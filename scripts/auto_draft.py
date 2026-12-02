"""Single-pass Gemini Flash caption drafter using 512px thumbnails & brand docs."""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import brand_config as bc
import build_dashboard
import gdrive_sync
import prep_media

DAY_NAME_MAP = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}


def _extract_json_block(raw_text: str) -> dict[str, Any]:
    text = (raw_text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        brace = re.search(r"(\{.*\})", text, flags=re.DOTALL)
        if brace:
            text = brace.group(1)
    return json.loads(text)


def _load_thumb_parts(prepped_folder: Path, limit: int = 8):
    from google.genai import types

    thumbs_dir = prepped_folder / "_thumbs"
    thumbs = sorted(thumbs_dir.glob("*.jpg"))[:limit]
    parts = []
    for t in thumbs:
        parts.append(types.Part.from_bytes(data=t.read_bytes(), mime_type="image/jpeg"))
    return parts


def _next_schedule_slot(cfg: dict[str, Any], existing_rows: list[dict[str, str]]) -> str:
    taken = {
        (r.get("scheduled_at") or "").strip()[:16]
        for r in existing_rows
        if r.get("status") in ("drafted", "approved", "published") and r.get("scheduled_at")
    }
    cadence = cfg.get("posting_cadence", {})
    pref_days = {DAY_NAME_MAP[d] for d in cadence.get("preferred_days", ["Mon", "Wed", "Fri", "Sun"]) if d in DAY_NAME_MAP}
    pref_times = cadence.get("preferred_times_local", ["12:30", "18:30"]) or ["12:30"]

    now = datetime.now()
    for day_offset in range(0, 30):
        day = now.date() + timedelta(days=day_offset)
        if pref_days and day.weekday() not in pref_days:
            continue
        for t_str in pref_times:
            hh, mm = map(int, t_str.split(":"))
            candidate = datetime.combine(day, datetime.min.time()).replace(hour=hh, minute=mm)
            if candidate <= now + timedelta(minutes=30):
                continue
            iso = candidate.strftime("%Y-%m-%dT%H:%M")
            if iso not in taken:
                return iso
    fallback = (now + timedelta(hours=3)).replace(minute=0, second=0, microsecond=0)
    return fallback.strftime("%Y-%m-%dT%H:%M")


def _has_size_and_price(text: str) -> tuple[bool, bool]:
    low = (text or "").lower()
    has_size = bool(
        re.search(r"\b(xxs|xs|s|m|l|xl|2xl|xxl|3xl|xxxl|small|medium|large)\b", low)
        or re.search(r"\b\d{2}\s*[x×]\s*\d{2}\b", low)
        or re.search(r"\bsize\s*[:=]\s*\w+", low)
    )
    has_price = bool(
        re.search(r"\$\s*\d+", low)
        or re.search(r"\b\d+\s*(?:usd|bucks|shipped)\b", low)
        or re.search(r"\bprice\s*[:=]\s*\d+", low)
    )
    return has_size, has_price


def _sanitize_draft_output(
    cfg: dict[str, Any],
    row: dict[str, str],
    draft: dict[str, Any],
    note_text: str,
    forced_mode: str | None = None,
) -> dict[str, str]:
    sellers_data = bc.read_json(cfg["sellers_json"], default={}) or {}
    inspo_handles = {
        (e.get("handle") or "").lstrip("@").lower()
        for e in sellers_data.get("aesthetic_inspiration", [])
    }

    detected_mode = bc.detect_post_mode(row["folder"], note_text)
    if forced_mode and forced_mode in bc.VALID_MODES:
        raw_mode = forced_mode
    elif detected_mode in bc.VALID_MODES:
        # Caption/folder detection (defaulting strictly to 'vault') is authoritative over model JSON
        raw_mode = detected_mode
    else:
        raw_mode = "vault"

    caption = (draft.get("caption") or "").strip()
    first_comment = (draft.get("first_comment") or "").strip()
    alt_text = (draft.get("alt_text") or "").strip()
    seller = (draft.get("seller_handle") or row.get("seller_handle") or "").strip()
    if seller and not seller.startswith("@"):
        seller = f"@{seller}"

    # Never auto-tag inspiration handles unless explicitly mentioned in folder/note
    if seller and seller.lstrip("@").lower() in inspo_handles:
        combined_hint = f"{row['folder']} {note_text}".lower()
        if seller.lstrip("@").lower() not in combined_hint:
            seller = ""

    if raw_mode == "forsale":
        has_size, has_price = _has_size_and_price(note_text)
        if not (has_size and has_price) and "[ADD SIZE / PRICE]" not in caption:
            caption = f"{caption}\n\n[ADD SIZE / PRICE]".strip()

    return {
        "content_pillar": raw_mode,
        "seller_handle": seller,
        "caption": caption,
        "first_comment": first_comment,
        "alt_text": alt_text,
    }


def _extract_mode_examples(raw_text: str, mode: str) -> str:
    """Return top preamble/guardrail plus only the section matching `mode`."""
    text = (raw_text or "").strip()
    if not text:
        return ""
    sections = re.split(r"(?m)^(?=##\s+)", text)
    has_preamble = bool(sections[0].strip()) and not sections[0].lstrip().startswith("##")
    preamble = sections[0].strip() if has_preamble else ""
    body_sections = sections[1:] if has_preamble else sections
    pattern = re.compile(rf"(?:`{re.escape(mode)}`|\b{re.escape(mode)}\b)", re.IGNORECASE)
    matched = [s.strip() for s in body_sections if pattern.search(s.splitlines()[0])]
    if not matched:
        return text[:2500]
    guardrail_lines = [ln for ln in preamble.splitlines() if "GUARDRAIL" in ln.upper()]
    header = "\n".join(guardrail_lines).strip() or preamble[:400]
    combined = f"{header}\n\n" + "\n\n".join(matched) if header else "\n\n".join(matched)
    return combined[:3600]


def _build_draft_prompt(
    cfg: dict[str, Any],
    row: dict[str, str],
    note_text: str,
    forced_mode: str | None = None,
) -> str:
    mode_hint = forced_mode if (forced_mode and forced_mode in bc.VALID_MODES) else bc.detect_post_mode(row["folder"], note_text)
    voice = cfg["brand_voice_md"].read_text(encoding="utf-8")[:2500] if cfg["brand_voice_md"].exists() else ""
    rules = cfg["house_rules_md"].read_text(encoding="utf-8")[:1800] if cfg["house_rules_md"].exists() else ""
    raw_examples = cfg["style_examples_md"].read_text(encoding="utf-8") if cfg["style_examples_md"].exists() else ""
    examples = _extract_mode_examples(raw_examples, mode_hint)
    sellers = cfg["sellers_json"].read_text(encoding="utf-8")[:1800] if cfg["sellers_json"].exists() else "{}"
    forsale_guard = (
        "\n- FOR SALE GUARDRAIL: Use ONLY explicit size, price, condition, or shipping from user_note/folder. "
        "NEVER invent or copy example specs; if size or price is missing, include '[ADD SIZE / PRICE]'."
        if mode_hint == "forsale"
        else ""
    )

    return f"""You are the social media manager for {cfg['handle']}.
Draft ONE Instagram post from the attached 512px thumbnail(s) and context below.

### HOUSE RULES
{rules}

### BRAND VOICE
{voice}

### STYLE EXAMPLES
{examples}

### SELLERS DIRECTORY
{sellers}

### POST INPUT METADATA
- post_id: {row['post_id']}
- folder: {row['folder']}
- media_type: {row['media_type']}
- required_mode: {mode_hint}
- detected_seller_hint: {row.get('seller_handle') or 'none'}
- user_note: {note_text or 'none'}{forsale_guard}

Return ONLY valid JSON with exact keys:
{{
  "content_pillar": "{mode_hint}",
  "seller_handle": "@handle or empty string",
  "caption": "1-3 punchy lines matching mode & voice, no hashtags",
  "first_comment": "1 collector question + 5-7 niche hashtags",
  "alt_text": "concise accessible visual description of the shirt/graphic"
}}
"""


def draft_single_post(
    brand: str,
    row: dict[str, str],
    all_rows: list[dict[str, str]],
    forced_mode: str | None = None,
) -> dict[str, str]:
    from google.genai import types

    cfg = bc.load_brand(brand)
    prepped_folder = cfg["prepped_dir"] / row["folder"]
    note_file = prepped_folder / "note.txt"
    note_text = note_file.read_text(encoding="utf-8").strip() if note_file.exists() else row.get("notes", "")

    client = bc.get_gemini_client()
    model = bc.get_verified_gemini_model(client)
    thumb_parts = _load_thumb_parts(prepped_folder)
    prompt = _build_draft_prompt(cfg, row, note_text, forced_mode=forced_mode)

    contents: list[Any] = list(thumb_parts) + [prompt]
    resp = client.models.generate_content(
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.4,
        ),
    )
    parsed = _extract_json_block(resp.text or "{}")
    cleaned = _sanitize_draft_output(cfg, row, parsed, note_text, forced_mode=forced_mode)

    row["content_pillar"] = cleaned["content_pillar"]
    row["seller_handle"] = cleaned["seller_handle"]
    row["caption"] = cleaned["caption"]
    row["first_comment"] = cleaned["first_comment"]
    row["alt_text"] = cleaned["alt_text"]
    if not row.get("scheduled_at"):
        row["scheduled_at"] = _next_schedule_slot(cfg, all_rows)
    row["status"] = "drafted"
    return row


def redraft_for_mode(brand: str, post_id: str, target_mode: str) -> dict[str, str]:
    """Switch a draft's mode and regenerate copy reusing already-prepped media on disk."""
    mode = (target_mode or "").strip().lower()
    if mode not in bc.VALID_MODES:
        raise ValueError(f"Unsupported mode '{target_mode}'")

    cfg = bc.load_brand(brand)
    rows = bc.read_pipeline(brand)
    row = next((r for r in rows if r.get("post_id") == post_id), None)
    if not row:
        raise ValueError(f"Post {post_id} not found in {brand}/pipeline.csv")
    if (row.get("status") or "").strip().lower() == "published":
        raise ValueError(f"Cannot switch mode on already published post {post_id}")

    prepped_folder = cfg["prepped_dir"] / row["folder"]
    if not prepped_folder.exists():
        raise FileNotFoundError(f"Prepped folder missing for {post_id}: {prepped_folder}")

    draft_single_post(brand, row, rows, forced_mode=mode)
    bc.write_pipeline(brand, rows)
    refresh_next_actions()
    build_dashboard.build_all()
    bc.append_log(f"Switched {brand} {post_id} to mode={mode} and regenerated draft")
    return row


def rewrite_draft_with_ai(
    brand: str,
    row: dict[str, str],
    instruction: str,
    use_thumbs: bool = True,
) -> dict[str, str]:
    """Rewrite an existing draft on demand (Telegram Mode B 'ai: <instruction>')."""
    from google.genai import types

    cfg = bc.load_brand(brand)
    prepped_folder = cfg["prepped_dir"] / row["folder"]
    note_file = prepped_folder / "note.txt"
    note_text = note_file.read_text(encoding="utf-8").strip() if note_file.exists() else ""
    voice = cfg["brand_voice_md"].read_text(encoding="utf-8")[:2000] if cfg["brand_voice_md"].exists() else ""
    rules = cfg["house_rules_md"].read_text(encoding="utf-8")[:1500] if cfg["house_rules_md"].exists() else ""

    client = bc.get_gemini_client()
    model = bc.get_verified_gemini_model(client)
    parts = _load_thumb_parts(prepped_folder) if use_thumbs else []

    prompt = f"""Revise this Instagram draft for {cfg['handle']} per the user's edit instruction.

### VOICE & RULES
{voice}
{rules}

### CURRENT DRAFT
- content_pillar: {row.get('content_pillar', 'vault')}
- seller_handle: {row.get('seller_handle', '')}
- caption: {row.get('caption', '')}
- first_comment: {row.get('first_comment', '')}
- note_txt: {note_text or 'none'}

### USER EDIT INSTRUCTION
{instruction}

Return ONLY valid JSON with keys:
{{"content_pillar": "...", "seller_handle": "...", "caption": "...", "first_comment": "...", "alt_text": "..."}}
"""
    resp = client.models.generate_content(
        model=model,
        contents=list(parts) + [prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.45,
        ),
    )
    parsed = _extract_json_block(resp.text or "{}")

    new_mode = (parsed.get("content_pillar") or row.get("content_pillar") or "vault").strip().lower()
    if new_mode not in bc.VALID_MODES:
        new_mode = row.get("content_pillar") or "vault"
    row["content_pillar"] = new_mode
    seller = (parsed.get("seller_handle") if "seller_handle" in parsed else row.get("seller_handle", "")) or ""
    if seller and not seller.startswith("@"):
        seller = f"@{seller}"
    row["seller_handle"] = seller
    new_caption = (parsed.get("caption") or row.get("caption", "")).strip()
    if new_mode == "forsale":
        has_size, has_price = _has_size_and_price(f"{note_text}\n{instruction}")
        if not (has_size and has_price) and "[ADD SIZE / PRICE]" not in new_caption:
            new_caption = f"{new_caption}\n\n[ADD SIZE / PRICE]".strip()
    row["caption"] = new_caption
    row["first_comment"] = (parsed.get("first_comment") or row.get("first_comment", "")).strip()
    row["alt_text"] = (parsed.get("alt_text") or row.get("alt_text", "")).strip()
    return row


def draft_comments_batch(brand: str) -> int:
    """Batch-draft suggested replies for pending comments using reply-bank.md (never auto-approves)."""
    from google.genai import types

    cfg = bc.load_brand(brand)
    inbox = bc.read_json(cfg["comments_inbox"], default=[]) or []
    pending = [c for c in inbox if c.get("status") == "pending" and not c.get("suggested_reply")]
    if not pending:
        print(f"[auto_draft] {brand}: no pending comments to draft.")
        return 0

    voice = cfg["brand_voice_md"].read_text(encoding="utf-8")[:1800] if cfg["brand_voice_md"].exists() else ""
    bank = cfg["reply_bank_md"].read_text(encoding="utf-8")[:2200] if cfg["reply_bank_md"].exists() else ""
    batch_items = [
        {"comment_id": c["comment_id"], "username": c.get("username", ""), "text": c.get("text", ""), "post_id": c.get("post_id", "")}
        for c in pending[:25]
    ]

    client = bc.get_gemini_client()
    model = bc.get_verified_gemini_model(client)
    prompt = f"""Draft concise, authentic replies for {cfg['handle']} using the Reply Bank and Brand Voice.
Never claim an item is for sale unless the reply clearly belongs to a sale thread.

### BRAND VOICE
{voice}

### REPLY BANK
{bank}

### COMMENTS
{json.dumps(batch_items, ensure_ascii=False)}

Return ONLY valid JSON: {{"replies": [{{"comment_id": "...", "suggested_reply": "..."}}]}}
"""
    resp = client.models.generate_content(
        model=model,
        contents=[prompt],
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.3),
    )
    parsed = _extract_json_block(resp.text or "{}")
    reply_map = {r["comment_id"]: r["suggested_reply"] for r in parsed.get("replies", []) if r.get("comment_id")}

    updated = 0
    for c in inbox:
        if c.get("comment_id") in reply_map:
            c["suggested_reply"] = reply_map[c["comment_id"]].strip()
            c["status"] = "drafted"
            updated += 1
    bc.write_json(cfg["comments_inbox"], inbox)
    build_dashboard.build_all()
    print(f"[auto_draft] {brand}: drafted {updated} comment reply suggestion(s).")
    return updated


def refresh_next_actions() -> None:
    """Keep plan/next-actions.json synced with live queue items + user reminders."""
    path = bc.PLAN_DIR / "next-actions.json"
    existing = bc.read_json(path, default=[]) or []
    static_items = [item for item in existing if not str(item.get("ref", "")).startswith("auto:")]

    dynamic_items: list[dict[str, str]] = []
    for b in bc.active_brands():
        rows = bc.read_pipeline(b)
        drafted = [r for r in rows if r.get("status") == "drafted"]
        approved = [r for r in rows if r.get("status") == "approved"]
        flagged = [r for r in drafted if "[ADD SIZE / PRICE]" in (r.get("caption") or "")]
        if flagged:
            dynamic_items.append(
                {
                    "when": "Today",
                    "status": "today",
                    "kind": "Prep",
                    "title": f"{len(flagged)} {b} forsale draft(s) need size/price",
                    "detail": ", ".join(r["post_id"] for r in flagged[:4]),
                    "ref": f"auto:{b}:forsale_flags",
                }
            )
        if drafted:
            dynamic_items.append(
                {
                    "when": "Review",
                    "status": "today",
                    "kind": "Reminder",
                    "title": f"{len(drafted)} {b} draft(s) awaiting Telegram approval",
                    "detail": ", ".join(r["post_id"] for r in drafted[:4]),
                    "ref": f"auto:{b}:drafted",
                }
            )
        if approved:
            dynamic_items.append(
                {
                    "when": "Queued",
                    "status": "upcoming",
                    "kind": "Sprint",
                    "title": f"{len(approved)} {b} post(s) approved & scheduled",
                    "detail": ", ".join(f"{r['post_id']} ({r.get('scheduled_at') or 'next'})" for r in approved[:4]),
                    "ref": f"auto:{b}:approved",
                }
            )
    bc.write_json(path, dynamic_items + static_items)


def run_brand(
    brand: str,
    post_id: str | None = None,
    skip_sync: bool = False,
    notify: bool = True,
) -> list[dict[str, str]]:
    if not skip_sync:
        gdrive_sync.sync_brand(brand)
    prep_media.prep_inbox(brand)

    rows = bc.read_pipeline(brand)
    targets = [
        r for r in rows
        if r.get("status") == "prepped" and (not post_id or r.get("post_id") == post_id)
    ]
    drafted: list[dict[str, str]] = []
    for row in targets:
        draft_single_post(brand, row, rows)
        bc.write_pipeline(brand, rows)
        drafted.append(row)

    if drafted:
        refresh_next_actions()
        build_dashboard.build_all()
        if notify:
            import telegram_approval

            for row in drafted:
                telegram_approval.send_approval_card(brand, row)
        bc.append_log(f"Drafted {len(drafted)} post(s) for {brand}: {', '.join(r['post_id'] for r in drafted)}")
    return drafted


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Drive, prep media, draft captions with Gemini, notify Telegram.")
    parser.add_argument("--brand", help="Brand slug (defaults to all enabled brands)")
    parser.add_argument("--post-id", help="Draft only a specific prepped post_id")
    parser.add_argument("--skip-sync", action="store_true", help="Skip Google Drive sync step")
    parser.add_argument("--no-telegram", action="store_true", help="Skip sending Telegram cards")
    parser.add_argument("--draft-comments", action="store_true", help="Batch-draft pending comment replies")
    args = parser.parse_args()

    for b in bc.resolve_brand_list(args.brand):
        if args.draft_comments:
            draft_comments_batch(b)
        else:
            run_brand(b, post_id=args.post_id, skip_sync=args.skip_sync, notify=not args.no_telegram)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

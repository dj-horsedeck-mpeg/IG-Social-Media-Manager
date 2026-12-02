"""4-button Telegram mobile approval, media upload intake, and conversational edit mode."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import brand_config as bc
import build_dashboard
import prep_media

OFFSET_PATH = bc.CACHE_DIR / "telegram_offset.json"
EDIT_STATE_PATH = bc.CACHE_DIR / "telegram_edit_state.json"
MAX_BOT_DOWNLOAD_BYTES = int(19.5 * 1024 * 1024)  # Guardrail below Telegram's 20 MB bot limit

MODE_BADGES = {
    "vault": "VAULT",
    "shoutout": "SHOUTOUT",
    "forsale": "FOR SALE",
    "drop_teaser": "DROP TEASER",
}


def _tg_creds() -> tuple[str, int]:
    bc.load_env()
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_raw = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_raw:
        raise RuntimeError("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID missing in .env")
    return token, int(chat_raw)


def _tg_call(method: str, data: dict[str, Any] | None = None, files: Any = None, timeout: int = 35) -> dict[str, Any]:
    token, _ = _tg_creds()
    url = f"https://api.telegram.org/bot{token}/{method}"
    try:
        resp = requests.post(url, data=data or {}, files=files, timeout=timeout)
    except requests.RequestException as exc:
        raise RuntimeError(f"Telegram {method} request error: {type(exc).__name__}") from exc
    body = resp.json() if resp.content else {}
    if not body.get("ok"):
        desc = body.get("description") or f"HTTP {resp.status_code}"
        raise RuntimeError(f"Telegram {method} failed: {desc}")
    return body["result"]


def notify_telegram(text: str, reply_markup: dict[str, Any] | None = None) -> dict[str, Any]:
    _, chat_id = _tg_creds()
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = json.dumps(reply_markup)
    return _tg_call("sendMessage", data=payload)


def _is_authorized_message(msg: dict[str, Any], allowed_id: int) -> bool:
    chat_id = (msg.get("chat") or {}).get("id")
    from_id = (msg.get("from") or {}).get("id")
    return chat_id == allowed_id and from_id == allowed_id


def _is_authorized_callback(cb: dict[str, Any], allowed_id: int) -> bool:
    from_id = (cb.get("from") or {}).get("id")
    msg_chat_id = ((cb.get("message") or {}).get("chat") or {}).get("id")
    return from_id == allowed_id and msg_chat_id == allowed_id


def _build_card_text(brand: str, row: dict[str, str], slide_count: int) -> str:
    cfg = bc.load_brand(brand)
    mode = (row.get("content_pillar") or "vault").lower()
    badge = MODE_BADGES.get(mode, mode.upper())
    seller = row.get("seller_handle") or "None"
    sched = row.get("scheduled_at") or "Next open slot"
    lines = [
        f"[{badge}] {cfg['handle']} | {row['post_id']}",
        f"Media: {row.get('media_type', 'IMAGE')} ({slide_count} slide{'s' if slide_count != 1 else ''})",
        f"Seller Credit: {seller}",
        f"Scheduled: {sched}",
        "",
        "Caption:",
        row.get("caption") or "(empty)",
        "",
        "First Comment:",
        row.get("first_comment") or "(empty)",
    ]
    return "\n".join(lines)[:4096]


def _approval_keyboard(brand: str, post_id: str, active_mode: str = "vault") -> dict[str, Any]:
    current = (active_mode or "vault").strip().lower()
    mode_buttons = [
        ("vault", "Vault"),
        ("shoutout", "Shoutout"),
        ("forsale", "For Sale"),
        ("drop_teaser", "Drop Teaser"),
    ]
    return {
        "inline_keyboard": [
            [
                {"text": "✅ Approve", "callback_data": f"approve:{brand}:{post_id}"},
                {"text": "🚀 Publish", "callback_data": f"publish_now:{brand}:{post_id}"},
                {"text": "✏️ Edit", "callback_data": f"edit:{brand}:{post_id}"},
                {"text": "❌ Reject", "callback_data": f"reject:{brand}:{post_id}"},
            ],
            [
                {
                    "text": f"✓ {label}" if key == current else label,
                    "callback_data": f"m:{brand}:{post_id}:{key}",
                }
                for key, label in mode_buttons
            ],
        ]
    }


def _update_card_message(cb: dict[str, Any], text: str, reply_markup: dict[str, Any] | None = None) -> None:
    """Update the tapped Telegram preview message in place; fall back to sendMessage if needed."""
    msg = cb.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    message_id = msg.get("message_id")
    if chat_id and message_id:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text[:4096],
        }
        if reply_markup is not None:
            payload["reply_markup"] = json.dumps(reply_markup)
        try:
            _tg_call("editMessageText", data=payload)
            return
        except RuntimeError as exc:
            if "message is not modified" in str(exc).lower():
                return
    notify_telegram(text, reply_markup=reply_markup)


def send_approval_card(brand: str, row: dict[str, str]) -> None:
    _, chat_id = _tg_creds()
    cfg = bc.load_brand(brand)
    prepped_folder = cfg["prepped_dir"] / row["folder"]
    thumbs = sorted((prepped_folder / "_thumbs").glob("*.jpg"))
    media_count = len(bc.top_level_media_files(prepped_folder)) or len(thumbs)

    if len(thumbs) == 1:
        with thumbs[0].open("rb") as fh:
            _tg_call(
                "sendPhoto",
                data={"chat_id": chat_id, "caption": f"Preview: {row['post_id']} ({cfg['handle']})"},
                files={"photo": fh},
            )
    elif len(thumbs) > 1:
        batch = thumbs[:10]
        files_map = {}
        media_spec = []
        handles = []
        try:
            for idx, tpath in enumerate(batch):
                field = f"file{idx}"
                fh = tpath.open("rb")
                handles.append(fh)
                files_map[field] = fh
                entry: dict[str, Any] = {"type": "photo", "media": f"attach://{field}"}
                if idx == 0:
                    entry["caption"] = f"Preview: {row['post_id']} ({len(thumbs)} slides)"
                media_spec.append(entry)
            _tg_call(
                "sendMediaGroup",
                data={"chat_id": chat_id, "media": json.dumps(media_spec)},
                files=files_map,
            )
        finally:
            for fh in handles:
                fh.close()

    card_text = _build_card_text(brand, row, media_count)
    notify_telegram(
        card_text,
        reply_markup=_approval_keyboard(brand, row["post_id"], row.get("content_pillar", "vault")),
    )


def _extract_media_item(msg: dict[str, Any]) -> dict[str, Any] | None:
    if msg.get("photo"):
        best = msg["photo"][-1]
        return {
            "file_id": best["file_id"],
            "file_size": best.get("file_size", 0),
            "filename": f"tg_photo_{best['file_unique_id']}.jpg",
            "kind": "photo",
        }
    if msg.get("video"):
        vid = msg["video"]
        name = vid.get("file_name") or f"tg_video_{vid['file_unique_id']}.mp4"
        return {
            "file_id": vid["file_id"],
            "file_size": vid.get("file_size", 0),
            "filename": name,
            "kind": "video",
        }
    if msg.get("document"):
        doc = msg["document"]
        name = doc.get("file_name") or f"tg_doc_{doc['file_unique_id']}"
        ext = Path(name).suffix.lower()
        mime = (doc.get("mime_type") or "").lower()
        if ext in bc.IMAGE_EXTS or ext in bc.VIDEO_EXTS or mime.startswith(("image/", "video/")):
            if not ext and mime.startswith("image/"):
                name += "." + mime.split("/")[-1].replace("jpeg", "jpg")
            return {
                "file_id": doc["file_id"],
                "file_size": doc.get("file_size", 0),
                "filename": name,
                "kind": "document",
            }
    return None


def _download_tg_file(file_id: str, dest_path: Path) -> Path:
    token, _ = _tg_creds()
    info = _tg_call("getFile", data={"file_id": file_id})
    file_path = info["file_path"]
    url = f"https://api.telegram.org/file/bot{token}/{file_path}"
    resp = requests.get(url, timeout=60, stream=True)
    resp.raise_for_status()
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if not dest_path.suffix:
        dest_path = dest_path.with_suffix(Path(file_path).suffix or ".jpg")
    with dest_path.open("wb") as fh:
        for chunk in resp.iter_content(chunk_size=1024 * 256):
            if chunk:
                fh.write(chunk)
    return dest_path


def _parse_brand_route(caption: str) -> tuple[str, str]:
    raw = (caption or "").strip()
    low = raw.lower()
    for b in bc.list_brands():
        cfg = bc.load_brand(b)
        tag = (cfg.get("telegram_tag") or f"#{b}").strip().lower()
        if tag and re.match(rf"^{re.escape(tag)}(?:\b|$|\s)", low):
            stripped = raw[len(tag):].strip()
            return b, stripped
    return bc.resolve_default_brand(), raw


def _handle_callback(cb: dict[str, Any]) -> None:
    cb_id = cb["id"]
    data = cb.get("data") or ""
    parts = data.split(":")
    if len(parts) < 3:
        _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": "Unknown action"})
        return
    action = parts[0]
    brand = parts[1]
    post_id = parts[2]
    rows = bc.read_pipeline(brand)
    row = next((r for r in rows if r.get("post_id") == post_id), None)
    if not row:
        _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Post {post_id} not found"})
        return

    if action in ("m", "mode") and len(parts) == 4:
        target_mode = parts[3].strip().lower()
        if target_mode not in bc.VALID_MODES:
            _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Unknown mode {target_mode}"})
            return
        if (row.get("status") or "").strip().lower() == "published":
            _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"{post_id} is already published"})
            return

        _tg_call(
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": f"Redrafting as {MODE_BADGES.get(target_mode, target_mode)}..."},
        )
        edit_state = bc.read_json(EDIT_STATE_PATH, default=None)
        if edit_state and edit_state.get("brand") == brand and edit_state.get("post_id") == post_id:
            EDIT_STATE_PATH.unlink(missing_ok=True)

        import auto_draft

        updated_row = auto_draft.redraft_for_mode(brand, post_id, target_mode)
        cfg = bc.load_brand(brand)
        prepped_folder = cfg["prepped_dir"] / updated_row["folder"]
        media_count = len(bc.top_level_media_files(prepped_folder)) or len(list((prepped_folder / "_thumbs").glob("*.jpg")))
        _update_card_message(
            cb,
            _build_card_text(brand, updated_row, media_count),
            reply_markup=_approval_keyboard(brand, post_id, updated_row.get("content_pillar", target_mode)),
        )
        return

    if action == "approve":
        row["status"] = "approved"
        bc.write_pipeline(brand, rows)
        import auto_draft

        auto_draft.refresh_next_actions()
        build_dashboard.build_all()
        _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Approved {post_id}"})
        notify_telegram(f"✅ Approved `{post_id}` ({brand}). Scheduled for `{row.get('scheduled_at') or 'next slot'}`.")

    elif action == "publish_now":
        row["status"] = "approved"
        bc.write_pipeline(brand, rows)
        build_dashboard.build_all()
        _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Publishing {post_id} now..."})
        notify_telegram(f"🚀 Publishing `{post_id}` to Instagram now...")
        import publish_ig

        publish_ig.publish_single(brand, post_id, force=True)

    elif action == "edit":
        bc.write_json(
            EDIT_STATE_PATH,
            {
                "brand": brand,
                "post_id": post_id,
                "started_at": datetime.now().isoformat(timespec="seconds"),
            },
        )
        _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Editing {post_id}"})
        notify_telegram(
            f"✏️ Editing `{post_id}` ({brand}). Send one of:\n"
            "• Plain text -> replace caption directly\n"
            "• `ai: <instruction>` -> rewrite caption/first comment with Gemini\n"
            "• Photo(s)/video -> add slides (prefix caption with `replace` to swap all media, add `ai: ...` to also redraft)\n"
            "• `cancel` -> exit edit mode"
        )

    elif action == "reject":
        if (row.get("status") or "").strip().lower() == "published":
            _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"{post_id} is already published"})
            return
        deleted = prep_media.delete_draft_media(brand, row)
        rows = [r for r in rows if r.get("post_id") != post_id]
        bc.write_pipeline(brand, rows)

        edit_state = bc.read_json(EDIT_STATE_PATH, default=None)
        if edit_state and edit_state.get("brand") == brand and edit_state.get("post_id") == post_id:
            EDIT_STATE_PATH.unlink(missing_ok=True)

        import auto_draft

        auto_draft.refresh_next_actions()
        build_dashboard.build_all()
        bc.append_log(f"Rejected & deleted {brand} {post_id} ({len(deleted)} local item(s) removed)")
        print(f"[telegram_approval] Rejected & permanently deleted {brand} {post_id} ({len(deleted)} item(s))")
        _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"Rejected & deleted {post_id}"})
        cleanup_note = (
            f"🗑 Staged files permanently deleted ({len(deleted)} item{'s' if len(deleted) != 1 else ''})."
            if deleted
            else "🗑 No staged files remained on disk."
        )
        _update_card_message(
            cb,
            f"❌ Rejected `{post_id}` ({brand}) — removed from queue.\n{cleanup_note}",
            reply_markup={"inline_keyboard": []},
        )


def _handle_media_batch(messages: list[dict[str, Any]]) -> None:
    items: list[dict[str, Any]] = []
    captions: list[str] = []
    for msg in messages:
        media = _extract_media_item(msg)
        if not media:
            continue
        if media["file_size"] > MAX_BOT_DOWNLOAD_BYTES:
            notify_telegram(
                f"⚠️ File `{media['filename']}` exceeds Telegram's 20 MB bot limit "
                f"({media['file_size'] / (1024 * 1024):.1f} MB). Drop large 4K videos into your Google Drive Inbox folder instead."
            )
            return
        items.append(media)
        cap = (msg.get("caption") or "").strip()
        if cap:
            captions.append(cap)

    if not items:
        return

    full_caption = "\n".join(dict.fromkeys(captions)).strip()
    edit_state = bc.read_json(EDIT_STATE_PATH, default=None)

    # Mode B: Edit Existing Draft media (validate target still exists in prepped queue)
    if edit_state and edit_state.get("post_id"):
        brand = edit_state["brand"]
        post_id = edit_state["post_id"]
        e_cfg = bc.load_brand(brand)
        e_row = next((r for r in bc.read_pipeline(brand) if r.get("post_id") == post_id), None)
        if not e_row or not (e_cfg["prepped_dir"] / e_row["folder"]).exists():
            EDIT_STATE_PATH.unlink(missing_ok=True)
            edit_state = None

    if edit_state and edit_state.get("post_id"):
        brand = edit_state["brand"]
        post_id = edit_state["post_id"]
        low_cap = full_caption.lower()
        is_replace = low_cap.startswith("replace")
        ai_match = re.search(r"\bai\s*:\s*(.+)$", full_caption, flags=re.IGNORECASE | re.DOTALL)

        tmp_dir = bc.CACHE_DIR / f"tg_edit_{int(time.time())}"
        downloaded: list[Path] = []
        try:
            for idx, m in enumerate(items, start=1):
                p = _download_tg_file(m["file_id"], tmp_dir / f"{idx:02d}_{bc.sanitize_slug(m['filename'], 40)}")
                downloaded.append(p)
            row = prep_media.add_media_to_post(brand, post_id, downloaded, replace_media=is_replace)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

        if ai_match:
            import auto_draft

            rows = bc.read_pipeline(brand)
            target = next(r for r in rows if r["post_id"] == post_id)
            auto_draft.rewrite_draft_with_ai(brand, target, ai_match.group(1).strip(), use_thumbs=True)
            bc.write_pipeline(brand, rows)
            row = target

        EDIT_STATE_PATH.unlink(missing_ok=True)
        build_dashboard.build_all()
        send_approval_card(brand, row)
        return

    # Mode A: New Post Upload
    brand, clean_caption = _parse_brand_route(full_caption)
    cfg = bc.load_brand(brand)
    mode = bc.detect_post_mode("", clean_caption)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    folder_name = f"{mode}_tg_{stamp}"
    dest_dir = cfg["inbox_dir"] / folder_name
    dest_dir.mkdir(parents=True, exist_ok=True)

    for idx, m in enumerate(items, start=1):
        fname = f"{idx:02d}_{bc.sanitize_slug(m['filename'], 40)}"
        _download_tg_file(m["file_id"], dest_dir / fname)

    if clean_caption:
        bc.atomic_write_text(dest_dir / "note.txt", clean_caption + "\n")

    notify_telegram(f"Received {len(items)} file(s) -> prepping & drafting now... ({cfg['handle']})")
    import auto_draft

    auto_draft.run_brand(brand, skip_sync=True, notify=True)


def _handle_text_message(msg: dict[str, Any]) -> None:
    text = (msg.get("text") or "").strip()
    if not text:
        return
    edit_state = bc.read_json(EDIT_STATE_PATH, default=None)

    if edit_state and edit_state.get("post_id"):
        brand = edit_state["brand"]
        post_id = edit_state["post_id"]
        if text.lower() == "cancel":
            EDIT_STATE_PATH.unlink(missing_ok=True)
            notify_telegram(f"Cancelled edit mode for `{post_id}`.")
            return

        rows = bc.read_pipeline(brand)
        row = next((r for r in rows if r.get("post_id") == post_id), None)
        if not row:
            EDIT_STATE_PATH.unlink(missing_ok=True)
            notify_telegram(f"Post `{post_id}` no longer exists; cleared edit state.")
            return

        if text.lower().startswith("ai:"):
            instruction = text[3:].strip()
            import auto_draft

            auto_draft.rewrite_draft_with_ai(brand, row, instruction, use_thumbs=True)
        else:
            row["caption"] = text

        bc.write_pipeline(brand, rows)
        EDIT_STATE_PATH.unlink(missing_ok=True)
        build_dashboard.build_all()
        send_approval_card(brand, row)
        return

    if text.lower() in ("/start", "/status", "status"):
        default_brand = bc.resolve_default_brand()
        default_cfg = bc.load_brand(default_brand)
        rows = bc.read_pipeline(default_brand)
        drafted = sum(1 for r in rows if r.get("status") == "drafted")
        approved = sum(1 for r in rows if r.get("status") == "approved")
        published = sum(1 for r in rows if r.get("status") == "published")
        notify_telegram(
            f"IG_Agent Ready ({default_cfg['handle']})\n"
            f"Drafted: {drafted} | Approved: {approved} | Published: {published}\n"
            "Send 1+ photos/video anytime to create a draft (prefix `#brand2` to route to your second brand)."
        )


def _fetch_updates(offset: int | None, timeout: int = 0) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"timeout": timeout, "allowed_updates": json.dumps(["message", "callback_query"])}
    if offset is not None:
        params["offset"] = offset
    return _tg_call("getUpdates", data=params, timeout=max(35, timeout + 10))


def check_approvals_once(poll_timeout: int = 0) -> int:
    """Poll Telegram once (with 2.5s album debounce if media_group_id seen), process updates, return count."""
    bc.ensure_dirs()
    _, allowed_id = _tg_creds()
    offset_data = bc.read_json(OFFSET_PATH, default={}) or {}
    offset = offset_data.get("offset")

    updates = _fetch_updates(offset, timeout=poll_timeout)
    if not updates:
        return 0

    # Debounce multi-photo albums arriving across adjacent getUpdates chunks
    has_media_group = any((u.get("message") or {}).get("media_group_id") for u in updates)
    if has_media_group:
        next_offset = max(u["update_id"] for u in updates) + 1
        time.sleep(2.5)
        more = _fetch_updates(next_offset, timeout=0)
        if more:
            updates.extend(more)

    max_id = max(u["update_id"] for u in updates)
    bc.write_json(OFFSET_PATH, {"offset": max_id + 1})

    media_groups: dict[str, list[dict[str, Any]]] = {}
    group_order: list[str] = []

    for upd in updates:
        if "callback_query" in upd:
            cb = upd["callback_query"]
            if not _is_authorized_callback(cb, allowed_id):
                continue
            _handle_callback(cb)
        elif "message" in upd:
            msg = upd["message"]
            if not _is_authorized_message(msg, allowed_id):
                continue
            media = _extract_media_item(msg)
            if media:
                gid = msg.get("media_group_id") or f"single_{msg['message_id']}"
                if gid not in media_groups:
                    media_groups[gid] = []
                    group_order.append(gid)
                media_groups[gid].append(msg)
            elif msg.get("text"):
                _handle_text_message(msg)

    for gid in group_order:
        _handle_media_batch(media_groups[gid])

    return len(updates)


def main() -> int:
    parser = argparse.ArgumentParser(description="Telegram 4-button approval & mobile upload handler.")
    parser.add_argument("--check-approvals", action="store_true", help="Poll once, handle updates/albums, exit")
    parser.add_argument("--listen", action="store_true", help="Run continuous Telegram polling loop")
    args = parser.parse_args()

    if args.listen:
        print("[telegram_approval] Listening for Telegram updates (Ctrl+C to stop)...")
        while True:
            try:
                check_approvals_once(poll_timeout=20)
            except KeyboardInterrupt:
                break
            except Exception as exc:
                print(f"[telegram_approval] Poll error: {exc}")
                time.sleep(5)
        return 0

    check_approvals_once(poll_timeout=0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

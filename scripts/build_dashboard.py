"""Generate dashboard/data.js for all brands so the static HTML dashboard works over file://."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import brand_config as bc

STATUS_STAGES = ("prepped", "drafted", "approved", "published", "rejected")


def _post_thumbs_rel(cfg: dict[str, Any], row: dict[str, str]) -> list[str]:
    folder_name = (row.get("folder") or "").strip()
    if not folder_name:
        return []
    stage_dir = "3-posted" if row.get("status") == "published" else "2-prepped"
    base = cfg["posted_dir"] if row.get("status") == "published" else cfg["prepped_dir"]
    thumbs_dir = base / folder_name / "_thumbs"
    if not thumbs_dir.exists():
        alt_base = cfg["prepped_dir"] if stage_dir == "3-posted" else cfg["posted_dir"]
        alt_stage = "2-prepped" if stage_dir == "3-posted" else "3-posted"
        if (alt_base / folder_name / "_thumbs").exists():
            thumbs_dir = alt_base / folder_name / "_thumbs"
            stage_dir = alt_stage
        else:
            return []
    thumbs = sorted(thumbs_dir.glob("*.jpg"))
    brand = cfg["brand"]
    return [f"../brands/{brand}/{stage_dir}/{folder_name}/_thumbs/{t.name}" for t in thumbs]


def _read_text_safe(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _build_brand_payload(brand: str) -> dict[str, Any]:
    cfg = bc.load_brand(brand)
    rows = bc.read_pipeline(brand)
    collabs = bc.read_collabs(brand)
    sellers_dir = bc.read_json(cfg["sellers_json"], default={}) or {}
    comments = bc.read_json(cfg["comments_inbox"], default=[]) or []

    counts = {s: 0 for s in STATUS_STAGES}
    seller_credits: dict[str, int] = {}
    enriched_posts: list[dict[str, Any]] = []

    for r in rows:
        st = (r.get("status") or "prepped").lower()
        if st in counts:
            counts[st] += 1
        sh = (r.get("seller_handle") or "").strip().lstrip("@").lower()
        if sh:
            seller_credits[sh] = seller_credits.get(sh, 0) + 1
        enriched = dict(r)
        enriched["thumbs"] = _post_thumbs_rel(cfg, r)
        for num_field in ("likes", "comments", "saves", "shares", "reach"):
            try:
                enriched[num_field] = int(r.get(num_field) or 0)
            except ValueError:
                enriched[num_field] = 0
        enriched_posts.append(enriched)

    pending_comments = sum(1 for c in comments if c.get("status") in ("pending", "drafted", "approved"))

    enriched_collabs: list[dict[str, Any]] = []
    seen_handles: set[str] = set()
    for c in collabs:
        h = (c.get("handle") or "").strip().lstrip("@").lower()
        seen_handles.add(h)
        row_copy = dict(c)
        row_copy["posts_credited"] = seller_credits.get(h, 0)
        enriched_collabs.append(row_copy)

    # Ensure sellers_directory handles always appear in network view even if omitted from CSV
    for group_key in ("featured_sellers", "aesthetic_inspiration", "collab_artists"):
        for item in sellers_dir.get(group_key, []):
            h = (item.get("handle") or "").strip().lstrip("@").lower()
            if h and h not in seen_handles:
                seen_handles.add(h)
                enriched_collabs.append(
                    {
                        "handle": h,
                        "category": item.get("category", group_key),
                        "relationship": group_key.replace("_", " ").title(),
                        "status": "watching",
                        "last_touch": "",
                        "story_reposts": "0",
                        "notes": item.get("notes", ""),
                        "posts_credited": seller_credits.get(h, 0),
                    }
                )

    return {
        "brand": brand,
        "handle": cfg["handle"],
        "display_name": cfg.get("display_name", brand),
        "tagline": cfg.get("tagline", ""),
        "enabled": bool(cfg.get("enabled", False)),
        "active_phase": cfg.get("active_phase", "phase_1_curation"),
        "phases": cfg.get("phases", ["phase_1_curation", "phase_2_drops"]),
        "posting_cadence": cfg.get("posting_cadence", {}),
        "funnel": counts,
        "pending_comments": pending_comments,
        "posts": enriched_posts,
        "collabs": enriched_collabs,
        "sellers_directory": sellers_dir,
        "comments_inbox": comments,
        "docs": {
            "brand_voice": _read_text_safe(cfg["brand_voice_md"]),
            "house_rules": _read_text_safe(cfg["house_rules_md"]),
            "style_examples": _read_text_safe(cfg["style_examples_md"]),
            "reply_bank": _read_text_safe(cfg["reply_bank_md"]),
            "dm_templates": _read_text_safe(cfg["dm_templates_md"]),
        },
    }


def build_all() -> Path:
    bc.ensure_dirs()
    brands = bc.list_brands()
    next_actions = bc.read_json(bc.PLAN_DIR / "next-actions.json", default=[]) or []
    health = bc.read_json(bc.CACHE_DIR / "health_status.json", default={}) or {}

    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "default_brand": bc.resolve_default_brand() if brands else "",
        "brand_order": brands,
        "next_actions": next_actions,
        "health": health,
        "brands": {b: _build_brand_payload(b) for b in brands},
    }

    js_text = "// Auto-generated by scripts/build_dashboard.py\nwindow.IG_DASHBOARD = " + json.dumps(
        payload, ensure_ascii=False, indent=2
    ) + ";\n"
    out_path = bc.DASHBOARD_DIR / "data.js"
    bc.atomic_write_text(out_path, js_text)
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build dashboard/data.js for all brands.")
    parser.parse_args()
    out = build_all()
    print(f"[build_dashboard] Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

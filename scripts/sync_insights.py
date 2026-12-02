"""Sync post insights (reach, saves, shares, likes, comments) and unanswered comments."""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import brand_config as bc
import build_dashboard


def _graph_get(path: str, token: str, params: dict[str, Any]) -> dict[str, Any]:
    url = f"{bc.graph_base_url()}/{path.lstrip('/')}"
    q = dict(params)
    q["access_token"] = token
    resp = requests.get(url, params=q, timeout=25)
    body = resp.json() if resp.content else {}
    if resp.status_code >= 400 or "error" in body:
        err = (body.get("error") or {}).get("message", resp.text[:200])
        raise RuntimeError(err)
    return body


def sync_brand(brand: str) -> dict[str, int]:
    cfg = bc.load_brand(brand)
    ig_id = cfg["ig_account_id"]
    token = cfg["ig_access_token"]
    if not ig_id or not token:
        print(f"[sync_insights] {brand}: skipped (IG credentials not set).")
        return {"posts_updated": 0, "new_comments": 0}

    own_handle = cfg["handle"].lstrip("@").lower()
    rows = bc.read_pipeline(brand)
    inbox: list[dict[str, Any]] = bc.read_json(cfg["comments_inbox"], default=[]) or []
    known_cids = {c.get("comment_id") for c in inbox if c.get("comment_id")}

    posts_updated = 0
    new_comments = 0

    for row in rows:
        ig_media_id = (row.get("ig_media_id") or "").strip()
        if row.get("status") != "published" or not ig_media_id:
            continue

        try:
            meta = _graph_get(ig_media_id, token, {"fields": "id,like_count,comments_count"})
            if "like_count" in meta:
                row["likes"] = str(meta["like_count"])
            if "comments_count" in meta:
                row["comments"] = str(meta["comments_count"])
            posts_updated += 1
        except Exception as exc:
            print(f"[sync_insights] {row['post_id']} counts skipped: {exc}")

        try:
            ins = _graph_get(f"{ig_media_id}/insights", token, {"metric": "reach,saved,shares"})
            for item in ins.get("data", []):
                name = item.get("name")
                vals = item.get("values") or []
                val = vals[0].get("value", 0) if vals else 0
                if name == "reach":
                    row["reach"] = str(val)
                elif name == "saved":
                    row["saves"] = str(val)
                elif name == "shares":
                    row["shares"] = str(val)
        except Exception as exc:
            print(f"[sync_insights] {row['post_id']} insights skipped: {exc}")

        try:
            cmts = _graph_get(
                f"{ig_media_id}/comments",
                token,
                {"fields": "id,text,username,timestamp,replies{id,username}"},
            )
            for c in cmts.get("data", []):
                cid = c.get("id")
                if not cid or cid in known_cids:
                    continue
                username = (c.get("username") or "").lstrip("@")
                if username.lower() == own_handle:
                    continue
                replies = (c.get("replies") or {}).get("data", [])
                already_replied = any((r.get("username") or "").lower() == own_handle for r in replies)
                if already_replied:
                    continue
                inbox.append(
                    {
                        "comment_id": cid,
                        "post_id": row["post_id"],
                        "ig_media_id": ig_media_id,
                        "username": username,
                        "text": c.get("text", ""),
                        "timestamp": c.get("timestamp", ""),
                        "suggested_reply": "",
                        "reply_text": "",
                        "status": "pending",
                        "fetched_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                known_cids.add(cid)
                new_comments += 1
        except Exception as exc:
            print(f"[sync_insights] {row['post_id']} comments skipped: {exc}")

    bc.write_pipeline(brand, rows)
    bc.write_json(cfg["comments_inbox"], inbox)
    build_dashboard.build_all()
    print(f"[sync_insights] {brand}: updated {posts_updated} post(s), {new_comments} new comment(s).")
    return {"posts_updated": posts_updated, "new_comments": new_comments}


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync IG post insights and unanswered comments.")
    parser.add_argument("--brand", help="Brand slug (defaults to all enabled brands)")
    args = parser.parse_args()

    for b in bc.resolve_brand_list(args.brand):
        sync_brand(b)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

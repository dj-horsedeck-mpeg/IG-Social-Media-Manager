"""Post ONLY explicitly approved comment replies from comments_inbox.json."""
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


def reply_brand(brand: str, dry_run: bool = False) -> int:
    cfg = bc.load_brand(brand)
    inbox: list[dict[str, Any]] = bc.read_json(cfg["comments_inbox"], default=[]) or []
    approved = [c for c in inbox if c.get("status") == "approved"]
    if not approved:
        print(f"[reply_comments] {brand}: no approved replies waiting.")
        return 0

    token = cfg["ig_access_token"]
    if not dry_run and not token:
        raise RuntimeError(f"Missing IG_ACCESS_TOKEN_{cfg['env_suffix']} in .env")

    sent = 0
    for item in approved:
        msg = (item.get("reply_text") or item.get("suggested_reply") or "").strip()
        cid = item.get("comment_id")
        if not cid or not msg:
            continue
        if dry_run:
            print(f"[dry-run] Would POST {bc.graph_base_url()}/{cid}/replies -> @{item.get('username')}: {msg}")
            sent += 1
            continue
        resp = requests.post(
            f"{bc.graph_base_url()}/{cid}/replies",
            data={"message": msg, "access_token": token},
            timeout=25,
        )
        body = resp.json() if resp.content else {}
        if resp.status_code >= 400 or "error" in body:
            err = (body.get("error") or {}).get("message", resp.text[:200])
            print(f"[reply_comments] Failed {cid}: {err}")
            continue
        item["status"] = "replied"
        item["reply_id"] = body.get("id", "")
        item["replied_at"] = datetime.now(timezone.utc).isoformat()
        sent += 1

    if not dry_run and sent:
        bc.write_json(cfg["comments_inbox"], inbox)
        build_dashboard.build_all()
        bc.append_log(f"Posted {sent} approved comment replie(s) for {brand}")
    return sent


def main() -> int:
    parser = argparse.ArgumentParser(description="Post explicitly approved comment replies.")
    parser.add_argument("--brand", help="Brand slug (defaults to all enabled brands)")
    parser.add_argument("--dry-run", action="store_true", help="Print approved replies without posting")
    args = parser.parse_args()

    for b in bc.resolve_brand_list(args.brand):
        reply_brand(b, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

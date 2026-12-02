"""Publish ONLY explicitly approved posts via Meta Graph API v27.0 and Cloudflare R2."""
from __future__ import annotations

import argparse
import json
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
import r2_stage


def _graph_post(path: str, token: str, payload: dict[str, Any]) -> dict[str, Any]:
    url = f"{bc.graph_base_url()}/{path.lstrip('/')}"
    data = dict(payload)
    data["access_token"] = token
    resp = requests.post(url, data=data, timeout=45)
    body = resp.json() if resp.content else {}
    if resp.status_code >= 400 or "error" in body:
        err = body.get("error", {}) if isinstance(body, dict) else {}
        msg = err.get("message") or resp.text[:300]
        raise RuntimeError(f"Graph POST {path} failed ({resp.status_code}): {msg}")
    return body


def _graph_get(path: str, token: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{bc.graph_base_url()}/{path.lstrip('/')}"
    q = dict(params or {})
    q["access_token"] = token
    resp = requests.get(url, params=q, timeout=30)
    body = resp.json() if resp.content else {}
    if resp.status_code >= 400 or "error" in body:
        err = body.get("error", {}) if isinstance(body, dict) else {}
        msg = err.get("message") or resp.text[:300]
        raise RuntimeError(f"Graph GET {path} failed ({resp.status_code}): {msg}")
    return body


def _poll_container(container_id: str, token: str, timeout_s: int = 180) -> str:
    deadline = time.time() + timeout_s
    delay = 3.0
    while time.time() < deadline:
        info = _graph_get(container_id, token, {"fields": "status_code,status"})
        code = (info.get("status_code") or "").upper()
        if code in ("FINISHED", "PUBLISHED"):
            return code
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Container {container_id} failed with {code}: {info.get('status', '')}")
        time.sleep(delay)
        delay = min(delay * 1.3, 10.0)
    raise TimeoutError(f"Timed out waiting for container {container_id} to finish")


def _create_container_with_fallback(
    ig_id: str, token: str, payload: dict[str, Any], dry_run: bool = False
) -> str:
    if dry_run:
        return "dry_run_container"
    try:
        res = _graph_post(f"{ig_id}/media", token, payload)
        return res["id"]
    except RuntimeError as exc:
        if "user_tags" in payload or "alt_text" in payload:
            fallback = {k: v for k, v in payload.items() if k not in ("user_tags", "alt_text")}
            print(f"[publish_ig] Retrying container without optional user_tags/alt_text: {exc}")
            res = _graph_post(f"{ig_id}/media", token, fallback)
            return res["id"]
        raise


def _is_due(scheduled_at: str) -> bool:
    raw = (scheduled_at or "").strip()
    if not raw:
        return True
    try:
        dt = datetime.fromisoformat(raw.replace("Z", ""))
        return datetime.now() >= dt
    except ValueError:
        return True


def _user_tags_json(row: dict[str, str]) -> str | None:
    handle = (row.get("seller_handle") or "").strip().lstrip("@")
    if not handle:
        return None
    return json.dumps([{"username": handle, "x": 0.5, "y": 0.5}])


def _archive_to_posted(cfg: dict[str, Any], folder_name: str) -> None:
    src = cfg["prepped_dir"] / folder_name
    if not src.exists():
        return
    dst = cfg["posted_dir"] / folder_name
    if dst.exists():
        dst = cfg["posted_dir"] / f"{folder_name}_{datetime.now().strftime('%H%M%S')}"
    shutil.move(str(src), str(dst))


def _notify_safe(text: str) -> None:
    try:
        import telegram_approval

        telegram_approval.notify_telegram(text)
    except Exception as exc:
        print(f"[publish_ig] Telegram notify skipped: {exc}")


def publish_single(
    brand: str,
    post_id: str,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Publish a single approved row from pipeline.csv."""
    cfg = bc.load_brand(brand)
    rows = bc.read_pipeline(brand)
    row = next((r for r in rows if r.get("post_id") == post_id), None)
    if not row:
        raise ValueError(f"Post {post_id} not found in {brand}/pipeline.csv")

    if row.get("status") != "approved":
        raise PermissionError(
            f"Refusing to publish {post_id}: status is '{row.get('status')}', must be 'approved'."
        )
    if not force and not dry_run and not _is_due(row.get("scheduled_at", "")):
        return {"post_id": post_id, "status": "skipped_not_due", "scheduled_at": row.get("scheduled_at")}

    folder = cfg["prepped_dir"] / row["folder"]
    media_files = bc.top_level_media_files(folder)
    if not media_files:
        raise FileNotFoundError(f"No formatted media files found in {folder}")

    media_type = (row.get("media_type") or "IMAGE").upper()
    if media_type == "CAROUSEL" and not (2 <= len(media_files) <= 20):
        if len(media_files) == 1:
            media_type = "REELS" if media_files[0].suffix.lower() in bc.VIDEO_EXTS else "IMAGE"
        else:
            media_files = media_files[:20]

    if not dry_run:
        if not cfg["ig_account_id"] or not cfg["ig_access_token"]:
            raise RuntimeError(f"Missing IG_ACCOUNT_ID_{cfg['env_suffix']} or IG_ACCESS_TOKEN_{cfg['env_suffix']} in .env")

    if dry_run:
        plan = {
            "dry_run": True,
            "brand": brand,
            "post_id": post_id,
            "media_type": media_type,
            "endpoint": f"{bc.graph_base_url()}/{cfg['ig_account_id'] or '<IG_ACCOUNT_ID>'}/media",
            "slides": [p.name for p in media_files],
            "seller_handle": row.get("seller_handle", ""),
            "caption_preview": (row.get("caption") or "")[:140],
            "first_comment_preview": (row.get("first_comment") or "")[:120],
        }
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        return plan

    ig_id = cfg["ig_account_id"]
    token = cfg["ig_access_token"]
    staged = r2_stage.stage_post_media(brand, post_id, media_files)
    staged_keys = [s["key"] for s in staged]

    try:
        caption = row.get("caption") or ""
        alt_text = (row.get("alt_text") or "").strip()
        user_tags = _user_tags_json(row)

        if media_type == "STORIES":
            item = staged[0]
            payload: dict[str, Any] = {"media_type": "STORIES"}
            payload["video_url" if item["is_video"] else "image_url"] = item["url"]
            creation_id = _create_container_with_fallback(ig_id, token, payload)
            _poll_container(creation_id, token)

        elif media_type == "REELS" or (media_type == "IMAGE" and staged[0]["is_video"]):
            item = staged[0]
            payload = {
                "media_type": "REELS",
                "video_url": item["url"],
                "caption": caption,
                "share_to_feed": "true",
            }
            creation_id = _create_container_with_fallback(ig_id, token, payload)
            _poll_container(creation_id, token)

        elif media_type == "CAROUSEL" and len(staged) >= 2:
            child_ids: list[str] = []
            for idx, item in enumerate(staged[:20]):
                cpayload: dict[str, Any] = {"is_carousel_item": "true"}
                if item["is_video"]:
                    cpayload["media_type"] = "VIDEO"
                    cpayload["video_url"] = item["url"]
                else:
                    cpayload["image_url"] = item["url"]
                    if alt_text:
                        cpayload["alt_text"] = alt_text
                    if idx == 0 and user_tags:
                        cpayload["user_tags"] = user_tags
                cid = _create_container_with_fallback(ig_id, token, cpayload)
                _poll_container(cid, token)
                child_ids.append(cid)

            parent_payload = {
                "media_type": "CAROUSEL",
                "children": ",".join(child_ids),
                "caption": caption,
            }
            creation_id = _create_container_with_fallback(ig_id, token, parent_payload)
            _poll_container(creation_id, token)

        else:
            item = staged[0]
            payload = {"image_url": item["url"], "caption": caption}
            if alt_text:
                payload["alt_text"] = alt_text
            if user_tags:
                payload["user_tags"] = user_tags
            creation_id = _create_container_with_fallback(ig_id, token, payload)
            _poll_container(creation_id, token)

        pub = _graph_post(f"{ig_id}/media_publish", token, {"creation_id": creation_id})
        ig_media_id = pub["id"]

        first_comment = (row.get("first_comment") or "").strip()
        if first_comment and media_type != "STORIES":
            try:
                _graph_post(f"{ig_media_id}/comments", token, {"message": first_comment})
            except Exception as c_exc:
                row["notes"] = f"{row.get('notes', '')} | first_comment_err: {c_exc}".strip(" |")

        row["status"] = "published"
        row["ig_media_id"] = ig_media_id
        bc.write_pipeline(brand, rows)
        _archive_to_posted(cfg, row["folder"])
        bc.append_log(f"Published {brand} {post_id} ({media_type}) -> IG Media ID {ig_media_id}")
        build_dashboard.build_all()
        _notify_safe(
            f"✅ Published `{post_id}` ({cfg['handle']})\n"
            f"Mode: {row.get('content_pillar', 'vault')} | Type: {media_type}\n"
            f"IG Media ID: `{ig_media_id}`"
        )
        return {"post_id": post_id, "status": "published", "ig_media_id": ig_media_id}

    except Exception as exc:
        row["status"] = "error"
        row["notes"] = f"{row.get('notes', '')} | publish_err: {exc}".strip(" |")
        bc.write_pipeline(brand, rows)
        build_dashboard.build_all()
        _notify_safe(f"⚠️ Publish error on `{post_id}` ({cfg['handle']}): {exc}")
        raise
    finally:
        try:
            r2_stage.delete_keys(staged_keys)
        except Exception as clean_exc:
            print(f"[publish_ig] R2 cleanup warning: {clean_exc}")


def publish_brand(
    brand: str,
    dry_run: bool = False,
    post_id: str | None = None,
    force: bool = False,
) -> list[dict[str, Any]]:
    rows = bc.read_pipeline(brand)
    targets = [
        r for r in rows
        if r.get("status") == "approved" and (not post_id or r.get("post_id") == post_id)
    ]
    results: list[dict[str, Any]] = []
    for row in targets:
        try:
            res = publish_single(brand, row["post_id"], dry_run=dry_run, force=force)
            results.append(res)
        except Exception as exc:
            print(f"[publish_ig] {brand} {row.get('post_id')}: {exc}")
            results.append({"post_id": row.get("post_id"), "status": "error", "error": str(exc)})
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish approved Instagram posts via Meta Graph API.")
    parser.add_argument("--brand", help="Brand slug (defaults to all enabled brands)")
    parser.add_argument("--post-id", help="Publish only a specific approved post_id")
    parser.add_argument("--dry-run", action="store_true", help="Validate & print payloads without publishing")
    parser.add_argument("--force", action="store_true", help="Ignore scheduled_at and publish immediately")
    args = parser.parse_args()

    for b in bc.resolve_brand_list(args.brand):
        publish_brand(b, dry_run=args.dry_run, post_id=args.post_id, force=args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

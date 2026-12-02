"""Google Drive drop-folder watcher for multi-brand Instagram inbox syncing."""
from __future__ import annotations

import argparse
import io
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import brand_config as bc

DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]
SYNC_CACHE_PATH = bc.CACHE_DIR / "gdrive_synced.json"

DRIVE_MIME_TO_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "text/plain": ".txt",
}


def _resolve_sa_path() -> Path | None:
    bc.load_env()
    raw = (os.getenv("GDRIVE_SERVICE_ACCOUNT_JSON") or "credentials/gdrive_service_account.json").strip()
    p = Path(raw)
    if not p.is_absolute():
        p = bc.ROOT / p
    return p if p.exists() and p.is_file() else None


def _build_drive_service(sa_path: Path):
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    creds = service_account.Credentials.from_service_account_file(
        str(sa_path), scopes=DRIVE_SCOPES
    )
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _is_supported_file(name: str, mime_type: str) -> bool:
    ext = Path(name).suffix.lower()
    if name.lower() == "note.txt" or ext == ".txt":
        return True
    if ext in bc.IMAGE_EXTS or ext in bc.VIDEO_EXTS:
        return True
    return mime_type in DRIVE_MIME_TO_EXT


def _is_media_file(name: str, mime_type: str) -> bool:
    ext = Path(name).suffix.lower()
    if ext in bc.IMAGE_EXTS or ext in bc.VIDEO_EXTS:
        return True
    return mime_type.startswith(("image/", "video/"))


def _download_drive_file(service, file_id: str, dest_path: Path) -> None:
    from googleapiclient.http import MediaIoBaseDownload

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    request = service.files().get_media(fileId=file_id, supportsAllDrives=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    with tmp_path.open("wb") as fh:
        downloader = MediaIoBaseDownload(fh, request, chunksize=4 * 1024 * 1024)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    os.replace(tmp_path, dest_path)


def _list_folder_children(service, folder_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    page_token: str | None = None
    while True:
        resp = (
            service.files()
            .list(
                q=f"'{folder_id}' in parents and trashed = false",
                fields="nextPageToken, files(id, name, mimeType, size)",
                pageSize=100,
                pageToken=page_token,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
            .execute()
        )
        items.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return items


def _move_drive_item(service, file_id: str, inbox_id: str, processed_id: str) -> tuple[bool, str]:
    if not processed_id:
        return False, "processed folder ID not set"
    try:
        service.files().update(
            fileId=file_id,
            addParents=processed_id,
            removeParents=inbox_id,
            supportsAllDrives=True,
            fields="id, parents",
        ).execute()
        return True, "moved"
    except Exception as exc:
        return False, f"move skipped ({exc})"


def check_drive_brand(brand: str) -> dict[str, Any]:
    """Read-only configuration & connectivity verification for one brand."""
    cfg = bc.load_brand(brand)
    sa_path = _resolve_sa_path()
    inbox_id = cfg["gdrive_inbox_id"]
    if not sa_path:
        return {
            "brand": brand,
            "status": "skipped",
            "reason": f"Service account JSON not found ({os.getenv('GDRIVE_SERVICE_ACCOUNT_JSON', 'credentials/gdrive_service_account.json')})",
        }
    if not inbox_id:
        return {
            "brand": brand,
            "status": "skipped",
            "reason": f"GDRIVE_INBOX_FOLDER_ID_{cfg['env_suffix']} is blank",
        }
    try:
        service = _build_drive_service(sa_path)
        meta = (
            service.files()
            .get(fileId=inbox_id, fields="id, name", supportsAllDrives=True)
            .execute()
        )
        children = _list_folder_children(service, inbox_id)
        return {
            "brand": brand,
            "status": "ok",
            "inbox_name": meta.get("name", inbox_id),
            "pending_items": len(children),
        }
    except Exception as exc:
        return {"brand": brand, "status": "error", "reason": str(exc)}


def sync_brand(brand: str) -> dict[str, Any]:
    """Download new subfolders & standalone media from a brand's Drive Inbox."""
    cfg = bc.load_brand(brand)
    sa_path = _resolve_sa_path()
    inbox_id = cfg["gdrive_inbox_id"]
    processed_id = cfg["gdrive_processed_id"]

    if not sa_path:
        msg = f"[gdrive_sync] {brand}: skipped (service account JSON not present yet)."
        print(msg)
        return {"brand": brand, "status": "skipped", "downloaded": 0, "reason": msg}
    if not inbox_id:
        msg = f"[gdrive_sync] {brand}: skipped (GDRIVE_INBOX_FOLDER_ID_{cfg['env_suffix']} not set)."
        print(msg)
        return {"brand": brand, "status": "skipped", "downloaded": 0, "reason": msg}

    bc.ensure_dirs()
    cache: dict[str, Any] = bc.read_json(SYNC_CACHE_PATH, default={}) or {}
    brand_cache: dict[str, Any] = cache.setdefault(brand, {})

    service = _build_drive_service(sa_path)
    top_items = _list_folder_children(service, inbox_id)
    downloaded_folders = 0
    warnings: list[str] = []

    for item in top_items:
        item_id = item["id"]
        item_name = item["name"]
        mime = item.get("mimeType", "")
        if item_id in brand_cache:
            continue

        if mime == "application/vnd.google-apps.folder":
            children = _list_folder_children(service, item_id)
            media_children = [c for c in children if _is_supported_file(c["name"], c.get("mimeType", ""))]
            if not media_children:
                continue

            safe_name = bc.sanitize_slug(item_name, max_len=64)
            target_dir = cfg["inbox_dir"] / safe_name
            if target_dir.exists():
                target_dir = cfg["inbox_dir"] / f"{safe_name}_{item_id[:6]}"

            saved_count = 0
            for child in media_children:
                cname = Path(child["name"]).name
                if not Path(cname).suffix and child.get("mimeType") in DRIVE_MIME_TO_EXT:
                    cname += DRIVE_MIME_TO_EXT[child["mimeType"]]
                _download_drive_file(service, child["id"], target_dir / cname)
                saved_count += 1

            # Record BEFORE moving to prevent duplicates even if move fails
            brand_cache[item_id] = {
                "name": item_name,
                "local_folder": target_dir.name,
                "files": saved_count,
                "synced_at": datetime.now(timezone.utc).isoformat(),
            }
            bc.write_json(SYNC_CACHE_PATH, cache)

            moved, move_note = _move_drive_item(service, item_id, inbox_id, processed_id)
            if not moved and processed_id:
                warnings.append(f"{item_name}: {move_note}")
            downloaded_folders += 1
            print(f"[gdrive_sync] {brand}: synced folder {item_name} -> {target_dir.name} ({saved_count} file(s), {move_note})")

        elif _is_media_file(item_name, mime):
            stem = bc.sanitize_slug(Path(item_name).stem, max_len=40)
            folder_name = f"vault_gdrive_{stem}_{item_id[:6]}"
            target_dir = cfg["inbox_dir"] / folder_name
            fname = Path(item_name).name
            if not Path(fname).suffix and mime in DRIVE_MIME_TO_EXT:
                fname += DRIVE_MIME_TO_EXT[mime]
            _download_drive_file(service, item_id, target_dir / fname)

            brand_cache[item_id] = {
                "name": item_name,
                "local_folder": target_dir.name,
                "files": 1,
                "synced_at": datetime.now(timezone.utc).isoformat(),
            }
            bc.write_json(SYNC_CACHE_PATH, cache)

            moved, move_note = _move_drive_item(service, item_id, inbox_id, processed_id)
            if not moved and processed_id:
                warnings.append(f"{item_name}: {move_note}")
            downloaded_folders += 1
            print(f"[gdrive_sync] {brand}: synced file {item_name} -> {folder_name} ({move_note})")

    return {
        "brand": brand,
        "status": "ok",
        "downloaded": downloaded_folders,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Google Drive Inbox folders to local 1-inbox/.")
    parser.add_argument("--brand", help="Brand slug (defaults to all enabled brands)")
    parser.add_argument("--check", action="store_true", help="Read-only connectivity & config check")
    args = parser.parse_args()

    brands = bc.resolve_brand_list(args.brand)
    if args.check:
        for b in brands:
            res = check_drive_brand(b)
            print(f"[gdrive_sync --check] {b}: {res['status']} ({res.get('reason') or res.get('inbox_name')})")
        return 0

    for b in brands:
        sync_brand(b)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

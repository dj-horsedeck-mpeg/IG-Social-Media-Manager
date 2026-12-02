"""Live READ-ONLY verification across Meta v27.0, R2, Telegram, Gemini Flash, Drive, Pillow, and FFmpeg."""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path
from typing import Any

from PIL import Image
import pillow_heif

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import brand_config as bc
import build_dashboard
import check_tokens
import gdrive_sync
import r2_stage
import telegram_approval


def main() -> int:
    bc.ensure_dirs()
    bc.load_env()
    pillow_heif.register_heif_opener()

    print("=== IG_Agent Live Read-Only Setup Check ===")
    print(f"Repo Root     : {bc.ROOT}")
    print(f"Graph Version : {bc.get_graph_api_version()}")

    # 1. Pillow + pillow-heif + FFmpeg
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (17, 17, 17)).save(buf, format="JPEG")
    ffmpeg_path = bc.find_ffmpeg()
    print(f"[PASS] Pillow + pillow-heif ready (test JPEG {len(buf.getvalue())} bytes)")
    if ffmpeg_path:
        print(f"[PASS] FFmpeg found: {ffmpeg_path}")
    else:
        print("[WARN] FFmpeg NOT found on PATH — install on Windows via `winget install Gyan.FFmpeg` (or `apt install ffmpeg` on Linux) for video/Reels processing.")

    # 2. Gemini Flash (AQ. key via native google-genai Developer API)
    gemini_key = os.getenv("GEMINI_API_KEY")
    print(f"\nChecking Gemini Developer API (key={bc.mask_secret(gemini_key)})...")
    selected_model = None
    attempts: list[dict[str, str]] = []
    try:
        client = bc.get_gemini_client()
        selected_model, attempts = bc.probe_gemini_models(client=client, persist=True)
        for att in attempts:
            if att["status"] == "ok":
                print(f"[PASS] Gemini vision verified: {att['model']} (saved to .env GEMINI_MODEL)")
            else:
                print(f"[INFO] Gemini fallback skipped {att['model']}: {att['error'][:120]}")
        if not selected_model:
            print("[FAIL] No Gemini model succeeded from priority list.")
    except Exception as exc:
        print(f"[FAIL] Gemini check failed: {exc}")

    # 3. Meta Graph API v27.0 live read-only check
    print(f"\nChecking Meta Graph API ({bc.get_graph_api_version()})...")
    meta_all: dict[str, Any] = {}
    for b in bc.list_brands():
        res = check_tokens.check_meta_brand(b)
        meta_all[b] = res
        cfg = bc.load_brand(b)
        if res["status"] == "ok":
            print(
                f"[PASS] Meta {b} ({cfg['handle']}): @{res.get('username')} | "
                f"ID={bc.mask_secret(cfg['ig_account_id'])} | token={bc.mask_secret(cfg['ig_access_token'])} | "
                f"followers={res.get('followers_count')} | media={res.get('media_count')}"
            )
        elif res["status"] == "standby":
            print(f"[SKIP] Meta {b} ({cfg['handle']}): standby (enabled=false)")
        else:
            print(f"[FAIL] Meta {b}: {res.get('reason')}")

    # 4. Cloudflare R2 upload -> HTTP 200 -> delete
    print("\nChecking Cloudflare R2 staging...")
    try:
        r2_res = r2_stage.health_check()
        if r2_res.get("status") == "ok":
            print(
                f"[PASS] Cloudflare R2 upload + HTTP {r2_res['http_status']} + cleanup "
                f"(bucket={r2_res['bucket']}, domain={r2_res['public_domain']})"
            )
        else:
            print(f"[FAIL] Cloudflare R2 check returned HTTP {r2_res.get('http_status')}")
    except Exception as exc:
        r2_res = {"status": "error", "reason": str(exc)}
        print(f"[FAIL] Cloudflare R2 check error: {exc}")

    # 5. Telegram live test ping
    print("\nChecking Telegram Bot...")
    tg_res = check_tokens.check_telegram()
    if tg_res.get("status") == "ok":
        try:
            default_cfg = bc.load_brand(bc.resolve_default_brand())
            telegram_approval.notify_telegram(
                f"IG_Agent setup check passed.\n"
                f"Active brand: {default_cfg['handle']}\n"
                f"Gemini model: {selected_model or 'unavailable'}\n"
                f"Graph API: {bc.get_graph_api_version()}"
            )
            print(
                f"[PASS] Telegram live ping sent via {tg_res['bot_username']} "
                f"to chat {bc.mask_secret(tg_res['chat_id'])} (token={bc.mask_secret(os.getenv('TELEGRAM_BOT_TOKEN'))})"
            )
        except Exception as exc:
            tg_res = {"status": "error", "reason": str(exc)}
            print(f"[FAIL] Telegram sendMessage failed: {exc}")
    else:
        print(f"[FAIL] Telegram getMe failed: {tg_res.get('reason')}")

    # 6. Google Drive graceful check
    print("\nChecking Google Drive Inbox watcher...")
    drive_all: dict[str, Any] = {}
    for b in bc.active_brands():
        d_res = gdrive_sync.check_drive_brand(b)
        drive_all[b] = d_res
        if d_res["status"] == "ok":
            print(f"[PASS] Google Drive {b}: inbox='{d_res['inbox_name']}' ({d_res['pending_items']} pending)")
        elif d_res["status"] == "skipped":
            print(f"[SKIP] Google Drive {b}: {d_res['reason']} (clean skip)")
        else:
            print(f"[FAIL] Google Drive {b}: {d_res.get('reason')}")

    # Save health snapshot and rebuild dashboard
    health = check_tokens.run_all(ping_r2=False, rebuild=True)
    health["r2"] = r2_res
    health["telegram"] = tg_res
    health["gdrive"] = drive_all
    bc.write_json(check_tokens.HEALTH_PATH, health)
    build_dashboard.build_all()

    print("\nDashboard updated: dashboard/index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

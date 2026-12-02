"""Check Meta token/profile health, R2, Telegram, Gemini, and Drive; save _cache/health_status.json."""
from __future__ import annotations

import argparse
import os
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
import gdrive_sync

HEALTH_PATH = bc.CACHE_DIR / "health_status.json"


def check_meta_brand(brand: str) -> dict[str, Any]:
    cfg = bc.load_brand(brand)
    if not cfg.get("enabled", False):
        return {
            "brand": brand,
            "handle": cfg["handle"],
            "status": "standby",
            "reason": "Brand disabled in config.json (awaiting IG ID/token)",
        }
    ig_id = cfg["ig_account_id"]
    token = cfg["ig_access_token"]
    if not ig_id or not token:
        return {
            "brand": brand,
            "handle": cfg["handle"],
            "status": "warn",
            "reason": "IG account ID or token missing in .env",
        }
    url = f"{bc.graph_base_url()}/{ig_id}"
    params = {"fields": "id,username,name,followers_count,media_count", "access_token": token}
    try:
        resp = requests.get(url, params=params, timeout=20)
        body = resp.json() if resp.content else {}
        if resp.status_code >= 400 or "error" in body:
            err = (body.get("error") or {}).get("message", resp.text[:200])
            return {"brand": brand, "handle": cfg["handle"], "status": "error", "reason": err}

        result: dict[str, Any] = {
            "brand": brand,
            "handle": cfg["handle"],
            "status": "ok",
            "username": body.get("username", ""),
            "followers_count": body.get("followers_count"),
            "media_count": body.get("media_count"),
            "graph_version": bc.get_graph_api_version(),
        }
        app_id = (os.getenv("META_APP_ID") or "").strip()
        app_secret = (os.getenv("META_APP_SECRET") or "").strip()
        if app_id and app_secret:
            dbg = requests.get(
                f"{bc.graph_base_url()}/debug_token",
                params={"input_token": token, "access_token": f"{app_id}|{app_secret}"},
                timeout=15,
            ).json()
            data = dbg.get("data") or {}
            exp_ts = data.get("expires_at")
            if exp_ts:
                exp_dt = datetime.fromtimestamp(int(exp_ts), tz=timezone.utc)
                days_left = (exp_dt - datetime.now(timezone.utc)).days
                result["token_days_left"] = days_left
                if days_left < 7:
                    result["status"] = "warn"
                    result["reason"] = f"Meta token expires in {days_left} day(s)"
        return result
    except Exception as exc:
        return {"brand": brand, "handle": cfg["handle"], "status": "error", "reason": str(exc)}


def check_telegram() -> dict[str, Any]:
    bc.load_env()
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        return {"status": "error", "reason": "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID"}
    try:
        resp = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=15)
        body = resp.json() if resp.content else {}
        if body.get("ok"):
            bot_user = body["result"].get("username", "")
            return {"status": "ok", "bot_username": f"@{bot_user}", "chat_id": chat_id}
        return {"status": "error", "reason": body.get("description", "getMe failed")}
    except Exception as exc:
        return {"status": "error", "reason": type(exc).__name__}


def run_all(ping_r2: bool = False, rebuild: bool = True) -> dict[str, Any]:
    bc.ensure_dirs()
    bc.load_env()
    meta_results = {b: check_meta_brand(b) for b in bc.list_brands()}
    drive_results = {b: gdrive_sync.check_drive_brand(b) for b in bc.active_brands()}
    tg_res = check_telegram()

    gemini_model = (os.getenv("GEMINI_MODEL") or "").strip()
    gemini_ok = bool(os.getenv("GEMINI_API_KEY")) and bool(gemini_model)
    gemini_res = {
        "status": "ok" if gemini_ok else ("warn" if os.getenv("GEMINI_API_KEY") else "error"),
        "model": gemini_model or "<unset>",
        "key_masked": bc.mask_secret(os.getenv("GEMINI_API_KEY")),
    }

    if ping_r2:
        import r2_stage

        try:
            r2_res = r2_stage.health_check()
        except Exception as exc:
            r2_res = {"status": "error", "reason": str(exc)}
    else:
        has_r2 = all(os.getenv(k) for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_PUBLIC_BASE_URL"))
        r2_res = {
            "status": "ok" if has_r2 else "error",
            "bucket": os.getenv("R2_BUCKET_NAME", "your-r2-bucket"),
            "public_domain": os.getenv("R2_PUBLIC_BASE_URL", ""),
        }

    ffmpeg_path = bc.find_ffmpeg()
    health = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "meta": meta_results,
        "r2": r2_res,
        "telegram": tg_res,
        "gemini": gemini_res,
        "gdrive": drive_results,
        "ffmpeg": {"status": "ok" if ffmpeg_path else "warn", "path": ffmpeg_path or "missing"},
    }
    bc.write_json(HEALTH_PATH, health)

    # Warn on Telegram if an active IG token failed or expires soon
    for b, m in meta_results.items():
        if m.get("status") in ("error", "warn") and bc.load_brand(b).get("enabled"):
            try:
                import telegram_approval

                telegram_approval.notify_telegram(f"⚠️ Token/Profile alert for `{b}`: {m.get('reason')}")
            except Exception:
                pass

    if rebuild:
        build_dashboard.build_all()
    return health


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Meta, R2, Telegram, Gemini, Drive health.")
    parser.add_argument("--ping-r2", action="store_true", help="Also execute live R2 upload+HTTP200+delete check")
    args = parser.parse_args()

    res = run_all(ping_r2=args.ping_r2, rebuild=True)
    for b, m in res["meta"].items():
        print(f"[check_tokens] Meta {b}: {m['status']} ({m.get('username') or m.get('reason')})")
    print(f"[check_tokens] R2: {res['r2']['status']} | Telegram: {res['telegram']['status']} | Gemini: {res['gemini']['status']} ({res['gemini']['model']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

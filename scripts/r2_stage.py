"""Cloudflare R2 staging uploader & cleanup using boto3 S3-compatible API."""
from __future__ import annotations

import mimetypes
import os
import sys
import time
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
import requests

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import brand_config as bc


def _r2_settings() -> dict[str, str]:
    bc.load_env()
    return {
        "account_id": (os.getenv("R2_ACCOUNT_ID") or "").strip(),
        "access_key": (os.getenv("R2_ACCESS_KEY_ID") or "").strip(),
        "secret_key": (os.getenv("R2_SECRET_ACCESS_KEY") or "").strip(),
        "bucket": (os.getenv("R2_BUCKET_NAME") or "your-r2-bucket").strip(),
        "public_base": (os.getenv("R2_PUBLIC_BASE_URL") or "").strip().rstrip("/"),
    }


def get_r2_client():
    cfg = _r2_settings()
    missing = [k for k in ("account_id", "access_key", "secret_key", "bucket", "public_base") if not cfg[k]]
    if missing:
        raise RuntimeError(f"Missing R2 configuration in .env: {', '.join(missing)}")
    endpoint = f"https://{cfg['account_id']}.r2.cloudflarestorage.com"
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=cfg["access_key"],
        aws_secret_access_key=cfg["secret_key"],
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )
    return client, cfg


def _guess_content_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".mp4":
        return "video/mp4"
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def upload_file(local_path: Path, key: str) -> dict[str, Any]:
    client, cfg = get_r2_client()
    content_type = _guess_content_type(local_path)
    with local_path.open("rb") as fh:
        client.put_object(
            Bucket=cfg["bucket"],
            Key=key,
            Body=fh,
            ContentType=content_type,
        )
    public_url = f"{cfg['public_base']}/{key.lstrip('/')}"
    return {
        "key": key,
        "url": public_url,
        "path": str(local_path),
        "is_video": local_path.suffix.lower() in bc.VIDEO_EXTS,
        "content_type": content_type,
    }


def stage_post_media(brand: str, post_id: str, media_paths: list[Path]) -> list[dict[str, Any]]:
    staged: list[dict[str, Any]] = []
    for path in media_paths:
        key = f"staging/{brand}/{post_id}/{path.name}"
        staged.append(upload_file(path, key))
    return staged


def delete_keys(keys: list[str]) -> None:
    if not keys:
        return
    client, cfg = get_r2_client()
    objs = [{"Key": k} for k in keys]
    client.delete_objects(Bucket=cfg["bucket"], Delete={"Objects": objs, "Quiet": True})


def health_check() -> dict[str, Any]:
    """Upload a tiny test object, verify HTTP 200 via R2_PUBLIC_BASE_URL, and immediately delete it."""
    client, cfg = get_r2_client()
    key = f"_healthcheck/ping_{int(time.time())}.txt"
    payload = b"ig_agent_r2_ok"
    client.put_object(Bucket=cfg["bucket"], Key=key, Body=payload, ContentType="text/plain")
    url = f"{cfg['public_base']}/{key}"
    try:
        resp = requests.get(url, timeout=15)
        ok = resp.status_code == 200 and resp.content == payload
        return {
            "status": "ok" if ok else "error",
            "http_status": resp.status_code,
            "bucket": cfg["bucket"],
            "public_domain": cfg["public_base"],
        }
    finally:
        client.delete_object(Bucket=cfg["bucket"], Key=key)

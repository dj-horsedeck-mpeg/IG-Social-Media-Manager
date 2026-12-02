"""Shared repo-relative configuration, .env loader, CSV/JSON helpers, and Gemini setup."""
from __future__ import annotations

import csv
import errno
import io
import json
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "_cache"
BACKUPS_DIR = ROOT / "backups"
DASHBOARD_DIR = ROOT / "dashboard"
PLAN_DIR = ROOT / "plan"
CREDENTIALS_DIR = ROOT / "credentials"

PIPELINE_FIELDS = [
    "post_id",
    "folder",
    "content_pillar",
    "media_type",
    "seller_handle",
    "caption",
    "first_comment",
    "alt_text",
    "scheduled_at",
    "status",
    "ig_media_id",
    "likes",
    "comments",
    "saves",
    "shares",
    "reach",
    "notes",
]

COLLABS_FIELDS = [
    "handle",
    "category",
    "relationship",
    "status",
    "last_touch",
    "story_reposts",
    "notes",
]

VALID_MODES = ("vault", "shoutout", "forsale", "drop_teaser")
GEMINI_MODEL_PRIORITY = (
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp", ".tif", ".tiff"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".avi", ".webm", ".mkv"}

_ENV_LOADED = False


def load_env(force: bool = False) -> None:
    """Load ROOT/.env without overriding already-exported environment variables."""
    global _ENV_LOADED
    if _ENV_LOADED and not force:
        return
    env_path = ROOT / ".env"
    if env_path.exists():
        load_dotenv(env_path, override=force)
    _ENV_LOADED = True


def update_env_var(key: str, value: str) -> None:
    """Persist a single KEY=value into ROOT/.env and current os.environ."""
    load_env()
    os.environ[key] = value
    env_path = ROOT / ".env"
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    out: list[str] = []
    replaced = False
    prefix = f"{key}="
    for line in lines:
        if line.startswith(prefix):
            out.append(f"{key}={value}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(f"{key}={value}")
    atomic_write_text(env_path, "\n".join(out) + "\n")


def get_graph_api_version() -> str:
    load_env()
    ver = (os.getenv("GRAPH_API_VERSION") or "v27.0").strip()
    if not ver.startswith("v"):
        ver = f"v{ver}"
    return ver


def graph_base_url() -> str:
    return f"https://graph.facebook.com/{get_graph_api_version()}"


def mask_secret(value: str | None) -> str:
    """Mask sensitive values for console output and status files."""
    if not value:
        return "<unset>"
    s = str(value).strip()
    if len(s) <= 10:
        return "***"
    return f"{s[:4]}...{s[-4:]}"


def ensure_dirs() -> None:
    for d in (CACHE_DIR, BACKUPS_DIR, PLAN_DIR, CREDENTIALS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        try:
            os.replace(tmp_path, path)
        except OSError as exc:
            # Single-file Docker bind mounts return EBUSY/EXDEV on atomic rename; fall back to in-place write
            if exc.errno in (errno.EBUSY, errno.EXDEV, errno.EPERM):
                tmp_path.unlink(missing_ok=True)
                with path.open("w", encoding="utf-8", newline="") as direct:
                    direct.write(content)
            else:
                raise
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def list_brands() -> list[str]:
    brands_root = ROOT / "brands"
    if not brands_root.exists():
        return []
    out = [
        p.name
        for p in sorted(brands_root.iterdir())
        if p.is_dir() and (p / "config.json").exists()
    ]
    return out


def load_brand(brand: str) -> dict[str, Any]:
    """Load a brand's config.json plus resolved directory paths and .env secrets."""
    load_env()
    brand_dir = ROOT / "brands" / brand
    cfg_path = brand_dir / "config.json"
    if not cfg_path.exists():
        raise FileNotFoundError(f"Unknown brand '{brand}' (missing {cfg_path})")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    suffix = cfg.get("env_suffix", brand.upper()).strip()

    inbox_dir = brand_dir / "1-inbox"
    prepped_dir = brand_dir / "2-prepped"
    posted_dir = brand_dir / "3-posted"
    for d in (inbox_dir, prepped_dir, posted_dir, brand_dir / "outreach"):
        d.mkdir(parents=True, exist_ok=True)

    cfg.update(
        {
            "brand": brand,
            "env_suffix": suffix,
            "brand_dir": brand_dir,
            "inbox_dir": inbox_dir,
            "prepped_dir": prepped_dir,
            "posted_dir": posted_dir,
            "pipeline_csv": brand_dir / "pipeline.csv",
            "collabs_csv": brand_dir / "collabs_outreach.csv",
            "comments_inbox": brand_dir / "comments_inbox.json",
            "sellers_json": brand_dir / "sellers_directory.json",
            "brand_voice_md": brand_dir / "brand_voice.md",
            "house_rules_md": brand_dir / "house-rules.md",
            "style_examples_md": brand_dir / "style_examples.md",
            "reply_bank_md": brand_dir / "reply-bank.md",
            "dm_templates_md": brand_dir / "outreach" / "dm-templates.md",
            "ig_account_id": (os.getenv(f"IG_ACCOUNT_ID_{suffix}") or "").strip(),
            "ig_access_token": (os.getenv(f"IG_ACCESS_TOKEN_{suffix}") or "").strip(),
            "gdrive_inbox_id": (os.getenv(f"GDRIVE_INBOX_FOLDER_ID_{suffix}") or "").strip(),
            "gdrive_processed_id": (os.getenv(f"GDRIVE_PROCESSED_FOLDER_ID_{suffix}") or "").strip(),
        }
    )
    return cfg


def active_brands() -> list[str]:
    enabled: list[str] = []
    for name in list_brands():
        cfg = load_brand(name)
        if cfg.get("enabled", False):
            enabled.append(name)
    return enabled


def resolve_default_brand() -> str:
    enabled = active_brands()
    if enabled:
        return enabled[0]
    all_b = list_brands()
    if all_b:
        return all_b[0]
    raise RuntimeError("No brands found under brands/")


def resolve_brand_list(brand_arg: str | None = None, include_disabled: bool = False) -> list[str]:
    if brand_arg:
        load_brand(brand_arg)
        return [brand_arg]
    return list_brands() if include_disabled else active_brands()


def read_csv_rows(path: Path, fieldnames: list[str]) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        rows: list[dict[str, str]] = []
        for raw in reader:
            row = {k: (raw.get(k) or "") for k in fieldnames}
            rows.append(row)
        return rows


def write_csv_rows(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: str(row.get(k, "") or "") for k in fieldnames})
    atomic_write_text(path, buf.getvalue())


def read_pipeline(brand: str) -> list[dict[str, str]]:
    cfg = load_brand(brand)
    return read_csv_rows(cfg["pipeline_csv"], PIPELINE_FIELDS)


def write_pipeline(brand: str, rows: list[dict[str, Any]]) -> None:
    cfg = load_brand(brand)
    write_csv_rows(cfg["pipeline_csv"], rows, PIPELINE_FIELDS)


def read_collabs(brand: str) -> list[dict[str, str]]:
    cfg = load_brand(brand)
    return read_csv_rows(cfg["collabs_csv"], COLLABS_FIELDS)


def write_collabs(brand: str, rows: list[dict[str, Any]]) -> None:
    cfg = load_brand(brand)
    write_csv_rows(cfg["collabs_csv"], rows, COLLABS_FIELDS)


def append_log(entry: str) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    log_path = ROOT / "log.md"
    if not log_path.exists():
        log_path.write_text("# IG_Agent Activity Log\n\n", encoding="utf-8")
    line = f"- `{stamp}` — {entry.strip()}\n"
    with log_path.open("a", encoding="utf-8", newline="") as handle:
        handle.write(line)


def detect_post_mode(folder_name: str, note_text: str = "") -> str:
    """Detect post mode from folder prefix or note/caption; ALWAYS defaults to 'vault'."""
    name_low = (folder_name or "").lower().strip()
    note_low = (note_text or "").lower().strip()

    if name_low.startswith("forsale_"):
        return "forsale"
    if name_low.startswith("shoutout_"):
        return "shoutout"
    if name_low.startswith(("drop_", "drop_teaser_")):
        return "drop_teaser"
    if name_low.startswith("vault_"):
        return "vault"

    if re.search(r"(?:^|\s)(?:#forsale|mode\s*:\s*forsale|\bforsale\b|\bfor[- ]sale\b)", note_low):
        return "forsale"
    if re.search(r"(?:^|\s)(?:#shoutout|mode\s*:\s*shoutout|\bshoutout\b)", note_low):
        return "shoutout"
    if re.search(
        r"(?:^|\s)(?:#drop(?:_teaser)?|mode\s*:\s*drop(?:_teaser)?|\bdrop[ _-]?teaser\b|\bpre-?order\b)"
        r"|(?:^|\n)\s*drop(?:\s*:|\s+)",
        note_low,
    ):
        return "drop_teaser"
    return "vault"


def detect_story_flag(folder_name: str, note_text: str = "") -> bool:
    name_low = (folder_name or "").lower()
    note_low = (note_text or "").lower()
    return name_low.startswith(("story_", "stories_")) or bool(
        re.search(r"(?:^|\s)(?:#story|mode\s*:\s*stor(?:y|ies)|type\s*:\s*stor(?:y|ies))", note_low)
    )


def sanitize_slug(value: str, max_len: int = 48) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", (value or "").strip()).strip("._-")
    return (cleaned or "item")[:max_len]


def find_ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def get_gemini_client():
    """Return official google-genai Developer API client (never Vertex AI)."""
    load_env()
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set in .env")
    from google import genai

    return genai.Client(api_key=api_key)


def probe_gemini_models(
    client=None, persist: bool = True
) -> tuple[str | None, list[dict[str, str]]]:
    """Test Gemini vision models in priority order and optionally save winner to .env."""
    from google.genai import types
    from PIL import Image

    if client is None:
        client = get_gemini_client()

    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=(24, 24, 24)).save(buf, format="JPEG", quality=80)
    img_part = types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg")

    attempts: list[dict[str, str]] = []
    selected: str | None = None
    for model_id in GEMINI_MODEL_PRIORITY:
        try:
            resp = client.models.generate_content(
                model=model_id,
                contents=[img_part, "Reply with the single word OK."],
            )
            text = (getattr(resp, "text", None) or "").strip()
            attempts.append({"model": model_id, "status": "ok", "reply": text[:40]})
            selected = model_id
            break
        except Exception as exc:
            attempts.append({"model": model_id, "status": "error", "error": str(exc)[:180]})

    if selected and persist:
        update_env_var("GEMINI_MODEL", selected)
    return selected, attempts


def get_verified_gemini_model(client=None) -> str:
    load_env()
    configured = (os.getenv("GEMINI_MODEL") or "").strip()
    if configured and configured in GEMINI_MODEL_PRIORITY:
        return configured
    selected, attempts = probe_gemini_models(client=client, persist=True)
    if selected:
        return selected
    if configured:
        return configured
    raise RuntimeError(f"No Gemini model available from {GEMINI_MODEL_PRIORITY}: {attempts}")


def top_level_media_files(folder: Path) -> list[Path]:
    """Return sorted direct media files in a post folder, ignoring _thumbs/_raw/etc."""
    if not folder.exists() or not folder.is_dir():
        return []
    files: list[Path] = []
    for item in sorted(folder.iterdir()):
        if not item.is_file() or item.name.startswith("."):
            continue
        ext = item.suffix.lower()
        if ext in IMAGE_EXTS or ext in VIDEO_EXTS:
            files.append(item)
    return files

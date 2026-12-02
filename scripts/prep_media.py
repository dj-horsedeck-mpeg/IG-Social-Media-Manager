"""Format inbox photos (4:5 1080x1350 JPEG) and videos (9:16 MP4) + 512px thumbnails."""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps
import pillow_heif

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import brand_config as bc

pillow_heif.register_heif_opener()

TARGET_IMG_SIZE = (1080, 1350)
MAX_IMG_BYTES = 8 * 1024 * 1024
MAX_VIDEO_BYTES = 100 * 1024 * 1024
THUMB_MAX_EDGE = 512
MAT_COLOR = (17, 17, 17)


def format_image_4x5(src_path: Path, dst_path: Path, thumb_path: Path) -> None:
    """Convert image to 1080x1350 JPEG <=8MB (smart pad if off-ratio so graphics never clip) + 512px thumb."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    thumb_path.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(src_path) as raw_img:
        img = ImageOps.exif_transpose(raw_img)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            canvas = Image.new("RGB", rgba.size, MAT_COLOR)
            canvas.paste(rgba, mask=rgba.split()[-1])
            rgb = canvas
        else:
            rgb = img.convert("RGB")

        w, h = rgb.size
        ratio = w / max(h, 1)
        # Only center-fit when already near 4:5 (0.80); otherwise pad cleanly so bootleg graphics never clip
        if 0.76 <= ratio <= 0.86:
            formatted = ImageOps.fit(
                rgb, TARGET_IMG_SIZE, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5)
            )
        else:
            contained = ImageOps.contain(rgb, TARGET_IMG_SIZE, method=Image.Resampling.LANCZOS)
            formatted = Image.new("RGB", TARGET_IMG_SIZE, MAT_COLOR)
            offset = (
                (TARGET_IMG_SIZE[0] - contained.width) // 2,
                (TARGET_IMG_SIZE[1] - contained.height) // 2,
            )
            formatted.paste(contained, offset)

        for quality in (92, 86, 80, 72):
            formatted.save(dst_path, format="JPEG", quality=quality, optimize=True, progressive=True)
            if dst_path.stat().st_size <= MAX_IMG_BYTES:
                break

        thumb = formatted.copy()
        thumb.thumbnail((THUMB_MAX_EDGE, THUMB_MAX_EDGE), Image.Resampling.LANCZOS)
        thumb.save(thumb_path, format="JPEG", quality=82, optimize=True)


def _extract_video_thumb(video_path: Path, thumb_path: Path, ffmpeg_bin: str) -> None:
    thumb_path.parent.mkdir(parents=True, exist_ok=True)
    raw_frame = thumb_path.with_suffix(".raw.jpg")
    for seek in ("00:00:01", "00:00:00"):
        cmd = [
            ffmpeg_bin,
            "-y",
            "-ss",
            seek,
            "-i",
            str(video_path),
            "-vframes",
            "1",
            "-q:v",
            "2",
            str(raw_frame),
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        if res.returncode == 0 and raw_frame.exists() and raw_frame.stat().st_size > 0:
            break
    if not raw_frame.exists() or raw_frame.stat().st_size == 0:
        Image.new("RGB", (THUMB_MAX_EDGE, THUMB_MAX_EDGE), MAT_COLOR).save(thumb_path, format="JPEG")
        return
    try:
        with Image.open(raw_frame) as im:
            im = im.convert("RGB")
            im.thumbnail((THUMB_MAX_EDGE, THUMB_MAX_EDGE), Image.Resampling.LANCZOS)
            im.save(thumb_path, format="JPEG", quality=82, optimize=True)
    finally:
        raw_frame.unlink(missing_ok=True)


def format_video_9x16(src_path: Path, dst_path: Path, thumb_path: Path) -> None:
    """Convert video to 9:16 1080x1920 H.264/AAC MP4 <=100MB via ffmpeg + 512px poster thumb."""
    ffmpeg_bin = bc.find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError(
            "ffmpeg is required to process videos. Install on Windows via `winget install Gyan.FFmpeg` or Linux `apt install ffmpeg`."
        )
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    vf = "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=#111111,setsar=1"
    for crf in ("23", "28", "32"):
        cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            str(src_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "medium",
            "-crf",
            crf,
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(dst_path),
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        if res.returncode != 0:
            err = res.stderr.decode("utf-8", errors="ignore")[-400:]
            raise RuntimeError(f"ffmpeg failed on {src_path.name}: {err}")
        if dst_path.stat().st_size <= MAX_VIDEO_BYTES:
            break
    _extract_video_thumb(dst_path, thumb_path, ffmpeg_bin)


def _next_post_id(brand: str, existing_rows: list[dict[str, str]]) -> str:
    cfg = bc.load_brand(brand)
    slug = (cfg.get("post_id_prefix") or bc.sanitize_slug(brand, 8)).lower()
    today = datetime.now().strftime("%Y%m%d")
    base = f"{slug}-{today}-"
    used = {r.get("post_id", "") for r in existing_rows}
    idx = 1
    while f"{base}{idx:03d}" in used:
        idx += 1
    return f"{base}{idx:03d}"


def _infer_seller_from_text(brand: str, text: str) -> str:
    cfg = bc.load_brand(brand)
    sellers = bc.read_json(cfg["sellers_json"], default={}) or {}
    low = (text or "").lower()
    if not low:
        return ""
    candidates: list[str] = []
    for key in ("featured_sellers", "collab_artists"):
        for entry in sellers.get(key, []):
            h = (entry.get("handle") or "").lstrip("@").lower()
            if h:
                candidates.append(h)
    # Only credit aesthetic_inspiration handles when explicitly mentioned in note/folder
    for entry in sellers.get("aesthetic_inspiration", []):
        h = (entry.get("handle") or "").lstrip("@").lower()
        if h and (f"@{h}" in low or re.search(rf"\b{re.escape(h)}\b", low)):
            return f"@{h}"
    for h in candidates:
        if f"@{h}" in low or re.search(rf"\b{re.escape(h)}\b", low):
            return f"@{h}"
    m = re.search(r"@([a-zA-Z0-9._]{2,30})", text or "")
    return f"@{m.group(1)}" if m else ""


def _determine_media_type(media_files: list[Path], folder_name: str, note_text: str) -> str:
    if bc.detect_story_flag(folder_name, note_text):
        return "STORIES"
    if len(media_files) > 1:
        return "CAROUSEL"
    if media_files and media_files[0].suffix.lower() in bc.VIDEO_EXTS:
        return "REELS"
    return "IMAGE"


def _archive_raw_inbox_folder(src_folder: Path, prepped_folder: Path) -> None:
    raw_dir = prepped_folder / "_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    for item in list(src_folder.iterdir()):
        if item.name.startswith("."):
            continue
        target = raw_dir / item.name
        if target.exists():
            target = raw_dir / f"{datetime.now().strftime('%H%M%S')}_{item.name}"
        shutil.move(str(item), str(target))
    try:
        src_folder.rmdir()
    except OSError:
        pass


def prep_single_folder(
    brand: str,
    folder_path: Path,
    archive_inbox: bool = True,
) -> dict[str, str] | None:
    """Prep one inbox folder into 2-prepped/<folder>/, create _thumbs/, and register in pipeline.csv."""
    cfg = bc.load_brand(brand)
    raw_media = bc.top_level_media_files(folder_path)
    if not raw_media:
        return None

    note_file = folder_path / "note.txt"
    note_text = note_file.read_text(encoding="utf-8").strip() if note_file.exists() else ""

    folder_slug = bc.sanitize_slug(folder_path.name, max_len=72)
    prepped_folder = cfg["prepped_dir"] / folder_slug
    if prepped_folder.exists() and bc.top_level_media_files(prepped_folder):
        folder_slug = f"{folder_slug}_{datetime.now().strftime('%H%M%S')}"
        prepped_folder = cfg["prepped_dir"] / folder_slug

    prepped_folder.mkdir(parents=True, exist_ok=True)
    thumbs_dir = prepped_folder / "_thumbs"
    thumbs_dir.mkdir(parents=True, exist_ok=True)

    if note_text:
        bc.atomic_write_text(prepped_folder / "note.txt", note_text + "\n")

    formatted_paths: list[Path] = []
    for idx, src in enumerate(raw_media, start=1):
        stem = f"{idx:02d}_{bc.sanitize_slug(src.stem, max_len=36)}"
        ext = src.suffix.lower()
        thumb_path = thumbs_dir / f"{stem}.jpg"
        if ext in bc.IMAGE_EXTS:
            dst_path = prepped_folder / f"{stem}.jpg"
            format_image_4x5(src, dst_path, thumb_path)
            formatted_paths.append(dst_path)
        elif ext in bc.VIDEO_EXTS:
            dst_path = prepped_folder / f"{stem}.mp4"
            format_video_9x16(src, dst_path, thumb_path)
            formatted_paths.append(dst_path)

    if archive_inbox:
        _archive_raw_inbox_folder(folder_path, prepped_folder)

    rows = bc.read_pipeline(brand)
    post_id = _next_post_id(brand, rows)
    mode = bc.detect_post_mode(folder_slug, note_text)
    media_type = _determine_media_type(formatted_paths, folder_slug, note_text)
    seller_handle = _infer_seller_from_text(brand, f"{folder_slug} {note_text}")

    row = {
        "post_id": post_id,
        "folder": folder_slug,
        "content_pillar": mode,
        "media_type": media_type,
        "seller_handle": seller_handle,
        "caption": "",
        "first_comment": "",
        "alt_text": "",
        "scheduled_at": "",
        "status": "prepped",
        "ig_media_id": "",
        "likes": "0",
        "comments": "0",
        "saves": "0",
        "shares": "0",
        "reach": "0",
        "notes": note_text.replace("\n", " | ")[:240] if note_text else "",
    }
    rows.append(row)
    bc.write_pipeline(brand, rows)
    print(f"[prep_media] {brand}: prepped {post_id} ({media_type}, mode={mode}, {len(formatted_paths)} slide(s))")
    return row


def add_media_to_post(
    brand: str,
    post_id: str,
    incoming_files: list[Path],
    replace_media: bool = False,
) -> dict[str, str]:
    """Add or replace media inside an existing 2-prepped/<folder>/ post (used by Telegram Edit Mode)."""
    cfg = bc.load_brand(brand)
    rows = bc.read_pipeline(brand)
    target_row = next((r for r in rows if r.get("post_id") == post_id), None)
    if not target_row:
        raise ValueError(f"Post ID {post_id} not found in {brand}/pipeline.csv")

    folder_name = target_row["folder"]
    prepped_folder = cfg["prepped_dir"] / folder_name
    if not prepped_folder.exists():
        raise FileNotFoundError(f"Prepped folder missing: {prepped_folder}")
    thumbs_dir = prepped_folder / "_thumbs"
    thumbs_dir.mkdir(parents=True, exist_ok=True)

    existing_media = bc.top_level_media_files(prepped_folder)
    if replace_media and existing_media:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_dir = bc.BACKUPS_DIR / brand / f"{post_id}_{stamp}"
        backup_thumbs = backup_dir / "_thumbs"
        backup_thumbs.mkdir(parents=True, exist_ok=True)
        for f in existing_media:
            shutil.move(str(f), str(backup_dir / f.name))
            t = thumbs_dir / f"{f.stem}.jpg"
            if t.exists():
                shutil.move(str(t), str(backup_thumbs / t.name))
        existing_media = []

    next_idx = len(existing_media) + 1
    for offset, src in enumerate(incoming_files):
        idx = next_idx + offset
        stem = f"{idx:02d}_{bc.sanitize_slug(src.stem, max_len=36)}"
        ext = src.suffix.lower()
        thumb_path = thumbs_dir / f"{stem}.jpg"
        if ext in bc.IMAGE_EXTS:
            format_image_4x5(src, prepped_folder / f"{stem}.jpg", thumb_path)
        elif ext in bc.VIDEO_EXTS:
            format_video_9x16(src, prepped_folder / f"{stem}.mp4", thumb_path)

    updated_media = bc.top_level_media_files(prepped_folder)
    note_file = prepped_folder / "note.txt"
    note_text = note_file.read_text(encoding="utf-8") if note_file.exists() else ""
    target_row["media_type"] = _determine_media_type(updated_media, folder_name, note_text)
    bc.write_pipeline(brand, rows)
    return target_row


def _is_within_dir(child: Path, parent: Path) -> bool:
    try:
        c_res = child.resolve()
        p_res = parent.resolve()
        c_res.relative_to(p_res)
        return c_res != p_res
    except ValueError:
        return False


def _delete_path_safely(base_dir: Path, target: Path) -> str | None:
    if not target.exists() and not target.is_symlink():
        return None
    if target.name.startswith(".") or not _is_within_dir(target, base_dir):
        return None
    if target.is_dir() and not target.is_symlink():
        shutil.rmtree(target, ignore_errors=True)
    else:
        target.unlink(missing_ok=True)
    try:
        return target.relative_to(bc.ROOT).as_posix()
    except ValueError:
        return target.name


def delete_draft_media(brand: str, row: dict[str, str]) -> list[str]:
    """Permanently delete local inbox/prepped/backup files & folders for one rejected draft."""
    if (row.get("status") or "").strip().lower() == "published":
        raise ValueError(f"Refusing to delete published post {row.get('post_id')}")

    cfg = bc.load_brand(brand)
    post_id = (row.get("post_id") or "").strip()
    folder_name = (row.get("folder") or "").strip()
    deleted: list[str] = []

    allowed_roots = [cfg["inbox_dir"], cfg["prepped_dir"]]
    backup_root = bc.BACKUPS_DIR / brand

    # Delete exact folder/file matching row['folder'] strictly inside 1-inbox/ and 2-prepped/
    if folder_name and folder_name not in (".", "..") and "/" not in folder_name and "\\" not in folder_name:
        for base in allowed_roots:
            res = _delete_path_safely(base, base / folder_name)
            if res:
                deleted.append(res)

    # Also catch any post_id-prefixed staging/backup artifacts under 1-inbox/, 2-prepped/, or backups/<brand>/
    if post_id and len(post_id) >= 6 and "/" not in post_id and "\\" not in post_id:
        for base in (*allowed_roots, backup_root):
            if not base.exists():
                continue
            for entry in list(base.iterdir()):
                if entry.name == post_id or entry.name.startswith(f"{post_id}_"):
                    res = _delete_path_safely(base, entry)
                    if res and res not in deleted:
                        deleted.append(res)

    return deleted


def _wrap_loose_inbox_files(inbox_dir: Path) -> None:
    loose = bc.top_level_media_files(inbox_dir)
    if not loose:
        return
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    for idx, media in enumerate(loose, start=1):
        stem = bc.sanitize_slug(media.stem, max_len=32)
        dest_dir = inbox_dir / f"vault_local_{stem}_{stamp}_{idx}"
        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(media), str(dest_dir / media.name))


def prep_inbox(brand: str) -> list[dict[str, str]]:
    """Process every new post folder in brands/<brand>/1-inbox/."""
    cfg = bc.load_brand(brand)
    _wrap_loose_inbox_files(cfg["inbox_dir"])
    prepped: list[dict[str, str]] = []
    for entry in sorted(cfg["inbox_dir"].iterdir()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        row = prep_single_folder(brand, entry, archive_inbox=True)
        if row:
            prepped.append(row)
    return prepped


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare 1-inbox media for Instagram & 512px thumbnails.")
    parser.add_argument("--brand", help="Brand slug (defaults to all enabled brands)")
    args = parser.parse_args()

    for b in bc.resolve_brand_list(args.brand):
        prep_inbox(b)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

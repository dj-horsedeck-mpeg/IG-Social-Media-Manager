# IG_Agent — Operating Manual

Ultra-low-token, multi-brand Instagram automation agency (`brand_one` active by default; `brand_two` standby). Deterministic Python handles Drive sync, media formatting, R2 staging, Meta Graph API (`v27.0`), Telegram polling, insights, and dashboard builds. Gemini Flash runs **only** on 512px thumbnails, `ai:` Telegram rewrites, Row 2 mode switches, or batched comment drafts (`--draft-comments`).

## Core Rules (Non-Negotiable)
1. **Approval Gate:** NEVER publish to Instagram unless a row's `pipeline.csv` `status` equals `"approved"`. Use `--dry-run` on `publish_ig.py` and `reply_comments.py` when testing.
2. **Default to Vault:** Every new upload defaults to `content_pillar = "vault"` (personal archive / NFS). NEVER invent prices, sizes, dates, or specs. Only switch to `forsale`, `shoutout`, or `drop_teaser` when explicitly indicated or selected via Row 2 mode buttons.
3. **Credit Makers, Never Scrape:** Pull collaborator handles only from `brands/<brand>/sellers_directory.json` and `style_examples.md`.
4. **Telegram Lock:** Only the authorized `TELEGRAM_CHAT_ID` in `.env` may upload media, edit drafts, or tap approval buttons.
5. **Credential Hygiene:** Keep secrets solely in `.env` and `credentials/`. Never commit or echo raw tokens.

## Daily & Automated Workflow
- **24/7 Worker:** `python scripts/run_worker.py` (local) or `docker compose up -d` (cloud Linux/Pi) polls Telegram every 30s, Drive + `auto_draft` every 15m, IG publish every 15m, insights every 6h, and token health daily.
- **Manual Inbox Drop:** Drop photos/videos (+ optional `note.txt`) into `brands/<brand>/1-inbox/<mode>_<name>/` and run `python scripts/auto_draft.py --brand brand_one`.
- **Dashboard:** Open `dashboard/index.html` directly in any browser (`file://`, no server needed).

## Key Scripts
- `scripts/setup_check.py` — Live read-only checks (Meta, R2, Telegram, Gemini, Drive, Pillow/FFmpeg).
- `scripts/auto_draft.py` — Drive sync -> media prep -> single-pass 512px Gemini draft -> Telegram card (`--draft-comments` for reply drafts).
- `scripts/telegram_approval.py` — Mobile uploads with caption hints, 2-row inline buttons (Row 1 actions + Row 2 mode switches), permanent `Reject` media cleanup, `"ai: ..."` & media edits.
- `scripts/publish_ig.py` — Stages to R2, publishes via Graph API `v27.0`, posts first comment, archives to `3-posted/`, cleans R2 (`--dry-run` supported).
- `scripts/sync_insights.py` / `scripts/reply_comments.py` — Pulls reach/saves/shares + comments; posts approved replies only.

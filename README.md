# IG_Agent — Low-Token Multi-Brand Instagram Agency

A lightweight, self-hosted Instagram content pipeline and mobile Telegram remote control. Deterministic Python handles media formatting, cloud staging, Meta Graph API publishing, insights syncing, Google Drive watching, and static dashboard generation — calling **Gemini Vision** only once per post using 512px thumbnails (and on demand for AI rewrites or mode switches).

---

## What It Does

1. **Dual Media Intake:**
   - **Telegram Mobile Bot:** Send a photo, a multi-photo album (auto-grouped into one Instagram Carousel), or a video (<= 20 MB) directly from your phone. Optional captions act as mode & spec hints (`forsale XL $85 @maker_one`, `shoutout @maker`, `drop teaser`, `#brand2`, `#story`).
   - **Google Drive Drop Folder + Local `1-inbox/`:** Drop folders of photos/videos (JPG, PNG, HEIC, WebP, MP4, MOV) plus optional `note.txt` into Google Drive or `brands/<brand>/1-inbox/`.
2. **Smart Media Prep (`prep_media.py`):**
   - Converts images to 4:5 (`1080x1350`) JPEGs (<= 8 MB) using smart padding so graphics never clip, plus `<= 512px` thumbnails for ultra-low-token AI vision.
   - Transcodes videos to 9:16 (`1080x1920`) H.264/AAC MP4s (<= 100 MB) via `ffmpeg`.
3. **4-Mode AI Caption Engine (`auto_draft.py`):**
   - **`vault`** *(default)* — Archive / rotation showcase (NFS). Never implies an item is for sale.
   - **`shoutout`** — Maker / collaborator spotlight designed to earn Story reposts.
   - **`forsale`** — Available piece using **only** explicit size/price/condition from `note.txt` or Telegram caption (auto-inserts `[ADD SIZE / PRICE]` if missing).
   - **`drop_teaser`** — Scarcity / preorder teaser with Comment-to-DM CTA.
   - Keeps main captions clean and places hashtags + discussion prompts into `first_comment`.
4. **2-Row Telegram Mobile Approval (`telegram_approval.py`):**
   - **Row 1 (Actions):** `Approve` | `Publish` | `Edit` | `Reject`
   - **Row 2 (One-Tap Mode Switch):** `Vault` | `Shoutout` | `For Sale` | `Drop Teaser` (with `✓` on the active mode — swaps mode and regenerates the draft reusing already-prepped disk media without re-downloading).
   - **Permanent Reject Cleanup:** Tapping `Reject` permanently deletes that draft's local inbox/prepped/backup media files and removes its queue entry so rejected assets never pile up on disk, confirming cleanup on the Telegram card.
   - **Edit Mode:** Send plain text to replace the caption, `ai: <instruction>` for a Gemini rewrite, new photo(s) to append slides, `replace` (+ optional `ai: ...`) to swap media, or `cancel`.
5. **Ephemeral R2 Staging & Official Meta Graph API Publishing (`r2_stage.py`, `publish_ig.py`):**
   - Publishes **only** rows with `status == "approved"` (supports `--dry-run`).
   - Uploads temporarily to Cloudflare R2 -> publishes via Meta Graph API (`IMAGE`, `CAROUSEL` up to 20 items, `REELS`, `STORIES`) -> posts `first_comment` -> moves local media to `3-posted/` -> deletes staged R2 objects.
6. **Zero-Server Static Dashboard (`dashboard/`):**
   - Open `dashboard/index.html` directly via `file://` in any browser for system health badges, pipeline funnel, visual 512px post queue (`posts.html`), seller credit & collab tracker (`network.html`), and brand docs with 1-click copy (`brand.html`).
7. **24/7 Cross-Platform Worker (`run_worker.py` + Docker):**
   - Single-instance background loop polling Telegram every 30s, Drive + drafting every 15m, publishing every 15m, insights/comments every 6h, and token health daily. Runs on Windows (`python` / `pythonw` + Task Scheduler) or 24/7 on Linux via Docker Compose.

---

## Folder Structure

```text
IG_Agent/
├── .env.example                 # Copy to .env and fill in your credentials
├── Dockerfile                   # python:3.12-slim + ffmpeg container
├── docker-compose.yml           # Persistent mounts & restart: unless-stopped
├── requirements.txt             # Minimal Python dependencies
├── AGENT.md                     # Compact operating manual
├── STARTER-PROMPT.md            # Reusable task prompts
├── credentials/                 # Place optional gdrive_service_account.json here (gitignored)
├── brands/
│   ├── brand_one/               # Primary active brand (@yourbrand)
│   │   ├── config.json
│   │   ├── brand_voice.md
│   │   ├── house-rules.md
│   │   ├── style_examples.md    # Few-shot examples across all 4 modes
│   │   ├── reply-bank.md
│   │   ├── sellers_directory.json
│   │   ├── pipeline.csv
│   │   ├── collabs_outreach.csv
│   │   ├── 1-inbox/
│   │   ├── 2-prepped/
│   │   └── 3-posted/
│   └── brand_two/               # Standby second brand (enable when ready)
├── dashboard/                   # Static file:// multi-page HTML dashboard
├── plan/                        # Weekly review checklist & On Deck queue
└── scripts/                     # Modular Python CLI tools & 24/7 worker
```

---

## Prerequisites

1. **Python 3.12 or 3.13** + **FFmpeg** (required only for video/Reels processing).
2. **Meta Instagram Business / Creator Account** linked to a Facebook Page + Graph API access token (`instagram_basic`, `instagram_content_publish`, `instagram_manage_comments`, `instagram_manage_insights`).
3. **Cloudflare R2 Bucket** with a public Cloudflare R2 domain or custom domain (used only temporarily during Meta container ingestion, then immediately cleaned up).
4. **Telegram Bot** (from `@BotFather`) + your numeric **Telegram Chat ID** (strictly locked so only your account can interact with the bot).
5. **Google AI Studio Gemini API Key**.
6. *(Optional)* **Google Cloud Service Account JSON** with Drive Inbox/Processed folder IDs.

---

## Quick Start (Local PC)

### 1. Clone & Install Dependencies

```bash
git clone https://github.com/dj-horsedeck-mpeg/IG-Social-Media-Manager.git
cd IG-Social-Media-Manager
python -m venv venv
```

Activate and install:
- **Windows (PowerShell):**
  ```powershell
  .\venv\Scripts\Activate.ps1
  pip install -r requirements.txt
  ```
- **macOS / Linux:**
  ```bash
  source venv/bin/activate
  pip install -r requirements.txt
  ```

### 2. Configure Credentials & Brand Files

1. Copy `.env.example` to `.env` and fill in your credentials (**never commit `.env`**):
   - `IG_ACCOUNT_ID_BRAND1` / `IG_ACCESS_TOKEN_BRAND1`
   - `R2_ACCOUNT_ID` / `R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY` / `R2_BUCKET_NAME` / `R2_PUBLIC_BASE_URL`
   - `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID`
   - `GEMINI_API_KEY`
2. Customize `brands/brand_one/config.json`, `brand_voice.md`, `house-rules.md`, `sellers_directory.json`, and paste **5–10 of your own real favorite captions** into `brands/brand_one/style_examples.md`.

### 3. Run Live Read-Only Health Checks

```bash
python scripts/setup_check.py
```

This tests Meta Graph API, uploads/verifies/deletes a tiny Cloudflare R2 ping object, sends a Telegram test message, probes Gemini Vision (and writes the verified `GEMINI_MODEL` into `.env`), checks Google Drive (cleanly skipping if unconfigured), checks Pillow/FFmpeg, and builds `dashboard/data.js`.

### 4. Start the Worker

Run in foreground for testing:
```bash
python scripts/run_worker.py
```

Or on Windows, register silent background auto-start via Task Scheduler:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1 -WhatIf   # preview
powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1           # install & start
powershell -ExecutionPolicy Bypass -File scripts\worker_status.ps1           # check status & logs
```

> **Important:** Run only **one** worker instance at a time (either your local PC **or** your cloud VM) so two pollers do not trigger Telegram `409 Conflict` errors.

---

## 24/7 Cloud Docker Deployment (Linux VPS / Raspberry Pi)

1. Copy the repository (including your `.env` and optional `credentials/gdrive_service_account.json`) to your Linux host (e.g. `~/IG_Agent`).
2. Run the included bootstrap script (creates a 2 GB swapfile if needed, installs Docker + Compose v2, builds and starts the container with `restart: unless-stopped`):
   ```bash
   bash ~/IG_Agent/scripts/cloud_vm_bootstrap.sh
   ```
3. Monitor logs anytime:
   ```bash
   cd ~/IG_Agent && sudo docker compose logs -f
   ```

---

## Daily Usage

### From Your Phone (Telegram)
- **Default (`vault`) upload:** Send 1 photo or select multiple photos as an album (creates a Carousel). No caption needed.
- **Mode & detail hints on upload:** Add a photo caption like:
  - `forsale XL 23x29 $85 clean fade @maker_one` -> `forsale` mode with specs passed straight to drafting
  - `shoutout @maker_one` -> `shoutout` mode
  - `drop teaser @collab_artist` -> `drop_teaser` mode
  - Prefix `#brand2 ...` -> routes to `brands/brand_two/`
  - Include `#story` -> formats as `STORIES`
- **Reviewing a preview card:**
  - Tap **Row 2** (`Vault`, `Shoutout`, `For Sale`, `Drop Teaser`) to switch modes and regenerate copy in-place reusing prepped media.
  - Tap **Row 1**:
    - `Approve` -> schedules for the next open slot in `config.json`.
    - `Publish` -> stages to R2 and posts to Instagram immediately.
    - `Edit` -> reply with replacement text, `ai: <instruction>`, more photos, `replace` (+ `ai: ...`), or `cancel`.
    - `Reject` -> removes the draft from the queue and permanently deletes its staged local files.

### From Your Desktop
- Drop folders (optionally prefixed `vault_`, `forsale_`, `shoutout_`, `drop_`) + optional `note.txt` into `brands/brand_one/1-inbox/` and run `python scripts/auto_draft.py`.
- Preview publishing safely without posting: `python scripts/publish_ig.py --dry-run`.
- Sync analytics & fetch unanswered comments: `python scripts/sync_insights.py`.
- Batch-draft comment replies (`comments_inbox.json` stays `drafted` until you manually mark `"approved"`): `python scripts/auto_draft.py --draft-comments` then `python scripts/reply_comments.py --dry-run`.
- Open `dashboard/index.html` in Chrome/Edge to browse your queue, metrics, seller tracker, and brand docs.

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| **Telegram `409 Conflict` in logs** | Stop duplicate workers so only one instance (local PC or cloud VM) polls `getUpdates`. |
| **Bot stuck in Edit Mode** | Send `cancel` to the bot on Telegram, or delete `_cache/telegram_edit_state.json`. |
| **Video > 20 MB rejected by Telegram** | Drop large 4K Reels into Google Drive `Inbox` or `brands/<brand>/1-inbox/` on disk. |
| **Videos fail to convert** | Install `ffmpeg` and ensure it is on `PATH` (or run inside the included Docker image, which bundles `ffmpeg`). |
| **`[ADD SIZE / PRICE]` appears on `forsale`** | Intentional guardrail when size or price was missing from the upload caption/`note.txt`. Tap `Edit` to add exact specs before approving. |

---

## Security & Privacy Notes
- `.gitignore` excludes `.env`, `credentials/`, `venv/`, `_cache/`, `backups/`, and `*.zip`.
- Incoming Telegram messages/callbacks from any chat ID other than `TELEGRAM_CHAT_ID` are silently ignored.
- Nothing posts to Instagram unless `pipeline.csv` `status` is explicitly `"approved"`.

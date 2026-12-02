# IG Agent — Automated Instagram Manager & Telegram Reviewer

A lightweight, low-token Instagram content pipeline and human-in-the-loop Telegram review bot built with Python, Docker, Telegram, Meta Graph API (`v27.0`), Cloudflare R2, and the Google Gemini API.

Designed to be adaptable to **any niche or brand voice** via customizable style guides—configured out of the box for **vintage & thrift curation** (showcasing archive finds for community appreciation and listing curated pieces for sale).

> **Run Locally on Desktop or 24/7 in the Cloud:**
> - **Desktop Mode (Windows / macOS / Linux):** You can run IG Agent straight off your desktop PC—just note that **your desktop must stay powered on and awake** for the background worker to poll Telegram and publish scheduled posts.
> - **24/7 Cloud Mode (PC Off):** To run **24/7 with your desktop turned off**, deploy the included Docker setup on a budget or Always Free **Google Cloud VM (`e2-micro`)** (or Raspberry Pi / Linux VPS).
> - **Not Tech-Savvy? Use Google Antigravity:** **Google Antigravity** helped put this project together. If you're unsure where to start, what keys to set, or where to put files, open this repository in **Google Antigravity** and ask—it can walk you through setup, API configuration, brand customization, and troubleshooting step by step.

---

## What It Is & What It Does

**IG Agent** turns raw photos or videos snapped on your phone—whether you're out at the racks, sorting an estate haul, or photographing pieces at home—into niche-styled, ready-to-publish Instagram drafts from a single Telegram chat.

### Core Features
* **Multi-Source Media Ingestion (`1-inbox/` → `2-prepped/`):**
  * **Telegram Mobile Uploads:** Send 1 photo, a multi-photo album (auto-grouped into one Instagram Carousel), or a video (<= 20 MB) directly to your Telegram bot from anywhere.
  * **Google Drive Watcher & Local Inbox:** Drop folders of photos/videos (JPG, PNG, HEIC, WebP, MP4, MOV) plus an optional `note.txt` into a watched Google Drive Inbox folder or `brands/<brand_name>/1-inbox/`.
  * **Smart Formatting (`prep_media.py`):** Formats images to 4:5 (`1080x1350`) JPEGs using smart padding so graphics never clip, transcodes videos to 9:16 (`1080x1920`) MP4 via `ffmpeg`, and extracts lightweight `<= 512px` thumbnails so Gemini Vision uses minimal tokens.
* **Niche-Adaptable AI Caption & Mode Drafting (`auto_draft.py`):** Uses Gemini Flash alongside brand-specific guides (`brand_voice.md`, `house-rules.md`, `style_examples.md`) to draft clean captions and split hashtags + discussion prompts into `first_comment`:
  * **Vault (`vault`, default):** Rare archive pieces, personal collection grails, single-stitch/tag spotlights, and thrift appreciation posts (NFS).
  * **Shoutout (`shoutout`):** Maker spotlights, fellow pickers, local thrift spots, and community highlights designed to earn Story reposts.
  * **For Sale (`forsale`):** Curated vintage/thrift pieces available to buy—enforcing explicit pricing, sizing/measurements, condition notes, and inserting `[ADD SIZE / PRICE]` if missing.
  * **Drop Teaser (`drop_teaser`):** Upcoming rack previews, fresh haul sneak peeks, and scheduled limited-run/preorder announcements.
* **Photo Caption Hints on Upload:** Attach a quick note in Telegram when sending a photo (e.g., `forsale 90s single stitch XL 23x29 $45` or `vault 1994 tour tee nfs`) to steer the initial mode, era/tag details, and pricing on the very first pass.
* **Interactive 2-Row Telegram Review Card (`telegram_approval.py`):**
  * **Row 1 (Actions):** `Approve` | `Publish` | `Edit` | `Reject`
  * **Row 2 (One-Tap Mode Switcher):** `Vault` | `Shoutout` | `For Sale` | `Drop Teaser` — marks the active mode (`✓`) and regenerates the caption in-place by reusing the already-prepped media on disk without re-downloading or re-processing images.
  * **Edit Mode:** Tap `Edit` and reply with plain text to replace the caption, `ai: <instruction>` for a Gemini rewrite, extra photos to add slides, `replace` (+ optional `ai: ...`) to swap photos, or `cancel`.
* **Zero-Accumulation Rejection Cleanup:** Tapping `Reject` permanently deletes the draft's staged/prepped local files and queue row so passed-over photos never fill up disk space, and confirms cleanup directly on the Telegram card.
* **Ephemeral R2 Staging & Official Meta Publishing (`r2_stage.py`, `publish_ig.py`):** Stages approved media temporarily to Cloudflare R2, publishes via Meta's official Graph API (`v27.0`), posts `first_comment`, archives local media to `3-posted/`, and immediately deletes staged R2 objects.
* **Zero-Server Local Dashboard (`dashboard/`):** Open `dashboard/index.html` directly in Chrome or Edge (`file://`) to check API health, pipeline funnel, 512px post previews, seller/collab outreach (`network.html`), and brand docs (`brand.html`).
* **Multi-Brand & Multi-Niche Architecture:** Customize `brands/brand_one/style_examples.md` (and activate `brands/brand_two/` when ready) to adapt the bot to vintage apparel, home goods, collectibles, or any storefront/page.

---

## Project Architecture

```text
IG_Agent/
├── .env.example                 # Copy to .env and add your API keys (NEVER commit .env)
├── Dockerfile                   # python:3.12-slim + ffmpeg runtime
├── docker-compose.yml           # Container definition (service: ig-agent, container: ig-agent-worker)
├── requirements.txt             # Python packages
├── AGENT.md                     # Compact operating rules
├── STARTER-PROMPT.md            # Reusable task prompts
├── credentials/                 # Place optional gdrive_service_account.json here (gitignored)
├── dashboard/                   # Static file:// multi-page HTML dashboard
├── plan/                        # Weekly review rhythm & On Deck actions
├── scripts/
│   ├── run_worker.py            # Main 24/7 polling loop & task coordinator
│   ├── prep_media.py            # Image/video formatting, 512px thumbs & reject cleanup
│   ├── auto_draft.py            # Gemini API caption, mode switch & guardrail generation
│   ├── telegram_approval.py     # Telegram inline keyboards, callbacks & upload intake
│   ├── r2_stage.py              # Ephemeral Cloudflare R2 upload & post-publish cleanup
│   ├── publish_ig.py            # Official Meta Graph API v27.0 publisher (--dry-run supported)
│   ├── gdrive_sync.py           # Optional Google Drive drop-folder watcher
│   ├── sync_insights.py         # Post reach/saves/shares & comments sync
│   ├── reply_comments.py        # Approved comment reply poster (--dry-run supported)
│   ├── check_tokens.py          # API/token health checker
│   ├── build_dashboard.py       # Generates dashboard/data.js
│   ├── setup_check.py           # Live read-only verification across all services
│   ├── cloud_vm_bootstrap.sh    # 1-shot Ubuntu/Debian Google Cloud VM setup script
│   ├── install_tasks.ps1        # Windows Task Scheduler auto-start installer
│   └── worker_status.ps1        # Windows worker status & log viewer
└── brands/
    ├── brand_one/               # Primary active brand (@yourbrand)
    │   ├── 1-inbox/             # Raw incoming media staging
    │   ├── 2-prepped/           # Formatted 4:5 / 9:16 media + 512px _thumbs/
    │   ├── 3-posted/            # Archived media after publishing
    │   ├── config.json          # Brand handle, cadence & routing tag
    │   ├── brand_voice.md       # Tone & writing rules
    │   ├── house-rules.md       # Non-negotiable guardrails
    │   ├── style_examples.md    # Brand voice examples & mode guardrails
    │   ├── reply-bank.md        # Pre-approved reply templates
    │   ├── sellers_directory.json
    │   ├── pipeline.csv
    │   └── collabs_outreach.csv
    └── brand_two/               # Pre-scaffolded standby second brand
```

---

## Prerequisites

1. **Python 3.12 or 3.13** + **FFmpeg** (only needed for video/Reels; bundled automatically in the Docker image).
2. **Meta Instagram Business / Creator Account** linked to a Facebook Page + Graph API access token.
3. **Cloudflare R2 Bucket** with a public Cloudflare R2 domain or custom domain (for temporary media URLs during Meta ingestion).
4. **Telegram Bot Token** (from `@BotFather`) + your numeric **Telegram Chat ID** (strictly locked so only your account can interact with the bot).
5. **Google AI Studio Gemini API Key**.
6. *(Optional)* **Google Cloud Service Account JSON** (`credentials/gdrive_service_account.json`) + Google Drive Inbox/Processed folder IDs.

---

## Quick Start (Desktop Mode)

> Remember: When running locally on your desktop, **your PC must remain powered on and awake** for Telegram polling and scheduled posting to run. Run only **one** worker at a time (either Desktop **or** Cloud VM) to avoid Telegram `409 Conflict` errors.

### 1. Clone & Install Dependencies

```bash
git clone https://github.com/dj-horsedeck-mpeg/IG-Social-Media-Manager.git
cd IG-Social-Media-Manager
python -m venv venv
```

Activate and install packages:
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

### 2. Configure `.env` & Brand Style

1. Copy `.env.example` to `.env` and fill in your API keys (**never commit `.env`**).
2. Edit `brands/brand_one/config.json`, `brand_voice.md`, `sellers_directory.json`, and paste **5–10 of your favorite real captions** into `brands/brand_one/style_examples.md`.

### 3. Run Read-Only Health Check

```bash
python scripts/setup_check.py
```

Verifies Meta Graph API, Cloudflare R2 upload/HTTP 200/delete, Telegram ping, Gemini Vision model selection (saving `GEMINI_MODEL` into `.env`), Google Drive skip/check, Pillow/FFmpeg, and builds `dashboard/data.js`.

### 4. Start the Worker on Desktop

- **Run interactively in terminal:**
  ```bash
  python scripts/run_worker.py
  ```
- **Or run silently in the background on Windows (Task Scheduler):**
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1 -WhatIf   # preview
  powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1           # install & start
  powershell -ExecutionPolicy Bypass -File scripts\worker_status.ps1           # check status & logs
  ```

---

## 24/7 Cloud Mode (Google Cloud `e2-micro` VM — PC Off)

Run the bot 24/7 with your desktop shut off using Docker:

1. Upload your project folder (along with your `.env` and optional `credentials/gdrive_service_account.json`) to `~/IG_Agent` on an Ubuntu/Debian VM.
2. Run the bootstrap script (configures a 2 GB `/swapfile` for 1 GB RAM VMs, installs Docker + Compose v2, builds the image, and starts `ig-agent-worker` with `restart: unless-stopped`):
   ```bash
   bash ~/IG_Agent/scripts/cloud_vm_bootstrap.sh
   ```
3. Stream live logs anytime:
   ```bash
   cd ~/IG_Agent && sudo docker compose logs -f
   ```

---

## Daily Usage

### From Your Phone (Telegram)
- **Quick upload:** Send 1 photo, a multi-photo album (auto-grouped into a Carousel), or a video (<= 20 MB). No caption required (defaults safely to `vault`).
- **Steer mode & specs via photo caption:**
  - `forsale XL 23x29 $85 clean fade @maker_one` → drafts in `forsale` mode using your exact specs
  - `shoutout @maker_one` → drafts in `shoutout` mode
  - `drop teaser @collab_artist` → drafts in `drop_teaser` mode
  - `#brand2 ...` → routes upload to `brands/brand_two/`
  - `#story` → formats for Instagram Stories
- **Reviewing a preview card:**
  - Tap **Row 2** (`Vault`, `Shoutout`, `For Sale`, `Drop Teaser`) to switch modes and regenerate the caption cleanly in-place reusing prepped disk media.
  - Tap **Row 1**:
    - `Approve` → schedules for the next open slot in `config.json`.
    - `Publish` → stages to R2 and publishes to Instagram immediately.
    - `Edit` → reply with plain text, `ai: <instruction>`, additional photo(s), `replace` (+ `ai: ...`), or `cancel`.
    - `Reject` → deletes the draft's staged/prepped files from disk and removes it from the queue.

### From Your Desktop
- Drop folders (e.g. `vault_...`, `forsale_...`, `shoutout_...`, `drop_...`) + optional `note.txt` into `brands/brand_one/1-inbox/` and run `python scripts/auto_draft.py`.
- Dry-run checks (never publish live):
  - `python scripts/publish_ig.py --dry-run`
  - `python scripts/reply_comments.py --dry-run`
- Sync insights/comments: `python scripts/sync_insights.py`
- Batch-draft comment replies: `python scripts/auto_draft.py --draft-comments`
- Open `dashboard/index.html` directly in any browser (`file://`).

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| **Telegram `409 Conflict` in logs** | Stop duplicate pollers—only run either Desktop **or** Cloud VM, not both at once. |
| **Bot stuck in Edit Mode** | Send `cancel` on Telegram, or delete `_cache/telegram_edit_state.json`. |
| **Video > 20 MB rejected by Telegram** | Drop large 4K Reels into Google Drive `Inbox` or `brands/<brand>/1-inbox/`. |
| **Videos fail to convert on PC** | Install `ffmpeg` on `PATH` (or run inside Docker, where `ffmpeg` is preinstalled). |
| **`[ADD SIZE / PRICE]` appears on `forsale`** | Intentional guardrail when size or price was missing; tap `Edit` to add details before approving. |

---

## Security & Privacy
- `.gitignore` excludes `.env`, `credentials/*` (except `credentials/README.txt`), `venv/`, `_cache/`, `backups/`, and `*.zip`.
- Telegram intake and callbacks strictly ignore any message whose `chat.id` / `from.id` does not match `TELEGRAM_CHAT_ID`.
- Nothing publishes to Instagram unless `pipeline.csv` `status` is explicitly `"approved"`.

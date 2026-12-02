# Starter Prompts (Copy-Paste for Low-Token Sessions)

## 1. Process My Inbox
> Run `python scripts/auto_draft.py --brand brand_one`, check `brands/brand_one/pipeline.csv` for any `[ADD SIZE / PRICE]` flags, and summarize drafted posts ready on Telegram.

## 2. Review Week
> Run `python scripts/sync_insights.py --brand brand_one` and `python scripts/check_tokens.py`, then read `plan/weekly-rhythm.md` and `brands/brand_one/pipeline.csv` to give me a 5-bullet performance & queue summary (top saves/shares, pending approvals, maker credits needed).

## 3. Prep a Drop
> Draft a 3-post `drop_teaser` mini-sequence from `brands/brand_one/1-inbox/` using `brand_voice.md` and `outreach/dm-templates.md`, validate `pipeline.csv` statuses stay `drafted` (do NOT approve or publish), and send preview cards to Telegram.

## 4. Batch Reply Drafts
> Run `python scripts/auto_draft.py --brand brand_one --draft-comments` to populate `comments_inbox.json` using `reply-bank.md`, and list the drafted replies for my review before I approve any.

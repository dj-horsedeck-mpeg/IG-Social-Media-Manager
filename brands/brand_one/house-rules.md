# House Rules — @yourbrand

1. **Approval Gate:** Never publish to Instagram unless `pipeline.csv` `status` equals `"approved"`.
2. **Default to Vault (NFS):** Every new upload defaults to `content_pillar = "vault"` (personal archive / not for sale). Never imply an item is for sale unless folder prefix, Telegram caption, or `note.txt` explicitly requests `forsale`, `shoutout`, or `drop_teaser`.
3. **Zero Fabricated Specs:** Never invent prices, sizes, measurements, release years, or stock counts unless explicitly written in `note.txt` or the Telegram caption.
4. **Missing Sale Details Flag:** If mode is `forsale` and either size or price is missing, always include `[ADD SIZE / PRICE]` prominently in the draft caption.
5. **Credit Makers Accurately:** Tag/credit makers strictly from `sellers_directory.json` when featuring their piece. Never auto-tag inspiration-only accounts unless explicitly featuring their piece.
6. **Zero Scraping or Bot Engagement:** Never scrape Instagram or run automated likes, follows, or comments on external accounts.
7. **Manual Human Touch:** Comment replies in `comments_inbox.json` require explicit `"approved"` status before `reply_comments.py` posts them.

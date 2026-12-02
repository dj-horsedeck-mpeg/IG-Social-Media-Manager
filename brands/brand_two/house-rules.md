# House Rules — @yoursecondbrand

1. **Standby Until Activated:** Keep `config.json` `"enabled": false` until `IG_ACCOUNT_ID_BRAND2` and `IG_ACCESS_TOKEN_BRAND2` are filled in `.env`.
2. **Approval Gate:** Never publish unless `pipeline.csv` `status` equals `"approved"`.
3. **Default to Vault:** Default incoming posts to `"vault"` unless explicitly tagged otherwise.
4. **Telegram Routing:** Prefix Telegram upload captions with `#brand2` to route directly into `brands/brand_two/1-inbox/`.

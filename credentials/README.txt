Credentials Directory (Gitignored)
====================================

Drop your Google Cloud Service Account JSON key here as:
  credentials/gdrive_service_account.json

Setup checklist for Google Drive sync:
1. Create or reuse a Google Cloud project and enable the Google Drive API.
2. Create a Service Account, generate a JSON key, and save it to:
   credentials/gdrive_service_account.json
3. Share your Google Drive Inbox and Processed folders for each brand with the
   service account's client_email (Editor access so synced files can be moved
   from Inbox -> Processed).
4. Set GDRIVE_INBOX_FOLDER_ID_<ENV_SUFFIX> and GDRIVE_PROCESSED_FOLDER_ID_<ENV_SUFFIX> in .env.

SECURITY NOTE: Never commit .env or any *.json key files to GitHub.

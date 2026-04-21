"""
One-time setup: generate a Google Drive refresh token for the app.

Usage (pick ONE option):

Option A — pass credentials as env vars:
  export GOOGLE_CLIENT_ID="your-client-id.apps.googleusercontent.com"
  export GOOGLE_CLIENT_SECRET="your-client-secret"
  python3 setup_drive_auth.py

Option B — place Google's OAuth client JSON next to this script as `client_secret.json`

Either way, a browser opens → sign in → approve → refresh token is printed.
"""
import json
import os
import sys
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/drive"]


def main():
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print("Missing dependency. Run:")
        print("  pip install google-auth-oauthlib google-api-python-client")
        sys.exit(1)

    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()

    here = Path(__file__).parent
    secret_file = here / "client_secret.json"

    if client_id and client_secret:
        # Build the config dict in-memory
        client_config = {
            "installed": {
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uris": ["http://localhost"],
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        }
        flow = InstalledAppFlow.from_client_config(client_config, SCOPES)
    elif secret_file.exists():
        flow = InstalledAppFlow.from_client_secrets_file(str(secret_file), SCOPES)
        raw = json.loads(secret_file.read_text())
        block = raw.get("installed") or raw.get("web") or {}
        client_id = block.get("client_id", "")
        client_secret = block.get("client_secret", "")
    else:
        print("ERROR: No credentials found.")
        print("Either set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET env vars,")
        print(f"or place client_secret.json in {here}")
        sys.exit(1)

    print("Opening browser for Google authorization…\n")
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")

    if not creds.refresh_token:
        print("\nERROR: No refresh_token returned. Visit")
        print("https://myaccount.google.com/permissions → revoke the app → rerun this script.")
        sys.exit(1)

    print("\n" + "=" * 72)
    print("  SUCCESS — copy these exports into your shell (or Render env vars):")
    print("=" * 72)
    print(f'export GOOGLE_CLIENT_ID="{client_id}"')
    print(f'export GOOGLE_CLIENT_SECRET="{client_secret}"')
    print(f'export GOOGLE_REFRESH_TOKEN="{creds.refresh_token}"')
    print('export GOOGLE_DRIVE_FOLDER_ID="PASTE_THE_DRIVE_FOLDER_ID_HERE"')
    print("=" * 72)
    print("\nGet the folder ID from the Drive URL: drive.google.com/drive/folders/<THIS_PART>\n")


if __name__ == "__main__":
    main()

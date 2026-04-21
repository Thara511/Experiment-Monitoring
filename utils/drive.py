import os
import io

SCOPES = ["https://www.googleapis.com/auth/drive"]

_service_cache = None


def _get_service():
    global _service_cache
    if _service_cache:
        return _service_cache

    client_id = os.environ.get("GOOGLE_CLIENT_ID")
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET")
    refresh_token = os.environ.get("GOOGLE_REFRESH_TOKEN")

    if not (client_id and client_secret and refresh_token):
        raise RuntimeError(
            "GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, and GOOGLE_REFRESH_TOKEN must all be set"
        )

    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )

    _service_cache = build("drive", "v3", credentials=creds, cache_discovery=False)
    return _service_cache


def is_enabled() -> bool:
    return all(
        os.environ.get(k)
        for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN", "GOOGLE_DRIVE_FOLDER_ID")
    )


def upload_file(content: bytes, filename: str) -> str:
    from googleapiclient.http import MediaIoBaseUpload

    folder_id = os.environ["GOOGLE_DRIVE_FOLDER_ID"]
    service = _get_service()

    media = MediaIoBaseUpload(io.BytesIO(content), mimetype="application/octet-stream", resumable=True)
    file_meta = {"name": filename, "parents": [folder_id]}
    f = service.files().create(body=file_meta, media_body=media, fields="id").execute()
    return f["id"]


def download_file(file_id: str) -> bytes:
    from googleapiclient.http import MediaIoBaseDownload

    service = _get_service()
    request = service.files().get_media(fileId=file_id)
    buf = io.BytesIO()
    dl = MediaIoBaseDownload(buf, request)
    done = False
    while not done:
        _, done = dl.next_chunk()
    return buf.getvalue()


def delete_file(file_id: str):
    service = _get_service()
    service.files().delete(fileId=file_id).execute()

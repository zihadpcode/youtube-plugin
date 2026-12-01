"""OAuth sign-in and the authorized YouTube client.

Secrets live in ~/.config/youtube-plugin (override with YOUTUBE_PLUGIN_DIR), readable
only by you. Nothing is sent anywhere except Google's own OAuth and API hosts.
"""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# youtube.force-ssl: read + manage videos, playlists, comments, captions, channel
# settings and uploads. Nothing outside YouTube.
SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]

CONFIG_DIR = Path(os.environ.get("YOUTUBE_PLUGIN_DIR", Path.home() / ".config" / "youtube-plugin"))
CLIENT_SECRET = CONFIG_DIR / "client_secret.json"
TOKEN = CONFIG_DIR / "token.json"


def _private(path: Path) -> None:
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)


def _ensure_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_DIR.chmod(stat.S_IRWXU)


def login(client_secret: str | None = None) -> str:
    """Run the browser sign-in and store a refreshable token. Returns the token path."""
    _ensure_dir()
    if client_secret:
        shutil.copyfile(Path(client_secret).expanduser(), CLIENT_SECRET)
        _private(CLIENT_SECRET)
    if not CLIENT_SECRET.exists():
        raise SystemExit(
            f"No OAuth client found. Run: youtube-plugin login --client-secret /path/to/client_secret.json\n"
            f"(it is copied to {CLIENT_SECRET})"
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline", open_browser=True)
    TOKEN.write_text(creds.to_json())
    _private(TOKEN)
    return str(TOKEN)


_creds: Credentials | None = None
_service = None


def credentials() -> Credentials:
    global _creds
    if _creds is None:
        if not TOKEN.exists():
            raise RuntimeError("Not signed in to YouTube. Run `youtube-plugin login` in a terminal first.")
        _creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not _creds.valid:
        if _creds.refresh_token:
            _creds.refresh(Request())
            TOKEN.write_text(_creds.to_json())
            _private(TOKEN)
        else:
            raise RuntimeError("YouTube sign-in is no longer valid. Run `youtube-plugin login` again.")
    return _creds


def youtube():
    """The YouTube Data API v3 client, built once and reused (google-auth refreshes the token)."""
    global _service
    if _service is None:
        _service = build("youtube", "v3", credentials=credentials(), cache_discovery=False)
    else:
        credentials()
    return _service

"""Transcripts for any public YouTube video, using only the Python standard library.

YouTube has no official API for other people's captions, so this does what the
YouTube app does: ask youtube.com's player endpoint for the video's caption
tracks, then download the chosen track. It talks only to www.youtube.com and
sends no account data (no sign-in, no cookies except YouTube's EU consent cookie).
If YouTube changes this format, the fix belongs here.
"""

from __future__ import annotations

import html
import http.cookiejar
import json
import re
import ssl
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import urlparse

import certifi

WATCH_URL = "https://www.youtube.com/watch?v={id}"
PLAYER_URL = "https://www.youtube.com/youtubei/v1/player?key={key}"
# The Android client still returns caption track URLs that work without a signed-in session.
CLIENT = {"client": {"clientName": "ANDROID", "clientVersion": "20.10.38"}}
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
TIMEOUT = 20
MAX_BYTES = 20 * 1024 * 1024


class TranscriptError(RuntimeError):
    pass


@dataclass
class Track:
    language: str
    code: str
    auto_generated: bool
    url: str


@dataclass
class Segment:
    start: float
    duration: float
    text: str


def _opener() -> urllib.request.OpenerDirector:
    jar = http.cookiejar.CookieJar()
    tls = ssl.create_default_context(cafile=certifi.where())  # verified HTTPS with Mozilla's CA list
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), urllib.request.HTTPSHandler(context=tls))
    op.addheaders = [("User-Agent", UA), ("Accept-Language", "en-US,en;q=0.9")]
    op.jar = jar  # type: ignore[attr-defined]
    return op


def _read(op, req) -> bytes:
    with op.open(req, timeout=TIMEOUT) as r:
        if urlparse(r.geturl()).hostname not in {"www.youtube.com", "youtube.com", "consent.youtube.com"}:
            raise TranscriptError("YouTube redirected somewhere unexpected; not following it.")
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise TranscriptError("Response from YouTube was unexpectedly large.")
    return data


def _api_key(op, video_id: str) -> str:
    page = _read(op, WATCH_URL.format(id=video_id)).decode("utf-8", "replace")
    if 'action="https://consent.youtube.com/s"' in page:
        # EU cookie wall: accept only the essential consent cookie, then reload.
        m = re.search(r'name="v" value="(.*?)"', page)
        if not m:
            raise TranscriptError("YouTube showed a cookie-consent page that could not be passed.")
        op.jar.set_cookie(http.cookiejar.Cookie(  # type: ignore[attr-defined]
            0, "CONSENT", "YES+" + m.group(1), None, False, ".youtube.com", True, True,
            "/", True, True, None, False, None, None, {}))
        page = _read(op, WATCH_URL.format(id=video_id)).decode("utf-8", "replace")
    if 'class="g-recaptcha"' in page:
        raise TranscriptError("YouTube is rate-limiting this network (captcha). Try again later.")
    m = re.search(r'"INNERTUBE_API_KEY":\s*"([A-Za-z0-9_-]+)"', page)
    if not m:
        raise TranscriptError("Could not read YouTube's page; the video may be unavailable.")
    return m.group(1)


def list_tracks(video_id: str, op=None) -> list[Track]:
    op = op or _opener()
    key = _api_key(op, video_id)
    body = json.dumps({"context": CLIENT, "videoId": video_id}).encode()
    req = urllib.request.Request(PLAYER_URL.format(key=key), data=body,
                                 headers={"Content-Type": "application/json"})
    data = json.loads(_read(op, req))
    status = data.get("playabilityStatus", {})
    if status.get("status") not in (None, "OK"):
        raise TranscriptError(f"Video not playable: {status.get('reason') or status.get('status')}")
    tracks = (data.get("captions", {}).get("playerCaptionsTracklistRenderer", {}).get("captionTracks")) or []
    if not tracks:
        raise TranscriptError("This video has no captions or transcripts.")
    out = []
    for t in tracks:
        name = t.get("name", {})
        label = name.get("simpleText") or "".join(r.get("text", "") for r in name.get("runs", []))
        url = t["baseUrl"].replace("&fmt=srv3", "")
        if urlparse(url).hostname not in {"www.youtube.com", "youtube.com"}:
            continue
        out.append(Track(label, t["languageCode"], t.get("kind") == "asr", url))
    return out


def _parse(xml_bytes: bytes) -> list[Segment]:
    root = ET.fromstring(xml_bytes)
    segs = []
    for el in root.iter("text"):
        raw = "".join(el.itertext())
        text = re.sub(r"<[^>]+>", "", html.unescape(raw)).strip()
        if text:
            segs.append(Segment(float(el.get("start", 0)), float(el.get("dur", 0)), text))
    return segs


def fetch(video_id: str, languages: list[str]) -> tuple[Track, list[Segment]]:
    """Best track for the preferred languages: manual captions beat auto-generated ones."""
    op = _opener()
    tracks = list_tracks(video_id, op)
    chosen = None
    for code in languages:
        matches = [t for t in tracks if t.code == code or t.code.split("-")[0] == code]
        matches.sort(key=lambda t: t.auto_generated)
        if matches:
            chosen = matches[0]
            break
    if chosen is None:
        have = ", ".join(sorted({t.code for t in tracks}))
        raise TranscriptError(f"No transcript in {languages}. Available: {have}")
    segs = _parse(_read(op, chosen.url))
    if not segs:
        raise TranscriptError("YouTube returned an empty transcript.")
    return chosen, segs

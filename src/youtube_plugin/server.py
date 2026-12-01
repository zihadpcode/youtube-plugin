"""YouTube MCP server: read YouTube, fetch transcripts, manage your uploads and channel settings."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, urlparse

from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from . import transcripts
from .auth import youtube

mcp = MCPServer(
    "youtube",
    instructions=(
        "Read and manage YouTube for the signed-in user. Video and channel arguments accept IDs or URLs; "
        "channels also accept @handles, and an empty channel means the user's own. "
        "Quota: 10,000 units/day; search costs 100, upload ~1,600, most reads 1. Prefer list_channel_videos "
        "and get_videos over search. Uploads default to private. delete_video needs confirm=<video id>: "
        "show the user what will be deleted and get their OK before passing it."
    ),
)

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
DESTROY = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)

_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


# ---------- helpers ----------

def video_id(value: str) -> str:
    v = value.strip()
    if _ID.match(v):
        return v
    u = urlparse(v if "://" in v else f"https://{v}")
    host = (u.hostname or "").removeprefix("www.").removeprefix("m.")
    if host == "youtu.be":
        cand = u.path.lstrip("/").split("/")[0]
    elif host.endswith("youtube.com"):
        q = parse_qs(u.query).get("v")
        if q:
            cand = q[0]
        else:
            parts = [p for p in u.path.split("/") if p]
            cand = parts[1] if len(parts) > 1 and parts[0] in {"shorts", "live", "embed", "v"} else ""
    else:
        cand = ""
    if not _ID.match(cand):
        raise ValueError(f"Not a YouTube video ID or URL: {value!r}")
    return cand


def channel_filter(channel: str | None) -> dict[str, Any]:
    """channels.list filter for: None (mine), UC… id, @handle, or a channel URL."""
    if not channel:
        return {"mine": True}
    c = channel.strip()
    if "youtube.com" in c:
        parts = [p for p in urlparse(c if "://" in c else f"https://{c}").path.split("/") if p]
        if parts and parts[0].startswith("@"):
            c = parts[0]
        elif len(parts) > 1 and parts[0] == "channel":
            c = parts[1]
        else:
            raise ValueError(f"Unsupported channel URL: {channel!r}")
    if c.startswith("@"):
        return {"forHandle": c}
    if c.startswith("UC"):
        return {"id": c}
    return {"forHandle": "@" + c}


def call(request) -> dict[str, Any]:
    try:
        return request.execute()
    except HttpError as e:
        reason = e.reason or str(e)
        raise RuntimeError(f"YouTube API error {e.status_code}: {reason}") from None


def page(resp: dict[str, Any], items: list[Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"items": items}
    if resp.get("nextPageToken"):
        out["next_page_token"] = resp["nextPageToken"]
    if "pageInfo" in resp:
        out["total_results"] = resp["pageInfo"].get("totalResults")
    return out


def brief_video(v: dict[str, Any]) -> dict[str, Any]:
    s, st, cd, stat = v.get("snippet", {}), v.get("status", {}), v.get("contentDetails", {}), v.get("statistics", {})
    return {
        "id": v["id"],
        "url": f"https://www.youtube.com/watch?v={v['id']}",
        "title": s.get("title"),
        "description": s.get("description"),
        "channel": s.get("channelTitle"),
        "channel_id": s.get("channelId"),
        "published_at": s.get("publishedAt"),
        "tags": s.get("tags"),
        "category_id": s.get("categoryId"),
        "default_language": s.get("defaultLanguage"),
        "duration": cd.get("duration"),
        "privacy": st.get("privacyStatus"),
        "publish_at": st.get("publishAt"),
        "made_for_kids": st.get("madeForKids"),
        "upload_status": st.get("uploadStatus"),
        "views": stat.get("viewCount"),
        "likes": stat.get("likeCount"),
        "comments": stat.get("commentCount"),
        "thumbnail": (s.get("thumbnails", {}).get("high") or s.get("thumbnails", {}).get("default") or {}).get("url"),
    }


def _channel(channel: str | None, parts: str) -> dict[str, Any]:
    items = call(youtube().channels().list(part=parts, **channel_filter(channel))).get("items", [])
    if not items:
        raise ValueError(f"Channel not found: {channel or '(your channel)'}")
    return items[0]


def _file(path: str) -> str:
    p = Path(path).expanduser()
    if not p.is_file():
        raise ValueError(f"File not found: {p}")
    return str(p)


# ---------- read ----------

@mcp.tool(annotations=READ)
def search(
    query: str,
    type: Literal["video", "channel", "playlist"] = "video",
    max_results: int = 10,
    order: Literal["relevance", "date", "viewCount", "rating", "title"] = "relevance",
    channel: str | None = None,
    page_token: str | None = None,
) -> dict[str, Any]:
    """Search YouTube. Costs 100 quota units per call, so prefer the list tools when you know the channel."""
    kw: dict[str, Any] = dict(part="snippet", q=query, type=type, maxResults=min(max_results, 50), order=order)
    if channel:
        kw["channelId"] = _channel(channel, "id")["id"]
    if page_token:
        kw["pageToken"] = page_token
    resp = call(youtube().search().list(**kw))
    items = []
    for it in resp.get("items", []):
        s, rid = it["snippet"], it["id"]
        iid = rid.get("videoId") or rid.get("channelId") or rid.get("playlistId")
        items.append({"kind": rid["kind"].split("#")[1], "id": iid, "title": s.get("title"),
                      "channel": s.get("channelTitle"), "published_at": s.get("publishedAt"),
                      "description": s.get("description")})
    return page(resp, items)


@mcp.tool(annotations=READ)
def get_videos(videos: list[str]) -> list[dict[str, Any]]:
    """Details, status and stats for up to 50 videos (IDs or URLs)."""
    ids = [video_id(v) for v in videos][:50]
    resp = call(youtube().videos().list(part="snippet,contentDetails,statistics,status", id=",".join(ids)))
    return [brief_video(v) for v in resp.get("items", [])]


@mcp.tool(annotations=READ)
def get_channel(channel: str | None = None) -> dict[str, Any]:
    """A channel's profile, stats and settings. Empty = your own channel."""
    c = _channel(channel, "snippet,statistics,brandingSettings,contentDetails,status")
    s, b = c["snippet"], c.get("brandingSettings", {}).get("channel", {})
    return {
        "id": c["id"],
        "title": s.get("title"),
        "handle": s.get("customUrl"),
        "description": s.get("description"),
        "country": s.get("country"),
        "published_at": s.get("publishedAt"),
        "subscribers": c.get("statistics", {}).get("subscriberCount"),
        "views": c.get("statistics", {}).get("viewCount"),
        "videos": c.get("statistics", {}).get("videoCount"),
        "uploads_playlist_id": c.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads"),
        "keywords": b.get("keywords"),
        "default_language": b.get("defaultLanguage"),
        "unsubscribed_trailer": b.get("unsubscribedTrailer"),
        "banner": c.get("brandingSettings", {}).get("image", {}).get("bannerExternalUrl"),
        "privacy": c.get("status", {}).get("privacyStatus"),
        "made_for_kids": c.get("status", {}).get("madeForKids"),
    }


@mcp.tool(annotations=READ)
def list_channel_videos(channel: str | None = None, max_results: int = 25, page_token: str | None = None) -> dict[str, Any]:
    """A channel's uploads, newest first, with details. Empty channel = yours (includes private/unlisted). ~2 units."""
    uploads = _channel(channel, "contentDetails")["contentDetails"]["relatedPlaylists"]["uploads"]
    kw: dict[str, Any] = dict(part="contentDetails", playlistId=uploads, maxResults=min(max_results, 50))
    if page_token:
        kw["pageToken"] = page_token
    resp = call(youtube().playlistItems().list(**kw))
    ids = [it["contentDetails"]["videoId"] for it in resp.get("items", [])]
    vids = get_videos(ids) if ids else []
    return page(resp, vids)


@mcp.tool(annotations=READ)
def list_playlists(channel: str | None = None, max_results: int = 25, page_token: str | None = None) -> dict[str, Any]:
    """A channel's playlists. Empty = yours."""
    f = channel_filter(channel)
    kw: dict[str, Any] = dict(part="snippet,contentDetails,status", maxResults=min(max_results, 50))
    kw.update(f if "mine" in f else {"channelId": _channel(channel, "id")["id"]})
    if page_token:
        kw["pageToken"] = page_token
    resp = call(youtube().playlists().list(**kw))
    return page(resp, [{"id": p["id"], "title": p["snippet"]["title"], "description": p["snippet"].get("description"),
                        "videos": p["contentDetails"]["itemCount"], "privacy": p["status"]["privacyStatus"]}
                       for p in resp.get("items", [])])


@mcp.tool(annotations=READ)
def list_playlist_items(playlist_id: str, max_results: int = 25, page_token: str | None = None) -> dict[str, Any]:
    """Videos in a playlist, in playlist order."""
    kw: dict[str, Any] = dict(part="snippet,contentDetails", playlistId=playlist_id, maxResults=min(max_results, 50))
    if page_token:
        kw["pageToken"] = page_token
    resp = call(youtube().playlistItems().list(**kw))
    return page(resp, [{"position": i["snippet"]["position"], "video_id": i["contentDetails"]["videoId"],
                        "title": i["snippet"]["title"], "channel": i["snippet"].get("videoOwnerChannelTitle")}
                       for i in resp.get("items", [])])


@mcp.tool(annotations=READ)
def list_comments(
    video: str, max_results: int = 20, order: Literal["relevance", "time"] = "relevance", page_token: str | None = None
) -> dict[str, Any]:
    """Top-level comments on a video."""
    kw: dict[str, Any] = dict(part="snippet", videoId=video_id(video), maxResults=min(max_results, 100),
                              order=order, textFormat="plainText")
    if page_token:
        kw["pageToken"] = page_token
    resp = call(youtube().commentThreads().list(**kw))
    out = []
    for t in resp.get("items", []):
        c = t["snippet"]["topLevelComment"]["snippet"]
        out.append({"id": t["id"], "author": c.get("authorDisplayName"), "text": c.get("textDisplay"),
                    "likes": c.get("likeCount"), "replies": t["snippet"].get("totalReplyCount"),
                    "published_at": c.get("publishedAt")})
    return page(resp, out)


@mcp.tool(annotations=READ)
def list_video_categories(region: str = "US") -> list[dict[str, str]]:
    """Category IDs you can assign to videos (e.g. 22 People & Blogs, 27 Education, 28 Science & Technology)."""
    resp = call(youtube().videoCategories().list(part="snippet", regionCode=region))
    return [{"id": c["id"], "title": c["snippet"]["title"]} for c in resp.get("items", []) if c["snippet"].get("assignable")]


# ---------- transcripts ----------

@mcp.tool(annotations=READ)
def get_transcript(video: str, languages: list[str] | None = None, timestamps: bool = False) -> dict[str, Any]:
    """Transcript of any public video (manual or auto-generated captions). Uses no API quota.

    languages: preferred language codes in order, e.g. ["en", "es"]. timestamps=True returns timed segments.
    """
    vid = video_id(video)
    track, segs = transcripts.fetch(vid, languages or ["en"])
    base = {"video_id": vid, "language": track.code, "auto_generated": track.auto_generated}
    if timestamps:
        return base | {"segments": [{"start": round(s.start, 2), "duration": round(s.duration, 2), "text": s.text}
                                    for s in segs]}
    return base | {"text": " ".join(s.text.replace("\n", " ") for s in segs)}


@mcp.tool(annotations=READ)
def list_transcript_languages(video: str) -> list[dict[str, Any]]:
    """Which transcript languages a video has."""
    return [{"language": t.language, "code": t.code, "auto_generated": t.auto_generated}
            for t in transcripts.list_tracks(video_id(video))]


@mcp.tool(annotations=READ)
def list_captions(video: str) -> list[dict[str, Any]]:
    """Caption tracks on one of YOUR videos (official API)."""
    resp = call(youtube().captions().list(part="snippet", videoId=video_id(video)))
    return [{"id": c["id"], "language": c["snippet"]["language"], "name": c["snippet"].get("name"),
             "kind": c["snippet"].get("trackKind"), "draft": c["snippet"].get("isDraft")}
            for c in resp.get("items", [])]


@mcp.tool(annotations=READ)
def download_caption(caption_id: str, format: Literal["srt", "vtt", "sbv"] = "srt") -> str:
    """Download a caption track from one of YOUR videos (id from list_captions). 200 units."""
    try:
        data = youtube().captions().download(id=caption_id, tfmt=format).execute()
    except HttpError as e:
        raise RuntimeError(f"YouTube API error {e.status_code}: {e.reason}") from None
    return data.decode("utf-8") if isinstance(data, bytes) else str(data)


# ---------- manage videos ----------

Privacy = Literal["private", "unlisted", "public"]


@mcp.tool(annotations=WRITE)
def upload_video(
    file_path: str,
    title: str,
    description: str = "",
    tags: list[str] | None = None,
    category_id: str = "22",
    privacy: Privacy = "private",
    publish_at: str | None = None,
    made_for_kids: bool = False,
    default_language: str | None = None,
) -> dict[str, Any]:
    """Upload a local video file. Defaults to private. publish_at (ISO 8601, e.g. 2026-12-05T15:00:00Z)
    schedules it and requires privacy='private'. ~1,600 quota units."""
    snippet: dict[str, Any] = {"title": title, "description": description, "categoryId": category_id}
    if tags:
        snippet["tags"] = tags
    if default_language:
        snippet["defaultLanguage"] = default_language
    status: dict[str, Any] = {"privacyStatus": privacy, "selfDeclaredMadeForKids": made_for_kids}
    if publish_at:
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at
    media = MediaFileUpload(_file(file_path), chunksize=8 * 1024 * 1024, resumable=True)
    req = youtube().videos().insert(part="snippet,status", body={"snippet": snippet, "status": status}, media_body=media)
    resp = None
    try:
        while resp is None:
            _, resp = req.next_chunk(num_retries=3)
    except HttpError as e:
        raise RuntimeError(f"Upload failed {e.status_code}: {e.reason}") from None
    return {"id": resp["id"], "url": f"https://www.youtube.com/watch?v={resp['id']}",
            "studio": f"https://studio.youtube.com/video/{resp['id']}/edit",
            "privacy": resp["status"]["privacyStatus"], "publish_at": resp["status"].get("publishAt"),
            "note": "YouTube is still processing it; check get_processing_status."}


@mcp.tool(annotations=WRITE)
def update_video(
    video: str,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    category_id: str | None = None,
    privacy: Privacy | None = None,
    publish_at: str | None = None,
    made_for_kids: bool | None = None,
    default_language: str | None = None,
    embeddable: bool | None = None,
) -> dict[str, Any]:
    """Change a video's details. Only the fields you pass change; everything else is kept."""
    vid = video_id(video)
    items = call(youtube().videos().list(part="snippet,status", id=vid)).get("items", [])
    if not items:
        raise ValueError(f"Video not found or not yours: {vid}")
    cur = items[0]
    sn, st = cur["snippet"], cur["status"]
    snippet = {k: sn[k] for k in ("title", "description", "tags", "categoryId", "defaultLanguage") if k in sn}
    for key, val in (("title", title), ("description", description), ("tags", tags),
                     ("categoryId", category_id), ("defaultLanguage", default_language)):
        if val is not None:
            snippet[key] = val
    status = {k: st[k] for k in ("privacyStatus", "publishAt", "embeddable", "license", "publicStatsViewable")
              if k in st}
    status["selfDeclaredMadeForKids"] = st.get("madeForKids", False) if made_for_kids is None else made_for_kids
    if privacy is not None:
        status["privacyStatus"] = privacy
        if privacy != "private":
            status.pop("publishAt", None)
    if publish_at is not None:
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at
    if embeddable is not None:
        status["embeddable"] = embeddable
    resp = call(youtube().videos().update(part="snippet,status", body={"id": vid, "snippet": snippet, "status": status}))
    return brief_video(resp)


@mcp.tool(annotations=WRITE)
def set_thumbnail(video: str, image_path: str) -> dict[str, Any]:
    """Set a custom thumbnail (JPG/PNG, max 2 MB, 1280x720 recommended). Needs a verified channel."""
    vid = video_id(video)
    resp = call(youtube().thumbnails().set(videoId=vid, media_body=MediaFileUpload(_file(image_path))))
    return {"video_id": vid, "thumbnails": resp.get("items", [{}])[0]}


@mcp.tool(annotations=READ)
def get_processing_status(video: str) -> dict[str, Any]:
    """Upload/processing progress of one of your videos."""
    vid = video_id(video)
    items = call(youtube().videos().list(part="status,processingDetails", id=vid)).get("items", [])
    if not items:
        raise ValueError(f"Video not found or not yours: {vid}")
    return {"video_id": vid, "upload_status": items[0]["status"].get("uploadStatus"),
            "failure_reason": items[0]["status"].get("failureReason"),
            "rejection_reason": items[0]["status"].get("rejectionReason"),
            "processing": items[0].get("processingDetails")}


@mcp.tool(annotations=DESTROY)
def delete_video(video: str, confirm: str | None = None) -> dict[str, Any]:
    """Permanently delete one of your videos. Without confirm, nothing is deleted and the target is
    described. Show that to the user; after they approve, call again with confirm=<the video id>."""
    vid = video_id(video)
    items = call(youtube().videos().list(part="snippet,status,statistics", id=vid)).get("items", [])
    if not items:
        raise ValueError(f"Video not found or not yours: {vid}")
    target = brief_video(items[0])
    if confirm != vid:
        return {"deleted": False, "would_delete": target,
                "next": f"This cannot be undone. Call again with confirm='{vid}' once the user approves."}
    call(youtube().videos().delete(id=vid))
    return {"deleted": True, "video": {"id": vid, "title": target["title"]}}


# ---------- channel settings ----------

@mcp.tool(annotations=WRITE)
def update_channel(
    description: str | None = None,
    keywords: str | None = None,
    country: str | None = None,
    default_language: str | None = None,
    unsubscribed_trailer: str | None = None,
) -> dict[str, Any]:
    """Change your channel's general settings. Only the fields you pass change.
    keywords: space-separated; wrap multi-word ones in double quotes. country: ISO code like US.
    unsubscribed_trailer: video ID/URL shown to non-subscribers."""
    c = _channel(None, "brandingSettings")
    branding = c.get("brandingSettings", {})
    ch = dict(branding.get("channel", {}))
    for key, val in (("description", description), ("keywords", keywords), ("country", country),
                     ("defaultLanguage", default_language)):
        if val is not None:
            ch[key] = val
    if unsubscribed_trailer is not None:
        ch["unsubscribedTrailer"] = video_id(unsubscribed_trailer)
    body = {"id": c["id"], "brandingSettings": {**branding, "channel": ch}}
    call(youtube().channels().update(part="brandingSettings", body=body))
    return get_channel(None)


@mcp.tool(annotations=WRITE)
def set_channel_banner(image_path: str) -> dict[str, Any]:
    """Set your channel banner (JPG/PNG, at least 2048x1152, max 6 MB; 2560x1440 recommended)."""
    up = call(youtube().channelBanners().insert(media_body=MediaFileUpload(_file(image_path))))
    c = _channel(None, "brandingSettings")
    branding = c.get("brandingSettings", {})
    branding["image"] = {"bannerExternalUrl": up["url"]}
    call(youtube().channels().update(part="brandingSettings", body={"id": c["id"], "brandingSettings": branding}))
    return {"banner": up["url"]}


def run() -> None:
    mcp.run()

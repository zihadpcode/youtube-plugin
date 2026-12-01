# youtube plugin

A small, self-hosted [MCP](https://modelcontextprotocol.io) server that lets an AI assistant read YouTube, fetch transcripts, and manage your own uploads and channel settings. Runs locally; talks only to Google and youtube.com. See [PRIVACY.md](PRIVACY.md).

## Tools
- **Read:** `search`, `get_videos`, `get_channel`, `list_channel_videos`, `list_playlists`, `list_playlist_items`, `list_comments`, `list_video_categories`
- **Transcripts:** `get_transcript`, `list_transcript_languages` (any public video, no quota), `list_captions`, `download_caption` (your videos)
- **Videos:** `upload_video` (private by default), `update_video`, `set_thumbnail`, `get_processing_status`, `delete_video` (requires explicit confirm)
- **Channel:** `update_channel`, `set_channel_banner`

## Setup
1. In Google Cloud: create a project, enable **YouTube Data API v3**, configure the OAuth consent screen (External, published), and create a **Desktop app** OAuth client. Download its JSON.
2. Sign in (opens your browser):
   ```sh
   uv run --directory /path/to/youtube-plugin youtube-plugin login --client-secret ~/Downloads/client_secret_XXX.json
   ```
   Secrets are stored in `~/.config/youtube-plugin/` (mode 600), never in this repo.
3. Add to Claude Code:
   ```sh
   claude mcp add --scope user youtube-plugin -- uv run --directory /path/to/youtube-plugin youtube-plugin
   ```

## Notes
- Daily quota is 10,000 units: `search` costs 100, an upload about 1,600, most reads 1.
- Videos uploaded from an unaudited API project are locked private until Google approves a [YouTube API audit](https://support.google.com/youtube/contact/yt_api_form).
- Transcripts of other people's videos are read from youtube.com's player data (there is no official API for this), so YouTube changes can break it.

## License
MIT

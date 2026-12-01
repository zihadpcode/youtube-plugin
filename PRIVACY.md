# Privacy Policy — youtube plugin

_Last updated: November 30, 2026_

**youtube plugin** is a personal, self-hosted tool that lets an AI assistant (via the Model Context Protocol) read YouTube and manage the signed-in user's own channel.

## What it accesses
When you sign in with Google, you grant the `youtube.force-ssl` scope. The tool uses it only to do what you ask: read videos, channels, playlists, comments and captions, upload and edit your videos, and change your channel settings.

## Where your data goes
- Everything runs on your own computer. There is no server operated by the developer.
- Your OAuth token is stored only on your computer (`~/.config/youtube-plugin/token.json`, readable only by your user account).
- Data is sent only to Google (YouTube Data API, Google OAuth) and youtube.com (for public video transcripts).
- No analytics, telemetry, advertising, or third-party sharing. The developer never receives your data.

## Google API Services
Use of information received from Google APIs adheres to the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the Limited Use requirements. This tool also uses YouTube API Services; see the [YouTube Terms of Service](https://www.youtube.com/t/terms) and [Google Privacy Policy](https://policies.google.com/privacy).

## Removing access
Delete `~/.config/youtube-plugin/` and revoke access at <https://myaccount.google.com/permissions>.

## Contact
Open an issue at <https://github.com/zihadpcode/youtube-plugin/issues>.

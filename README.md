# reels-publisher

Drop a reel into a folder, write the caption once, and publish it to
**YouTube Shorts**, **LinkedIn** (your profile) and a **Facebook Page**.
It uses **official APIs only**: no browser automation, no scraping, no passwords.

```
reels/
  2026-12-04-coding-habits/
    video.mp4      <- your original export (9:16, 1080x1920)
    post.yaml      <- caption, hashtags, compliance answers
    .published.json  (written by the tool: post ids/links)
```

## Web UI (easiest)

```powershell
python -m publisher web
```

This opens http://127.0.0.1:8000. From there you can:
- **New reel**: drop the video, write the caption and hashtags, answer the compliance questions, then **Save & preview**.
- **Preview**: see the caption, title and format for each platform, plus any warnings or blockers.
- **Publish**: confirm, then watch each platform's progress and get the post links.
- **Accounts**: connect YouTube, LinkedIn and your Facebook Page, and check token expiry.

The server listens only on `127.0.0.1`, and every action that changes something
needs a per-run token, so other websites can't trigger a publish.

## Command line

```powershell
# 1. new reel
mkdir reels\2026-12-04-coding-habits
copy reels\_example\post.yaml reels\2026-12-04-coding-habits\
# put video.mp4 in it and edit post.yaml

# 2. preview: validates video + captions for each platform, posts nothing
python -m publisher check reels\2026-12-04-coding-habits

# 3. publish (asks for confirmation)
python -m publisher publish reels\2026-12-04-coding-habits

# only some platforms
python -m publisher publish reels\2026-12-04-coding-habits --only youtube,facebook
```

If one platform fails, the others are still saved. Re-run `publish` and it
retries **only** the failed ones. A reel never posts twice unless you pass `--force`.

## Setup

One time per platform: see **[docs/SETUP.md](docs/SETUP.md)**.

```powershell
python -m publisher auth youtube
python -m publisher auth linkedin
python -m publisher auth facebook
python -m publisher status
```

## Rules you must know

Read **[docs/COMPLIANCE.md](docs/COMPLIANCE.md)**. The short version:

1. **Facebook = Page only.** The API can't post to personal profiles.
2. **LinkedIn = personal profile.** Company Pages need separate approval (Community Management API).
3. **YouTube uploads are private** until your API project passes YouTube's (free) audit.
4. **Instagram music isn't licensed for YouTube or LinkedIn.** Export without it, or use licensed audio.
5. Mark **AI-generated/altered** content (`ai_generated: true`). India's IT Rules 2026 require a label.

## What gets posted where

| | YouTube | LinkedIn | Facebook |
|---|---|---|---|
| Endpoint | `videos.insert` (resumable) | Videos API + `rest/posts` | `video_reels` (Reels API), `/videos` fallback |
| Caption | `description` + `title` | `commentary` (auto-escaped, real hashtags) | `description` |
| Becomes | Short (if vertical and ≤ 3 min) | Native video post | Reel (if 3–90 s vertical) |
| Token life | refresh token (app *In production*) | 60 days | Page token, no expiry |

## Tests

```powershell
pytest -q
```

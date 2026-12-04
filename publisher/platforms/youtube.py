"""YouTube via the YouTube Data API v3 (videos.insert, resumable upload).

Auth: OAuth 2.0 installed-app flow, scope youtube.upload only (least privilege).
Shorts: there is no "Short" flag. A vertical/square video <= 3 min is a Short.
"""
from __future__ import annotations

import time

from ..config import SECRETS_DIR, ConfigError, env, resolve_path
from ..http import PublishError
from ..media import YT_SHORT_MAX_S, MediaInfo
from ..post import Post

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
TOKEN_FILE = SECRETS_DIR / "youtube_token.json"
CHUNK = 8 * 1024 * 1024


def authorize() -> None:
    from google_auth_oauthlib.flow import InstalledAppFlow

    path = resolve_path(env("YOUTUBE_CLIENT_SECRETS", ".secrets/youtube_client_secret.json"))
    if not path.exists():
        raise ConfigError(f"OAuth client file not found: {path} (see docs/SETUP.md, YouTube step 3)")

    flow = InstalledAppFlow.from_client_secrets_file(str(path), SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    print("YouTube authorized. Token saved to .secrets/youtube_token.json")


def _credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not TOKEN_FILE.exists():
        raise ConfigError("YouTube not authorized yet. Run: python -m publisher auth youtube")
    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as exc:  # google.auth.exceptions.RefreshError
                raise ConfigError(
                    "YouTube token expired or revoked. If your OAuth app is still in 'Testing', "
                    "tokens die after 7 days - publish the consent screen to 'In production' "
                    "(docs/SETUP.md) and run: python -m publisher auth youtube"
                ) from exc
            TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise ConfigError("YouTube token invalid. Run: python -m publisher auth youtube")
    return creds


def status() -> str:
    try:
        _credentials()
        return "ok"
    except ConfigError as exc:
        return str(exc)


def build_body(post: Post) -> dict:
    yt = post.youtube
    tags = [str(t).lstrip("#") for t in (yt.get("tags") or post.hashtags)]
    snippet = {
        "title": post.youtube_title(),
        "description": post.text_for("youtube"),
        "tags": tags,
        "categoryId": str(yt.get("category_id", "22")),  # 22 = People & Blogs
    }
    if yt.get("language"):
        snippet["defaultLanguage"] = snippet["defaultAudioLanguage"] = yt["language"]
    return {
        "snippet": snippet,
        "status": {
            "privacyStatus": yt.get("privacy", "public"),
            # COPPA: YouTube requires an explicit audience declaration.
            "selfDeclaredMadeForKids": post.made_for_kids,
            # Altered / synthetic content disclosure (shows a label to viewers).
            "containsSyntheticMedia": post.ai_generated,
            "embeddable": True,
        },
    }


def publish(post: Post, info: MediaInfo | None) -> dict:
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    youtube = build("youtube", "v3", credentials=_credentials(), cache_discovery=False)
    body = build_body(post)
    media = MediaFileUpload(str(post.video), chunksize=CHUNK, resumable=True, mimetype="video/*")
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
        notifySubscribers=bool(post.youtube.get("notify_subscribers", True)),
    )

    response, retries = None, 0
    while response is None:
        try:
            progress, response = request.next_chunk()
            if progress:
                print(f"    uploading {int(progress.progress() * 100)}%")
        except HttpError as exc:
            if exc.resp.status in (500, 502, 503, 504) and retries < 5:
                retries += 1
                time.sleep(2 ** retries)
                continue
            if exc.resp.status == 403 and b"quotaExceeded" in (exc.content or b""):
                raise PublishError(
                    "YouTube daily quota exceeded (an upload costs ~1600 of the default 10,000 units). "
                    "Try again after midnight Pacific time."
                ) from exc
            raise PublishError(f"YouTube upload failed: {exc}") from exc

    video_id = response["id"]
    is_short = info is None or (info.is_vertical_or_square and info.duration <= YT_SHORT_MAX_S)
    url = f"https://www.youtube.com/shorts/{video_id}" if is_short else f"https://youtu.be/{video_id}"

    got = response.get("status", {}).get("privacyStatus")
    wanted = body["status"]["privacyStatus"]
    note = None
    if got and got != wanted:
        note = (
            f"YouTube set privacy to '{got}' instead of '{wanted}'. Uploads from unaudited API projects "
            "created after 28 Jul 2020 are locked to private until the project passes YouTube's "
            "API compliance audit - see docs/SETUP.md."
        )
    return {"id": video_id, "url": url, **({"note": note} if note else {})}

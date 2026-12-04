"""Facebook PAGE via the official Graph API (Reels Publishing API).

The Graph API cannot post to a personal Facebook profile (removed in 2018).
You need a Facebook Page where you are an admin / have CREATE_CONTENT.

Permissions: pages_show_list, pages_read_engagement, pages_manage_posts.
For your own Page, with you holding a role on the app, these work in
Development mode without App Review.

Reels API: 3-90 s vertical, max 30 API-published reels per Page per 24 h.
Longer or horizontal videos fall back to a normal Page video (/videos).
"""
from __future__ import annotations

import getpass
import time

import requests

from ..config import META_GRAPH_VERSION, SECRETS_DIR, ConfigError, env, load_json, save_json
from ..http import PublishError, check, json_of, with_retries
from ..media import MediaInfo, facebook_uses_reels
from ..post import Post

TOKEN_FILE = SECRETS_DIR / "facebook_token.json"
GRAPH = f"https://graph.facebook.com/{META_GRAPH_VERSION}"
GRAPH_VIDEO = f"https://graph-video.facebook.com/{META_GRAPH_VERSION}"
RUPLOAD = f"https://rupload.facebook.com/video-upload/{META_GRAPH_VERSION}"
PERMISSIONS = "pages_show_list,pages_read_engagement,pages_manage_posts"


# ---------------------------------------------------------------- auth

def list_pages(short_token: str) -> list[dict]:
    """Swap a short-lived user token for Page tokens. Returns Pages incl. their tokens."""
    app_id = env("META_APP_ID", required=True)
    app_secret = env("META_APP_SECRET", required=True)
    short_token = short_token.strip()
    if not short_token:
        raise ConfigError("No token pasted.")

    # Exchange for a long-lived user token (~60 days) ...
    long_user = json_of(check(requests.get(f"{GRAPH}/oauth/access_token", params={
        "grant_type": "fb_exchange_token",
        "client_id": app_id,
        "client_secret": app_secret,
        "fb_exchange_token": short_token,
    }, timeout=30), "Meta token exchange"))["access_token"]

    # ... whose Page tokens do not expire (until password change / revocation).
    pages = json_of(check(requests.get(f"{GRAPH}/me/accounts", params={
        "fields": "id,name,access_token,tasks",
        "access_token": long_user,
    }, timeout=30), "Meta list pages")).get("data", [])
    if not pages:
        raise ConfigError("No Facebook Pages found for this user. The API can only post to Pages, not profiles.")
    return pages


def save_page(page: dict) -> None:
    if "CREATE_CONTENT" not in page.get("tasks", []):
        raise ConfigError(f"You lack CREATE_CONTENT on Page '{page['name']}'.")
    save_json(TOKEN_FILE, {"page_id": page["id"], "page_name": page["name"], "page_token": page["access_token"]})


def authorize() -> None:
    print(
        "1. Open https://developers.facebook.com/tools/explorer/\n"
        "2. Pick your app (top right), then 'User Token'.\n"
        f"3. Add permissions: {PERMISSIONS}\n"
        "4. Click 'Generate Access Token', approve, and copy the token.\n"
    )
    pages = list_pages(getpass.getpass("Paste the user access token (input hidden): "))

    wanted = env("FACEBOOK_PAGE_ID")
    page = next((p for p in pages if p["id"] == wanted), None) if wanted else None
    if page is None:
        for i, p in enumerate(pages, 1):
            print(f"  {i}. {p['name']} ({p['id']})")
        choice = input("Which Page? number: ").strip()
        page = pages[int(choice) - 1]
    save_page(page)
    print(f"Facebook authorized for Page '{page['name']}'.")


def _token() -> dict:
    tok = load_json(TOKEN_FILE)
    if not tok:
        raise ConfigError("Facebook not authorized yet. Run: python -m publisher auth facebook")
    return tok


def status() -> str:
    try:
        tok = _token()
    except ConfigError as exc:
        return str(exc)
    resp = requests.get(f"{GRAPH}/me", params={"access_token": tok["page_token"], "fields": "id,name"}, timeout=30)
    if resp.status_code >= 400:
        return "Page token rejected - run: python -m publisher auth facebook"
    return f"ok (Page: {tok['page_name']})"


# ---------------------------------------------------------------- publish

def publish(post: Post, info: MediaInfo | None) -> dict:
    tok = _token()
    if facebook_uses_reels(info):
        return _publish_reel(post, tok)
    return _publish_video(post, tok)


def _publish_reel(post: Post, tok: dict) -> dict:
    page_id, token = tok["page_id"], tok["page_token"]

    # 1. Start an upload session.
    start = json_of(with_retries(lambda: requests.post(
        f"{GRAPH}/{page_id}/video_reels",
        data={"upload_phase": "start", "access_token": token},
        timeout=60,
    ), "Facebook reel start"))
    video_id = start["video_id"]

    # 2. Upload the bytes to rupload.
    size = post.video.stat().st_size

    def upload():
        with post.video.open("rb") as f:
            return requests.post(
                f"{RUPLOAD}/{video_id}",
                headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)},
                data=f,
                timeout=900,
            )

    print("    uploading ...")
    with_retries(upload, "Facebook reel upload")

    # 3. Finish + publish with the caption.
    with_retries(lambda: requests.post(
        f"{GRAPH}/{page_id}/video_reels",
        data={
            "upload_phase": "finish",
            "video_id": video_id,
            "video_state": "PUBLISHED",
            "description": post.text_for("facebook"),
            "access_token": token,
        },
        timeout=60,
    ), "Facebook reel publish")

    _wait_published(video_id, token)
    return {"id": video_id, "url": f"https://www.facebook.com/reel/{video_id}"}


def _publish_video(post: Post, tok: dict) -> dict:
    page_id, token = tok["page_id"], tok["page_token"]
    print("    uploading as a normal Page video ...")

    def upload():
        with post.video.open("rb") as f:
            return requests.post(
                f"{GRAPH_VIDEO}/{page_id}/videos",
                data={
                    "description": post.text_for("facebook"),
                    "published": "true",
                    "access_token": token,
                },
                files={"source": (post.video.name, f, "video/mp4")},
                timeout=1800,
            )

    video_id = json_of(with_retries(upload, "Facebook video upload"))["id"]
    return {"id": video_id, "url": f"https://www.facebook.com/{page_id}/videos/{video_id}"}


def _wait_published(video_id: str, token: str, timeout_s: int = 600) -> None:
    deadline, delay = time.time() + timeout_s, 5
    while time.time() < deadline:
        resp = requests.get(f"{GRAPH}/{video_id}", params={"fields": "status", "access_token": token}, timeout=30)
        if resp.status_code < 400:
            st = resp.json().get("status", {})
            if st.get("video_status") == "ready" or st.get("publishing_phase", {}).get("status") == "complete":
                return
            if st.get("video_status") == "error" or st.get("processing_phase", {}).get("status") == "error":
                raise PublishError(f"Facebook could not process the reel: {st}")
        time.sleep(delay)
        delay = min(delay * 2, 30)
    print("    Facebook still processing - the reel will appear once processing finishes.")

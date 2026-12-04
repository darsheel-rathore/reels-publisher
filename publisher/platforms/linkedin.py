"""LinkedIn personal profile via the official Videos API + Posts API.

Product needed on your LinkedIn app: "Share on LinkedIn" (scope w_member_social)
+ "Sign In with LinkedIn using OpenID Connect" (scopes openid, profile).
Both are self-serve. Posting to a Company Page needs the separately-approved
Community Management API - not used here.

Access tokens last 60 days and self-serve apps get no refresh token, so you
re-run `python -m publisher auth linkedin` roughly every two months.
"""
from __future__ import annotations

import re
import secrets
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import requests

from ..config import LINKEDIN_API_VERSION, SECRETS_DIR, ConfigError, env, load_json, save_json
from ..http import PublishError, check, json_of, with_retries
from ..media import MediaInfo
from ..post import HASHTAG_RE, Post

TOKEN_FILE = SECRETS_DIR / "linkedin_token.json"
SCOPES = "openid profile w_member_social"
API = "https://api.linkedin.com/rest"

# Reserved characters in LinkedIn's "little text" commentary format.
_RESERVED = re.compile(r"([\\|{}@\[\]()<>#*_~])")


def to_little_text(text: str) -> str:
    """Escape reserved chars and turn #tags into real LinkedIn hashtags."""
    out, last = [], 0
    for m in HASHTAG_RE.finditer(text):
        out.append(_RESERVED.sub(r"\\\1", text[last:m.start()]))
        tag = _RESERVED.sub(r"\\\1", m.group(1))
        out.append("{hashtag|\\#|" + tag + "}")
        last = m.end()
    out.append(_RESERVED.sub(r"\\\1", text[last:]))
    return "".join(out)


# ---------------------------------------------------------------- auth

def _redirect_uri() -> str:
    return f"http://localhost:{env('LINKEDIN_REDIRECT_PORT', '8765')}/callback"


def authorize() -> None:
    client_id = env("LINKEDIN_CLIENT_ID", required=True)
    client_secret = env("LINKEDIN_CLIENT_SECRET", required=True)
    state = secrets.token_urlsafe(24)
    url = "https://www.linkedin.com/oauth/v2/authorization?" + urllib.parse.urlencode({
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": _redirect_uri(),
        "scope": SCOPES,
        "state": state,
    })

    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            result.update({k: v[0] for k, v in qs.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"LinkedIn authorization received. You can close this tab.")

        def log_message(self, *args):
            pass

    port = int(env("LINKEDIN_REDIRECT_PORT", "8765"))
    server = HTTPServer(("localhost", port), Handler)
    print("Opening LinkedIn in your browser to approve access ...")
    print(f"If it does not open, visit:\n{url}\n")
    webbrowser.open(url)
    while not result:
        server.handle_request()
    server.server_close()

    if result.get("state") != state:
        raise ConfigError("LinkedIn OAuth state mismatch - aborting (possible CSRF).")
    if "error" in result:
        raise ConfigError(f"LinkedIn refused: {result.get('error')}: {result.get('error_description')}")

    token = json_of(check(requests.post(
        "https://www.linkedin.com/oauth/v2/accessToken",
        data={
            "grant_type": "authorization_code",
            "code": result["code"],
            "redirect_uri": _redirect_uri(),
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=30,
    ), "LinkedIn token exchange"))

    me = json_of(check(requests.get(
        "https://api.linkedin.com/v2/userinfo",
        headers={"Authorization": f"Bearer {token['access_token']}"},
        timeout=30,
    ), "LinkedIn userinfo"))

    save_json(TOKEN_FILE, {
        "access_token": token["access_token"],
        "expires_at": int(time.time()) + int(token.get("expires_in", 0)),
        "person_urn": f"urn:li:person:{me['sub']}",
        "name": me.get("name"),
    })
    print(f"LinkedIn authorized as {me.get('name')}. Token valid ~{int(token.get('expires_in', 0)) // 86400} days.")


def _token() -> dict:
    tok = load_json(TOKEN_FILE)
    if not tok:
        raise ConfigError("LinkedIn not authorized yet. Run: python -m publisher auth linkedin")
    if tok["expires_at"] - time.time() < 3600:
        raise ConfigError("LinkedIn token expired (60-day limit). Run: python -m publisher auth linkedin")
    return tok


def status() -> str:
    try:
        tok = _token()
    except ConfigError as exc:
        return str(exc)
    days = (tok["expires_at"] - time.time()) / 86400
    warn = "  <-- re-auth soon" if days < 7 else ""
    return f"ok ({tok.get('name')}, token expires in {days:.0f} days){warn}"


def _headers(tok: dict) -> dict:
    return {
        "Authorization": f"Bearer {tok['access_token']}",
        "LinkedIn-Version": LINKEDIN_API_VERSION,
        "X-Restli-Protocol-Version": "2.0.0",
        "Content-Type": "application/json",
    }


# ---------------------------------------------------------------- publish

def publish(post: Post, info: MediaInfo | None) -> dict:
    tok = _token()
    headers = _headers(tok)
    owner = tok["person_urn"]
    size = post.video.stat().st_size

    # 1. Register the upload.
    init = json_of(with_retries(lambda: requests.post(
        f"{API}/videos?action=initializeUpload",
        headers=headers,
        json={"initializeUploadRequest": {
            "owner": owner,
            "fileSizeBytes": size,
            "uploadCaptions": False,
            "uploadThumbnail": False,
        }},
        timeout=60,
    ), "LinkedIn initializeUpload"))["value"]
    video_urn = init["video"]

    # 2. Upload each byte range it asks for, collecting ETags.
    etags = []
    parts = init["uploadInstructions"]
    with post.video.open("rb") as f:
        for i, part in enumerate(parts, 1):
            first, last = int(part["firstByte"]), int(part["lastByte"])
            f.seek(first)
            chunk = f.read(last - first + 1)
            resp = with_retries(lambda: requests.put(
                part["uploadUrl"], data=chunk,
                headers={"Content-Type": "application/octet-stream"}, timeout=300,
            ), f"LinkedIn upload part {i}/{len(parts)}")
            etags.append(resp.headers.get("ETag") or resp.headers.get("etag"))
            print(f"    uploading {int(i / len(parts) * 100)}%")

    # 3. Finalize.
    with_retries(lambda: requests.post(
        f"{API}/videos?action=finalizeUpload",
        headers=headers,
        json={"finalizeUploadRequest": {
            "video": video_urn,
            "uploadToken": init.get("uploadToken", ""),
            "uploadedPartIds": etags,
        }},
        timeout=60,
    ), "LinkedIn finalizeUpload")

    # 4. Wait for processing so the post does not go out with a broken video.
    _wait_available(video_urn, headers)

    # 5. Create the post.
    li = post.linkedin
    resp = with_retries(lambda: requests.post(
        f"{API}/posts",
        headers=headers,
        json={
            "author": owner,
            "commentary": to_little_text(post.text_for("linkedin")),
            "visibility": li.get("visibility", "PUBLIC"),
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "content": {"media": {"title": li.get("title") or post.youtube_title(), "id": video_urn}},
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        },
        timeout=60,
    ), "LinkedIn create post")
    post_urn = resp.headers.get("x-restli-id") or resp.headers.get("X-RestLi-Id", "")
    return {"id": post_urn, "video": video_urn, "url": f"https://www.linkedin.com/feed/update/{post_urn}/"}


def _wait_available(video_urn: str, headers: dict, timeout_s: int = 600) -> None:
    encoded = urllib.parse.quote(video_urn, safe="")
    deadline = time.time() + timeout_s
    delay = 5
    while time.time() < deadline:
        resp = requests.get(f"{API}/videos/{encoded}", headers=headers, timeout=30)
        if resp.status_code < 400:
            state = resp.json().get("status")
            if state == "AVAILABLE":
                return
            if state == "PROCESSING_FAILED":
                raise PublishError(f"LinkedIn could not process the video: {resp.json()}")
            print(f"    LinkedIn processing ({state}) ...")
        time.sleep(delay)
        delay = min(delay * 2, 30)
    raise PublishError("LinkedIn video still processing after 10 min - try `publish` again later")

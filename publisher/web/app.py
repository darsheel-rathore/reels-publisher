"""Local web UI for reels-publisher.

Security model (it can post to your accounts, so this matters):
- Binds to 127.0.0.1 only - never reachable from your network.
- Rejects any Host header other than localhost/127.0.0.1 (blocks DNS rebinding).
- Every state-changing request needs a random per-run token that only the
  page served by this process knows (blocks other websites from POSTing here).
- Tokens/secrets never go to the browser; the Facebook Page token stays server-side.
"""
from __future__ import annotations

import io
import json
import re
import secrets
import sys
import threading
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any, Callable

import yaml
from flask import Flask, Response, abort, jsonify, request, send_file

from .. import service, state
from ..config import ROOT, ConfigError, env, resolve_path
from ..http import PublishError
from ..post import PLATFORMS, VIDEO_EXTS, PostError, load_post

REELS_DIR = ROOT / "reels"
STATIC = Path(__file__).parent / "static"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
APP_TOKEN = secrets.token_urlsafe(32)
LOCAL_HOSTS = {"127.0.0.1", "localhost"}


# ------------------------------------------------------------ job runner

class _StdoutRouter(io.TextIOBase):
    """Sends print() output from a job thread into that job's log."""

    def __init__(self, base):
        self.base = base
        self.targets: dict[int, list[str]] = {}

    def write(self, s: str) -> int:
        target = self.targets.get(threading.get_ident())
        if target is not None:
            target.append(s)
        else:
            self.base.write(s)
        return len(s)

    def flush(self) -> None:
        self.base.flush()


_router: _StdoutRouter | None = None


def _install_router() -> _StdoutRouter:
    global _router
    if _router is None:
        _router = _StdoutRouter(sys.stdout)
        sys.stdout = _router
    return _router


class Job:
    def __init__(self, kind: str):
        self.id = uuid.uuid4().hex
        self.kind = kind
        self.log: list[str] = []
        self.status = "running"
        self.result: Any = None
        self.error: str | None = None

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "status": self.status,
                "log": "".join(self.log), "result": self.result, "error": self.error}


JOBS: dict[str, Job] = {}
_busy: set[str] = set()
_busy_lock = threading.Lock()


def _start_job(kind: str, key: str, fn: Callable[[Callable[[str], None]], Any]) -> Job:
    with _busy_lock:
        if key in _busy:
            abort(Response(json.dumps({"error": "Already running - wait for it to finish."}),
                           409, mimetype="application/json"))
        _busy.add(key)
    job = Job(kind)
    JOBS[job.id] = job
    router = _install_router()

    def runner():
        router.targets[threading.get_ident()] = job.log
        try:
            job.result = fn(lambda line: job.log.append(line + "\n"))
            job.status = "done"
        except Exception as exc:  # report every failure to the UI
            job.error = str(exc)
            job.status = "failed"
        finally:
            router.targets.pop(threading.get_ident(), None)
            with _busy_lock:
                _busy.discard(key)

    threading.Thread(target=runner, daemon=True).start()
    return job


# ------------------------------------------------------------ helpers

def _err(message: str, status: int = 400):
    return jsonify({"error": message}), status


def _reel_dir(name: str) -> Path:
    if not NAME_RE.match(name):
        abort(404)
    folder = (REELS_DIR / name).resolve()
    if folder.parent != REELS_DIR.resolve() or not folder.is_dir():
        abort(404)
    return folder


def _videos(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in VIDEO_EXTS)


def _slug(text: str) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())[:6]
    return "-".join(words) or "reel"


def _tags(value: Any) -> list[str]:
    if isinstance(value, list):
        raw = value
    else:
        raw = re.split(r"[\s,]+", str(value or ""))
    return [t.strip().lstrip("#") for t in raw if str(t).strip().lstrip("#")]


def _yaml_from_form(meta: dict) -> dict:
    """Whitelist the form fields into post.yaml shape."""
    def s(key: str, src: dict) -> str:
        return str(src.get(key) or "").strip()

    def tri(v: Any) -> bool | None:
        return v if isinstance(v, bool) else None

    yt_in, li_in, fb_in = (meta.get(k) or {} for k in ("youtube", "linkedin", "facebook"))
    yt = {
        "title": s("title", yt_in),
        "privacy": s("privacy", yt_in) or "public",
        "category_id": s("category_id", yt_in) or "22",
        "description": s("description", yt_in),
    }
    li = {"visibility": s("visibility", li_in) or "PUBLIC", "commentary": s("commentary", li_in)}
    fb = {"description": s("description", fb_in)}

    out = {
        "caption": str(meta.get("caption") or "").strip(),
        "hashtags": _tags(meta.get("hashtags")),
        "platforms": [p for p in meta.get("platforms") or [] if p in PLATFORMS],
        "rights_confirmed": meta.get("rights_confirmed") is True,
        "ai_generated": tri(meta.get("ai_generated")),
        "made_for_kids": tri(meta.get("made_for_kids")),
        "youtube": {k: v for k, v in yt.items() if v},
        "linkedin": {k: v for k, v in li.items() if v},
        "facebook": {k: v for k, v in fb.items() if v},
    }
    return {k: v for k, v in out.items() if v != {}}


def _write_yaml(folder: Path, data: dict) -> None:
    text = "# Edited in the reels-publisher web UI\n" + yaml.safe_dump(
        data, allow_unicode=True, sort_keys=False, width=1000)
    (folder / "post.yaml").write_text(text, encoding="utf-8")


def _save_video(folder: Path) -> str | None:
    f = request.files.get("video")
    if not f or not f.filename:
        return None
    ext = Path(f.filename).suffix.lower()
    if ext not in VIDEO_EXTS:
        abort(Response(json.dumps({"error": f"Video must be one of {sorted(VIDEO_EXTS)}"}),
                       400, mimetype="application/json"))
    for old in _videos(folder):
        old.unlink()
    target = folder / f"video{ext}"
    f.save(target)
    return target.name


# ------------------------------------------------------------ app

def create_app() -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 ** 3  # LinkedIn max is 5 GB
    _install_router()
    fb_pending: dict[str, dict] = {}  # Facebook pages awaiting a choice (server-side only)

    @app.before_request
    def guard():
        host = (request.host or "").rsplit(":", 1)[0].strip("[]")
        if host not in LOCAL_HOSTS:
            abort(403)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("Origin")
            if origin and re.sub(r"^https?://|:\d+$", "", origin) not in LOCAL_HOSTS:
                abort(403)
            if not secrets.compare_digest(request.headers.get("X-App-Token", ""), APP_TOKEN):
                abort(403)

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    @app.get("/")
    def index():
        html = (STATIC / "index.html").read_text(encoding="utf-8").replace("__APP_TOKEN__", APP_TOKEN)
        return Response(html, mimetype="text/html", headers={"Cache-Control": "no-store"})

    # ---- reels

    @app.get("/api/reels")
    def list_reels():
        items = []
        if REELS_DIR.exists():
            for d in sorted(REELS_DIR.iterdir(), key=lambda p: p.name, reverse=True):
                if not d.is_dir() or not NAME_RE.match(d.name):
                    continue
                try:
                    meta = yaml.safe_load((d / "post.yaml").read_text(encoding="utf-8")) or {}
                except Exception:
                    meta = {}
                caption = str(meta.get("caption") or "").strip()
                items.append({
                    "name": d.name,
                    "caption": caption.splitlines()[0] if caption else "",
                    "platforms": meta.get("platforms") or list(PLATFORMS),
                    "published": {p: v.get("url") for p, v in state.load(d).items()},
                    "has_video": bool(_videos(d)),
                })
        return jsonify(items)

    @app.get("/api/reels/<name>")
    def get_reel(name):
        folder = _reel_dir(name)
        meta_path = folder / "post.yaml"
        meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        vids = _videos(folder)
        return jsonify({"name": name, "meta": meta or {}, "video": vids[0].name if vids else None,
                        "published": state.load(folder)})

    @app.post("/api/reels")
    def create_reel():
        meta = json.loads(request.form.get("meta") or "{}")
        name = str(request.form.get("name") or "").strip().lower()
        if not name:
            name = f"{date.today().isoformat()}-{_slug(str(meta.get('caption') or ''))}"
        if not NAME_RE.match(name):
            return _err("Folder name: lowercase letters, numbers, - and _ only")
        folder = REELS_DIR / name
        if folder.exists():
            return _err(f"A reel named '{name}' already exists", 409)
        data = _yaml_from_form(meta)
        if not data.get("platforms"):
            return _err("Pick at least one platform")
        folder.mkdir(parents=True)
        _save_video(folder)
        _write_yaml(folder, data)
        return jsonify({"name": name}), 201

    @app.put("/api/reels/<name>")
    def update_reel(name):
        folder = _reel_dir(name)
        if f"publish:{name}" in _busy:
            return _err("This reel is being published right now", 409)
        meta = json.loads(request.form.get("meta") or "{}")
        data = _yaml_from_form(meta)
        if not data.get("platforms"):
            return _err("Pick at least one platform")
        _save_video(folder)
        _write_yaml(folder, data)
        return jsonify({"name": name})

    @app.get("/api/reels/<name>/check")
    def check_reel(name):
        folder = _reel_dir(name)
        try:
            post = load_post(folder)
        except PostError as exc:
            return jsonify({"ok": False, "problems": exc.problems, "platforms": []})
        return jsonify(service.inspect(post, post.platforms))

    @app.post("/api/reels/<name>/publish")
    def publish_reel(name):
        folder = _reel_dir(name)
        try:
            post = load_post(folder)
        except PostError as exc:
            return _err("post.yaml problems: " + "; ".join(exc.problems))
        body = request.get_json(silent=True) or {}
        targets = [p for p in body.get("platforms") or post.platforms if p in post.platforms]
        if not targets:
            return _err("Nothing to publish")
        job = _start_job("publish", f"publish:{name}", lambda log: service.publish(post, targets, False, log))
        return jsonify({"job": job.id}), 202

    @app.get("/media/<name>")
    def media(name):
        vids = _videos(_reel_dir(name))
        if not vids:
            abort(404)
        return send_file(vids[0], conditional=True)

    # ---- jobs

    @app.get("/api/jobs/<job_id>")
    def get_job(job_id):
        job = JOBS.get(job_id)
        if job is None:
            abort(404)
        return jsonify(job.to_dict())

    # ---- accounts

    def _configured(platform: str) -> str | None:
        """Return what is missing from .env for this platform, or None."""
        if platform == "youtube":
            p = resolve_path(env("YOUTUBE_CLIENT_SECRETS", ".secrets/youtube_client_secret.json"))
            return None if p.exists() else "Put your OAuth client JSON at .secrets/youtube_client_secret.json"
        if platform == "linkedin":
            return None if env("LINKEDIN_CLIENT_ID") and env("LINKEDIN_CLIENT_SECRET") else \
                "Add LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET to .env"
        return None if env("META_APP_ID") and env("META_APP_SECRET") else \
            "Add META_APP_ID and META_APP_SECRET to .env"

    @app.get("/api/accounts")
    def accounts():
        from ..platforms import REGISTRY

        def one(item):
            name, mod = item
            try:
                st = mod.status()
            except Exception as exc:
                st = f"Error: {exc}"
            return {"platform": name, "connected": st.startswith("ok"), "status": st,
                    "missing": _configured(name)}

        with ThreadPoolExecutor(3) as pool:
            return jsonify(list(pool.map(one, REGISTRY.items())))

    @app.post("/api/auth/<platform>")
    def auth(platform):
        from ..platforms import REGISTRY

        if platform not in ("youtube", "linkedin"):
            abort(404)
        missing = _configured(platform)
        if missing:
            return _err(missing)
        job = _start_job("auth", f"auth:{platform}", lambda log: REGISTRY[platform].authorize())
        return jsonify({"job": job.id}), 202

    @app.post("/api/auth/facebook/token")
    def fb_token():
        from ..platforms import facebook

        missing = _configured("facebook")
        if missing:
            return _err(missing)
        token = str((request.get_json(silent=True) or {}).get("token") or "")
        try:
            pages = facebook.list_pages(token)
        except (ConfigError, PublishError) as exc:
            return _err(str(exc))
        fb_pending.clear()
        fb_pending.update({p["id"]: p for p in pages})
        return jsonify([{"id": p["id"], "name": p["name"], "can_post": "CREATE_CONTENT" in p.get("tasks", [])}
                        for p in pages])

    @app.post("/api/auth/facebook/page")
    def fb_page():
        from ..platforms import facebook

        page = fb_pending.get(str((request.get_json(silent=True) or {}).get("id") or ""))
        if page is None:
            return _err("Find your Pages again first")
        try:
            facebook.save_page(page)
        except ConfigError as exc:
            return _err(str(exc))
        fb_pending.clear()
        return jsonify({"page": page["name"]})

    return app


def run(port: int = 8000, open_browser: bool = True) -> None:
    app = create_app()
    url = f"http://127.0.0.1:{port}/"
    print(f"reels-publisher UI running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False)

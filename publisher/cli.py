"""Command line:

    python -m publisher web                      # local web UI on http://127.0.0.1:8000
    python -m publisher auth youtube|linkedin|facebook
    python -m publisher status
    python -m publisher check   reels/<folder>
    python -m publisher publish reels/<folder> [--only youtube,linkedin] [--force] [--yes]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import media, service, state
from .config import ConfigError
from .http import PublishError
from .post import PLATFORMS, Post, PostError, load_post


def _platforms_module():
    # Imported lazily so `check` works before API libraries are installed.
    from .platforms import REGISTRY
    return REGISTRY


def _targets(post: Post, only: str | None) -> list[str]:
    if not only:
        return post.platforms
    chosen = [p.strip().lower() for p in only.split(",") if p.strip()]
    bad = [p for p in chosen if p not in PLATFORMS]
    if bad:
        raise SystemExit(f"Unknown platform(s): {bad}")
    return chosen


def _preview(post: Post, targets: list[str]) -> bool:
    """Print what will be posted. Returns False if any platform has blocking errors."""
    report = service.inspect(post, targets)
    info = report["info"]
    print(f"\nReel: {post.name}  ({post.video.name})")
    if info:
        print(f"  {info['width']}x{info['height']}, {info['duration']:.1f}s, {info['size'] / media.MB:.1f} MB, "
              f"{info['vcodec']}/{info['acodec']}")
    print(f"  AI-generated: {post.ai_generated}   Made for kids: {post.made_for_kids}   "
          f"Rights confirmed: {post.rights_confirmed}")
    for p in report["platforms"]:
        mark = "ALREADY POSTED" if p["published"] else ("BLOCKED" if p["errors"] else "ready")
        print(f"\n--- {p['platform']} [{mark}]")
        if "title" in p:
            print(f"  title: {p['title']}")
            print(f"  privacy: {p['privacy']}")
        print("  caption: " + p["caption"].replace("\n", "\n           "))
        for w in p["warnings"]:
            print(f"  ! {w}")
        for e in p["errors"]:
            print(f"  X {e}")
        if p["published"]:
            print(f"  -> {p['published'].get('url')} ({p['published'].get('published_at')})")
    print()
    return report["ok"]


def cmd_check(args) -> int:
    post = load_post(args.folder)
    ok = _preview(post, _targets(post, args.only))
    print("Looks good. Run `publish` to post." if ok else "Fix the X items above before publishing.")
    return 0 if ok else 1


def cmd_publish(args) -> int:
    post = load_post(args.folder)
    targets = _targets(post, args.only)
    if not _preview(post, targets):
        print("Not publishing: fix the X items above.")
        return 1

    done = state.load(post.folder)
    todo = [p for p in targets if args.force or p not in done]
    if not todo:
        print("Already published everywhere requested. Use --force to post again (not recommended: duplicates look like spam).")
        return 0

    if not args.yes:
        answer = input(f"Publish to {', '.join(todo)} now? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Cancelled.")
            return 1

    results = service.publish(post, todo, force=args.force)
    failed = [p for p, r in results.items() if r["status"] == "failed"]
    if failed:
        print(f"\nFailed: {', '.join(failed)}. Successful platforms are saved; re-run `publish` to retry only the failed ones.")
        return 1
    print("\nAll done.")
    return 0


def cmd_auth(args) -> int:
    _platforms_module()[args.platform].authorize()
    return 0


def cmd_status(args) -> int:
    for name, mod in _platforms_module().items():
        print(f"{name:9} {mod.status()}")
    return 0


def cmd_web(args) -> int:
    from .web.app import run
    run(port=args.port, open_browser=not args.no_browser)
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Hindi captions on Windows consoles
    ap = argparse.ArgumentParser(prog="python -m publisher", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    w = sub.add_parser("web", help="open the local web UI")
    w.add_argument("--port", type=int, default=8000)
    w.add_argument("--no-browser", action="store_true")
    w.set_defaults(func=cmd_web)

    a = sub.add_parser("auth", help="connect an account (one-time per platform)")
    a.add_argument("platform", choices=PLATFORMS)
    a.set_defaults(func=cmd_auth)

    s = sub.add_parser("status", help="show which accounts are connected")
    s.set_defaults(func=cmd_status)

    for name, func, help_ in (("check", cmd_check, "validate a reel without posting"),
                              ("publish", cmd_publish, "post a reel")):
        c = sub.add_parser(name, help=help_)
        c.add_argument("folder", type=Path)
        c.add_argument("--only", help="comma list, e.g. youtube,linkedin")
        if name == "publish":
            c.add_argument("--force", action="store_true", help="re-post even if already published")
            c.add_argument("--yes", "-y", action="store_true", help="skip the confirmation prompt")
        c.set_defaults(func=func)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except PostError as exc:
        print(f"post.yaml problems:\n{exc}")
        return 2
    except (ConfigError, PublishError) as exc:
        print(f"Error: {exc}")
        return 2

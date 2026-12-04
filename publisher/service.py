"""Shared logic used by both the CLI and the local web UI."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Callable

from . import media, state
from .config import ConfigError
from .http import PublishError
from .post import Post


def inspect(post: Post, targets: list[str]) -> dict[str, Any]:
    """Everything a human needs to see before publishing. Posts nothing."""
    probe_error = None
    try:
        info = media.probe(post.video)
    except Exception as exc:  # unreadable / corrupt video
        info, probe_error = None, f"Could not read the video: {exc}"

    done = state.load(post.folder)
    platforms = []
    for p in targets:
        errors, warnings = media.check(p, info)
        if probe_error:
            errors = [probe_error]
            warnings = []
        entry = {
            "platform": p,
            "caption": post.text_for(p),
            "errors": errors,
            "warnings": warnings,
            "published": done.get(p),
        }
        if p == "youtube":
            entry["title"] = post.youtube_title()
            entry["privacy"] = post.youtube.get("privacy", "public")
        if p == "facebook":
            entry["format"] = "Reel" if media.facebook_uses_reels(info) else "Page video"
        if p == "youtube" and info:
            entry["format"] = "Short" if info.is_vertical_or_square and info.duration <= media.YT_SHORT_MAX_S else "Video"
        platforms.append(entry)

    return {
        "reel": post.name,
        "video": post.video.name,
        "info": asdict(info) if info else None,
        "ai_generated": post.ai_generated,
        "made_for_kids": post.made_for_kids,
        "rights_confirmed": post.rights_confirmed,
        "platforms": platforms,
        "ok": all(not e["errors"] for e in platforms),
    }


def publish(
    post: Post,
    targets: list[str],
    force: bool = False,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Publish to each target not yet published. Returns per-platform results."""
    from .platforms import REGISTRY  # lazy: needs API libraries

    report = inspect(post, targets)
    if not report["ok"]:
        raise PublishError("Blocked: fix the errors shown in the preview first.")

    try:
        info = media.probe(post.video)
    except Exception:
        info = None
    done = state.load(post.folder)
    results: dict[str, Any] = {}
    for p in targets:
        if p in done and not force:
            results[p] = {"status": "skipped", **done[p]}
            log(f"{p}: already published, skipping")
            continue
        log(f"==> {p}")
        try:
            result = REGISTRY[p].publish(post, info)
        except (PublishError, ConfigError) as exc:
            results[p] = {"status": "failed", "error": str(exc)}
            log(f"  FAILED: {exc}")
            continue
        except Exception as exc:  # never lose the other platforms' results
            results[p] = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
            log(f"  FAILED: {type(exc).__name__}: {exc}")
            continue
        state.record(post.folder, p, result)
        results[p] = {"status": "done", **result}
        log(f"  done: {result.get('url')}")
        if result.get("note"):
            log(f"  NOTE: {result['note']}")
    return results

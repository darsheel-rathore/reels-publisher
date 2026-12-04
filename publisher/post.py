"""A reel folder = one video file + post.yaml. This module loads and validates it."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

VIDEO_EXTS = {".mp4", ".mov", ".m4v"}
PLATFORMS = ("youtube", "linkedin", "facebook")
DEFAULT_AI_LABEL = "AI-generated / digitally altered content."

# YouTube rejects < and > in titles and descriptions.
_YT_FORBIDDEN = re.compile(r"[<>]")
HASHTAG_RE = re.compile(r"#([^\s#.,!?;:()\[\]{}<>\"'|@*~\\]+)")


class PostError(ValueError):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("\n".join(f"  - {p}" for p in problems))


@dataclass
class Post:
    folder: Path
    video: Path
    caption: str
    hashtags: list[str]
    platforms: list[str]
    rights_confirmed: bool
    ai_generated: bool
    ai_label: str
    made_for_kids: bool
    youtube: dict[str, Any] = field(default_factory=dict)
    linkedin: dict[str, Any] = field(default_factory=dict)
    facebook: dict[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.folder.name

    def text_for(self, platform: str) -> str:
        """Caption for one platform: override (if any) + missing hashtags + AI label."""
        overrides = {
            "youtube": self.youtube.get("description"),
            "linkedin": self.linkedin.get("commentary"),
            "facebook": self.facebook.get("description"),
        }
        body = (overrides.get(platform) or self.caption).strip()

        present = {m.lower() for m in HASHTAG_RE.findall(body)}
        missing = [h for h in self.hashtags if h.lower() not in present]
        if missing:
            body += "\n\n" + " ".join(f"#{h}" for h in missing)

        if self.ai_generated and self.ai_label:
            # Visible label for viewers (India IT Rules 2026 / platform AI-disclosure
            # policies). YouTube additionally gets the API flag containsSyntheticMedia.
            body = f"{self.ai_label}\n\n{body}"
        return body

    def youtube_title(self) -> str:
        title = self.youtube.get("title")
        if not title:
            first_line = self.caption.strip().splitlines()[0] if self.caption.strip() else self.name
            title = first_line
        title = _YT_FORBIDDEN.sub("", title).strip()
        return title[:100]


def _find_video(folder: Path) -> Path | None:
    videos = sorted(p for p in folder.iterdir() if p.suffix.lower() in VIDEO_EXTS)
    return videos[0] if videos else None


def _clean_tag(tag: Any) -> str:
    return str(tag).strip().lstrip("#").strip()


def load_post(folder: str | Path) -> Post:
    folder = Path(folder)
    problems: list[str] = []

    if not folder.is_dir():
        raise PostError([f"{folder} is not a folder"])
    meta_path = folder / "post.yaml"
    if not meta_path.exists():
        raise PostError([f"{meta_path} not found (copy reels/_example/post.yaml)"])

    data = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise PostError(["post.yaml must be a mapping of keys to values"])

    video = _find_video(folder)
    if video is None:
        problems.append(f"no video file ({', '.join(sorted(VIDEO_EXTS))}) in {folder}")

    caption = str(data.get("caption") or "").strip()
    if not caption:
        problems.append("caption is empty")

    hashtags = [t for t in (_clean_tag(h) for h in data.get("hashtags") or []) if t]

    platforms = [str(p).lower() for p in data.get("platforms") or PLATFORMS]
    unknown = [p for p in platforms if p not in PLATFORMS]
    if unknown:
        problems.append(f"unknown platforms {unknown}; allowed: {list(PLATFORMS)}")

    # Hard compliance gates: you must answer these yourself, every reel.
    rights = data.get("rights_confirmed")
    if rights is not True:
        problems.append(
            "rights_confirmed must be true: you confirm you own or have licensed ALL footage and "
            "music for every target platform (Instagram's in-app music library is licensed for "
            "Instagram only; see docs/COMPLIANCE.md)"
        )
    for key in ("ai_generated", "made_for_kids"):
        if not isinstance(data.get(key), bool):
            problems.append(f"{key} must be set explicitly to true or false")

    yt = data.get("youtube") or {}
    li = data.get("linkedin") or {}
    fb = data.get("facebook") or {}

    post = Post(
        folder=folder,
        video=video or folder / "missing.mp4",
        caption=caption,
        hashtags=hashtags,
        platforms=[p for p in platforms if p in PLATFORMS],
        rights_confirmed=rights is True,
        ai_generated=bool(data.get("ai_generated")),
        ai_label=str(data.get("ai_label") or DEFAULT_AI_LABEL),
        made_for_kids=bool(data.get("made_for_kids")),
        youtube=yt,
        linkedin=li,
        facebook=fb,
    )

    if caption and "youtube" in post.platforms:
        if yt.get("privacy", "public") not in ("public", "unlisted", "private"):
            problems.append("youtube.privacy must be public, unlisted or private")
        if len(post.youtube_title()) == 0:
            problems.append("youtube.title is empty")
        desc = post.text_for("youtube")
        if _YT_FORBIDDEN.search(desc):
            problems.append("YouTube description may not contain < or >")
        if len(desc.encode("utf-8")) > 5000:
            problems.append("YouTube description is over 5000 bytes")
        tags = yt.get("tags") or hashtags
        if sum(len(str(t)) + 1 for t in tags) > 500:
            problems.append("YouTube tags exceed 500 characters in total")

    if caption and "linkedin" in post.platforms:
        if len(post.text_for("linkedin")) > 3000:
            problems.append("LinkedIn commentary is over 3000 characters")
        if li.get("visibility", "PUBLIC") not in ("PUBLIC", "CONNECTIONS"):
            problems.append("linkedin.visibility must be PUBLIC or CONNECTIONS")

    if problems:
        raise PostError(problems)
    return post

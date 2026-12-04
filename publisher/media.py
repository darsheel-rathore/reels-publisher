"""Read video facts with ffprobe and check them against each platform's API limits.

Limits below come from the platforms' API docs (Dec 2026). Errors block a post;
warnings are printed but allowed.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class MediaInfo:
    duration: float
    width: int
    height: int
    size: int
    fps: float | None = None
    vcodec: str | None = None
    acodec: str | None = None

    @property
    def is_vertical_or_square(self) -> bool:
        return self.height >= self.width


def probe(path: Path) -> MediaInfo | None:
    """Return MediaInfo, or None if ffprobe is not installed."""
    if shutil.which("ffprobe") is None:
        return None
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise ValueError((proc.stderr or "ffprobe failed").strip().splitlines()[-1])
    data = json.loads(proc.stdout)
    v = next((s for s in data["streams"] if s.get("codec_type") == "video"), None)
    a = next((s for s in data["streams"] if s.get("codec_type") == "audio"), None)
    if v is None:
        raise ValueError(f"{path} has no video stream")

    w, h = int(v["width"]), int(v["height"])
    # Phone footage often stores landscape pixels + a 90° rotation flag.
    rotation = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rotation = int(float(sd["rotation"]))
    rotation = rotation or int(v.get("tags", {}).get("rotate", 0) or 0)
    if abs(rotation) % 180 == 90:
        w, h = h, w

    fps = None
    if v.get("avg_frame_rate") and v["avg_frame_rate"] != "0/0":
        num, den = v["avg_frame_rate"].split("/")
        fps = float(num) / float(den) if float(den) else None

    return MediaInfo(
        duration=float(data["format"].get("duration") or v.get("duration") or 0),
        width=w, height=h,
        size=path.stat().st_size,
        fps=fps,
        vcodec=v.get("codec_name"),
        acodec=a.get("codec_name") if a else None,
    )


MB = 1024 * 1024
GB = 1024 * MB

# Facebook Reels Publishing API: 3-90 s, 9:16, >= 540x960, 24-60 fps.
FB_REEL_MIN_S, FB_REEL_MAX_S = 3, 90
# Non-resumable Page video upload cap.
FB_VIDEO_MAX_BYTES = 1 * GB
# LinkedIn organic member video: 3 s - 15 min, 75 KB - 5 GB (help centre, Videos API).
LI_MIN_S, LI_MAX_S = 3, 15 * 60
LI_MIN_BYTES, LI_MAX_BYTES = 75 * 1024, 5 * GB
# YouTube: vertical/square and <= 3 min is classified as a Short.
YT_SHORT_MAX_S = 180


def facebook_uses_reels(info: MediaInfo | None) -> bool:
    if info is None:
        return True
    return FB_REEL_MIN_S <= info.duration <= FB_REEL_MAX_S and info.is_vertical_or_square


def check(platform: str, info: MediaInfo | None) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if info is None:
        warnings.append("ffprobe not found - video length/size not checked (install FFmpeg)")
        return errors, warnings

    if platform == "youtube":
        if not info.is_vertical_or_square or info.duration > YT_SHORT_MAX_S:
            warnings.append(
                f"YouTube will treat this as a normal video, not a Short "
                f"({info.width}x{info.height}, {info.duration:.0f}s; Shorts need vertical/square and <= 3 min)"
            )
        if info.duration > 60:
            warnings.append(
                "Shorts over 1 minute with ANY active copyright claim are blocked worldwide - "
                "make sure the audio is yours or licensed for YouTube"
            )

    elif platform == "linkedin":
        if info.duration < LI_MIN_S or info.duration > LI_MAX_S:
            errors.append(f"LinkedIn needs 3 s - 15 min, video is {info.duration:.1f}s")
        if info.size < LI_MIN_BYTES or info.size > LI_MAX_BYTES:
            errors.append(f"LinkedIn needs 75 KB - 5 GB, file is {info.size / MB:.1f} MB")
        if info.vcodec not in ("h264", "hevc"):
            warnings.append(f"LinkedIn prefers H.264 MP4; video codec is {info.vcodec}")

    elif platform == "facebook":
        if facebook_uses_reels(info):
            if info.width < 540 or info.height < 960:
                errors.append(f"Facebook Reels need at least 540x960, video is {info.width}x{info.height}")
            if info.fps and not (23.5 <= info.fps <= 60.5):
                warnings.append(f"Facebook Reels expect 24-60 fps, video is {info.fps:.1f} fps")
            ratio = info.width / info.height
            if abs(ratio - 9 / 16) > 0.02:
                warnings.append(f"Facebook Reels expect 9:16, video is {info.width}x{info.height}")
        else:
            warnings.append(
                f"Not Reels-eligible ({info.duration:.0f}s; Reels API allows {FB_REEL_MIN_S}-{FB_REEL_MAX_S}s vertical) "
                "- will be posted as a normal Page video instead"
            )
            if info.size > FB_VIDEO_MAX_BYTES:
                errors.append(f"Facebook simple upload is limited to 1 GB, file is {info.size / MB:.0f} MB")

    return errors, warnings

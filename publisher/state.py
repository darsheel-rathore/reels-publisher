"""Remembers what was already published, so re-running never double-posts.

Duplicate / repetitive posting is treated as spam by Meta, LinkedIn and YouTube.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import load_json, save_json

STATE_FILE = ".published.json"


def load(folder: Path) -> dict[str, Any]:
    return load_json(folder / STATE_FILE) or {}


def record(folder: Path, platform: str, result: dict[str, Any]) -> None:
    state = load(folder)
    state[platform] = {**result, "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    save_json(folder / STATE_FILE, state)

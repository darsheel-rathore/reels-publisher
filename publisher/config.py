"""Settings, secrets location and small JSON helpers.

Everything secret lives in `.env` (app ids / client secrets) and `.secrets/`
(OAuth tokens). Both are git-ignored. Nothing is ever hard-coded.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dotenv is in requirements.txt
    load_dotenv = None

ROOT = Path(__file__).resolve().parent.parent
SECRETS_DIR = ROOT / ".secrets"

if load_dotenv is not None:
    load_dotenv(ROOT / ".env")


class ConfigError(RuntimeError):
    """A required setting or token is missing."""


def env(name: str, default: str | None = None, required: bool = False) -> str | None:
    value = os.getenv(name, default)
    if required and not value:
        raise ConfigError(f"Missing {name} in .env (copy .env.example to .env and fill it in).")
    return value


# API versions are pinned so a platform change never surprises you mid-post.
# Bump them deliberately after reading the platform changelog.
LINKEDIN_API_VERSION = env("LINKEDIN_API_VERSION", "202609")  # YYYYMM, each supported >= 1 year
META_GRAPH_VERSION = env("META_GRAPH_VERSION", "v26.0")


def resolve_path(value: str) -> Path:
    """Paths in .env may be absolute or relative to the repo root."""
    p = Path(value)
    return p if p.is_absolute() else ROOT / p


def load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    try:
        os.chmod(path, 0o600)  # best effort; no-op on Windows
    except OSError:
        pass

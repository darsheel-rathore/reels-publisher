"""Shared HTTP helpers: error messages without leaking tokens, polite retries."""
from __future__ import annotations

import re
import time
from typing import Any, Callable

import requests

_TOKEN_RE = re.compile(r"(access_token=|Bearer |OAuth )[^&\s\"']+")
RETRY_STATUSES = {429, 500, 502, 503, 504}


class PublishError(RuntimeError):
    pass


def redact(text: str) -> str:
    return _TOKEN_RE.sub(r"\1***", text)


def check(resp: requests.Response, what: str) -> requests.Response:
    if resp.status_code >= 400:
        raise PublishError(f"{what} failed: HTTP {resp.status_code}: {redact(resp.text[:1500])}")
    return resp


def with_retries(call: Callable[[], requests.Response], what: str, attempts: int = 4) -> requests.Response:
    """Retry only on rate-limit / server errors, with exponential backoff.

    Respects Retry-After so we never hammer an API (all three platforms' terms
    forbid circumventing rate limits).
    """
    delay = 5.0
    for i in range(attempts):
        try:
            resp = call()
        except requests.ConnectionError as exc:
            if i == attempts - 1:
                raise PublishError(f"{what} failed: {redact(str(exc))}") from exc
        else:
            if resp.status_code not in RETRY_STATUSES or i == attempts - 1:
                return check(resp, what)
            retry_after = resp.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                delay = max(delay, float(retry_after))
        print(f"    {what}: temporary error, retrying in {delay:.0f}s ...")
        time.sleep(delay)
        delay *= 2
    raise PublishError(f"{what} failed after {attempts} attempts")


def json_of(resp: requests.Response) -> Any:
    try:
        return resp.json()
    except ValueError as exc:
        raise PublishError(f"Unexpected non-JSON response: {redact(resp.text[:500])}") from exc

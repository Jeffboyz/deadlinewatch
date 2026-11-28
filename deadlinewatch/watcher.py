"""Watcher — fetches allowlisted pages, read-only, with retries.

Only HTTP GET, only to hosts in ``sources.json``. Redirects to a host
outside the allowlist are refused and logged. Raw snapshots are stored
under ``snapshots/`` so a run can be replayed and audited offline.
In mock mode the watcher reads a recorded fixture file instead of the
network, so judges can run the agent with no key and no internet.

Header profiles: the first attempt uses the configured (identifying)
User-Agent. Some public listing sites refuse non-browser clients with
HTTP 403/405 even though the page is public; when that happens the
fetch is retried once with a browser-compatible header profile so the
standard public HTML is served. This is still a read-only GET to an
allowlisted host — the profile used is recorded on the result and in
the trace, never hidden. Sites behind a JavaScript bot challenge
(e.g. Cloudflare's "Just a moment..." interstitial) cannot be read by
any plain HTTP client; that refusal is classified and reported as-is
instead of being worked around.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import time
import urllib.error
import urllib.request
import zlib
from urllib.parse import urlparse

from .guardrails import host_allowed

# Statuses that usually mean "your client profile was refused", not
# "this page does not exist" — worth one browser-profile retry.
_REFUSAL_STATUSES = {401, 403, 405, 406, 429}

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip",
}


class AllowlistRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse any redirect that would leave the allowlist."""

    def __init__(self, allowed_hosts: set[str]):
        super().__init__()
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not host_allowed(newurl, self.allowed_hosts):
            raise urllib.error.URLError(
                f"redirect refused: {newurl} is not on the allowlist"
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def snapshot_name(url: str) -> str:
    host = urlparse(url).hostname or "unknown"
    digest = hashlib.sha256(url.encode()).hexdigest()[:10]
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    safe_host = "".join(c if c.isalnum() or c in ".-" else "_" for c in host)
    return f"{stamp}_{safe_host}_{digest}.html"


class FetchResult:
    def __init__(self, url: str, status: int, text: str, snapshot: str | None,
                 via: str = "configured headers"):
        self.url = url
        self.status = status
        self.text = text
        self.snapshot = snapshot
        self.via = via


def _decode_body(raw: bytes, headers) -> tuple[bytes, str]:
    """Undo content-encoding, then report (body_bytes, charset)."""
    encoding = (headers.get("Content-Encoding") or "").lower()
    if encoding == "gzip":
        raw = gzip.decompress(raw)
    elif encoding == "deflate":
        raw = zlib.decompress(raw)
    charset = headers.get_content_charset() or "utf-8"
    return raw, charset


def _classify_http_error(exc: urllib.error.HTTPError) -> str:
    """Turn an HTTPError into a precise, human-readable refusal reason."""
    base = f"HTTP {exc.code} {exc.reason}"
    try:
        raw = exc.read(65536)
        if (exc.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gzip.decompress(raw)
        body = raw.decode("utf-8", errors="replace").lower()
    except Exception:  # noqa: BLE001 — classification is best-effort
        body = ""
    if "just a moment" in body or "challenges.cloudflare.com" in body \
            or "cloudflare" in body:
        return (
            base + " — bot-challenge interstitial (Cloudflare): the site "
            "requires a JavaScript challenge that a read-only HTTP client "
            "cannot pass"
        )
    if "captcha" in body:
        return base + " — the site demands a CAPTCHA from this client"
    return base


def _open_with_profile(opener, url: str, headers: dict, timeout: int):
    request = urllib.request.Request(url, headers=headers)
    with opener.open(request, timeout=timeout) as resp:
        raw = resp.read()
        raw, charset = _decode_body(raw, resp.headers)
        return resp.status, raw, charset


def fetch(
    url: str,
    allowed_hosts: set[str],
    timeout: int,
    retries: int,
    backoff: float,
    user_agent: str,
    snapshot_dir: str,
    fixture_path: str | None = None,
) -> FetchResult:
    """Fetch one URL (or read its fixture in mock mode).

    Raises ``urllib.error.URLError`` after all retries and profiles.
    """
    if fixture_path is not None:
        with open(fixture_path, encoding="utf-8") as f:
            text = f.read()
        return FetchResult(url, 200, text, snapshot=None, via="mock fixture")

    if not host_allowed(url, allowed_hosts):
        raise urllib.error.URLError(f"refused: {url} is not on the allowlist")

    opener = urllib.request.build_opener(AllowlistRedirectHandler(allowed_hosts))
    profiles = [
        ("configured headers", {"User-Agent": user_agent}),
        ("browser-compatible headers", BROWSER_HEADERS),
    ]
    last_error: Exception | None = None
    for profile_idx, (via, headers) in enumerate(profiles):
        for attempt in range(retries + 1):
            try:
                status, raw, charset = _open_with_profile(
                    opener, url, headers, timeout
                )
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code not in _REFUSAL_STATUSES:
                    # A real answer (404, 500, …): retrying with another
                    # profile will not change it.
                    raise urllib.error.URLError(_classify_http_error(exc))
                if attempt < retries:
                    time.sleep(backoff * (attempt + 1))
                continue
            except Exception as exc:  # noqa: BLE001 — retry, then re-raise
                last_error = exc
                if attempt < retries:
                    time.sleep(backoff * (attempt + 1))
                continue
            text = raw.decode(charset, errors="replace")
            os.makedirs(snapshot_dir, exist_ok=True)
            snap = os.path.join(snapshot_dir, snapshot_name(url))
            with open(snap, "wb") as f:
                f.write(raw)
            return FetchResult(url, status, text, snapshot=snap, via=via)
        # This profile is exhausted. Only fall through to the next
        # profile when the failure was a client-profile refusal.
        if not (isinstance(last_error, urllib.error.HTTPError)
                and last_error.code in _REFUSAL_STATUSES):
            break
        if profile_idx == 0:
            last_error = urllib.error.URLError(
                _classify_http_error(last_error)
                + " (configured profile refused; retrying with "
                "browser-compatible headers)"
            )
    assert last_error is not None
    if isinstance(last_error, urllib.error.HTTPError):
        raise urllib.error.URLError(_classify_http_error(last_error))
    raise last_error

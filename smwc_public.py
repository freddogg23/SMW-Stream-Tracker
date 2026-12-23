"""Traffic controls for public SMW Central assets. No WebView session or audio data."""
from __future__ import annotations

from contextlib import closing
from email.utils import parsedate_to_datetime
import hashlib
import math
import re
import sqlite3
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request


IMAGE_LIMIT = 8 * 1024 * 1024
CACHE_LIMIT = 32 * 1024 * 1024
_image_slots = threading.BoundedSemaphore(2)
_lock = threading.Lock()
_deadlines = {}
_archive_lock = threading.Lock()
_next_archive = 0.0


class DownloadPaused(RuntimeError):
    """Stop this batch rather than contacting a busy host for each file."""


def archive_slot(url, cancel_event):
    """Pace actual archive requests, never local cache hits."""
    global _next_archive
    with _archive_lock:
        while True:
            wait = max(remaining(url), _next_archive - time.monotonic())
            if wait <= 0:
                _next_archive = time.monotonic() + 1.1
                return True
            if wait > 180:
                raise DownloadPaused("SMW Central asked the tracker to wait. Resume downloads later.")
            if cancel_event.wait(wait):
                return False


def retry_after(headers, default):
    """Keep server deadlines intact even if they exceed the UI's wait budget."""
    headers = headers or {}
    value = str(headers.get("Retry-After") or "").strip()
    try:
        seconds = float(value)
    except ValueError:
        try:
            seconds = parsedate_to_datetime(value).timestamp() - time.time()
        except (TypeError, ValueError, OverflowError, OSError):
            try:
                seconds = float(headers.get("X-RateLimit-Reset")) - time.time()
            except (ValueError, TypeError):
                return default
    if not math.isfinite(seconds) or seconds < 0:
        return default
    return max(2.0, seconds + 1.0)


def pause(url, seconds):
    host = urlsplit(url).hostname
    with _lock:
        _deadlines[host] = max(_deadlines.get(host, 0), time.monotonic() + seconds)


def remaining(url):
    with _lock:
        return max(0, _deadlines.get(urlsplit(url).hostname, 0) - time.monotonic())


def verification_page(data):
    head = data[:8192].lower()
    return any(marker in head for marker in (
        b"verify you're human", b"verify you are human", b"human verification",
        b"security verification", b"due to scrapers", b"cf-chl-",
    ))


def _read(path, key):
    if path.is_file():
        try:
            with closing(sqlite3.connect(path, timeout=0.25)) as db:
                row = db.execute(
                    "SELECT expires,etag,modified,data FROM images WHERE key=?", (key,)
                ).fetchone()
                if row and isinstance(row[3], bytes) and 0 < len(row[3]) <= IMAGE_LIMIT:
                    return float(row[0]), row[1], row[2], row[3]
        except (sqlite3.Error, OSError, ValueError, TypeError):
            pass
    return 0, "", "", b""


def _store(path, key, expires, etag, modified, data):
    # Keep only URL digests and bounded public image data. A missing or
    # read-only cache must never prevent viewing a screenshot.
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=1)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS images (key TEXT PRIMARY KEY, "
                       "expires REAL, etag TEXT, modified TEXT, data BLOB)")
            db.execute("DELETE FROM images WHERE key=?", (key,))
            if not data:
                return
            available = CACHE_LIMIT - len(data)
            total = db.execute("SELECT coalesce(sum(length(data)),0) FROM images").fetchone()[0]
            while total > available:
                oldest, size = db.execute("SELECT rowid,length(data) FROM images ORDER BY rowid LIMIT 1").fetchone()
                db.execute("DELETE FROM images WHERE rowid=?", (oldest,))
                total -= size
            db.execute("INSERT INTO images VALUES (?,?,?,?,?)", (key, expires, etag, modified, data))
    except (sqlite3.Error, OSError):
        pass


def _image(data):
    return (data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"BM"))
            or (data.startswith(b"RIFF") and data[8:12] == b"WEBP"))


def fetch_preview(url, cache_dir, open_url):
    """Return bytes and an expiry for the gallery's in-memory cache."""
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    public = (parsed.scheme == "https" and parsed.username is None
              and (host == "smwcentral.net" or host.endswith(".smwcentral.net")))
    path = cache_dir / "SMWCentralPreviews.sqlite3"
    key = hashlib.sha256(url.encode()).hexdigest()
    expires, etag, modified, old = _read(path, key) if public else (0, "", "", b"")
    if old and time.time() < expires:
        return old, expires
    headers = {"User-Agent": "SMW-Stream-Tracker/1.1"}
    for field, value in (("If-None-Match", etag), ("If-Modified-Since", modified)):
        if value and isinstance(value, str) and value.isprintable() and value.isascii():
            headers[field] = value
    with _image_slots:
        if remaining(url):
            return b"", 0
        try:
            with open_url(Request(url, headers=headers), timeout=20) as response:
                data = response.read(IMAGE_LIMIT + 1)
                info = response.headers or {}
                etag, modified = info.get("ETag", ""), info.get("Last-Modified", "")
        except HTTPError as exc:
            with exc:
                info = exc.headers or {}
                if exc.code in (429, 503) or (exc.code == 403 and public):
                    pause(url, retry_after(info, 60))
                if exc.code != 304 or not old:
                    raise
                data = old
    if data[:256].lstrip().startswith(b"<") and verification_page(data):
        pause(url, 60)
    if not data or len(data) > IMAGE_LIMIT or data[:256].lstrip().startswith(b"<"):
        return b"", 0
    flags = str(info.get("Cache-Control") or "").lower()
    if not public or "no-store" in flags or "private" in flags or not _image(data):
        if old:
            _store(path, key, 0, "", "", None)
        return data, 0
    ttl = 86400
    age = re.search(r'\bmax-age\s*=\s*"?(\d{1,12})\b', flags)
    if age:
        ttl = min(ttl, int(age.group(1)))
    if "no-cache" in flags:
        ttl = 0
    expires = time.time() + ttl
    _store(path, key, expires, etag, modified, data)
    return data, expires

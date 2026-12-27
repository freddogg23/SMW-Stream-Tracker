"""Traffic controls for public SMW Central assets. No WebView session or audio data."""
from __future__ import annotations

from contextlib import closing
from email.utils import parsedate_to_datetime
import hashlib
import io
import json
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


def screenshot_revision(game, urls):
    """Use the full submission, even when only the first four images are displayed."""
    owner = str(game.get("smwc_id") or game.get("catalog_key") or "").strip().removeprefix("SMWC:")
    fields = [owner, str(game.get("added_date") or "").strip(),
              str(game.get("download_url") or "").strip(), list(urls)]
    return owner, hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()


def _valid_screenshot(data):
    if not data or not _image(data):
        return False
    try:
        from PIL import Image
    except ImportError:
        return False
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > 16_000_000:
                return False
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            im.load()
        return True
    except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError):
        return False


def _screenshot(path, key, owner=None):
    if path.is_file():
        try:
            with closing(sqlite3.connect(path, timeout=1)) as db:
                row = db.execute(
                    "SELECT revision,etag,modified,data FROM screenshots WHERE key=? "
                    "AND (? IS NULL OR owner=?) ORDER BY requested DESC LIMIT 1", (key, owner, owner)
                ).fetchone()
                if row and isinstance(row[3], bytes) and 0 < len(row[3]) <= IMAGE_LIMIT:
                    return row
        except (sqlite3.Error, OSError):
            pass  # No screenshot table before the first gallery visit.
    return None


def _save_screenshot(path, key, version, requested, etag, modified, data):
    # Keep the latest successful copy per submission and URL. A late worker
    # for a previous revision must not replace an already refreshed image.
    owner, revision = version
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=2)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS screenshots (key TEXT, owner TEXT, revision TEXT, "
                       "requested INTEGER, etag TEXT, modified TEXT, data BLOB, PRIMARY KEY(key,owner))")
            if data is None:
                db.execute("DELETE FROM screenshots WHERE key=? AND owner=? AND requested<=?",
                           (key, owner, requested))
            else:
                db.execute("INSERT INTO screenshots VALUES (?,?,?,?,?,?,?) ON CONFLICT(key,owner) "
                           "DO UPDATE SET revision=excluded.revision, requested=excluded.requested, "
                           "etag=excluded.etag, modified=excluded.modified, data=excluded.data "
                           "WHERE excluded.requested>=screenshots.requested",
                           (key, owner, revision, requested, etag, modified, data))
    except (sqlite3.Error, OSError):
        pass  # A read-only or full disk must not prevent viewing the gallery.


def cached_preview(url, cache_dir):
    """Use the last saved public screenshot for a thumbnail, without revalidating online."""
    key = hashlib.sha256(url.encode()).hexdigest()
    path = cache_dir / "SMWCentralPreviews.sqlite3"
    saved = _screenshot(path, key)
    return saved[3] if saved else _read(path, key)[3]


def fetch_preview(url, cache_dir, open_url, *, revision=None):
    """Return bytes and an expiry for the gallery's in-memory cache."""
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    public = (parsed.scheme == "https" and parsed.username is None
              and (host == "smwcentral.net" or host.endswith(".smwcentral.net")))
    path = cache_dir / "SMWCentralPreviews.sqlite3"
    key = hashlib.sha256(url.encode()).hexdigest()
    permanent = public and revision is not None
    if permanent:
        requested = time.time_ns()
        saved = _screenshot(path, key, revision[0])
        if saved:
            previous, etag, modified, old = saved
        else:
            # Adopt a valid gallery image from an older build without an HTTP request.
            _, etag, modified, old = _read(path, key)
            previous = revision[1]
        if not _valid_screenshot(old):
            etag, modified, old = "", "", b""
        elif previous == revision[1]:
            if not saved:
                _save_screenshot(path, key, revision, requested, etag, modified, old)
            return old, math.inf
    else:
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
                etag = info.get("ETag", etag)
                modified = info.get("Last-Modified", modified)
    if data[:256].lstrip().startswith(b"<") and verification_page(data):
        pause(url, 60)
    if not data or len(data) > IMAGE_LIMIT or data[:256].lstrip().startswith(b"<"):
        return b"", 0
    flags = str(info.get("Cache-Control") or "").lower()
    if permanent:
        if not _valid_screenshot(data):
            return b"", 0
        if "no-store" in flags or "private" in flags:
            if old:
                _save_screenshot(path, key, revision, requested, "", "", None)
                _store(path, key, 0, "", "", None)
            return data, 0
        _save_screenshot(path, key, revision, requested, etag, modified, data)
        return data, math.inf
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

"""Revision-specific author credits can break a musical tie, never identify a song alone.

The credit tables hold normalized ROM digests, SMW Central submission numbers,
explicit hex slots and hashes of complete credit titles. No documents or
URLs are retained. No archive member is extracted or opened as a URL.
"""
from functools import lru_cache
import gzip
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import zipfile
import zlib


_FILENAME = "credits-v1.json.gz"
_SLOT_FILE = "credit-slots-v1.json.gz"
_MAX_ROM = 8 * 1024 * 1024
_MAX_RAW = 4 * 1024 * 1024
_MAX_IDS = 512
_DIGEST = re.compile(r"[0-9a-f]{64}")
_SID = re.compile(r"[1-9][0-9]{0,9}")
_DOCUMENT = re.compile(r"credit|read[ _-]?me|attribution|song|soundtrack|music|bgm|track[ _-]?list|\bost\b", re.I)
_LINK = re.compile(
    r"""(?<![\w./@?=&%-])https?://(?:www\.)?(?:smwcentral\.net/(?:\?p=section&a=details&id=|s/)|smwc\.me/s/)"""
    r"""([1-9][0-9]{0,9})(?=$|[\s'"<>)\]}#,;!]|[.:](?:\s|$))""", re.I | re.ASCII)
_BAD_FILE = (OSError, ValueError, EOFError, RuntimeError, OverflowError, zlib.error, zipfile.BadZipFile)
_SLOT = re.compile(
    r"^\s*(?P<mark>slot\s+|0x|\$)?(?P<slot>[a-f0-9]{2})(?:\s+|\s*[-:|]\s*)(?P<text>.+)$",
    re.I | re.ASCII)


def _digest(rom):
    payload = memoryview(rom)
    if len(payload) % 32768 == 512:
        payload = payload[512:]
    if not 0x78000 <= len(payload) <= _MAX_ROM or len(payload) % 32768:
        raise ValueError("Invalid ROM size")
    return sha256(payload).hexdigest()


def _bps_target(patch):
    """Validate the BPS envelope, returning the expected output size and CRC."""
    if (len(patch) < 20 or not patch.startswith(b"BPS1")
            or zlib.crc32(memoryview(patch)[:-4]) != int.from_bytes(patch[-4:], "little")):
        raise ValueError("Invalid BPS patch")
    pos = 4
    def number():
        nonlocal pos
        value = 0
        for shift in range(0, 35, 7):
            if pos >= len(patch) - 12:
                break
            b = patch[pos]
            pos += 1
            value += (b & 127) << shift
            if b & 128:
                return value
            value += 128 << shift
        raise ValueError("Invalid BPS length")
    source, target, metadata = number(), number(), number()
    if not source or not 0 < target <= _MAX_ROM + 512 or pos + metadata >= len(patch) - 12:
        raise ValueError("Invalid BPS sizes")
    return target, int.from_bytes(patch[-8:-4], "little")


def _title_key(title):
    """Hash a complete Game - Track name. Never match by a title fragment."""
    if not isinstance(title, str) or len(title) > 160:
        return None
    name = " ".join(title.split()).casefold()
    game, sep, track = name.partition(" - ")
    if (not sep or len(game) < 3 or len(track) < 3 or "://" in name or
            not game.isprintable() or not track.isprintable() or not any(c.isalpha() for c in track)):
        return None
    return sha256(b"SMW-credit-title-v1\0" + name.encode("utf-8")).hexdigest()


def _slot_rows(text):
    """Only accept explicit slot lines. Plain decimal track lists are ambiguous."""
    rows = []
    for line in text.splitlines():
        if len(line) > 768 or not (match := _SLOT.fullmatch(line)):
            continue
        slot, label = match["slot"], match["text"].strip(" \t-:|")
        if not 0 < int(slot, 16) < 255 or (not match["mark"] and slot.isalpha()):
            continue
        links = list(_LINK.finditer(label))
        if links:
            if len(links) != 1 or len(re.findall("://", label)) != 1:
                continue
            # A slot and a bare URL do not establish a named music credit.
            if not any(c.isalpha() for c in label[:links[0].start()]):
                continue
            tag = links[0][1]
        else:
            tag = _title_key(label.removesuffix(".txt"))
            if not tag:
                continue
        # A lone “3D Galax” could be a game title, not a slot. A standalone
        # unmarked row needs column spacing or an explicit separator too.
        column = re.match(r"^\s*\w{2}(?:\s{2,}|\t|\s*[-:|])", line)
        rows.append((int(slot, 16), tag, bool(match["mark"] or not slot.isdecimal()),
                     bool(match["mark"] or column)))
        if len(rows) > _MAX_IDS:
            return set()
    # A hex row like 2F distinguishes this table from a numbered playlist.
    if not any(r[2] for r in rows) or (len({r[0] for r in rows}) == 1 and not any(r[3] for r in rows)):
        return set()
    return {(n, tag) for n, tag, _, _ in rows}


def archive_evidence(path, *, include_slots=False):
    """Read bounded, named text documents from a local, single-BPS download."""
    try:
        path = Path(path)
        stat = path.stat()
        if stat.st_size > 32 * 1024 * 1024 or getattr(stat, "st_file_attributes", 0) & 0x441000:
            return None
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) > 2048:
                return None
            patches = [m for m in members if m.filename.lower().endswith((".bps", ".ips"))]
            if len(patches) != 1 or not patches[0].filename.lower().endswith(".bps"):
                return None  # Credits might describe a different revision in this archive.
            if patches[0].file_size > 12 * 1024 * 1024:
                return None
            ids = set()
            slots = set()
            remaining = 1024 * 1024
            for member in members:
                name = member.filename.rsplit("/", 1)[-1]
                if not name.lower().endswith((".txt", ".md", ".csv", ".html", ".htm", ".ini")):
                    continue
                if not _DOCUMENT.search(name):
                    continue
                if member.file_size > min(remaining, 256 * 1024):
                    return None
                remaining -= member.file_size
                raw = archive.read(member)
                try:
                    text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
                except UnicodeDecodeError:
                    text = raw.decode("latin1")
                text = text.replace("&amp;", "&")
                ids.update(_LINK.findall(text))
                if include_slots:
                    slots.update(_slot_rows(text))
                if len(ids) > _MAX_IDS or len(slots) > _MAX_IDS:
                    return None
            if include_slots and (ids or slots):
                return _bps_target(archive.read(patches[0])), frozenset(ids), frozenset(slots)
            if ids:
                return _bps_target(archive.read(patches[0])), frozenset(ids)
    except _BAD_FILE:
        pass
    return None


def encode(entries):
    rows = [[digest, sorted(ids)] for digest, ids in sorted(entries.items())]
    raw = json.dumps({"schema": 1, "roms": rows}, separators=(",", ":")).encode("ascii")
    data = gzip.compress(raw, mtime=0)
    decode(data)
    return data


def decode(data):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        raw = stream.read(_MAX_RAW + 1)
    if len(raw) > _MAX_RAW:
        raise ValueError("Oversized credit index")
    doc = json.loads(raw)
    if (not isinstance(doc, dict) or set(doc) != {"schema", "roms"} or type(doc["schema"]) is not int
            or doc["schema"] != 1 or not isinstance(doc["roms"], list)):
        raise ValueError("Unsupported credit index")
    entries = {}
    for pair in doc["roms"]:
        if (not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str)
                or not _DIGEST.fullmatch(pair[0]) or pair[0] in entries
                or not isinstance(pair[1], list) or not 0 < len(pair[1]) <= _MAX_IDS
                or any(not isinstance(s, str) or not _SID.fullmatch(s) for s in pair[1])
                or len(set(pair[1])) != len(pair[1])):
            raise ValueError("Invalid credit row")
        entries[pair[0]] = frozenset(pair[1])
    return entries


def encode_slots(entries):
    rows = [[digest, sorted(hints)] for digest, hints in sorted(entries.items())]
    raw = json.dumps({"schema": 1, "slots": rows}, separators=(",", ":")).encode("ascii")
    data = gzip.compress(raw, mtime=0)
    decode_slots(data)
    return data


def decode_slots(data):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        raw = stream.read(_MAX_RAW + 1)
    if len(raw) > _MAX_RAW:
        raise ValueError("Oversized credit slot index")
    doc = json.loads(raw)
    if (not isinstance(doc, dict) or set(doc) != {"schema", "slots"} or type(doc["schema"]) is not int
            or doc["schema"] != 1 or not isinstance(doc["slots"], list)):
        raise ValueError("Unsupported credit slot index")
    entries = {}
    for row in doc["slots"]:
        if (not isinstance(row, list) or len(row) != 2 or not isinstance(row[0], str)
                or not _DIGEST.fullmatch(row[0]) or row[0] in entries
                or not isinstance(row[1], list) or not 0 < len(row[1]) <= _MAX_IDS):
            raise ValueError("Invalid credit slot row")
        hints = set()
        for item in row[1]:
            if (not isinstance(item, list) or len(item) != 2 or type(item[0]) is not int
                    or not 0 < item[0] < 255 or not isinstance(item[1], str)
                    or not (_SID.fullmatch(item[1]) or _DIGEST.fullmatch(item[1]))
                    or tuple(item) in hints):
                raise ValueError("Invalid credit slot")
            hints.add(tuple(item))
        entries[row[0]] = frozenset(hints)
    return entries


def _read(path, limit, parser=decode):
    try:
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) <= limit:
            return parser(data)
    except _BAD_FILE + (RecursionError,):
        pass
    return {}


@lru_cache(maxsize=1)
def bundled_credits():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return _read(root / "music_index" / _FILENAME, _MAX_RAW)


@lru_cache(maxsize=1)
def bundled_slots():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return _read(root / "music_index" / _SLOT_FILE, _MAX_RAW, decode_slots)


def _local(digest):
    root = Path(os.environ.get("LOCALAPPDATA", ""))
    if not root.is_absolute():
        raise ValueError("Local storage unavailable")
    return root / "SMWStreamTracker" / "MusicIndex" / (digest + ".credits-v1.gz")


def _save(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)
    path = Path(tmp.name)
    try:
        with tmp:
            tmp.write(data)
        path.replace(target)
    finally:
        path.unlink(missing_ok=True)


def cache_credits(rom, zip_path):
    """Best effort on the patch worker. Never let missing credits fail a build."""
    try:
        evidence = archive_evidence(zip_path, include_slots=True)
        if not evidence or evidence[0] != (len(rom), zlib.crc32(rom)):
            return
        digest = _digest(rom)
        target = _local(digest)
        # Candidates can include non-music IDs. Only verified live catalog
        # entries with independent musical support can qualify at match time.
        if evidence[1]:
            _save(target, encode({digest: evidence[1]}))
        if evidence[2]:
            _save(target.with_name(digest + "." + _SLOT_FILE), encode_slots({digest: evidence[2]}))
    except Exception:
        return


def credit_ids(rom):
    """Look up one exact revision, independent of its filename or copier header."""
    try:
        digest = _digest(rom)
    except (TypeError, ValueError):
        return frozenset()
    ids = bundled_credits().get(digest, frozenset())
    try:
        return ids | _read(_local(digest), 16384).get(digest, frozenset())
    except _BAD_FILE:
        return ids


def credit_lookup(rom, layout, catalog):
    """Return candidate IDs per exact song key for existing strong-match checks.

    Only AMK's unambiguous single-bank layout can use an unqualified slot.
    The same score may appear at multiple slots. Never pool conflicting IDs
    or infer a listening link from a title used by different submissions.
    """
    ids = credit_ids(rom)
    if not isinstance(layout, dict) or not catalog:
        return lambda first: ids
    try:
        digest = _digest(rom)
    except (ValueError, TypeError):
        return lambda first: ids
    hints = bundled_slots().get(digest, frozenset())
    try:
        hints |= _read(_local(digest).with_name(digest + "." + _SLOT_FILE),
                       65536, decode_slots).get(digest, frozenset())
    except _BAD_FILE:
        pass
    if not hints:
        return lambda first: ids
    by_key = {}
    labels = {tag for slot, tag in hints if slot in layout and _DIGEST.fullmatch(tag)}
    by_title = {}
    if labels:
        seen = set()
        for track in catalog.values():
            if not track:
                continue
            sid, name = track.get("submission_id"), track.get("title")
            if not isinstance(sid, str) or not isinstance(name, str) or (sid, name) in seen:
                continue
            seen.add((sid, name))
            key = _title_key(name)
            if key in labels:
                by_title.setdefault(key, set()).add(sid)
    scoped = {tag for _, tag in hints if _SID.fullmatch(tag)}
    for slot, tag in hints:
        keys = layout.get(slot)
        if not keys:
            continue
        candidates = {tag} if _SID.fullmatch(tag) else by_title.get(tag, set())
        by_key.setdefault(keys[0], set()).update(candidates)
    # A slot-specific credit is not evidence for another song in this ROM.
    general = ids - scoped
    selected = {key: frozenset(values) if len(values) == 1 else frozenset()
                for key, values in by_key.items()}
    return lambda first: selected.get(first, general)


def credited_tie(ranking, catalog, credits):
    """Only break a near tie between independently strong arrangement matches."""
    from smw_music_patterns import as_alternate, title_only

    if not credits or len(ranking) < 2:
        return None
    top = ranking[0][0]
    if top < 1 or ranking[1][0] < .8 * top:
        return None
    chosen = work = None
    for score, key, sid in ranking:
        if score < .8 * top:
            break
        track = catalog.get(key)
        if not track or track.get("submission_id") != sid or not _SID.fullmatch(sid):
            return None  # Do not resolve a stale or ambiguous candidate set.
        title = title_only(track.get("title"))
        if not title or re.search(r"\b(?:packs?|playlists?|compilations?|sound\s*tracks?)\b",
                                  title["title"], re.I):
            return None
        # Credits often describe a different arrangement of the same work.
        # Never break a tie between distinct works, acts or levels.
        name = re.sub(r" \((?:[\w-]+ ){0,3}(?:mix|remix|arrange|arrangement|port)\)$",
                      "", title["title"].casefold())
        if not name or (work and work != name):
            return None
        work = name
        if sid in credits:
            if chosen or score < 1:
                return None
            chosen = track
    return as_alternate(chosen) if chosen else None

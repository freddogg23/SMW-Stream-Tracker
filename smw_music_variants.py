"""Direct comparisons for independently validated ROM and catalog scores.

These keys are in separate namespaces from exact file and score hashes.
They are only queried after the ordinary readers have declined a match.
"""
from functools import lru_cache
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
import zlib

from smw_music_loops import fingerprints
from smw_music_patterns import as_alternate, title_only
from smw_music_verified import decode

_LIMIT = 8 * 1024 * 1024


def _parts(voices):
    if len(voices) not in (8, 16) or sum(map(len, voices)) > 131072:
        return ()
    lines, count = set(), 0
    for v in voices:
        if not v:
            continue
        if (len(v) % 2 or min(v[::2]) < 128 or max(v[::2]) >= 218
                or min(v[1::2]) < 1 or max(v[1::2]) >= 128):
            return ()
        pitches = bytes(n for n in v[::2] if n < 198)
        if len(pitches) >= 8 and len(set(pitches)) >= 3:
            shape = bytes(n - pitches[0] + 80 for n in pitches)
            if shape not in lines:
                lines.add(shape)
                count += len(shape)
    if len(lines) < 2 or count < 64:
        return ()
    # A port can move a part to another channel. Keep *all* parts,
    # including rests, drums, duplicates and silent channels. Never move
    # anything between the introduction and the body.
    strict = sha256(b"SMW-channel-order-v1\0")
    held = sha256(b"SMW-credited-articulation-v1\0")
    for start in range(0, len(voices), 8):
        parts, relaxed = [], []
        for voice in voices[start:start+8]:
            parts.append(sha256(voice).digest())
            # Some older ports substitute a tie for a rest. This comparison
            # also requires independent attribution to this game revision.
            adjusted = bytearray(voice)
            adjusted[::2] = voice[::2].replace(b"\xc6", b"\xc7")
            relaxed.append(sha256(adjusted).digest())
        strict.update(b"".join(sorted(parts)))
        held.update(b"".join(sorted(relaxed)))
    return strict.hexdigest(), held.hexdigest()


def _keys(voices):
    pair = _parts(voices)
    if not pair:
        return (), None
    return (pair[0], *fingerprints(voices)), pair[1]


def reference_keys(voices):
    """Shared by the cloud builder and the runtime comparison pass."""
    strong, credited = _keys(voices)
    return strong + (credited,) if credited else ()


@lru_cache(maxsize=1)
def _preview_refs():
    """Test the additional keys against live titles before a catalog release."""
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle:
        return {}
    try:
        with gzip.open(Path(bundle) / "music_preview" / "variants-v1.json.gz", "rb") as stream:
            data = stream.read(_LIMIT + 1)
        if len(data) <= _LIMIT:
            rows = decode(json.loads(data))
            if all(isinstance(t, tuple) for t in rows.values()):
                return rows
    except (ValueError, OSError, EOFError, RecursionError, zlib.error):
        pass
    return {}


def _reference(key, catalog):
    if key in catalog:
        return True, catalog[key]
    # A published supplement, including an explicit withdrawal, supersedes
    # every preview decision. Never resolve a stale reference by title.
    if getattr(catalog, "preview", False) and not catalog.published:
        ref = _preview_refs().get(key)
        if ref:
            target, sid = ref
            track = catalog.get(target)
            if track and track.get("submission_id") == sid:
                return True, track
            return True, None
    return False, None


def identify(voices, catalog, credits=()):
    if not catalog:
        return None
    strong, credited = _keys(voices)
    matches = {}
    for key in strong:
        known, track = _reference(key, catalog)
        if known:
            if not track or not title_only(track.get("title")):
                return None
            matches[track["submission_id"]] = track
    if matches:
        if len(matches) != 1:
            return None
        return as_alternate(next(iter(matches.values())))
    if credited and credits:
        _, track = _reference(credited, catalog)
        if track and track.get("submission_id") in credits and title_only(track.get("title")):
            return as_alternate(track)
    return None

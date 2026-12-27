"""Whole-channel comparisons for unresolved music. No audio or stored event data."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import gzip
import json
import re
import sys

from smw_stock_music import verified_stock_title

TITLE_ONLY = "ROM song title"
MAX_SIZE = 8 * 1024 * 1024
_HEX = re.compile("[0-9a-f]{64}")


def patterns(voices):
    """Hash entire ordered parts independent of mixing, key and channel assignment.

    Preserve phrase boundaries. One signature retains all timing, rests and
    percussion in qualifying parts. A second requires the complete pitched
    pattern on every such part. Never match a short cue or unison copies.
    """
    groups = []
    for start in range(0, len(voices), 8):
        parts = []
        for voice in voices[start:start+8]:
            events = voice[::2]
            pitched = bytes(n for n in events if n < 198)
            if len(pitched) < 12 or len(set(pitched)) < 4:
                continue
            offset = pitched[0]
            line = bytes((n - offset) % 12 for n in pitched)
            if len(set(line)) < 4:
                continue
            timed = bytes((n - offset) % 12 if n < 198 else n for n in events)
            parts.append((sha256(timed + b"\xff" + voice[1::2]).digest(),
                          sha256(line).digest(), len(pitched)))
        groups.append(parts)
    parts = [p for g in groups for p in g]
    if len({p[1] for p in parts}) < 2 or sum(p[2] for p in parts) < 96:
        return ()
    return tuple(sha256(b"SMW-parts-v1" + bytes([i]) + b"".join(
        bytes([len(g)]) + b"".join(sorted(part[i] for part in g)) for g in groups
    )).hexdigest() for i in (0, 1))


def title_only(title):
    if not isinstance(title, str):
        return None
    title = " ".join(title.split())
    if not 3 <= len(title) <= 160 or "://" in title or title.startswith(("/", ".")):
        return None
    if re.search(r"\b(soundtrack|collection|medley|ost|music pack)\b", title, re.I):
        return None
    if title.casefold() in {"title", "unknown", "sample", "untitled", "track", "music"}:
        return None
    return {"title": title, "strategy": TITLE_ONLY}


def consensus(tracks):
    """A common display name never establishes a unique listening link."""
    if not tracks or not all(tracks):
        return None
    names = {" ".join(t["title"].split()).casefold() for t in tracks}
    if len(names) == 1:
        return title_only(tracks[0]["title"])
    return None


def as_alternate(track):
    from smw_game_music import details_url
    sid = track["submission_id"]
    return dict(title=track["title"], submission_id=sid,
                submission_url=details_url(sid), strategy="Alternate ROM arrangement")


class Patterns:
    def __init__(self, data):
        if not isinstance(data, dict) or data.get("schema") != 1:
            raise ValueError("Unknown music patterns")
        refs = {}
        for timed, untimed, key, tag in data["references"]:
            if not (_HEX.fullmatch(timed) and _HEX.fullmatch(untimed)):
                raise ValueError("Invalid music fingerprint")
            if key:
                if not _HEX.fullmatch(key) or not re.fullmatch("[1-9][0-9]{0,9}", tag):
                    raise ValueError("Invalid reference")
            elif not verified_stock_title(tag):
                raise ValueError("Invalid stock reference")
            for h in (timed, untimed):
                refs.setdefault(h, set()).add((key, tag))
        self.refs = refs
        self.stock = {}
        for full, name in data["stock"]:
            if not _HEX.fullmatch(full) or not verified_stock_title(name) or full in self.stock:
                raise ValueError("Invalid stock score")
            self.stock[full] = name

    def identify(self, full, voices, catalog, credits=()):
        if not catalog:
            return None
        if full in self.stock:
            return verified_stock_title(self.stock[full])
        for h in patterns(voices):
            if h not in self.refs:
                continue
            titles, tracks = set(), {}
            for key, tag in sorted(self.refs[h]):
                if not key:
                    titles.add(tag)
                    continue
                track = catalog.get(key)
                if not track or track.get("submission_id") != tag:
                    return None  # a withdrawn contender cannot promote a rival
                tracks[tag] = track
            if titles:
                if not tracks and len(titles) == 1:
                    return verified_stock_title(next(iter(titles)))
                return None
            if len(tracks) == 1:
                return as_alternate(next(iter(tracks.values())))
            agreed = consensus(list(tracks.values()))
            credited = tracks.keys() & set(credits)
            if agreed and len(credited) == 1:
                return as_alternate(tracks[next(iter(credited))])
            return agreed
        return None


@lru_cache(maxsize=1)
def bundled_patterns():
    path = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "music_index" / "patterns-v1.json.gz"
    try:
        with gzip.open(path, "rb") as f:
            data = f.read(MAX_SIZE + 1)
        if len(data) <= MAX_SIZE:
            return Patterns(json.loads(data))
    except (OSError, ValueError, TypeError, KeyError, EOFError):
        pass
    return None

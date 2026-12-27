"""Exact, multi-channel verification for cues below the main score threshold."""
from functools import lru_cache
import gzip
import json
from pathlib import Path
import re
import sys
import zlib

from smw_music_patterns import as_alternate, title_only
from smw_music_score import full_digest
from smw_stock_music import verified_stock_title


ASSET = "short-v1.json.gz"
_HEX = re.compile(r"[0-9a-f]{64}")
_LIMIT = 1024 * 1024


def fingerprint(voices):
    """Use dynamics-independent evidence only to qualify a *complete* score.

    Extra copies of the same line in unison or at another pitch cannot
    supply independent material. Keep every voice and duration in the hash.
    """
    lines, pitches, channels = set(), set(), set()
    total = 0
    for i, voice in enumerate(voices):
        if (len(voice) % 2 or any(not 0x80 <= n < 0xDA for n in voice[::2])
                or any(not 1 <= d < 128 for d in voice[1::2])):
            return None
        notes = bytes(n for n in voice[::2] if n < 0xC6)
        total += len(notes)
        pitches.update(notes)
        if len(notes) >= 4 and len(set(notes)) >= 3:
            channels.add(i % 8)
            lines.add(bytes(n - notes[0] + 0x80 for n in notes))
    if (total < 24 or len(pitches) < 5 or len(channels) < 2
            or len(lines) < 2 or sum(map(len, lines)) < 18):
        return None
    return full_digest(voices)


def decode(data):
    """One unique reference per full hash. A title alone must be stock."""
    if (type(data) is not dict or set(data) != {"schema", "references"}
            or type(data["schema"]) is not int or data["schema"] != 1
            or not isinstance(data["references"], list)):
        raise ValueError("Unsupported short music index")
    previous, result = "", {}
    for row in data["references"]:
        if (not isinstance(row, list) or len(row) != 3
                or not all(isinstance(x, str) for x in row)):
            raise ValueError("Invalid short music row")
        digest, target, tag = row
        if not _HEX.fullmatch(digest) or digest <= previous:
            raise ValueError("Invalid or duplicate short music digest")
        if target:
            if not _HEX.fullmatch(target) or not re.fullmatch("[1-9][0-9]{0,9}", tag):
                raise ValueError("Invalid short music reference")
        elif not verified_stock_title(tag):
            raise ValueError("Invalid stock cue")
        result[digest] = (target, tag)
        previous = digest
    return result


@lru_cache(maxsize=1)
def bundled_short():
    path = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "music_index" / ASSET
    try:
        with gzip.open(path, "rb") as stream:
            raw = stream.read(_LIMIT + 1)
        if len(raw) <= _LIMIT:
            return decode(json.loads(raw))
    except (OSError, ValueError, EOFError, RecursionError, zlib.error):
        pass
    return {}


class ShortChecks:
    """Consume only requested, verified primary rows from the existing ROM pass."""
    def __init__(self, wanted):
        self.wanted = wanted
        self.observed = {}

    def __call__(self, first, voices):
        if first not in self.wanted:
            return
        digest = fingerprint(voices)
        if self.observed.setdefault(first, digest) != digest:
            self.observed[first] = None

    def matches(self, catalog):
        if not catalog or not any(self.observed.values()):
            return {}
        references = bundled_short()
        results = {}
        for first, digest in self.observed.items():
            if first in catalog or digest not in references:
                continue
            target, tag = references[digest]
            if not target:
                results[first] = verified_stock_title(tag)
                continue
            track = catalog.get(target)
            if track and track.get("submission_id") == tag and title_only(track.get("title")):
                results[first] = as_alternate(track)
        return results

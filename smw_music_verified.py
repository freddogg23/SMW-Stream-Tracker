"""Reviewed game fingerprints and title-only consensus, separate from direct SPC keys."""
import json
from pathlib import Path
import re
import sys


STRATEGY = "Verified ROM music"
_KEY = re.compile(r"[0-9a-f]{64}")
_ID = re.compile(r"[1-9][0-9]{0,9}")
_BUNDLE_LIMIT = 4 * 1024 * 1024
_COLLECTION = re.compile(
    r"\b(?:sound\s*tracks?|osts?|collections?|compilations?|packs?|playlists?|medleys?|various artists)\b", re.I)
_PLACEHOLDER = re.compile(
    r"(?:unknown|untitled|unidentified|sample|placeholder|test|title|demo|tba|tbd|n/?a|song|music|theme|track)"
    r"(?:\s+(?:song|music|track|theme))?(?:\s*#?\d+)?", re.I)


def _title(value):
    if not isinstance(value, str) or len(value) > 160:
        return ""
    title = " ".join(value.split())
    if (len(title) < 3 or title.startswith((".", "/")) or not title.isprintable() or not any(c.isalpha() for c in title)
            or "://" in title or "www." in title.lower()):
        return ""
    return title


def decode(document):
    """Accept exactly one sorted, reviewed entry per strong first fingerprint."""
    if (type(document) is not dict or set(document) != {"schema", "matches"}
            or type(document["schema"]) is not int or document["schema"] != 1
            or not isinstance(document["matches"], list) or len(document["matches"]) > 32768):
        raise ValueError("Unsupported reviewed music data")
    previous = ""
    entries = {}
    for row in document["matches"]:
        if (not isinstance(row, list) or len(row) not in (2, 3)
                or not all(isinstance(v, str) for v in row)
                or not _KEY.fullmatch(row[0]) or row[0] <= previous):
            raise ValueError("Invalid, duplicate or unsorted game fingerprint")
        previous = row[0]
        if len(row) == 2:
            if not row[1] or _title(row[1]) != row[1]:
                raise ValueError("Invalid verified title")
            entries[previous] = row[1]
        else:
            if row[1] == previous or not _KEY.fullmatch(row[1]) or not _ID.fullmatch(row[2]):
                raise ValueError("Invalid verified catalog reference")
            entries[previous] = (row[1], row[2])
    return entries


class SequenceCatalog(dict):
    """Leave dictionary keys and ambiguous values unchanged for existing readers."""
    def __init__(self, source=()):
        super().__init__(source)
        self.search_tracks = getattr(source, "search_tracks", [])
        self.agreed = getattr(source, "agreed", {})
        self.verified = getattr(source, "verified", {})
        self.published = getattr(source, "published", False)
        self.preview = getattr(source, "preview", False)

    def __eq__(self, other):
        # An identical set of ordinary keys can have new or withdrawn labels.
        if isinstance(other, SequenceCatalog) and (
                self.published != other.published or self.preview != other.preview
                or self.search_tracks != other.search_tracks
                or self.verified != other.verified
                or self.agreed != other.agreed):
            return False
        return super().__eq__(other)

    def __ne__(self, other):
        return not self == other

    def add(self, key, track, disputed):
        previous = self.setdefault(key, track)
        if previous is track:
            return
        if previous is not None and previous["submission_id"] == track["submission_id"]:
            if " ".join(previous["title"].split()).casefold() != " ".join(track["title"].split()).casefold():
                disputed.add(key)
            return
        self[key] = None
        title = _title(previous["title"]) if previous else self.agreed.get(key)
        if (title and key not in disputed and title.casefold() == _title(track["title"]).casefold()
                and not _COLLECTION.search(title) and not _PLACEHOLDER.fullmatch(title)):
            self.agreed[key] = title
        else:
            self.agreed.pop(key, None)

    def attach(self, document, allow_preview):
        # Even an empty published list withdraws the whole test supplement.
        # A bad supplement must never stop existing exact matches from working.
        self.published = "verified" in document
        self.preview = False
        self.verified = {}
        try:
            if self.published:
                self.verified = decode(document["verified"])
            elif allow_preview and (bundle := getattr(sys, "_MEIPASS", None)):
                with (Path(bundle) / "music_preview" / "verified_music.json").open("rb") as stream:
                    data = stream.read(_BUNDLE_LIMIT + 1)
                if len(data) <= _BUNDLE_LIMIT:
                    self.verified = decode(json.loads(data))
                    self.preview = True
        except (OSError, ValueError, TypeError, RecursionError):
            pass


def transposed_key(voices):
    """An exact, entire score shifted by one common pitch interval.

    Preserve channel and phrase boundaries, every duration, and all rests
    and percussion. Relative motion across voices must also be unchanged.
    """
    from hashlib import sha256
    parts = [v[::2] for v in voices]
    pitched = [bytes(n for n in p if n < 198) for p in parts]
    if (sum(map(len, pitched)) < 96 or
            len({i % 8 for i, p in enumerate(pitched) if len(p) >= 12 and len(set(p)) >= 4}) < 2):
        return None
    base = min(min(p) for p in pitched if p)
    normalized = sha256(b"SMW-whole-transpose-v1\0")
    for voice, events in zip(voices, parts):
        normalized.update(len(voice).to_bytes(4, "little"))
        normalized.update(bytes(n - base if n < 198 else n for n in events))
        normalized.update(voice[1::2])
    return normalized.hexdigest()


def resolve(keys, catalog):
    """Never infer a link from a title or borrow an ambiguous submission."""
    if not keys or not catalog or any(key in catalog for key in keys):
        return None
    match = getattr(catalog, "verified", {}).get(keys[0])
    if isinstance(match, str):
        return {"title": match, "strategy": STRATEGY}
    if match:
        target, sid = match
        track = catalog.get(target)
        if track and track.get("submission_id") == sid:
            return {"title": track["title"], "strategy": STRATEGY,
                    "submission_id": sid, "submission_url": track["submission_url"]}
    return None

"""Compare unresolved game scores with a sampled, unordered fingerprint index."""
from array import array
from bisect import bisect_left
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from struct import Struct
import sys

_MAGIC = b"SMWARR01"
_HEADER = Struct("<8sII")
_RECORD = Struct("<32sQ8H")
_SAMPLE = 32
_LIMIT = 32 * 1024 * 1024


def features(voices):
    """Keep distinctive patterns with no event data, ordering or timing."""
    channels = [set() for _ in range(8)]
    for i, voice in enumerate(voices):
        channel = channels[i % 8]
        pitches = bytes((n - 128) % 12 for n in voice[::2] if n < 0xc6)
        for j in range(len(pitches) - 9):
            window = pitches[j:j + 10]
            if len(set(window)) >= 4:
                channel.add(int.from_bytes(sha256(window).digest()[:4], "little"))
    return tuple(c if len(c) >= 10 else set() for c in channels)


def pack_index(references):
    """Build sorted postings. A reference is a catalog hash, ID and 8 sets."""
    records, postings = bytearray(), []
    for key, sid, channels in references:
        if sum(bool(c) for c in channels) < 2:
            continue
        index = len(records) // _RECORD.size
        records.extend(_RECORD.pack(bytes.fromhex(key), int(sid), *map(len, channels)))
        for i, channel in enumerate(channels):
            # Uniform bottom-k sampling per channel keeps long tracks bounded.
            postings.extend((h << 32) | (index << 3) | i for h in sorted(channel)[:_SAMPLE])
    posting_array = array("Q", sorted(postings))
    if sys.byteorder != "little":
        posting_array.byteswap()
    header = _HEADER.pack(_MAGIC, len(records) // _RECORD.size, len(postings))
    body = header + records + posting_array.tobytes()
    if len(body) + 32 > _LIMIT:
        raise ValueError("Arrangement index exceeds the size limit.")
    return body + sha256(body).digest()


class Index:
    def __init__(self, data):
        if not _HEADER.size + 32 <= len(data) <= _LIMIT:
            raise ValueError("Invalid arrangement index size.")
        magic, count, num = _HEADER.unpack_from(data)
        start = _HEADER.size + count * _RECORD.size
        if (magic != _MAGIC or start + num * 8 + 32 != len(data)
                or sha256(memoryview(data)[:-32]).digest() != data[-32:]):
            raise ValueError("Invalid arrangement index.")
        self.refs = [(key.hex(), str(sid), sizes) for key, sid, *sizes in
                     _RECORD.iter_unpack(memoryview(data)[_HEADER.size:start])]
        self.postings = array("Q")
        self.postings.frombytes(memoryview(data)[start:-32])
        if sys.byteorder != "little":
            self.postings.byteswap()

    def rankings(self, channels):
        """Score distinct one-to-one channel matches, grouped by submission."""
        queries = {}
        for i, channel in enumerate(channels):
            for token in sorted(channel)[:128]:
                queries.setdefault(token, []).append(i)
        if len(queries) < 24:
            return []
        hits = {}
        for token, sources in queries.items():
            pos = bisect_left(self.postings, token << 32)
            end = pos
            while end < len(self.postings) and self.postings[end] >> 32 == token and end - pos <= 12:
                end += 1
            if end - pos > 12:
                continue  # common patterns provide poor evidence
            for posting in self.postings[pos:end]:
                ref, target = divmod(posting & 0xffffffff, 8)
                if ref < len(self.refs):
                    pairs = hits.setdefault(ref, {})
                    for source in sources:
                        pairs.setdefault((source, target), set()).add(token)
        best = {}
        for ref, pairs in hits.items():
            if len(pairs) < 2:
                continue
            key, sid, sizes = self.refs[ref]
            confidence = _confidence(pairs, channels, sizes)
            if confidence and (sid not in best or confidence > best[sid][0]):
                best[sid] = (confidence, key)
        return sorted(((score, key, sid) for sid, (score, key) in best.items()), reverse=True)

    def match(self, channels, catalog):
        return self.select(self.rankings(channels), catalog)

    @staticmethod
    def select(ranking, catalog):
        from smw_music_patterns import as_alternate
        if not ranking:
            return None
        score, key, sid = ranking[0]
        if score < 1 or (len(ranking) > 1 and ranking[1][0] >= .8 * score):
            return None
        track = catalog.get(key)
        if not track or str(track.get("submission_id")) != sid:
            return None
        return as_alternate(track)


def tied_title(ranking, catalog):
    """An ambiguous port is useful when every close contender names one work."""
    from smw_music_patterns import consensus
    if len(ranking) < 2 or ranking[0][0] < 1:
        return None
    tracks = []
    for score, key, sid in ranking:
        if score < .8 * ranking[0][0]:
            break
        track = catalog.get(key)
        if not track or track.get("submission_id") != sid:
            return None
        tracks.append(track)
    return consensus(tracks) if len(tracks) >= 2 else None


def _confidence(pairs, channels, sizes):
    # Estimate both fractions from uniformly sampled reference tokens. A
    # short shared pattern within a much longer channel is insufficient.
    options = []
    for (source, target), tokens in pairs.items():
        size = sizes[target]
        if len(tokens) < 7 or not size:
            continue
        support = len(tokens) / min(size, _SAMPLE)
        coverage = support * min(1, size / len(channels[source]))
        if coverage >= .35:
            options.append((coverage, len(tokens), source, target))
    used_q, used_r, matched = set(), set(), set()
    score = 0
    for coverage, _, source, target in sorted(options, reverse=True):
        if source in used_q or target in used_r:
            continue
        tokens = pairs[source, target]
        fresh = len(tokens - matched)
        if fresh < 7 or fresh < len(tokens) * .45:
            continue
        used_q.add(source)
        used_r.add(target)
        matched.update(tokens)
        score += coverage * fresh / len(tokens)
    if (len(used_q) < 2 or len(matched) < 24
            or len(matched) < .20 * sum(min(s, _SAMPLE) for s in sizes)
            or len(matched) < .20 * sum(min(len(c), _SAMPLE) for c in channels)):
        return 0
    return score


@lru_cache(maxsize=1)
def bundled_index():
    path = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "music_index" / "arrangements-v1.bin"
    try:
        with path.open("rb") as f:
            return Index(f.read(_LIMIT + 1))
    except (OSError, ValueError):
        return None


def find_arrangements(rom: bytes, layout, catalog):
    """Check unresolved full scores only. Never override an ambiguous key."""
    from smw_music_candidates import candidates
    from smw_game_music import _unmatched, lookup
    from smw_music_credits import credit_lookup, credited_tie
    from smw_music_variants import identify
    from smw_music_score import full_digest
    from smw_music_patterns import bundled_patterns, title_only, TITLE_ONLY
    from smw_music_editions import edition_tie
    from smw_music_short import ShortChecks
    from smw_music_verified import resolve, transposed_key

    if not catalog:
        return {}
    wanted = _unmatched(layout, catalog)
    if not wanted or (index := bundled_index()) is None:
        return {}
    table = bundled_patterns()
    credit_for = credit_lookup(rom, layout, catalog)
    found = {}
    short = ShortChecks(wanted)
    for first, voices in candidates(rom, layout, wanted, short=short):
        credits = credit_for(first)
        # Extended reader keys are deliberately absent from the primary
        # cache. Check the newly validated full score before fuzzy matches.
        full = full_digest(voices)
        if full in catalog:
            if track := lookup((full,), catalog):
                found[first] = track
            continue
        ranking = index.rankings(features(voices))
        track = Index.select(ranking, catalog)
        if not track and table:
            track = table.identify(full, voices, catalog, credits)
        if not track or track.get("strategy") == TITLE_ONLY:
            track = credited_tie(ranking, catalog, credits) or track or tied_title(ranking, catalog)
        if not track:
            track = edition_tie(ranking, catalog)
        if (not track and getattr(catalog, "verified", None)
                and (not ranking or ranking[0][0] < 1)):
            normalized = transposed_key(voices)
            if normalized and (match := resolve((normalized,), catalog)):
                track = match if match.get("submission_id") else title_only(match["title"])
        if not track and (not ranking or ranking[0][0] < 1):
            track = identify(voices, catalog, credits)
        if track:
            found[first] = track
    for first, track in short.matches(catalog).items():
        found.setdefault(first, track)
    return found

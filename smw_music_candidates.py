"""Transient access to validated scores for unresolved ROM fingerprints."""
from smw_music_score import collect_scores


def rows(layout):
    """Yield nonempty fingerprint tuples from all verified banks and room overrides."""
    songs = layout if isinstance(layout, dict) else getattr(layout, "songs", None)
    for bank in (songs, getattr(layout, "map_songs", None), getattr(layout, "title_songs", None)):
        if bank:
            for keys in bank.values():
                if keys:
                    yield keys
    overrides = getattr(songs, "room_overrides", None)
    if overrides:
        for _, keys in overrides.values():
            if keys:
                yield keys


def candidates(rom: bytes, layout, wanted: set[str], *, allow_arpeggios=True, short=None):
    """Yield one (exact key, opaque channels) per unambiguous requested score.

    Reuse the ROM readers' existing validation. A cached row is never enough
    to associate a score with an exact key unless that row is reproduced.
    """
    from smw_game_music import read_rom

    if not wanted:
        return
    requested = {keys for keys in rows(layout) if len(keys) >= 2 and keys[0] in wanted}
    if not requested:
        return
    # Primary scores follow the exact/relative keys and optional volume key.
    # Additional scores are kept separately and bound to the exact key.
    possible = {digest for keys in requested for digest in keys[2:4]}
    scores = {}
    short_rows = {}

    def capture_short(first, voices):
        if first in wanted and short_rows.setdefault(first, voices) != voices:
            short_rows[first] = None

    def capture(full, voices):
        if full in possible or any(raw in wanted and digest == full for raw, digest in extra.items()):
            scores.setdefault(full, voices)

    with collect_scores(capture, extended=True, allow_arpeggios=allow_arpeggios,
                        short=capture_short if short is not None else None) as extra:
        _, verified = read_rom(rom)

    matches = {}
    for keys in rows(verified):
        if keys in requested and extra.get(keys[0], "") is not None:
            applicable = matches.setdefault(keys[0], set())
            applicable.update(full for full in keys[2:4] if full in scores)
            if (extended := extra.get(keys[0])) in scores:
                applicable.add(extended)
    # End collection before yielding so a caller can read other ROMs or
    # abandon iteration without retaining a callback in the current context.
    for first, digests in matches.items():
        if len(digests) == 1:
            yield first, scores[next(iter(digests))]
        elif not digests and short is not None and short_rows.get(first) is not None:
            short(first, short_rows[first])

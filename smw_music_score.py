"""Bounded AddmusicK score fingerprints shared by ROM and SPC readers."""
import hashlib
import struct

# Parameter bytes, starting at $DA. $E6 and $E9 are handled separately.
# Variable arpeggios and unrecognized extensions disable score matching.
_ARGS = (
    1, 1, 2, 3, 3, 0,                          # DA-DF
    1, 2, 1, 2, 1, 3, 1, 1, 2, 3, 1, 3, 3, 2, 1, 3,  # E0-EF
    0, 3, 3, 2, 1, 8, 2, -1, 1, 2, 2, -1, 4, 0, 0, -1,  # F0-FF
)
_LIMIT = 65536


def _voices(data, base, tables):
    """Expand durations, note events and loops without interpreting audio effects."""
    data = data + b"\0"  # Reader strips SPC directory padding and trailing zeroes.
    addresses = [struct.unpack_from("<8H", data, table) for table in tables]
    starts = sorted({v - base for group in addresses for v in group if v})
    if not starts or starts[0] != max(tables) + 16 or starts[-1] >= len(data) - 1:
        raise ValueError
    ends = dict(zip(starts, starts[1:] + [len(data)]))
    budget = _LIMIT

    def read(pos, end, depth=0):
        nonlocal budget
        if depth > 2 or not starts[0] <= pos < end:
            raise ValueError
        events = bytearray()
        mark = None
        while pos < end:
            budget -= 1
            if budget < 0:
                raise ValueError
            op = data[pos]
            pos += 1
            if op == 0:
                break
            if op < 0xDA:
                # Low bytes set the duration, optionally followed by articulation.
                events.append(op)
                if op < 128 and pos < end and data[pos] < 128:
                    pos += 1
                continue
            size = _ARGS[op - 0xDA]
            if size < 0 or pos + size > end:
                raise ValueError
            if op == 0xE9:
                address, count = struct.unpack_from("<HB", data, pos)
                if not count:
                    raise ValueError
                block = read(address - base, len(data), depth + 1)
            elif op == 0xE6:
                count = data[pos]
                if not count and mark is None:
                    mark = len(events)
                    pos += 1
                    continue
                if not count or mark is None:
                    raise ValueError
                block = events[mark:]
                mark = None
            else:
                if op == 0xFA and (data[pos] > 6 or (data[pos] == 6 and data[pos+1] >= 128)):
                    raise ValueError
                pos += size
                continue
            # Charge the expanded size before allocating repeated data.
            budget -= len(block) * count
            if budget < 0:
                raise ValueError
            events.extend(block * count)
            pos += size
        if mark is not None:
            raise ValueError
        return events

    for group in addresses:
        for address in group:
            voice = bytearray()
            if address:
                start = address - base
                duration = 0
                for event in read(start, ends[start]):
                    if event < 128:
                        duration = event
                    else:
                        if not duration:
                            raise ValueError
                        voice.append(event)
                        voice.append(duration)
            yield bytes(voice)


def score_keys(data, base, tables):
    """Fingerprint a complete score, then a long loop with octave edits."""
    try:
        voices = list(_voices(data, base, tables))
    except (ValueError, struct.error):
        return ()
    # Require substantial independent material. A short jingle, drum loop
    # or a single duplicated channel must never become a melody-only hit.
    pitched = [bytes(n for n in v[::2] if n < 0xC6) for v in voices]
    if (sum(map(len, pitched)) < 48 or len(set(b"".join(pitched))) < 5
            or len({v for v in pitched if len(v) >= 12 and len(set(v)) >= 3}) < 2):
        return ()
    # Include every phrase/channel boundary, duration, rest, tie and percussion
    # event. $FF is outside the range of both notes and durations.
    full = hashlib.sha256(b"AMK-score-v1\0" + b"\xff".join(voices)).hexdigest()
    main = pitched[-8:]
    if sum(map(len, main)) < 960:
        return (full,)
    # Edited arrangements can shift a passage up or down one octave. Require
    # the entire main phrase's pitch classes in order on every channel.
    classes = [bytes((n - 128) % 12 for n in v) for v in main]
    if len({v for v in classes if len(v) >= 96 and len(set(v)) >= 5}) < 3:
        return (full,)
    melody = hashlib.sha256(b"AMK-pitch-class-v1\0" + b"\xff".join(classes)).hexdigest()
    return full, melody

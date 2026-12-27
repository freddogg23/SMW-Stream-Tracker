"""Bounded score fingerprints shared by ROM and SPC readers."""
import hashlib
import struct
from contextlib import contextmanager
from contextvars import ContextVar

# Parameter bytes, starting at $DA. $E6 and $E9 are handled separately.
# Variable arpeggios and unrecognized extensions disable primary score matching.
_ARGS = (
    1, 1, 2, 3, 3, 0,                          # DA-DF
    1, 2, 1, 2, 1, 3, 1, 1, 2, 3, 1, 3, 3, 2, 1, 3,  # E0-EF
    0, 3, 3, 2, 1, 8, 2, -1, 1, 2, 2, -1, 4, 0, 0, -1,  # F0-FF
)
_LIMIT = 65536
_score_collector = ContextVar("smw_score_collector", default=None)
_legacy_key = ContextVar("smw_legacy_score_key", default=None)


class _ExtendedCommand(ValueError):
    """A command excluded from primary catalog fingerprints."""


@contextmanager
def collect_scores(callback, *, extended=False, allow_arpeggios=True, short=None):
    """Observe validated full scores in this context without changing reader keys.

    Optional arrangement-only results are indexed by their exact stream digest.
    They never become direct lookup keys in the catalog or in cached ROM rows.
    Set allow_arpeggios=False for comparison requiring no pitch-effect skips.
    short receives only structurally valid primary streams below the normal
    material threshold. It cannot add keys to a normal lookup.
    """
    extra = {} if extended else None
    token = _score_collector.set((callback, extra, allow_arpeggios, short))
    try:
        yield extra
    finally:
        _score_collector.reset(token)


@contextmanager
def legacy_score_key(driver, raw):
    """Bind the exact track ID when scoring one member of a grouped bank."""
    token = _legacy_key.set((driver, raw))
    try:
        yield
    finally:
        _legacy_key.reset(token)


def _extension_size(data, pos, end, op):
    """Bound AddmusicKFF setup and arpeggio commands by this channel's end.

    See AddmusicKFF's hex command reference and Music.cpp parameter counts.
    Arpeggiator effects can change playback, so these are arrangement-only.
    """
    if pos >= end:
        raise ValueError
    code = data[pos]
    if op == 0xFB:
        if code < 0x80:
            return code + 2  # count, step duration, offsets
        if code in (0x80, 0x81):
            return 3
    elif op == 0xFA and pos + 1 < end:
        if code == 0x7F and data[pos + 1] in (1, 2, 4, 5):
            return 2  # verified hot patch presets
        if code == 0xFE:
            if data[pos + 1] < 0x80:
                return 2
            if pos + 2 < end and data[pos + 2] < 0x80:
                return 3  # at most two documented flag bytes
    raise ValueError


def _voices(data, base, tables, *, data_start=None, data_end=None, extended=False,
            allow_arpeggios=True, dialect=None):
    """Expand durations, note events and loops without interpreting audio effects."""
    data = data + b"\0"  # Reader strips SPC directory padding and trailing zeroes.
    addresses = [struct.unpack_from("<8H", data, table) for table in tables]
    starts = sorted({v - base for group in addresses for v in group if v})
    # Some older drivers put the pointer tables *after* the channels.
    # Read the pointers first, then bound all voice and loop reads to the
    # verified stream region so table bytes cannot be treated as events.
    if data_start is None:
        data_start = max(tables) + 16
    if data_end is not None:
        if not 0 <= data_start < data_end <= len(data) - 1:
            raise ValueError
        data = data[:data_end] + b"\0"
    if not starts or starts[0] != data_start or starts[-1] >= len(data) - 1:
        raise ValueError
    ends = dict(zip(starts, starts[1:] + [len(data)]))
    budget = _LIMIT

    def read(pos, end, depth=0):
        nonlocal budget
        if extended or dialect:
            end = min(end, len(data) - 1)  # no implicit zero byte as an extension operand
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
            if dialect:
                # In this driver $E6 turns off tremolo and has no operand.
                # HFD's patched $E5 uses two operands for a custom sample.
                # $ED dispatches the DSP-write and tuning commands separately.
                if op > 0xF2:
                    raise ValueError
                if op == 0xE6:
                    continue
                if op == 0xE5 and dialect == "HFD" and pos < end and data[pos] >= 128:
                    size = 2
                if op == 0xED:
                    if dialect == "Romi" or pos >= end:
                        raise ValueError
                    if dialect == "HFD" and data[pos] >= 128:
                        if data[pos] not in (0x80, 0x81):
                            raise ValueError  # never follow an embedded upload
                        size = 3 if data[pos] == 0x80 else 2
            if op == 0xFB or (op == 0xFA and pos < end and data[pos] > 6):
                if not extended:
                    raise _ExtendedCommand
                if op == 0xFB and not allow_arpeggios:
                    raise ValueError
                size = _extension_size(data, pos, end, op)
            if size < 0 or pos + size > end:
                raise ValueError
            if op == 0xE9:
                address, count = struct.unpack_from("<HB", data, pos)
                if dialect:
                    # A single return pointer per channel. Accept only complete
                    # subroutines in the same track, after the channel starts.
                    target = address - base
                    if depth or not starts[-1] < target < len(data) - 1 or data[target-1] != 0:
                        raise ValueError
                    if not count and dialect in ("Romi", "Romi-ED"):
                        # $0EA5 stores the counter before jumping. At the
                        # terminator $0C5C advances to the next phrase if
                        # zero, without returning to the caller.
                        tail = read(target, len(data), depth + 1)
                        budget -= len(tail)
                        if not tail or budget < 0:
                            raise ValueError
                        events.extend(tail)
                        break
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
                if op == 0xFA and data[pos] == 6 and data[pos+1] >= 128:
                    raise ValueError
                pos += size
                continue
            # Charge the expanded size before allocating repeated data.
            budget -= len(block) * count
            if budget < 0:
                raise ValueError
            events.extend(block * count)
            pos += size
        else:
            if dialect and depth:
                raise ValueError  # subroutine reached its track boundary without a terminator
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


def full_digest(voices):
    """Return the existing channel- and phrase-sensitive score fingerprint."""
    return hashlib.sha256(b"AMK-score-v1\0" + b"\xff".join(voices)).hexdigest()


def score_keys(data, base, tables, *, data_start=None, data_end=None):
    """Fingerprint a complete score, then a long loop with octave edits."""
    collector = _score_collector.get()
    secondary = False
    try:
        voices = list(_voices(data, base, tables, data_start=data_start, data_end=data_end))
    except (ValueError, struct.error) as exc:
        # Revisit failed streams only during a requested arrangement scan.
        if collector is None or collector[1] is None:
            return ()
        legacy = _legacy_key.get() if data_start is not None and data_end is not None else None
        if data_start is None and data_end is None and isinstance(exc, _ExtendedCommand):
            options = dict(extended=True, allow_arpeggios=collector[2])
        elif (legacy and legacy[0] in ("HFD", "Romi", "Romi-ED")
              and data_start is not None and data_end is not None):
            options = dict(data_start=data_start, data_end=data_end, dialect=legacy[0])
        else:
            return ()
        try:
            voices = list(_voices(data, base, tables, **options))
        except (ValueError, struct.error):
            return ()
        secondary = True
    # Require substantial independent material. A short jingle, drum loop
    # or a single duplicated channel must never become a melody-only hit.
    pitched = [bytes(n for n in v[::2] if n < 0xC6) for v in voices]
    if (sum(map(len, pitched)) < 48 or len(set(b"".join(pitched))) < 5
            or len({v for v in pitched if len(v) >= 12 and len(set(v)) >= 3}) < 2):
        if not secondary and collector is not None and collector[3] is not None:
            legacy = _legacy_key.get() if data_start is not None and data_end is not None else None
            first = legacy[1] if legacy else hashlib.sha256(data).hexdigest()
            collector[3](first, tuple(voices))
        return ()
    # Include every phrase/channel boundary, duration, rest, tie and percussion
    # event. $FF is outside the range of both notes and durations.
    full = full_digest(voices)
    if collector is not None:
        callback, extra = collector[:2]
        if secondary:
            first = legacy[1] if legacy else hashlib.sha256(data).hexdigest()
            if extra.setdefault(first, full) != full:
                extra[first] = None  # conflicting interpretations cannot identify this stream
        callback(full, tuple(voices))
        if secondary:
            return ()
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

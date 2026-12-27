"""Conservative fingerprints for complete repeated or padded loop sections.

The last phrase in the native reader is the loop. Never match a prefix by
itself. The bytes outside a candidate period must be exact repetitions or
provably empty padding, with a narrow exception for an unchanged pulse.
"""
from hashlib import sha256
from math import gcd


def _trim(voice, length, span):
    if length == span:
        return voice
    ticks = 0
    for i in range(0, len(voice), 2):
        ticks += voice[i + 1]
        if ticks >= span:
            break
    extra = ticks - span
    if extra and voice[i] not in (0xc6, 0xc7):
        return None  # never cut a pitched event or percussion hit
    # Some exports continue a uniform pulse beyond the actual phrase.
    # Do not accept a changed pulse or one that begins partway through.
    if not extra and voice == voice[:2] * (len(voice) // 2):
        return voice[:i+2]
    if not set(voice[i+2::2]) <= {0xc6, 0xc7}:
        return None
    if extra:
        return voice[:i+1] + bytes([voice[i+1] - extra])
    return voice[:i+2]


def _single_pass(group):
    """Reduce only complete, simultaneous repeats in every active channel."""
    common = gcd(*(len(v)//2 for v in group))
    for count in range(min(64, common), 1, -1):
        if common % count:
            continue
        once = tuple(v[:len(v)//count] for v in group)
        if all(unit * count == v for unit, v in zip(once, group)):
            return once
    return group


def _channel_digest(voice):
    # Once a part ends on a rest, splitting that rest into further rests
    # or ties is immaterial. Keep its total time and every preceding event.
    rest = len(voice)
    for i in range(len(voice)-2, -1, -2):
        if voice[i] == 0xc7:
            rest = i
        elif voice[i] != 0xc6:
            break
    total = sum(voice[rest+1::2])
    return sha256(voice[:rest] + b"\xff" + total.to_bytes(4, "little")).digest()


def fingerprints(voices):
    """Return an opaque signature of the full intro and one verified loop."""
    if len(voices) not in (8, 16) or sum(map(len, voices)) > 131072:
        return ()
    for voice in voices:
        if not voice:
            continue
        events, durations = voice[::2], voice[1::2]
        if (len(voice) % 2 or min(events) < 0x80 or max(events) >= 0xda
                or not min(durations) or max(durations) >= 128):
            return ()
    active = [v for v in voices[-8:] if v]
    if len(active) < 2:
        return ()
    lengths = [sum(v[1::2]) for v in active]
    span = min(lengths)
    group = [_trim(v, n, span) for v, n in zip(active, lengths)]
    if None in group:
        return ()
    group = _single_pass(group)
    # Insist on independent material even after removing extra passes.
    # A doubled part, drum track or an intro alone cannot pass.
    lines = set()
    for voice in group:
        pitched = bytes(n for n in voice[::2] if n < 0xc6)
        if len(pitched) >= 24 and len(set(pitched)) >= 5:
            lines.add(bytes((n - pitched[0]) % 12 for n in pitched))
    if len(lines) < 2 or sum(map(len, lines)) < 128:
        return ()
    sections = [tuple(v for v in voices[:-8] if v), group]
    digest = sha256(b"SMW-loop-complete-v1\0")
    for section in sections:
        digest.update(bytes([len(section)]))
        for token in sorted(_channel_digest(v) for v in section):
            digest.update(token)
    return (digest.hexdigest(),)

"""Read-only SMW music detection. No ROM data leaves the PC."""
from __future__ import annotations

from concurrent.futures import Future
from dataclasses import dataclass, field
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import queue
import re
import struct
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from smw_live_rom import local_candidate
from smw_bank_titles import BankTitles, STRATEGY as BANK_STRATEGY
from smw_music_banks import FixedBanks
from smw_legacy_music import LegacyMusic, read_alternate_amk, read_legacy
from smw_music_score import score_keys
from smw_music_verified import SequenceCatalog, resolve as verified_match, STRATEGY as VERIFIED_MUSIC
from smw_music_patterns import TITLE_ONLY, title_only
from smw_music_stock_variants import read_stock_variant
from smw_stock_music import OriginalMusic, original_music, stock_song, is_stock_song, verified_stock_title

CATALOG_URL = (
    "https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/"
    "music-index-latest/SMWCentralSequences.json.gz"
)
MAX_ROM = 8 * 1024 * 1024  # Expanded SA-1 ROMs. AMK data is in the first 4 MiB.
MAX_COMPRESSED = 5 * 1024 * 1024
MAX_JSON = 16 * 1024 * 1024
# This internal (room, level) marker cannot collide with playable level zero.
AMK_OVERWORLD_CONTEXT = (-1, -1)
AMK_TITLE_CONTEXT = (-2, -2)
# No verified song number. Never use this marker for a ROM-slot lookup.
AUDIO_ONLY_SLOT = 0


class UnsupportedMusicDriver(ValueError):
    """A recognized ROM layout without a verifiable music engine."""

    def __init__(self, rom):
        super().__init__("This game's music needs audio identification.")
        self.digest = hashlib.sha256(rom).hexdigest()


# Operand sizes for fixed-length AddmusicK commands seen before the first
# note. Stop on durations, loops and unknown commands rather than scanning
# raw data for E0, which could also be a parameter or part of a pointer.
_INTRO_ARGS = {
    0xDA: 1, 0xDB: 1, 0xDC: 2, 0xDE: 3, 0xDF: 0,
    0xE2: 1, 0xE4: 1, 0xE7: 1, 0xED: 2, 0xEE: 1, 0xEF: 3,
    0xF0: 0, 0xF1: 3, 0xF3: 2, 0xF4: 1, 0xF6: 2, 0xF8: 1, 0xF9: 2,
}


def _initial_master_volume(data: bytes, base: int, tables: list[int]) -> int | None:
    """Locate only the opening global volume operand in the first channel."""
    start = max(tables) + 16
    offsets = [address - base for address in struct.unpack_from("<8H", data, tables[0])
               if address]
    if not offsets or min(offsets) != start or max(offsets) >= len(data):
        return None
    end = min((offset for offset in offsets if offset > start), default=len(data))
    pos = start
    while pos < end:
        opcode = data[pos]
        if opcode == 0xE0:
            return pos + 1 if pos + 1 < end else None
        if opcode == 0xFA and pos + 2 < end:
            # Allow standard two-argument extensions and the short AMK setup
            # flag. Longer flag sequences must not be mistaken for commands.
            if data[pos+1] > 4 and data[pos+1:pos+3] != b"\x06\x01":
                return None
            pos += 3
        elif opcode in _INTRO_ARGS:
            pos += 1 + _INTRO_ARGS[opcode]
        else:
            return None
    return None


def song_keys(data: bytes, base: int) -> tuple[str, ...]:
    """Prefer exact data, relocation and volume edits over score matches.

    SPC dumps pad to the sample directory boundary. Keep all significant
    bytes, including instruments. Only adjust pointers into this same song.
    Use the same key order on the catalog builder and in the tracker.
    """
    data = data.rstrip(b"\0")
    if len(data) < 64 or base < 0x800 or base + len(data) > 0x10000:
        return ()
    exact = hashlib.sha256(data).hexdigest()
    key = bytearray(data)
    # A one-shot song ends its phrase list with a null word. Only looping
    # songs have the extra pointer after the repeat marker.
    repeat = next((pos for pos in (2, 4) if data[pos:pos+2] == b"\xff\x00"), None)
    one_shot = data[2:4] == b"\0\0"
    if (repeat is None and data[4:6] == b"\xc0\x01"
            and int.from_bytes(data[6:8], "little") in (base, base + 2)):
        repeat = 4
    if repeat is None and not one_shot:
        return (exact,)
    phrase_end = 2 if one_shot else repeat
    header_size = 4 if one_shot else phrase_end + 4
    tables = [int.from_bytes(data[p:p+2], "little") - base for p in range(0, phrase_end, 2)]
    if any(start < header_size or start + 16 > len(data) for start in tables):
        return (exact,)

    def adjust(pos):
        if pos + 1 < len(data):
            target = int.from_bytes(data[pos:pos+2], "little") - base
            if 0 <= target <= len(data) + 1:
                key[pos:pos+2] = target.to_bytes(2, "little")
                return True
        return False

    for pos in range(0, phrase_end, 2):
        adjust(pos)
    if not one_shot:
        adjust(phrase_end + 2)
    for start in tables:
        for pos in range(start, start + 16, 2):
            adjust(pos)
    # Loop/subroutine and remote-command pointers in channel streams.
    cursor = max(tables) + 16
    # An operand (for example FC just before a loop) may itself look
    # like an opcode. Never relocate two overlapping operands.
    next_event = len(data)
    for event in reversed(list(re.finditer(b"[\xe9\xfc]", data[cursor:]))):
        pos = event.start() + cursor + 1
        if pos + 1 < next_event and adjust(pos):
            next_event = pos - 1
    relative = hashlib.sha256(b"AMK-relative-v1\0" + key).hexdigest()
    scores = score_keys(bytes(data), base, tables)
    volume = _initial_master_volume(data, base, tables)
    if volume is None:
        return (exact, relative) + scores
    # Keep this in its own namespace so an edited song cannot outrank a
    # full match or resolve to one of two different submissions by accident.
    key[volume] = 0
    adjusted = hashlib.sha256(b"AMK-initial-volume-v1\0" + key).hexdigest()
    return (exact, relative, adjusted) + scores


def _pc(address, sa1=False):
    if not address & 0x8000:
        raise ValueError("Invalid LoROM pointer")
    bank = address >> 16
    if sa1:
        # AddmusicK's PCToSNES emits $00-$3F and $80-$BF for the first and
        # second 2 MiB respectively. The high banks aren't LoROM mirrors.
        if bank & 0x40:
            raise ValueError("Unsupported SA-1 song pointer")
        if bank >= 0x80:
            bank -= 0x40
    return (bank & 0x7f) * 0x8000 + (address & 0x7fff)


def read_rom(rom: bytes):
    """Recognize stock music, earlier Addmusic drivers and AddmusicK layouts."""
    if len(rom) % 32768 == 512:
        rom = rom[512:]
    if len(rom) > MAX_ROM or len(rom) % 32768 or len(rom) < 0x78000:
        raise ValueError("This ROM does not use a supported music layout.")
    sa1 = rom[0x7fd5] == 0x23
    data_end = min(len(rom), 0x400000)
    standard = rom[0x7fd5] in (0x20, 0x30, 0x23)
    if standard and (sa1 or len(rom) <= data_end) and rom[0x70000:0x70004] == b"@AMK":
        try:
            return _read_amk(rom, sa1, data_end)
        except ValueError:
            layout = read_alternate_amk(rom, song_keys)
            if layout is None:
                raise
            return hashlib.sha256(rom).hexdigest(), layout
    layout = original_music(rom) if len(rom) <= data_end else None
    layout = layout or read_stock_variant(rom) or read_legacy(rom, song_keys) or read_alternate_amk(rom, song_keys)
    if layout is not None:
        return hashlib.sha256(rom).hexdigest(), layout
    if not standard:
        if hashlib.sha256(rom).hexdigest() == "43b8806471e12c84ace6eeeea121832288945ed6d6fecfc0f43781c3b4e13e81":
            raise ValueError("Mario's Treasure Hunt was patched without its required header. Rebuild it from the original ROM and IPS patch.")
        raise ValueError("This ROM does not use a supported music layout.")
    if not sa1 and len(rom) > data_end:
        raise ValueError("LoROM music detection supports ROMs up to 4 MiB.")
    # Xka Shack streams one video soundtrack. Verify the player AND the
    # stream before using the embedded credits. It has no SMW slot table.
    if (len(rom) == 0x400000
            and hashlib.sha256(rom[:0x565]).hexdigest() == "b2d8113b2e6db72daf31ecb2d923390e2a8de01656efb4379358594071879ed6"
            and hashlib.sha256(rom[0x8000:]).hexdigest() == "57e04ec341800c05995cb58fa4d885cbd8c785b6d89f081301e47d5912f41a2c"):
        return hashlib.sha256(rom).hexdigest(), LegacyMusic({1: ()}, "", embedded=True)
    raise UnsupportedMusicDriver(rom)


def _read_amk(rom, sa1, data_end):
    # Formats 0 and 1 use the same song pointer and upload header. Still
    # require the live selector and verified block lengths for either one.
    if rom[0x70004] not in (0, 1):
        raise UnsupportedMusicDriver(rom)
    ptr = _pc(int.from_bytes(rom[0x70008:0x7000b], "little"), sa1)
    driver = rom[0x70020:min(ptr, 0x73000)]
    if b"\x8f\x00\xb0\x7f" not in driver or b"\xcf\x00\xb0\x7f" not in driver:
        raise UnsupportedMusicDriver(rom)
    slots = {}
    for i in range(256):
        pos = ptr + 3 * i
        if pos + 3 > data_end:
            raise ValueError("Incomplete AddmusicK song table.")
        address = int.from_bytes(rom[pos:pos+3], "little")
        if address == 0xffffff:
            break
        if not address:
            continue
        start = _pc(address, sa1)
        if start < 8 or start + 4 > data_end or rom[start-8:start-4] != b"STAR":
            continue
        size, inverse, length, base = struct.unpack_from("<HHHH", rom, start - 4)
        if (size ^ inverse != 65535 or size != length + 3
                or start + 4 + length > data_end):
            continue
        keys = song_keys(rom[start+4:start+4+length], base)
        if keys:
            slots[i] = keys
    if not slots:
        raise UnsupportedMusicDriver(rom)
    return hashlib.sha256(rom).hexdigest(), slots


def details_url(submission):
    value = str(submission)
    return ("https://www.smwcentral.net/?p=section&a=details&id=" + value
            if re.fullmatch(r"[1-9][0-9]{0,9}", value) else "")


def load_catalog(raw, *, allow_preview=False):
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        decoded = stream.read(MAX_JSON + 1)
    if len(decoded) > MAX_JSON:
        raise ValueError("Oversized song index")
    data = json.loads(decoded)
    if data.get("schema") != 1 or not isinstance(data.get("tracks"), list):
        raise ValueError("Unsupported song index")
    catalog = SequenceCatalog()
    disputed = set()
    for keys, sid, title, author, member in data["tracks"]:
        if not details_url(sid) or not title or not isinstance(keys, list):
            continue
        track = dict(title=str(title)[:160], author=str(author)[:160],
                     submission_id=str(sid), submission_url=details_url(sid),
                     spc_filename=str(member)[:300], strategy="ROM sequence")
        # Search lists submissions even when their keys are ambiguous or absent.
        # Reuse the metadata object without changing ROM matching decisions.
        if isinstance(title, str) and title.strip():
            catalog.search_tracks.append(track)
        for key in keys:
            if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
                continue
            if not isinstance(title, str) or len(title) > 160:
                disputed.add(key)  # A truncated shared prefix is not title consensus.
            catalog.add(key, track, disputed)
    if not catalog:
        raise ValueError("Empty song index")
    # A shared exact key is never a unique listening link. Preserve all
    # competing metadata, including multiple members of one submission.
    ambiguous = {k: [] for k, value in catalog.items()
                 if value is None and k not in catalog.agreed and k not in disputed}
    if ambiguous:
        from smw_music_editions import exact_album_member, same_work
        for keys, sid, title, _, member in data["tracks"]:
            if not isinstance(keys, list) or not details_url(sid) or not title:
                continue
            for key in keys:
                if isinstance(key, str) and key in ambiguous:
                    ambiguous[key].append(dict(submission_id=str(sid), title=str(title),
                                               spc_filename=str(member)))
        for key, tracks in ambiguous.items():
            if match := same_work(tracks) or exact_album_member(tracks):
                catalog.agreed[key] = match["title"]
    catalog.attach(data, allow_preview)
    return catalog


# Two older arrangements of Kirby 64's Rock Star Select. Match the full
# score (every channel and duration), independent of the hack and slot.
# The public submission is a different port of the same song. Require
# both its normalized fingerprint and its ID before offering playback.
_ROCK_STAR_SELECT = ("5a9389c0184bbf5783d4e26cc66563b28f382a7603ad21947adab938c6874695", "25958")
_ALTERNATE_SCORES = {
    "7f553e4545ca266cd60853cba116530458d6bb3dd95945b2432f5dbc5b81fe80": _ROCK_STAR_SELECT,
    "1b58723404c87632784280642d875498b5f388b4bb5a37d809bbca2f6f026582": _ROCK_STAR_SELECT,
}


def lookup(keys, catalog):
    if not catalog:
        return None
    if stock := stock_song(keys):
        return stock
    # A direct match or ambiguity always takes precedence over a related port.
    for key in keys:
        if key in catalog:
            if catalog[key] is not None:
                return catalog[key]
            # Multiple ports can agree on a title without establishing a link.
            agreed = getattr(catalog, "agreed", {})
            return title_only(agreed.get(key))
    for key in keys:
        if reference := _ALTERNATE_SCORES.get(key):
            target, sid = reference
            track = catalog.get(target)
            if track and track.get("submission_id") == sid:
                # The online port's author and SPC filename do not describe
                # the version in the game. Only use its title and listen link.
                return dict(title=track["title"], submission_id=sid,
                            submission_url=details_url(sid), strategy="Alternate ROM arrangement")
    match = verified_match(keys, catalog)
    if match and not match.get("submission_id"):
        original = verified_stock_title(match["title"].removeprefix("Super Mario World - "))
        if original and original["title"] == match["title"]:
            return original
    if not match:
        from smw_stock_cues import stock_cue
        return stock_cue(keys)
    return match


def fetch_catalog():
    url = os.environ.get("SMW_STREAM_TRACKER_SEQUENCES_URL", CATALOG_URL)
    if not url.startswith("https://"):
        raise ValueError("The sequence catalog needs HTTPS.")
    with urlopen(Request(url, headers={"User-Agent": "SMWStreamTracker"}), timeout=12) as r:
        payload = r.read(MAX_COMPRESSED + 1)
    if len(payload) > MAX_COMPRESSED:
        raise ValueError("Oversized song index")
    return load_catalog(payload, allow_preview=True)


class PreviewCatalog(SequenceCatalog):
    """Identifies a packaged test snapshot, so it never replaces a live catalog."""


def _preview_catalog(service):
    # Only explicitly packaged preview EXEs contain this resource. Never trust
    # an arbitrary file next to an installation or in the working directory.
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle or not service or "SMW_STREAM_TRACKER_SEQUENCES_URL" in os.environ:
        return None
    path = Path(bundle) / "music_preview" / "SMWCentralSequences.json.gz"
    if not path.is_file():
        return None
    from smwc_music_index import fetch_cloud_music_catalog_status
    # The preview still requires a working online SMW Central music service.
    fetch_cloud_music_catalog_status(service)
    with path.open("rb") as stream:
        raw = stream.read(MAX_COMPRESSED + 1)
    if len(raw) > MAX_COMPRESSED:
        raise ValueError("Oversized preview catalog")
    return PreviewCatalog(load_catalog(raw, allow_preview=True))


class _FileAnalysis(tuple):
    """Keep the (digest, layout) interface and reuse the worker's single read."""

    def __new__(cls, parsed, rom):
        analysis = super().__new__(cls, parsed)
        analysis.rom = rom
        return analysis


def _read_file(path, expected=""):
    with Path(path).open("rb") as handle:
        rom = handle.read(MAX_ROM + 513)
    if expected and hashlib.sha256(rom).hexdigest() != expected:
        raise ValueError("This file differs from the mapped ROM revision.")
    return rom


def analyze_file(path, expected=""):
    from smw_music_preindex import preindexed

    rom = _read_file(path, expected)
    return _FileAnalysis(preindexed(rom) or read_rom(rom), rom)


@dataclass
class _ArrangementCheck:
    """Publish exact hits first. The same scanner completes the optional pass."""
    scan: tuple
    catalog: dict
    matches: Future = field(default_factory=Future)


def _unmatched(layout, catalog):
    from smw_music_candidates import rows
    from smw_music_amm import STOCK_BY_DIGEST
    from smw_music_amk_variants import STOCK_BY_DIGEST as VARIANT_STOCK

    # Never let another occurrence bypass an exact or ambiguous key.
    # Single-key banks can supply a title but no verified arrangement.
    wanted, skip = set(), set()
    for keys in rows(layout):
        if (keys[0] in STOCK_BY_DIGEST or keys[0] in VARIANT_STOCK
                or any(k in catalog for k in keys) or lookup(keys, catalog)):
            skip.add(keys[0])
        elif len(keys) >= 2:
            wanted.add(keys[0])
    return wanted - skip


def _find_arrangements(rom, candidate, result, catalog, unknown):
    from smw_music_arrangements import find_arrangements

    digest, layout = result
    if rom is None:
        # A changed catalog can resolve a new track long after the file was
        # parsed. Recheck the entire revision before reusing its selectors.
        rom = _read_file(*candidate)
        content = memoryview(rom)[512:] if len(rom) % 32768 == 512 else rom
        if hashlib.sha256(content).hexdigest() != digest:
            return {}
    matches = find_arrangements(rom, layout, catalog)
    return {key: track for key, track in matches.items()
            if key in unknown and isinstance(track, dict) and track.get("title")
            and (details_url(track.get("submission_id")) or is_stock_song(track)
                 or (track.get("strategy") == TITLE_ONLY and title_only(track["title"]) == track))}


def _context(worker):
    if worker is None or worker.stop_event.is_set():
        return None
    candidate = local_candidate(worker)
    if not candidate:
        return None
    return id(worker), worker.previous_rom_path, candidate


class GameMusic:
    """One in-memory online index and one active ROM. Tick from the Tk thread."""

    def __init__(self, preview_service=None):
        self.preview_service = preview_service
        self.bank_titles = BankTitles()
        self.audio = None
        self.context = self.digest = None
        self.audio_only = False
        self.slots = {}
        self.valid_slots = frozenset()
        self.catalog = {}
        self._resolved = None
        self._arranging = self._arranged_catalog = None
        self._arrangements = {}
        self.pending = False
        self.inbox = queue.SimpleQueue()
        self.refresh_at = self.retry_at = 0
        self.index_error = ""
        self.message = "Start a supported SMW hack to see its music."

    def _download(self):
        try:
            catalog = fetch_catalog()
            if (getattr(self.catalog, "published", False)
                    and isinstance(catalog, SequenceCatalog) and not catalog.published):
                # A server rollback cannot bring withdrawn test labels back.
                catalog.verified = {}
                catalog.preview = False
                catalog.published = True
            return catalog, ""
        except HTTPError as exc:
            if exc.code != 404:
                return None, f"Song index request failed (HTTP {exc.code}). Retrying in a minute."
            if not self.catalog or isinstance(self.catalog, PreviewCatalog):
                if isinstance(self.catalog, PreviewCatalog):
                    from smwc_music_index import fetch_cloud_music_catalog_status
                    fetch_cloud_music_catalog_status(self.preview_service)
                    return self.catalog, ""
                snapshot = _preview_catalog(self.preview_service)
                if snapshot:
                    return snapshot, ""
            return None, "The game music index hasn’t been published yet. Use Identify What's Playing for audio."

    def _needs_sequence_index(self, slots):
        # Verified original banks use built-in names. If the audio catalog
        # is already online, don't delay them for an unrelated index download.
        built_in = isinstance(slots, OriginalMusic) or getattr(slots, "embedded", False)
        return not (built_in and self.audio and self.audio.online)

    def _scan(self, context, refresh, parsed=None):
        result, catalog, error = parsed, None, ""
        rom = None
        if result is None:
            try:
                analysis = analyze_file(*context[2])
                # Only send the digest and selectors to Tk.
                result, rom = tuple(analysis), getattr(analysis, "rom", None)
            except UnsupportedMusicDriver as exc:
                # Keep the verified ROM identity, never infer an AMK slot.
                # The audio service has its own index and needs no ROM catalog.
                self.inbox.put((context, (exc.digest, None), None, ""))
                return
            except ValueError as exc:
                error = str(exc)
            except (OSError, OverflowError):
                error = "Set the local ROM path in Game Library to identify songs."
        if result and self.bank_titles.refresh(result[1]) and parsed is None:
            # Show the direct title as soon as the small bank catalog arrives.
            # A due general catalog will refresh on the following tick.
            self.inbox.put((context, result, None, ""))
            return
        if result and refresh and self._needs_sequence_index(result[1]):
            try:
                catalog, error = self._download()
            except (ValueError, gzip.BadGzipFile, EOFError):
                error = "The game music index is invalid. Retrying in a minute."
            except Exception:
                error = "Couldn’t reach the music service. Check your connection. Retrying in a minute."
        # An unchanged hourly refresh needs neither another ROM read nor
        # another matching pass. Keep preview and live indexes distinct.
        if catalog and type(catalog) is type(self.catalog) and catalog == self.catalog:
            catalog = self.catalog
        scan = (context, result, catalog, error)
        index = catalog or self.catalog
        if (not result or not index or (error and isinstance(index, PreviewCatalog))
                or (parsed is not None and index is self._arranged_catalog)):
            self.inbox.put(scan)
            return
        try:
            unknown = _unmatched(result[1], index)
        except Exception:
            unknown = set()
        if not unknown:
            self.inbox.put(scan)
            return
        check = _ArrangementCheck(scan, index)
        self.inbox.put(check)
        try:
            matches = _find_arrangements(rom, context[2], result, index, unknown)
        except Exception:
            # A missing optional resource or a changed file leaves normal
            # community and audio lookup available for unresolved slots.
            matches = {}
        check.matches.set_result(matches)

    def tick(self, worker):
        current = _context(worker)
        now = time.monotonic()
        if self.context != current:
            self.context = current
            if self._arranging is not None:
                self._arranging = None
                self.pending = False
            self._arranged_catalog = None
            self._arrangements = {}
            self.audio_only = False
            self.slots = {}
            self.valid_slots = frozenset()
            self._resolved = None
            self.digest = None
            self.retry_at = 0
            self.index_error = ""
            self.message = "Reading the game's music…"
        if not self.inbox.empty():
            update = self.inbox.get()
            check = update if isinstance(update, _ArrangementCheck) else None
            context, result, catalog, error = check.scan if check else update
            self._arranging = check if current == context else None
            self.pending = self._arranging is not None
            if catalog:
                self.catalog = catalog
                self.refresh_at = now + (60 if isinstance(catalog, PreviewCatalog) else 3600)
            elif error and result and isinstance(self.catalog, PreviewCatalog):
                self.catalog = {}
                self.refresh_at = 0
            if self.catalog is not self._arranged_catalog:
                self._arranged_catalog = None
                self._arrangements = {}
            if current == context:
                self.audio_only = bool(result and result[1] is None)
                if result:
                    self.digest, self.slots = result
                    if self.audio_only:
                        self.slots = {}
                    self.valid_slots = (self.slots.level_slots if isinstance(self.slots, (OriginalMusic, LegacyMusic))
                                        else frozenset(self.slots))
                else:
                    self.digest, self.slots = None, {}
                    self.valid_slots = frozenset()
                self.message = error
                self.index_error = error if result and not self.catalog else ""
                self.retry_at = now + (60 if error else 0)
        check = self._arranging
        if check and check.matches.done():
            context, (digest, layout), _, _ = check.scan
            if (current == context and self.digest == digest
                    and self.slots is layout and self.catalog is check.catalog):
                self._arrangements = check.matches.result()
                self._arranged_catalog = check.catalog
                self._resolved = None
            self._arranging = None
            self.pending = False
        if current is None:
            if worker is not None:
                worker.amk_tracking_enabled = False
                worker.audio_only_music = False
                worker.legacy_music = None
                worker.music_sa1 = False
            self.message = ("A matching local SMW ROM is needed for game music."
                            if worker and getattr(worker, "previous_rom_path", None)
                            else "Start a supported SMW hack to see its music.")
            return None
        # A held song needs no more index requests. Defer any due background
        # refresh until the goal, a map return or a different level.
        holding_song = (self.digest and self.catalog
                        and getattr(worker, "_amk_held_level", None) is not None)
        if (not self.audio_only and not self.pending and not holding_song and now >= self.retry_at
                and (not self.digest or (self.bank_titles.retry_at and self.bank_titles.due(self.slots))
                     or (now >= self.refresh_at and self._needs_sequence_index(self.slots)))):
            self.pending = True
            parsed = (self.digest, self.slots) if self.digest else None
            threading.Thread(target=self._scan, args=(current, now >= self.refresh_at, parsed),
                             name="Game music scan", daemon=True).start()
        worker.legacy_music = self.slots if isinstance(self.slots, LegacyMusic) else None
        worker.original_music_map = getattr(self.slots, "submaps", None)
        worker.original_music_map_slots = getattr(self.slots, "map_slots", OriginalMusic.map_slots)
        worker.music_submap_offset = getattr(self.slots, "submap_offset", 0x1F11)
        worker.music_sa1 = getattr(self.slots, "sa1", False)
        worker.original_music_title = getattr(self.slots, "title_slot", 0)
        worker.music_audio_title = getattr(self.slots, "audio_title", False)
        worker.amk_song_slots = self.valid_slots
        worker.audio_only_music = self.audio_only
        worker.amk_tracking_enabled = bool(self.digest)
        if not self.digest:
            return None
        if not self.audio_only and not self.catalog:
            self.message = self.index_error or "Checking the game music index…"
        identity = worker.current_amk_identity
        if not identity:
            self._resolved = None
            if getattr(worker, "_amk_finished_level", None) is not None:
                self.message = "Level clear. Waiting for the overworld or next level…"
                return None
            if not self.catalog and self.retry_at > now:
                return None
            self.message = ("Live music is unavailable on this connection."
                            if getattr(worker, "_amk_unavailable", False)
                            else "Waiting for the next room or music change…")
            return None
        slot, room, level = identity
        overworld = identity[1:] == AMK_OVERWORLD_CONTEXT
        title_screen = identity[1:] == AMK_TITLE_CONTEXT
        if not self._valid_slot(identity) or not (title_screen or overworld or (0 <= level <= 511 and 0 <= room <= 65535)):
            self._resolved = None
            self.message = "Waiting for overworld music…" if overworld else "Waiting for level music…"
            return None
        song = self._song(identity)
        if song:
            self.message = song["title"]
        elif self.uses_audio_only(identity):
            self.message = ("Checking game audio…" if self.audio and self.audio.enabled
                            else "Enable automatic listening or use Identify What's Playing.")
        elif self._arranging is not None:
            self.message = "Checking alternate arrangements…"
        elif self.catalog:
            self.message = f"No verified match for slot {slot:02X}. Try audio identification."
        title = str(worker.current_hack_record.get("title") or worker.current_hack_title or "SMW hack")
        shared_song = None
        if song:
            if song.get("strategy") == "Stock SMW":
                shared_song = {"title": song["title"], "stock": True}
            elif song.get("strategy") == "Embedded soundtrack":
                shared_song = {"title": song["title"], "embedded": True}
            elif (song.get("strategy") in (BANK_STRATEGY, TITLE_ONLY, VERIFIED_MUSIC)
                  and not song.get("submission_id")):
                shared_song = {"title": song["title"], "bank": True}
            else:
                shared_song = {k: song[k] for k in ("title", "submission_id")}
        state = {"hack": title.strip()[:160], "rom": self.digest[:16], "level": level,
                 "room": room, "slot": slot, "song": shared_song}
        if overworld:
            state.update(overworld=True, level=0, room=0)
        elif title_screen:
            state.update(title_screen=True, level=0, room=0)
        return state

    def uses_audio_only(self, identity):
        """Keep unverified selectors local to one visit, even in a readable game."""
        return self.audio_only or (
            isinstance(self.slots, LegacyMusic) and identity is not None and identity[0] == AUDIO_ONLY_SLOT
        ) or (
            isinstance(self.slots, OriginalMusic)
            and (identity == (AUDIO_ONLY_SLOT, *AMK_OVERWORLD_CONTEXT)
                 or (getattr(self.slots, "audio_title", False)
                     and identity == (AUDIO_ONLY_SLOT, *AMK_TITLE_CONTEXT)))
        )

    def _valid_slot(self, identity):
        slot = identity[0]
        if self.uses_audio_only(identity):
            return slot == AUDIO_ONLY_SLOT
        if isinstance(self.slots, LegacyMusic):
            if self._room_bank(identity):
                return bool(self.sequence(identity))
            return self.slots.accepts(slot, self.map_bank(identity), identity[1:] == AMK_TITLE_CONTEXT)
        return 0 < slot < 255

    @staticmethod
    def map_bank(identity):
        return identity[1:] in (AMK_OVERWORLD_CONTEXT, AMK_TITLE_CONTEXT)

    def _room_bank(self, identity):
        return (isinstance(self.slots, LegacyMusic) and not self.map_bank(identity)
                and getattr(self.slots.songs, "room_overrides", None) is not None)

    def sequence(self, identity):
        """Only return keys from the active bank, including for shared matches."""
        if self._room_bank(identity):
            return self.slots.songs.room_keys(identity[1], identity[0])
        if isinstance(self.slots, LegacyMusic):
            return self.slots.keys(identity[0], self.map_bank(identity), identity[1:] == AMK_TITLE_CONTEXT)
        if isinstance(self.slots, dict):
            return self.slots.get(identity[0], ())
        return ()

    def _direct(self, identity):
        slot = identity[0]
        if isinstance(self.slots, OriginalMusic):
            return self.slots.resolve(slot, self.map_bank(identity))
        if isinstance(self.slots, LegacyMusic):
            if isinstance(self.slots.songs, FixedBanks):
                # A room upload can replace the normal level bank entirely.
                keys = self.sequence(identity)
                return lookup(keys, self.catalog) or self.bank_titles.resolve(keys)
            if self.slots.embedded:
                return {"title": "Xka Shack soundtrack · Rick Astley", "strategy": "Embedded soundtrack"}
            stock = self.slots.stock(slot, self.map_bank(identity), identity[1:] == AMK_TITLE_CONTEXT)
            if stock:
                return stock
        keys = self.sequence(identity)
        match = lookup(keys, self.catalog) if self.catalog else stock_song(keys)
        if (not match and keys and self._arranged_catalog is self.catalog
                and not any(key in self.catalog for key in keys)):
            return self._arrangements.get(keys[0])
        return match

    def _song(self, identity):
        if self.uses_audio_only(identity):
            return (self.audio.recalled(identity) or {}) if self.audio else {}
        if isinstance(getattr(self.slots, "songs", None), FixedBanks):
            # The bank catalog refreshes separately. Never reuse a cached
            # miss or a withdrawn label from the general sequence catalog.
            direct = self._direct(identity)
            if direct:
                return dict(direct)
            return (self.audio.recalled(identity) or {}) if self.audio else {}
        # The worker confirms the slot in each new area. When the same song
        # continues, reuse its catalog lookup across rooms and UI consumers.
        slot, _, level = identity
        if not self.catalog and self.audio is not None and self.audio.online:
            # We still have an online service. Original tracks can be named
            # by their ROM signatures while the sequence service recovers.
            return self._direct(identity) or self.audio.recalled(identity) or {}
        key = (self.digest, slot, level)
        cached = self._resolved
        if cached is None or cached[0] != key or cached[1] is not self.catalog:
            match = self._direct(identity) if self.catalog else None
            cached = (key, self.catalog, match or {})
            self._resolved = cached
        if not cached[2] and self.audio is not None and self._arranging is None:
            return self.audio.recalled(identity) or {}
        return dict(cached[2])

    def current(self, worker):
        """Recheck the live identity at redemption time, even between UI polls."""
        if not self.digest or self.context != _context(worker) or not worker.amk_tracking_enabled:
            return {}
        identity = worker.current_amk_identity
        if not identity or not self._valid_slot(identity):
            return {}
        return self._song(identity)

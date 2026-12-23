"""Read-only AddmusicK song detection. No ROM data leaves the PC."""
from __future__ import annotations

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
from smw_music_score import score_keys
from smw_stock_music import OriginalMusic, original_music, stock_song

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
    """Recognize verified original US music or LoROM/SA-1 AddmusicK v0."""
    if len(rom) % 32768 == 512:
        rom = rom[512:]
    if (len(rom) > MAX_ROM or len(rom) % 32768 or len(rom) < 0x78000
            or rom[0x7fd5] not in (0x20, 0x30, 0x23)):
        raise ValueError("This ROM does not use a supported music layout.")
    sa1 = rom[0x7fd5] == 0x23
    data_end = min(len(rom), 0x400000)
    if not sa1 and len(rom) > data_end:
        raise ValueError("LoROM music detection supports ROMs up to 4 MiB.")
    if rom[0x70000:0x70005] != b"@AMK\0":
        original = original_music(rom)
        if original:
            return hashlib.sha256(rom).hexdigest(), original
        raise ValueError("Unsupported music driver. Try Identify What's Playing.")
    ptr = _pc(int.from_bytes(rom[0x70008:0x7000b], "little"), sa1)
    driver = rom[0x70020:min(ptr, 0x73000)]
    if b"\x8f\x00\xb0\x7f" not in driver or b"\xcf\x00\xb0\x7f" not in driver:
        raise ValueError("This hack uses a different music register.")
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
        raise ValueError("No supported music slots were found.")
    return hashlib.sha256(rom).hexdigest(), slots


def details_url(submission):
    value = str(submission)
    return ("https://www.smwcentral.net/?p=section&a=details&id=" + value
            if re.fullmatch(r"[1-9][0-9]{0,9}", value) else "")


def load_catalog(raw):
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        decoded = stream.read(MAX_JSON + 1)
    if len(decoded) > MAX_JSON:
        raise ValueError("Oversized song index")
    data = json.loads(decoded)
    if data.get("schema") != 1 or not isinstance(data.get("tracks"), list):
        raise ValueError("Unsupported song index")
    catalog = {}
    for keys, sid, title, author, member in data["tracks"]:
        if not details_url(sid) or not title or not isinstance(keys, list):
            continue
        track = dict(title=str(title)[:160], author=str(author)[:160],
                     submission_id=str(sid), submission_url=details_url(sid),
                     spc_filename=str(member)[:300], strategy="ROM sequence")
        for key in keys:
            if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
                continue
            previous = catalog.setdefault(key, track)
            if previous is not None and previous["submission_id"] != str(sid):
                catalog[key] = None  # Ambiguous ports must fall back to audio.
    if not catalog:
        raise ValueError("Empty song index")
    return catalog


def lookup(keys, catalog):
    if not catalog:
        return None
    # A collision at a stronger key must not fall through to a weaker one.
    return stock_song(keys) or next((catalog[key] for key in keys if key in catalog), None)


def fetch_catalog():
    url = os.environ.get("SMW_STREAM_TRACKER_SEQUENCES_URL", CATALOG_URL)
    if not url.startswith("https://"):
        raise ValueError("The sequence catalog needs HTTPS.")
    with urlopen(Request(url, headers={"User-Agent": "SMWStreamTracker"}), timeout=12) as r:
        payload = r.read(MAX_COMPRESSED + 1)
    if len(payload) > MAX_COMPRESSED:
        raise ValueError("Oversized song index")
    return load_catalog(payload)


class PreviewCatalog(dict):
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
    return PreviewCatalog(load_catalog(raw))


def analyze_file(path, expected=""):
    with Path(path).open("rb") as handle:
        rom = handle.read(MAX_ROM + 513)
    if expected and hashlib.sha256(rom).hexdigest() != expected:
        raise ValueError("This file differs from the mapped ROM revision.")
    return read_rom(rom)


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
        self.audio = None
        self.context = self.digest = None
        self.slots = {}
        self.valid_slots = frozenset()
        self.catalog = {}
        self._resolved = None
        self.pending = False
        self.inbox = queue.SimpleQueue()
        self.refresh_at = self.retry_at = 0
        self.message = "Start a supported SMW hack to see its music."

    def _download(self):
        try:
            return fetch_catalog(), ""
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

    def _scan(self, context, refresh, parsed=None):
        result, catalog, error = parsed, None, ""
        if result is None:
            try:
                result = analyze_file(*context[2])
            except ValueError as exc:
                error = str(exc)
            except (OSError, OverflowError):
                error = "Set the local ROM path in Game Library to identify songs."
        if result and refresh:
            try:
                catalog, error = self._download()
            except (ValueError, gzip.BadGzipFile, EOFError):
                error = "The game music index is invalid. Retrying in a minute."
            except Exception:
                error = "Couldn’t reach the music service. Check your connection. Retrying in a minute."
        self.inbox.put((context, result, catalog, error))

    def tick(self, worker):
        current = _context(worker)
        now = time.monotonic()
        if self.context != current:
            self.context = current
            self.slots = {}
            self.valid_slots = frozenset()
            self._resolved = None
            self.digest = None
            self.retry_at = 0
            self.message = "Reading the game's music…"
        if not self.inbox.empty():
            context, result, catalog, error = self.inbox.get()
            self.pending = False
            if catalog:
                self.catalog = catalog
                self.refresh_at = now + (60 if isinstance(catalog, PreviewCatalog) else 3600)
            elif error and result and isinstance(self.catalog, PreviewCatalog):
                self.catalog = {}
                self.refresh_at = 0
            if current == context:
                if result:
                    self.digest, self.slots = result
                    self.valid_slots = (self.slots.level_slots if isinstance(self.slots, OriginalMusic)
                                        else frozenset(self.slots))
                else:
                    self.digest, self.slots = None, {}
                    self.valid_slots = frozenset()
                self.message = error
                self.retry_at = now + (60 if error else 0)
        if current is None:
            if worker is not None:
                worker.amk_tracking_enabled = False
            self.message = ("A matching local SMW ROM is needed for game music."
                            if worker and getattr(worker, "previous_rom_path", None)
                            else "Start a supported SMW hack to see its music.")
            return None
        # A held song needs no more index requests. Defer any due background
        # refresh until the goal, a map return or a different level.
        holding_song = (self.digest and self.catalog
                        and getattr(worker, "_amk_held_level", None) is not None)
        if (not self.pending and not holding_song and now >= self.retry_at
                and (not self.digest or now >= self.refresh_at)):
            self.pending = True
            parsed = (self.digest, self.slots) if self.digest else None
            threading.Thread(target=self._scan, args=(current, now >= self.refresh_at, parsed),
                             name="Game music scan", daemon=True).start()
        worker.original_music_map = self.slots.submaps if isinstance(self.slots, OriginalMusic) else None
        worker.original_music_title = self.slots.title_slot if isinstance(self.slots, OriginalMusic) else 0
        worker.amk_song_slots = self.valid_slots
        worker.amk_tracking_enabled = bool(self.digest)
        if not self.digest:
            return None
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
        if not 0 < slot < 255 or not (title_screen or overworld or (0 <= level <= 511 and 0 <= room <= 65535)):
            self._resolved = None
            self.message = "Waiting for overworld music…" if overworld else "Waiting for level music…"
            return None
        song = self._song(identity)
        if song:
            self.message = song["title"]
        elif self.catalog:
            self.message = f"No verified match for slot {slot:02X}. Try audio identification."
        title = str(worker.current_hack_record.get("title") or worker.current_hack_title or "SMW hack")
        shared_song = None
        if song:
            shared_song = ({"title": song["title"], "stock": True}
                           if song.get("strategy") == "Stock SMW"
                           else {k: song[k] for k in ("title", "submission_id")})
        state = {"hack": title.strip()[:160], "rom": self.digest[:16], "level": level,
                 "room": room, "slot": slot, "song": shared_song}
        if overworld:
            state.update(overworld=True, level=0, room=0)
        elif title_screen:
            state.update(title_screen=True, level=0, room=0)
        return state

    def _song(self, identity):
        # The worker confirms the slot in each new area. When the same song
        # continues, reuse its catalog lookup across rooms and UI consumers.
        slot, _, level = identity
        key = (self.digest, slot, level)
        cached = self._resolved
        if cached is None or cached[0] != key or cached[1] is not self.catalog:
            if isinstance(self.slots, OriginalMusic):
                map_bank = identity[1:] in (AMK_OVERWORLD_CONTEXT, AMK_TITLE_CONTEXT)
                match = self.slots.resolve(slot, map_bank) if self.catalog else None
            else:
                match = lookup(self.slots.get(slot, ()), self.catalog)
            cached = (key, self.catalog, match or {})
            self._resolved = cached
        if not cached[2] and self.audio is not None:
            return self.audio.recalled(identity) or {}
        return dict(cached[2])

    def current(self, worker):
        """Recheck the live identity at redemption time, even between UI polls."""
        if not self.digest or self.context != _context(worker) or not worker.amk_tracking_enabled:
            return {}
        identity = worker.current_amk_identity
        if not identity or not 0 < identity[0] < 255:
            return {}
        return self._song(identity)

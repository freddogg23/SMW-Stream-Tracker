"""Prepare local, content-addressed song selectors on the download worker.

Never persist ROM data, titles, audio, links, or cloud responses. The same
verified fingerprint can acquire a name later when the online catalog changes.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from smw_legacy_music import LegacyMusic
from smw_music_am4 import AM4Songs
from smw_music_amk_variants import VariantSongs
from smw_music_amm import AddmusicM
from smw_music_banks import FixedBanks
from smw_music_carol import CarolSongs
from smw_music_stock_variants import AlternateSubmaps, EditedMapEntry, EditedTitle, SA1Stock
from smw_stock_music import OriginalMusic


# Bump the revision whenever the parser's selectors or fingerprints change.
_REVISION = 2
_LIMIT = 256 * 1024
_STOCK = {cls.__name__: cls for cls in (OriginalMusic, SA1Stock, AlternateSubmaps, EditedMapEntry, EditedTitle)}
_KEY = re.compile("[0-9a-f]{64}")


def _path(digest):
    root = Path(os.environ.get("LOCALAPPDATA", ""))
    if not root.is_absolute():
        raise ValueError("Local app storage unavailable")
    return root / "SMWStreamTracker" / "MusicIndex" / (digest + ".idx")


def _encode(layout):
    if isinstance(layout, dict):
        return dict(driver="AMK", songs=layout)
    fields = dict(submaps=list(layout.submaps or ()), title=layout.title_slot)
    if isinstance(layout, OriginalMusic):
        return dict(fields, driver=type(layout).__name__)
    songs = layout.songs
    fields.update(driver=type(songs).__name__, songs=songs, address=layout.slot_address)
    if layout.map_songs is None:
        fields["sa1"] = layout.sa1
        return fields
    fields["maps"] = layout.map_songs
    if isinstance(songs, FixedBanks):
        # None permits the normal bank selector. An empty verified table
        # permits no rooms, so preserve those two states independently.
        fields["room_overrides"] = getattr(songs, "room_overrides", None)
        # A title can reuse an existing bank. Preserve identity so a saved
        # match continues to use the same namespace after a restart.
        fields["titles"] = ("level" if layout.title_songs is songs else
                            "map" if layout.title_songs is layout.map_songs else layout.title_songs)
    else:
        fields.update(level_stock=layout.stock_level, map_stock=layout.stock_map, rooms=songs.room_slots)
        if isinstance(songs, AM4Songs):
            fields.update(mask=songs.remap_mask, base=songs.remap_base, map_ids=sorted(songs.stock_map_slots))
        elif isinstance(songs, CarolSongs):
            fields["cleared"] = songs.cleared
    return fields


def _require(value):
    if not value:
        raise ValueError("Invalid song index")


def _number(value, limit=256):
    _require(type(value) is int and 0 <= value < limit)
    return value


def _fingerprints(values):
    _require(isinstance(values, list) and 1 <= len(values) <= 8
             and all(isinstance(k, str) and _KEY.fullmatch(k) for k in values))
    return tuple(values)


def _bank(data):
    _require(isinstance(data, dict) and len(data) <= 256)
    result = {}
    for key, values in data.items():
        result[_number(int(key))] = _fingerprints(values)
    return result


def _room_overrides(data, songs):
    if data is None:
        return None
    _require(isinstance(data, dict) and len(data) <= 512)
    result = {}
    for key, pair in data.items():
        room = _number(int(key), 512)
        _require(str(room) == key and isinstance(pair, list) and len(pair) == 2)
        slot = _number(pair[0], 255)
        _require(slot > 0 and slot in songs)
        result[room] = (slot, _fingerprints(pair[1]))
    return result


def _decode(data):
    # Explicit constructor allowlist. Never import a class, load a Python
    # object, use a path, or expand the permitted read addresses from JSON.
    driver = data["driver"]
    if driver == "AMK":
        return _bank(data["songs"])
    title = _number(data["title"])
    _require(isinstance(data["submaps"], list) and len(data["submaps"]) in (0, 7))
    submaps = bytes(_number(n) for n in data["submaps"])
    if driver in _STOCK:
        _require(len(submaps) == 7)
        return _STOCK[driver](submaps, title)
    address = data["address"]
    level = _bank(data["songs"])
    if driver in ("AddmusicM", "VariantSongs"):
        _require(re.fullmatch("F[56][0-9A-F]{4}", address) and type(data["sa1"]) is bool)
        cls = AddmusicM if driver == "AddmusicM" else VariantSongs
        songs = cls(0x7E0000 + int(address, 16) - 0xF50000)
        songs.update(level)
        return LegacyMusic(songs, address, sa1=data["sa1"])
    maps = _bank(data["maps"])
    if driver == "FixedBanks":
        _require(not address and level)
        songs = FixedBanks(level)
        songs.room_overrides = _room_overrides(data["room_overrides"], songs)
        ref = data["titles"]
        titles = songs if ref == "level" else maps if ref == "map" else _bank(ref)
        songs.map_songs, songs.title_songs, songs.submaps, songs.title_slot = maps, titles, submaps, title
        return LegacyMusic(songs, "", maps, submaps, title, title_songs=titles)
    if driver == "AM4Songs":
        _require(address in ("", "E007FF") or re.fullmatch("F[56][0-9A-F]{4}", address))
        mask, base = _number(data["mask"]), _number(data["base"])
        _require((mask, base) in ((0, 0x21), (3, 0x21), (3, 0x16)))
        songs = AM4Songs(address, mask, base)
        songs.stock_map_slots = frozenset(_number(v) for v in data["map_ids"])
        _require(songs.stock_map_slots <= OriginalMusic.map_slots)
        songs.title_slot, songs.submaps = title, submaps
    else:
        _require(driver == "CarolSongs" and address in ("", "F50660", "F506A5") and type(data["cleared"]) is bool)
        songs = CarolSongs(address, data["cleared"])
    _require(type(data["level_stock"]) is bool and type(data["map_stock"]) is bool)
    songs.stock_level, songs.stock_map = data["level_stock"], data["map_stock"]
    songs.room_slots = {_number(int(k), 512): _number(v) for k, v in data["rooms"].items()}
    songs.map_songs = maps
    songs.update(level)
    return LegacyMusic(songs, address, maps, submaps, title, songs.stock_level, songs.stock_map)


def _payload(digest, layout):
    return json.dumps([_REVISION, digest, _encode(layout)], separators=(",", ":")).encode("ascii")


def preindex(rom):
    """Best effort. An unreadable song or full disk must never fail a download."""
    try:
        from smw_game_music import read_rom
        _, layout = read_rom(rom)
        if getattr(layout, "embedded", False):
            return  # Single video soundtrack has no song table to index.
        digest = hashlib.sha256(rom).hexdigest()
        payload = _payload(digest, layout)
        if len(payload) > _LIMIT:
            return
        target = _path(digest)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)
        path = Path(tmp.name)
        try:
            with tmp:
                tmp.write(hashlib.sha256(payload).hexdigest().encode("ascii") + b"\n" + payload)
            path.replace(target)
        finally:
            path.unlink(missing_ok=True)
    except Exception:
        return


def preindexed(rom):
    """Only use a complete local record for these exact bytes, including any copier header."""
    try:
        from smw_game_music import MAX_ROM
        if len(rom) % 32768 not in (0, 512) or not 0x78000 <= len(rom) <= MAX_ROM + 512:
            return None
        digest = hashlib.sha256(rom).hexdigest()
        with _path(digest).open("rb") as stream:
            checksum, _, payload = stream.read(_LIMIT + 66).partition(b"\n")
        if len(payload) > _LIMIT or hashlib.sha256(payload).hexdigest().encode("ascii") != checksum:
            return None
        revision, expected, data = json.loads(payload)
        if revision != _REVISION or expected != digest:
            return None
        layout = _decode(data)
        if _payload(digest, layout) != payload:
            return None
        if len(rom) % 32768 == 512:
            digest = hashlib.sha256(memoryview(rom)[512:]).hexdigest()
        return digest, layout
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        return None

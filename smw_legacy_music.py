"""Map verified pre-AddmusicK song banks to live, read-only music selectors."""
from dataclasses import dataclass
import re

from smw_music_am4 import read_am4
from smw_music_amk_variants import STOCK_BY_DIGEST as VARIANT_STOCK, read_variant
from smw_music_banks import read_fixed
from smw_music_amm import STOCK_BY_DIGEST, read_amm
from smw_music_carol import read_carol
from smw_stock_music import OriginalMusic, stock_song, verified_stock_title


@dataclass(frozen=True)
class LegacyMusic:
    # An empty register selects the normal $0DDA snapshot. Other addresses
    # are validated below and read by the independent music connection.
    songs: dict
    slot_address: str
    # None means one bank for every screen. An empty dict means we could
    # verify the level table but cannot name any custom map music.
    map_songs: dict | None = None
    submaps: bytes | None = None
    title_slot: int = 0
    stock_level: bool = False
    stock_map: bool = False
    title_songs: dict | None = None
    sa1: bool = False
    embedded: bool = False

    @property
    def level_slots(self):
        return frozenset(self.songs).union(OriginalMusic.level_slots if self.stock_level else ())

    def _verified_map_slot(self, slot):
        return self.stock_map and slot in getattr(self.songs, "stock_map_slots", OriginalMusic.map_slots)

    def keys(self, slot, on_map, title=False):
        if title and self.title_songs is not None:
            return self.title_songs.get(slot, ())
        bank = self.map_songs if on_map and self.map_songs is not None else self.songs
        return bank.get(slot, ())

    def stock(self, slot, on_map, title=False):
        keys = self.keys(slot, on_map, title)
        if keys:
            if self.map_songs is None:
                match = verified_stock_title(STOCK_BY_DIGEST.get(keys[0]) or VARIANT_STOCK.get(keys[0]))
                if match:
                    return match
            return stock_song(keys)
        verified_bank = self._verified_map_slot(slot) if on_map else self.stock_level
        if verified_bank:
            return OriginalMusic.resolve(slot, on_map)
        return None

    def accepts(self, slot, on_map, title=False):
        if not 0 < slot < 255:
            return False
        if title and self.title_songs is not None:
            return slot in self.title_songs
        if self.embedded:
            return title and slot == 1
        if on_map and self.map_songs is not None:
            return slot in self.map_songs or self._verified_map_slot(slot)
        return slot in self.songs or (self.stock_level and slot in OriginalMusic.level_slots)

    def select(self, slot, track, room, on_map):
        """Return zero for an unverified selector, never an assumed song."""
        if not on_map and self.map_songs is not None:
            slot = self.songs.resolve_level(slot, track, room)
        return slot if self.accepts(slot, on_map, on_map and room == -2) else 0


def read_alternate_amk(rom, song_keys):
    bank = read_variant(rom, song_keys)
    if bank is None or not re.fullmatch(r"F[56][0-9A-F]{4}", bank.slot_address):
        return None
    return LegacyMusic(bank, bank.slot_address, sa1=rom[0x7fd5] == 0x23)


def read_legacy(rom, song_keys):
    """Only probe structurally verified legacy LoROM drivers."""
    if rom[0x7FD5] not in (0x20, 0x30):
        return None
    if (bank := read_fixed(rom)) is not None:
        layout = LegacyMusic(bank, "", bank.map_songs, bank.submaps, bank.title_slot,
                             title_songs=bank.title_songs)
    elif len(rom) > 0x400000:
        return None
    elif (bank := read_am4(rom, song_keys)) is not None:
        layout = LegacyMusic(bank, bank.slot_address, bank.map_songs, bank.submaps,
                             bank.title_slot, bank.stock_level, bank.stock_map)
    elif (bank := read_carol(rom, song_keys)) is not None:
        submaps = rom[0x20D8A:0x20D91]
        if submaps != rom[0x25BC8:0x25BCF]:
            submaps = b""
        title = 0
        if (rom[0x16C3:0x16C7] == bytes.fromhex("20 0e 81 a9")
                and rom[0x16C8:0x16CB] == bytes.fromhex("8d fb 1d")):
            title = rom[0x16C7]
        layout = LegacyMusic(bank, bank.slot_address, bank.map_songs, submaps, title,
                             bank.stock_level, bank.stock_map)
    elif (bank := read_amm(rom, song_keys)) is not None:
        layout = LegacyMusic(bank, bank.slot_address)
    else:
        return None
    if layout.slot_address and not re.fullmatch(r"(?:F[56][0-9A-F]{4}|E007FF)", layout.slot_address):
        return None
    return layout

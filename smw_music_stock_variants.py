"""Verified SMW song banks in alternate ROM and RAM layouts.

Match the active upload and selector code as well as the song data. Some
hacks leave a complete copy of the original banks in unused ROM space.
"""
import hashlib

from smw_stock_music import OriginalMusic


class SA1Stock(OriginalMusic):
    # The verified hooks use the SA-1 Pack BW-RAM remap for $0DDA,
    # player turn and both submaps. See SMW-SA1-Pack/docs/BW-RAM.md.
    sa1 = True


class AlternateSubmaps(OriginalMusic):
    # Both overworld paths read $1FC2,X instead of $1F11,X.
    submap_offset = 0x1fc2


class EditedMapEntry(OriginalMusic):
    # Some games start partway through the Special World sequence. The
    # remaining eight map selectors and every level selector are unedited.
    map_slots = OriginalMusic.map_slots - {9}

    @staticmethod
    def resolve(slot, overworld):
        if overworld and slot not in EditedMapEntry.map_slots:
            return None
        return OriginalMusic.resolve(slot, overworld)


class EditedTitle(EditedMapEntry):
    # Only request a listening fallback if the title actually starts the
    # modified song. A zero request is silence and must stay silent.
    audio_title = True


_STOCK = "5e28ea2b4324abf486af24249cee644045937f5da352bab7ba29521f74d1b09b"
_US_HOOKS = "0c850a410013b2e51576fa422f76dc4cec8c0f001dedca58993d73c7329ffd90"
_SA1_HOOKS = "c345719862bbf049ccf00dbef3f7b60071a1f844bf04cf501a889f09582f056f"
_SUBMAP_HOOKS = "e9724b7b323615211150bd5303f97ca228edbc3dfb951869ce7e367e348ba35b"
_VIP_HOOKS = "63506259dbcdb50c35d0ed7dbfd09e484079da9a0c62e0c9fdc7851a27f70717"
_BUS_HOOKS = "d58c87cc29e12562cca38f1069a7001dc55afa48d559ae1cf19581b6d37fd096"


def _digest(block):
    return hashlib.sha256(block).hexdigest()


def _hooks(cpu, world):
    # Same hook ranges used by original_music, relative to $00:8000 and
    # $04:8000 respectively so ExHiROM can use the actual mapped banks.
    return _digest(cpu[0x52:0x55] + cpu[0xe8:0x159] + cpu[0x1702:0x1705]
                   + cpu[0x1728:0x1740] + cpu[0x20b3:0x20b6]
                   + world[0xe38:0xe49] + world[0x5bf3:0x5c02])


def _edited_map(rom):
    # Separate the effect upload and the one changed pointer from the
    # common digest. Require known effects and an observed entry point.
    return (int.from_bytes(rom[0x718c5:0x718c7], "little") in (0x156e, 0x1574, 0x1576)
            and _digest(rom[0x70e42:0x718b1]) in {
                "fbe5a7b350662c3210e0d899e777056cc9d74555981e74b70af3fe6808e56cef",
                "647317e03024bb684d363da48550ed9a3577b3782048b0295f1c15b649c62aaa",
            }
            and _digest(rom[0x70000:0x70e42] + rom[0x718b1:0x718c5] + rom[0x718c7:0x770db])
            == "cc17e688cb22984317d586eb72838b9bc34a7da88ef87f36304547b93ea46057")


def _layout(rom, hooks, exhirom):
    if exhirom:
        if hooks == _US_HOOKS and _digest(rom[0x4e8000:0x4ef0db]) == _STOCK:
            return OriginalMusic
    elif rom[0x7fd5] == 0x23:
        if hooks == _SA1_HOOKS and _digest(rom[0x70000:0x770db]) == _STOCK:
            return SA1Stock
    elif len(rom) <= 0x400000 and rom[0x7fd5] in (0x20, 0x30):
        if hooks == _US_HOOKS and _edited_map(rom):
            return EditedMapEntry
        if hooks == _SUBMAP_HOOKS and _digest(rom[0x70000:0x770db]) == _STOCK:
            return AlternateSubmaps
        if hooks == _BUS_HOOKS:
            # Drive the Desert Bus moves the engine and effects to $BF:E555.
            # Require this exact transfer as well as the original song banks.
            if (_digest(rom[0x70000:0x770db]) == _STOCK
                    and _digest(rom[0x1fe555:0x1fe555+0x1aab]) ==
                    "2e769b2b5d7d9f5dacd4944f2b4cb659e3cffd2a6e2bc70eaf2035bf012ae19e"):
                return OriginalMusic
        if hooks == _VIP_HOOKS:
            # VIP 3 moves the original phrase tables and appends new map
            # songs. Only the original IDs have verified titles.
            if _digest(rom[0x70000:0x770a9] + rom[0x1f8008:0x1fc21d]) == (
                    "ab5e6cea01aa9f007333d52033da6238ec1efa03440d33cc417d0c0c6244a1c0"):
                return OriginalMusic
    return None


def read_stock_variant(rom):
    """Accept normalized ROMs only. The caller handles copier headers."""
    if not 0x80000 <= len(rom) <= 0x800000 or len(rom) % 0x8000:
        return None
    exhirom = len(rom) >= 0x4f0000 and rom[0xffd5] == rom[0x40ffd5] == 0x25
    zero, four = (0x408000, 0x448000) if exhirom else (0, 0x20000)
    cpu = rom[zero:zero+0x20b6]
    world = rom[four:four+0x5c02]
    layout = _layout(rom, _hooks(cpu, world), exhirom)
    if layout is None:
        return None
    submaps = world[0xd8a:0xd91]
    if submaps != world[0x5bc8:0x5bcf]:
        return None
    title = 0
    store = b"\x8d\xfb\x7d" if layout is SA1Stock else b"\x8d\xfb\x1d"
    if cpu[0x16c3:0x16c7] == b"\x20\x0e\x81\xa9" and cpu[0x16c8:0x16cb] == store:
        if cpu[0x16c7] in layout.map_slots:
            title = cpu[0x16c7]
        elif layout is EditedMapEntry and cpu[0x16c7] == 9:
            layout = EditedTitle
    return layout(bytes(submaps), title)

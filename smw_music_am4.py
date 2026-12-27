"""Read Romi Addmusic 4.x and HuFlungDu 4.05 banks without running ROM code.

The level upload hook and pointer table follow the layouts documented in
AddMusicKFF's src/AM405Remover/AddMusic.cpp. The live selector is the WRAM
or SRAM shadow used by the hook *before* it remaps the track in $0DDA.
"""
import hashlib
import struct

from smw_music_carol import _room_slots
from smw_music_score import legacy_score_key, score_keys
from smw_stock_music import OriginalMusic


class AM4Songs(dict):
    """Custom level slots plus the separately loaded overworld bank."""

    def __init__(self, address, mask, base):
        super().__init__()
        self.slot_address = address
        self.remap_mask = mask
        self.remap_base = base
        self.stock_level = False
        self.stock_map = False
        self.stock_map_slots = OriginalMusic.map_slots
        self.map_songs = {}
        self.title_slot = 0
        self.submaps = b""
        self.room_slots = {}

    def resolve_level(self, slot, track, room):
        """Confirm the shadow and actual port agree before trusting either."""
        if self.stock_level and slot == track and slot in OriginalMusic.level_slots:
            return slot
        if not self.slot_address:
            # Some patched hooks write to a LoROM address, which cannot
            # retain the original selector. Require an independently
            # verified room object AND the remapped live playback number.
            slot = self.room_slots.get(room, 0)
        if slot in self and track == self.remap_base + (slot & self.remap_mask):
            return slot
        return 0


def _pc(value):
    if not value & 0x8000 or value > 0xffffff:
        return -1
    return (value >> 16 & 127) * 0x8000 + (value & 0x7fff)


def _u24(block, at):
    return int.from_bytes(block[at:at+3], "little")


def _end(rom, start):
    """End of the RATS-protected block starting after the tag at start-8."""
    if start < 8 or start >= len(rom) or rom[start-8:start-4] != b"STAR":
        return 0
    size, inverse = struct.unpack_from("<HH", rom, start - 4)
    end = start + size + 1
    return end if size ^ inverse == 65535 and end <= len(rom) else 0


# Digests of driver code, independent of the ROM's title and song banks.
# The base driver's command table at $0F90 does not describe the later DSP
# and sample commands installed by the separate startup transfer.
_ROMI_CORE = "3dbb0e4a81b95785e44324a281a0ede97af45fa96428bbd759adbdccca99fc59"
_HFD_CORE = "ebfad8580029b6d1c92cbc4ce1598e468a2644490797148a2d9bbdc52438484b"
_ROMI_ED = "73c750f0ea20068afdceb52f4f83550281766a198cfdad677757325db5c4d7e6"
_HFD_PATCH = "a5fbf35c0fbb9c93033fa7cb59a704647dc08c7517beb5a7c465da30f0332e6f"


def _dialect(rom, *, hfd):
    """Opt into extra level command handling only for verified startup code."""
    if (len(rom) < 0xf7 or rom[0x52:0x55] != b"\x20\xe8\x80"
            or rom[0xe8:0xf7:5] != b"\xa9" * 3
            or any(rom[pos:pos+3] != bytes((0x8d, index, 0))
                   for index, pos in enumerate((0xea, 0xef, 0xf4)))):
        return "AM4"
    core = _pc(rom[0xe9] | rom[0xee] << 8 | rom[0xf3] << 16)
    if (core < 0 or rom[core:core+4] != struct.pack("<HH", 3646, 0x500)
            or hashlib.sha256(rom[core+4:core+3650]).hexdigest() != (_HFD_CORE if hfd else _ROMI_CORE)):
        return "AM4"
    if not hfd and rom[0x55:0x5b] == bytes.fromhex("9c 00 01 9c 09 01"):
        return "Romi"
    hook = _pc(_u24(rom, 0x56))
    if rom[0x55] != 0x5c or hook < 0 or hook + 36 > len(rom):
        return "AM4"
    code = rom[hook:hook+35] if hfd else rom[hook+1:hook+36]
    pointer = _pc(code[17] | code[21] << 8 | code[25] << 16)
    if (code[16] != 0xa9 or code[18:21] != b"\x85\x00\xa9" or code[22:25] != b"\x85\x01\xa9"
            or code[26:] != bytes.fromhex("85 02 f4 5a 80 5c 1d 81 80")):
        return "AM4"
    if not hfd:
        if (rom[hook:hook+17] == bytes.fromhex("9c 00 01 9c 09 01 4b 62 06 00 f4 4c 80 5c 4e 8a 80")
                and pointer == hook - 47 and _end(rom, pointer) == hook + 36
                and hashlib.sha256(rom[pointer:hook]).hexdigest() == _ROMI_ED):
            return "Romi-ED"
        return "AM4"
    if (code[:16] != bytes.fromhex("9c 00 01 9c 09 01 c2 10 a2 00 00 ca d0 fd e2 10")
            or pointer != hook + 35):
        return "AM4"
    end = _end(rom, hook)
    if end <= pointer or (end - 1) >> 15 != hook >> 15:
        return "AM4"
    # Optional transfers before the command patch must finish at its exact
    # boundary and must not overwrite any part of the core.
    while pointer < end - 759:
        size, dest = struct.unpack_from("<HH", rom, pointer)
        if not size or dest < 0x1360 or dest + size > 65536:
            return "AM4"
        pointer += size + 4
    if pointer == end - 759 and hashlib.sha256(rom[pointer:end]).hexdigest() == _HFD_PATCH:
        return "HFD"
    return "AM4"


# Bytes before the actual code, song selector comparison, shadow store,
# indexed pointer load, and $0DDA remap, keyed by the protected code size.
_HOOKS = {
    372: (389, 30, 38, 59, 123),  # HFD, 128 individual banks
    357: (97, 30, 38, 59, 123),   # Romi, 32 groups of four
    215: (97, 16, 23, 44, 108),
    326: (97, 16, 26, 51, 219),
    115: (96, 16, 23, 44, 77),
}


def _driver(rom, hook):
    for before in (389, 97, 96):
        length = _end(rom, hook - before) - hook
        if length in _HOOKS and _HOOKS[length][0] == before:
            break
    else:
        return None
    _, compare, store, load, remap = _HOOKS[length]
    code = rom[hook:hook+length]
    hfd = length == 372
    table = hook - (384 if hfd else 96)
    if (not code.startswith(bytes.fromhex("9c ae 0d 9c af 0d ad 00 01 c9 11 d0"))
            or code[13:16] != (b"\xae\xda\x0d" if length >= 357 else b"\xad\xda\x0d")
            or code[compare] != 0xcf or code[store] != 0x8f
            or code[compare+1:compare+4] != code[store+1:store+4]
            or code[store+4:store+6] != b"\xc9\x20"
            or code[load] != 0xbf or _pc(_u24(code, load+1) + 24) != table):
        return None
    if hfd:
        if (rom[table-5:table] != b"@HFD\x05" or code[51] != 0x20
                or int.from_bytes(code[52:54], "little") != (hook & 0x7fff) + 0x8000 + 357
                or code[357:] != bytes.fromhex("38 e9 20 00 85 00 0a 18 65 00 18 69 18 00 60")):
            return None
    elif code[load-8:load] != bytes.fromhex("4a 4a 85 00 0a 65 00 aa"):
        return None
    mask = 0 if hfd else 3
    if length == 326:
        expected = bytes.fromhex("29 03 09 18 3a 3a 8d da 0d")
    else:
        expected = bytes((0x29, mask)) + bytes.fromhex("1a 09 20 8d da 0d")
    if not code.startswith(expected, remap):
        return None
    address = _u24(code, store+1)
    if 0x7e0000 <= address <= 0x7fffff:
        bridge = f"{0xf50000 + address - 0x7e0000:06X}"
    elif address == 0x7007ff and length in (115, 326):
        bridge = "E007FF"
    elif length == 357 and address < 0x7e0000 and address & 0x8000:
        bridge = ""
    else:
        return None
    return code, table, AM4Songs(bridge, mask, 0x16 if length == 326 else 0x21)


def _tracks(data, base, pointers, first, *, early=False, header_end=None, dialect="AM4"):
    """AM4 appends each channel table and phrase list after its streams.

    Keep the original address space while bounding every score read to
    just that track. AM4 raw hashes have their own namespace because AMK
    uses a different binary layout. Only the score hashes are comparable.
    """
    start = header_end if header_end is not None else (64 if early else 0)
    result = {}
    for index, pointer in enumerate(pointers):
        if not pointer:
            continue
        pos = pointer - base
        if not 0 <= pos <= len(data) - 4:
            return {}
        one, two = struct.unpack_from("<HH", data, pos)
        tables = [one - base]
        if not two:
            end = pos + 4
        elif two == 255 and data[pos+4:pos+6] == struct.pack("<H", pointer):
            end = pos + 6
        elif (pos + 8 <= len(data) and pointer <= 65533
              and struct.unpack_from("<HH", data, pos+4) == (255, pointer + 2)):
            if not early or two != one:
                tables.append(two - base)
            end = pos + 8
        else:
            return {}
        if (tables[0] <= start or tables[-1] + 16 > len(data)
                or tables[-1] != tables[0] + 16 * (len(tables) - 1)
                or (not early and tables[-1] + 16 != pos)):
            return {}
        voices = [v - base for tbl in tables for v in struct.unpack_from("<8H", data, tbl) if v]
        if not result and header_end is not None and voices:
            # Fixed-header groups reserve a variable amount of space
            # before the first stream. Subsequent tracks must be adjacent.
            start = max(header_end, min(voices))
        if not voices or min(voices) != start or max(voices) >= tables[0]:
            return {}
        stop = tables[-1] + 16 if early else end
        raw = hashlib.sha256(b"AM4-v1\0" + data[start:stop]).hexdigest()
        with legacy_score_key(dialect, raw):
            scores = score_keys(data, base, tables, data_start=start, data_end=tables[0])
        result[first + index] = (raw, raw) + scores
        start = stop
    return result if start == len(data) else {}


def _upload(rom, start, first, count, *, early=False, dialect="AM4"):
    end = _end(rom, start)
    if end < start + 8 or rom[end-4:end] != bytes.fromhex("00 00 00 05"):
        return {}
    length, base = struct.unpack_from("<HH", rom, start)
    if not length or base + length > 65536:
        return {}
    split = start + 4 + length
    if early:
        if base != 0x6800 or split + 4 != end or length < 64:
            return {}
        # The oldest supported driver keeps four fixed phrase headers in
        # the first 64 bytes. Empty entries have a null first pointer.
        pointers = [base + j if rom[start+4+j:start+6+j] != b"\0\0" else 0
                    for j in range(0, 32, 8)]
    else:
        width = 32 if first < 0x20 else 8
        if split + width + 8 != end:
            return {}
        size, target = struct.unpack_from("<HH", rom, split)
        expected = {0x1392: 0x1372, 0x138c: 0x136c} if width == 32 else {0x13a8: 0x13a0, 0x22a5: 0x138a}
        if (size != width or expected.get(base) != target
                or (width == 32 and target != 0x1360 + 2 * (first - 1))):
            return {}
        pointers = struct.unpack_from(f"<{width//2}H", rom, split+4)
        if any(pointers[count:]):
            return {}
    return _tracks(rom[start+4:split], base, pointers, first, early=early, dialect=dialect)


def _submaps(rom, slots):
    if (rom[0x20d8a:0x20d91] == rom[0x25bc8:0x25bcf]
            and rom[0x20e38:0x20e49] == bytes.fromhex("e2 30 ae b3 0d bd 11 1f aa bd 8a 8d 8d fb 1d ab 6b")
            and rom[0x25bf3:0x25c02] == bytes.fromhex("b9 11 1f aa bf c8 db 04 8d fb 1d 9c 9e 1b 60")):
        slots.submaps = rom[0x20d8a:0x20d91]


def _maps(rom, hook, code, slots):
    _submaps(rom, slots)
    slots.stock_map = (
        rom[0x10e:0x11d] == bytes.fromhex("a9 b1 8d 00 00 a9 98 8d 01 00 a9 0e 8d 02 00")
        and hashlib.sha256(rom[0x718b1:0x72ed6]).hexdigest()
        == "027a8f4447bc055e451be0f0aec15849e9bf423271d0de8bb263d41996d50005"
    )
    if len(code) >= 357:
        if (rom[0x16c3] == 0xa9 and rom[0x16c5:0x16c8] == b"\xc9\x0a\x22"
                and _pc(_u24(rom, 0x16c8)) == hook + 232):
            slots.title_slot = rom[0x16c4]
        if (code[334:344] == bytes.fromhex("f4 4c 80 b0 04 5c 0e 81 80 a9")
                and code[345:348] == b"\x85\x00\xa9" and code[349:352] == b"\x85\x01\xa9"
                and code[353:357] == bytes.fromhex("5c 1a 81 80")):
            bank = _pc(code[344] | code[348] << 8 | code[352] << 16)
            slots.map_songs = _upload(rom, bank, 10, 16)
    else:
        if (rom[0x16c3:0x16c7] == bytes.fromhex("20 0e 81 a9") and rom[0x16c8:0x16cb] == b"\x8d\xfb\x1d"):
            slots.title_slot = rom[0x16c7]
        if len(code) == 215 and not slots.stock_map:
            bank = _pc(rom[0x10f] | rom[0x114] << 8 | rom[0x119] << 16)
            slots.map_songs = _upload(rom, bank, 7, 16)


def _fixed_headers(data, base, headers, first, *, padded=False, dialect="AM4"):
    """Read older eight-byte phrase headers with optional map padding."""
    header_end = headers[-1] + 8 - base
    if header_end > len(data):
        return {}
    pointers = []
    stop = 0
    for pointer in headers:
        a, b, repeat, back = struct.unpack_from("<4H", data, pointer - base)
        if not a:
            pointers.append(0)
            continue
        if repeat != 255 or back != pointer + 2 or b not in (a, a+16):
            return {}
        stop = b - base + 16
        pointers.append(pointer)
    if not 0 < stop <= len(data) or (not padded and stop != len(data)):
        return {}
    return _tracks(data[:stop], base, pointers, first, early=True, header_end=header_end, dialect=dialect)


def _older_maps(rom, slots):
    # The immediate operands select the map upload. Its first 9 songs
    # share a bank with 15 custom slots at $11-$1F.
    if (rom[0x10e] != 0xa9 or rom[0x110:0x114] != b"\x8d\0\0\xa9"
            or rom[0x115:0x119] != b"\x8d\x01\0\xa9" or rom[0x11a:0x11d] != b"\x8d\x02\0"):
        return
    bank = _pc(rom[0x10f] | rom[0x114] << 8 | rom[0x119] << 16)
    if (_end(rom, bank) != bank + 0x4205
            or struct.unpack_from("<HH", rom, bank) != (0x41fd, 0x1360)):
        return
    data = rom[bank+4:bank+4+0x41fd]
    if rom[0x20b3:0x20b6] == b"\x20\x0e\x81":
        _submaps(rom, slots)
    if (rom[0x16c3:0x16c7] == bytes.fromhex("20 0e 81 a9")
            and rom[0x16c8:0x16cb] == b"\x8d\xfb\x1d"):
        slots.title_slot = rom[0x16c7]
    # Verified against the original bank including both relocated
    # channel tables for Forest of Illusion, at offsets 5661 and 5677.
    map_digest = hashlib.sha256(data[:5693]).hexdigest()
    slots.stock_map = map_digest == "52d555542096ccf9ad8ce1ca7a47934f639d3e5354f07b166736123c3a567d89"
    if map_digest == "315e554de1662e03f2302377b87c1985747e774f5ded28d361efec82daf20202":
        # Bowser's Secret Weapon changes offsets 2294..2384 inside
        # entry 8. All other entries, including the title, are intact.
        slots.stock_map = True
        slots.stock_map_slots = OriginalMusic.map_slots - {8}
    headers = struct.unpack_from("<15H", data, 32)
    if headers == tuple(0x299d + 8*i for i in range(15)):
        slots.map_songs = _fixed_headers(data, 0x1360, headers, 0x11, padded=True)


def _older_groups(rom, hook):
    """Verify the fixed $06:83AB loader and its big-endian pointer groups."""
    code = rom[hook:hook+90]
    if (rom[0x173b:0x1746] != bytes.fromhex("29 ff 8d da 0d 22 ab 83 06 ea ea")
            or rom[0x1702:0x1705] != b"\x20\x34\x81"
            or rom[0x148:0x159] != bytes.fromhex("a9 d6 8d 00 00 a9 ae 8d 01 00 a9 0e 8d 02 00 80 c4")
            or struct.unpack_from("<HH", rom, 0x72ed6) != (0x420d, 0x1360)
            or code[:29] != bytes.fromhex("9c ae 0d 9c af 0d ad da 0d c9 20 90 43 cf 00 c1 7e "
                                          "18 f0 29 8f 00 c1 7e 29 fc da aa bf")
            or code[29:32] != code[36:39] or code[29:32] != code[43:46]
            or code[32:36] != b"\x85\x02\xe8\xbf" or code[39:43] != b"\x85\x01\xe8\xbf"
            or code[46:] != bytes.fromhex("85 00 fa 4b 62 06 00 f4 4c 80 5c 1d 81 80 38 ad da 0d "
                                          "29 03 1a 09 20 8d da 0d b0 02 a9 00 8d fb 1d 6b "
                                          "cf 00 c1 7e f0 f4 8f 00 c1 7e")):
        return None
    table = _pc(_u24(code, 29))
    bank = rom[0x72eda:0x72eda+0x420d]
    headers = struct.unpack_from("<4H", bank, 64)
    if _end(rom, table+8) != table+264 or headers != (0x6000, 0x6008, 0x6010, 0x6018):
        return None
    slots = AM4Songs("F5C100", 3, 0x21)
    dialect = _dialect(rom, hfd=False)
    for first in range(0x20, 0x100, 4):
        pointer = int.from_bytes(rom[table+first:table+first+3], "big")
        start = _pc(pointer)
        end = _end(rom, start)
        if not end or end < start + 42 or (start >> 15) != ((end - 3) >> 15):
            continue
        size, target = struct.unpack_from("<HH", rom, start)
        if (target != 0x6000 or size > 0xa000 or end != start + size + 6
                or rom[end-6:end-2] != bytes.fromhex("00 00 00 05")):
            continue
        slots.update(_fixed_headers(rom[start+4:end-6], target, headers, first, dialect=dialect))
    # Compare every original level slot we name and the complete original
    # score region. The expanded bank reuses the intervening pointer space.
    slots.stock_level = hashlib.sha256(bank[:16] + bank[34:36] + bank[80:16893]).hexdigest() == (
        "853145c61e45d1ed3a4af76d4503dbd89668a1fb3cd46981f9e4df7d83108ac0")
    _older_maps(rom, slots)
    return slots if slots or slots.stock_level or slots.stock_map or slots.map_songs else None


def read_am4(rom, song_keys):
    """Return confirmed level and map slots, or None for unknown patterns."""
    if (not 0x78000 <= len(rom) <= 0x400000 or rom[0x7fd5] not in (0x20, 0x30)
            or rom[0x1740] != 0x22):
        return None
    hook = _pc(_u24(rom, 0x1741))
    if hook == 0x303ab:
        return _older_groups(rom, hook)
    driver = _driver(rom, hook)
    if not driver:
        return None
    code, table, slots = driver
    count = slots.remap_mask + 1
    dialect = _dialect(rom, hfd=True) if len(code) == 372 else "AM4"
    uploads = {}
    for index, offset in enumerate(range(table, hook, 3)):
        raw = _u24(rom, offset)
        if raw in (0, 0xffffff):
            continue
        start = _pc(raw)
        if start not in uploads:
            uploads[start] = _upload(rom, start, 0x20, count, early=len(code) == 115, dialect=dialect)
        for number, keys in uploads[start].items():
            slots[number + index * count] = keys
    # Hacks using only custom map songs may intentionally leave every
    # level entry empty. Never interpret a corrupt table as an empty one.
    if uploads and not slots:
        return None
    if not slots.slot_address:
        slots.room_slots = {room: number for room, number in _room_slots(rom).items()
                            if number in slots}
        if not slots.room_slots:
            return None
    slots.stock_level = (
        rom[0x148:0x159] == bytes.fromhex("a9 d6 8d 00 00 a9 ae 8d 01 00 a9 0e 8d 02 00 80 c4")
        and hashlib.sha256(rom[0x72ed6:0x770db]).hexdigest()
        == "ca7fd2ecabd193371d9328f283442ce4644bf02a5612c3f392be50a445a73760"
    )
    _maps(rom, hook, code, slots)
    return slots if slots or slots.stock_level or slots.stock_map or slots.map_songs else None

"""Read Carol's fixed-bank Addmusic layout, including its separate map bank.

Bank offsets and tags follow AddMusicKFF src/AM405Remover/AddMusic.cpp.
The music loader itself determines which live selector is meaningful.
"""
import hashlib
import struct

from smw_stock_music import OriginalMusic


class CarolSongs(dict):
    """The level bank, overworld bank and verified source of a full song ID."""

    def __init__(self, address, cleared):
        super().__init__()
        self.slot_address = address
        self.cleared = cleared
        self.room_slots = {}
        self.map_songs = {}
        self.stock_map = self.stock_level = False

    def resolve_level(self, slot, track, room):
        if self.stock_level and track in OriginalMusic.level_slots:
            return track
        # A single four-song upload serves many different rooms. A reduced
        # playback number alone cannot tell which bank the loader chose.
        if not self.slot_address:
            slot = self.room_slots.get(room, 0)
        if slot in self and track == (0 if self.cleared else 0x21 + (slot & 3)):
            return slot
        return 0


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _loader(rom):
    # Match the instruction paths that select $14/$15 and a four-song
    # block, then either clear $0DDA or fold the ID into $21-$24.
    if rom[0x1740] != 0x22:
        return None
    address = int.from_bytes(rom[0x1741:0x1744], "little")
    if not address & 0x8000:
        return None
    start = ((address >> 16) & 127) * 0x8000 + (address & 0x7fff)
    code = rom[start:start+0xb0]
    if (rom[0x173b:0x1740] == bytes.fromhex("29 bf 8d da 0d")
            and code.startswith(bytes.fromhex("9c ae 0d 9c af 0d ad da 0d c9 20"))):
        if (code[11:44] == bytes.fromhex(
                "b0 01 6b 18 29 0c 0a 0a 0a 09 80 85 01 38 ad da 0d "
                "29 70 e9 20 4a 4a 4a 4a 69 14 85 02 a9 08 85 00")
                and code[0xa0:0xac] == bytes.fromhex("58 ad fb 1d 29 03 1a 09 20 8d fb 1d")
                and code[0xac:] in (b"\x9c\xda\x0d\x6b", b"\x8d\xda\x0d\x6b")):
            return CarolSongs("", code[0xac] == 0x9c), 0x6800
        # A later variant stores the full number at $7E0660 and moves
        # the destination of the grouped uploads lower in SPC memory.
        if _digest(code[:0x51]) == "2209705df19889e1785c8cc74ce483cac5283fb7ba4e3c4794187d0b5d1c047f":
            return CarolSongs("F50660", False), 0x3570
    if (start == 0xf66e8 and rom[0x173b:0x1740] == bytes.fromhex("22 69 e7 1e ea")
            and _digest(code[:0x97]) == "45c9f0fd01bc8b9c2dc88b6e4d13a10929e45f233e763f0016d303d9ea3b9aed"):
        return CarolSongs("F506A5", False), 0x6800
    return None


def _room_slots(rom):
    """Recover custom IDs from the standard room loader's music object.

    Only decode complete, independently bounded Layer 1 records with a
    verified object handler. Skip other loaders, ambiguous assignments and
    records whose object sizes don't lead exactly to the terminator.
    """
    if (rom[0x28605:0x28611] != bytes.fromhex("85 0a c8 b7 65 85 0b c8 b7 65 85 59")
            or rom[0x6a4c4:0x6a4c7] != bytes.fromhex("30 f1 0d")
            or rom[0x6f130:0x6f141] != bytes.fromhex(
                "a5 57 f0 04 3a 8d da 0d a5 59 f0 04 3a 8d da 0d 60")):
        return {}
    slots = {}
    for room in range(512):
        ptr = 0x2e000 + 3 * room
        address = int.from_bytes(rom[ptr:ptr+3], "little")
        if not address & 0x8000:
            continue
        start = ((address >> 16) & 127) * 0x8000 + (address & 0x7fff)
        if start < 0x80000 or start >= len(rom) or rom[start-8:start-4] != b"STAR":
            continue
        size, inv = struct.unpack_from("<HH", rom, start-4)
        last = start + size
        if (size ^ inv != 65535 or not 8 <= size < 8192 or last >= len(rom)
                or last > (start | 0x7fff) or rom[last] != 0xff):
            continue
        pos, slot = start + 5, 0
        while pos + 3 <= last:
            a, b, param = rom[pos:pos+3]
            if a == 0xff:
                break
            kind = ((a & 0x60) >> 1) | (b >> 4)
            if kind == 0x26:
                # The handler decrements the nonzero setting before
                # writing it to $0DDA. Reject conflicting assignments.
                if slot or a & 15 or b & 15 or not 0x21 <= param <= 0x40:
                    break
                slot = param - 1
            pos += 3
            if kind in (0x22, 0x23) or (kind == 0 and param == 0):
                pos += 1
            elif kind == 0x27:
                pos += 2
        if pos == last and slot:
            slots[room] = slot
    return slots


def _group(data, base, headers, song_keys):
    """Fingerprint members of a grouped upload without mixing adjacent songs."""
    members = []
    previous_end = headers[0] + 64
    for index, header in enumerate(headers):
        first, second, repeat, back = struct.unpack_from("<4H", data, header - base)
        if (repeat != 0xff or back != header + 2 or second not in (first, first + 16)
                or first < headers[0] + 64 or second + 16 > base + len(data)):
            continue
        tables = data[first-base:second-base+16]
        starts = [p for (p,) in struct.iter_unpack("<H", tables) if p]
        if not starts or not headers[0] + 64 <= min(starts) <= max(starts) < first:
            continue
        start = min(starts)
        if start < previous_end:
            # A duplicate or overlapping member makes both assignments
            # ambiguous. Validate the whole group before producing keys.
            return
        previous_end = second + 16
        members.append((index, start, first, second, tables))
    for index, start, first, second, tables in members:
        # Carol puts the channel tables after the streams. Present the
        # same channels and subroutine addresses to the common reader with
        # tables first. A duplicated table is one looping phrase.
        if first == second:
            origin = start - 22
            prefix = struct.pack("<3H", origin + 6, 0xff, origin)
        else:
            origin = start - 40
            prefix = struct.pack("<4H", origin + 8, origin + 24, 0xff, origin + 2)
        keys = song_keys(prefix + tables + data[start-base:first-base], origin)
        if keys:
            yield index, keys


def read_carol(rom, song_keys):
    """Parse only active, bounded LoROM transfers and recognized live hooks."""
    if (len(rom) < 0xf420d or rom[0x7fd5] not in (0x20, 0x30)
            or rom[0xf0000:0xf000c] != bytes.fromhex("53544152 0442fbbd fd416013")
            or rom[0x1702:0x1705] != b"\x20\x34\x81"
            or rom[0x20b3:0x20b6] != b"\x20\x0e\x81"
            or rom[0x20e38:0x20e49] != bytes.fromhex("e230aeb30dbd111faabd8a8d8dfb1dab6b")
            or rom[0x25bf3:0x25c02] != bytes.fromhex("b9111faabfc8db048dfb1d9c9e1b60")
            or rom[0x10e:0x11d] != bytes.fromhex("a9 08 8d 00 00 a9 80 8d 01 00 a9 1e 8d 02 00")
            or rom[0x148:0x157] != bytes.fromhex("a9 d6 8d 00 00 a9 ae 8d 01 00 a9 0e 8d 02 00")):
        return None
    loader = _loader(rom)
    if loader is None:
        return None
    result, base = loader
    pointers = struct.unpack_from("<4H", rom, 0x72f1a)
    if (pointers != tuple(base + i*8 for i in range(4))
            or struct.unpack_from("<HH", rom, 0x72ed6) != (
                0x420d if base == 0x6800 else 0x3e0c, 0x1360)):
        return None
    for block in range(8):
        at = 0xa0000 + block * 0x2000
        if (rom[at:at+10] != bytes.fromhex("53544152 0018ffe7 f017")
                or struct.unpack_from("<H", rom, at+10)[0] != base):
            continue
        data = rom[at+12:at+12+0x17f0]
        for member, keys in _group(data, base, pointers, song_keys):
            result[0x20 + block*4 + member] = keys
    if not result:
        return None
    # The original transfers are preserved except for relocated pointer
    # tables. Require the complete known bank before using stock names.
    result.stock_level = (_digest(rom[0x72ed6:0x72ed6+0x4211]) ==
                          "5f125df033db6135f7b255d62b40f5953f54c3a7862a2f6095b868537e94426b")
    if not result.slot_address:
        result.room_slots = _room_slots(rom)
    data = rom[0xf000c:0xf000c+0x41fd]
    result.stock_map = (_digest(data[:0x162d]) ==
                        "3fe1c31e6672bb824a987de322cd2a425491ac46fd6b6ad38391cb5c75ec38e6")
    pointers = struct.unpack_from("<8H", data, 32)
    if pointers == tuple(0x298d + i*8 for i in range(8)):
        for member, keys in _group(data, 0x1360, pointers, song_keys):
            result.map_songs[0x11 + member] = keys
    return result

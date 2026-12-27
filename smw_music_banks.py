"""Read fixed, separately uploaded music banks in older SMW hacks.

The loader has independent calls for the map, a level and sometimes the
title. A single song can span multiple blocks and share phrases with other
tracks. Identify the verified bank and the selected phrase list together.
"""
import hashlib
import struct


# Digests of the sound program (not the ROM or song data). Each selects the
# location of its 1-based song directory in the uploaded address space.
_PROGRAMS = {
    "5c50a486e61c19abfb118d0e7b286242ac746433887395b7e34825ae58646687": 0xC000,
    "c10d437565ddc00bfd510f79f5061e96e4f557ddc9c681c8f5e0b324af92e404": 0xC000,
    "52ddd3ec8c3808f1c772fd1953da67a6caa443e0a2c2cc806108673a56fe2625": 0xC000,
    "886d48089e25c896564ca630952a787fb744c4a6a66201359a0979c92f2f8f3e": 0xC000,
    "6676aae9df1e5cf2f791d935b6c3175699f0c753a6941d608c5a2c7cbf07498c": 0xBFC0,
    "21caa242541ea2d210dcc817c3e522d3d1254e49910de6c72fb5c0306d8cd489": 0x25EA,
}


class FixedBanks(dict):
    slot_address = ""
    stock_level = stock_map = False
    # None means a single level bank. An empty mapping means bank changes
    # were detected but none of the selectors could be confirmed.
    room_overrides: dict[int, tuple[int, tuple[str, ...]]] | None = None

    def resolve_level(self, slot, track, room):
        if self.room_overrides is not None:
            entry = self.room_overrides.get(room)
            return entry[0] if entry and entry[0] in self else 0
        return track if track in self else 0

    def room_keys(self, room, slot):
        if self.room_overrides is None:
            return self.get(slot, ())
        entry = self.room_overrides.get(room)
        return entry[1] if entry and entry[0] == slot else ()


def _address(cpu, offset, high):
    lo, hi, bank = cpu[offset:offset+11:5]
    if hi < 0x80 or bank in (0x7E, 0x7F):
        return -1
    return (bank & 127) * 32768 + ((hi & 127) << 8) + lo + (high if bank < 128 else 0)


def _transfers(rom, start):
    """Validate a complete, nonoverlapping upload chain before using it."""
    if start < 0:
        return {}
    blocks = {}
    pos = start
    for _ in range(9):
        if pos + 4 > min(len(rom), (start | 0x7FFF) + 1):
            break
        size, base = struct.unpack_from("<HH", rom, pos)
        if not size:
            return blocks if base == 0x500 else {}
        pos += 4
        if (base < 0x800 or base + size > 65536
                or any(base < a + len(chunk) and base + size > a for a, chunk in blocks.items())):
            break
        blocks[base] = rom[pos:pos+size]
        pos += size
    return {}


def _valid_phrases(blocks, first, directory, directory_end):
    """Validate the phrase list, every channel table and the loop target."""
    def locate(pointer, size):
        # The directory is reserved. Lower addresses are legitimate only
        # inside a separate upload that passed the same chain validation.
        if pointer < directory_end and pointer + size > directory:
            return None, 0
        for start, block in blocks.items():
            if start <= pointer <= start + len(block) - size:
                return block, pointer - start
        return None, 0

    tables = set()
    for idx in range(65):
        addr = first + idx * 2
        part, pos = locate(addr, 2)
        if part is None:
            return False
        table = struct.unpack_from("<H", part, pos)[0]
        if table == 0:
            if not idx:
                return False
            stop = addr + 2
            break
        if table == 0xFF:
            if not idx or pos + 4 > len(part):
                return False
            target = struct.unpack_from("<H", part, pos + 2)[0]
            if not (first <= target < addr and (target - first) % 2 == 0):
                return False
            stop = addr + 4
            break
        tables.add(table)
    else:
        return False

    # Repeating a table is fine. Partial overlaps or channel addresses
    # inside this entry's own pointers are never valid.
    occupied = set(range(first, stop))
    channels = set()
    for table in tables:
        part, pos = locate(table, 16)
        region = range(table, table + 16)
        if part is None or not occupied.isdisjoint(region):
            return False
        occupied.update(region)
        voices = struct.unpack_from("<8H", part, pos)
        if not any(voices):
            return False
        channels.update(ptr for ptr in voices if ptr)
    return occupied.isdisjoint(channels) and all(locate(ptr, 1)[0] is not None for ptr in channels)


def _songs(rom, start, directory):
    blocks = _transfers(rom, start)
    pointers = blocks.get(directory)
    if not pointers:
        return {}
    if directory != 0xC000 and (len(pointers) % 2 or len(pointers) > 128):
        return {}
    # For an inline directory, stop before the first data pointed to by
    # any entry. In split banks the first transfer is exactly the directory.
    end = min(128, len(pointers))
    # A split $260F bank puts a channel table before any inline phrase
    # lists. Slot $14 points to the list at $FB80, whose first table
    # occupies $C04A-$C059 directly after the 37 reserved entries.
    if (directory == 0xC000 and len(pointers) == 0x4000 and len(blocks) == 2
            and len(blocks.get(0x260F, b"")) == 5873
            and pointers[38:40] == struct.pack("<H", 0xFB80)
            and pointers[58:74] == bytes(16)
            and pointers[0x3B80:0x3B82] == struct.pack("<H", 0xC04A)
            and pointers[74:90] == struct.pack("<8H", 0xC161, 0, 0, 0, 0, 0, 0, 0)):
        end = 74
    entries = []
    for pos in range(0, end - 1, 2):
        if pos + 2 > end:
            break
        ptr = struct.unpack_from("<H", pointers, pos)[0]
        if ptr in (0, 65535):
            continue
        if directory == 0xC000 and directory + pos + 2 <= ptr < directory + end:
            end = ptr - directory
        entries.append((pos // 2 + 1, ptr))
    digest = hashlib.sha256(b"SMW-fixed-bank-v1\0")
    for address, data in blocks.items():
        digest.update(struct.pack("<HH", address, len(data)))
        digest.update(data)
    result = {}
    for slot, ptr in entries:
        if not _valid_phrases(blocks, ptr, directory, directory + end):
            continue
        # Do not treat other games' use of this slot as a song match.
        # Only share complete bank + entry fingerprints, never ROM bytes.
        key = digest.copy()
        key.update(struct.pack("<H", ptr))
        result[slot] = (key.hexdigest(),)
    return result


_LUIGI_QUEST = "e254efa178c9b780d931ac921bcf0ffb491b0dd5f624f65a01fc81a84b89b3b0"


def _room_overrides(rom, bank, directory):
    """Identify verified room uploads in Super Luigi: The Regular Quest."""
    # The active hook dispatches on $010B via $14:BCF9. Some callbacks
    # write directly to $1DFB, leaving the normal $0DDA selector stale.
    hooked = rom[0x25EE:0x25F2] == bytes.fromhex("5c d1 b8 94")
    dispatch = rom[0xA38D4:0xA38DC] == bytes.fromhex("ad 0b 01 0a aa bd f9 bc")
    if not hooked and not dispatch:
        return None
    if not (hooked and dispatch and directory == 0xC000 and hashlib.sha256(rom).hexdigest() == _LUIGI_QUEST):
        return {}
    # Only these callbacks unconditionally load a bank and start one
    # song. $100 falls through to $101's zero command. $0BA loads a bank
    # without a selector. Other rooms can inherit different prior uploads.
    uploads = {}
    overrides = {}
    for room in (0x000, 0x026, 0x02A, 0x02B, 0x103, 0x105, 0x106, 0x1B9):
        pointer = struct.unpack_from("<H", rom, 0xA3CF9 + 2 * room)[0]
        start = 0xA0000 + (pointer & 0x7FFF)
        # The verified code loads $xx:8000, calls the upload routine and
        # then writes the immediate selector. Use the actual command ID.
        source, slot = rom[start + 7], rom[start + 22]
        if source not in uploads:
            uploads[source] = _songs(rom, source * 0x8000, directory)
        if slot in bank and slot in uploads[source]:
            overrides[room] = slot, uploads[source][slot]
    return overrides


def read_fixed(rom):
    if len(rom) < 0x80000 or rom[0x7FD5] not in (0x20, 0x30):
        return None
    high = 0
    if len(rom) > 0x400000:
        if len(rom) != 0x800000 or rom[0x407FD5] != 0x20 or rom[0x7FD7] != 13:
            return None
        high = 0x400000
    cpu = rom[high:high+0x26000]
    if (cpu[0x1702:0x1705] != b"\x20\x34\x81" or cpu[0x20B3:0x20B6] != b"\x20\x0e\x81"
            or cpu[0x20E38:0x20E49] != bytes.fromhex("e230aeb30dbd111faabd8a8d8dfb1dab6b")
            or cpu[0x25BF3:0x25C02] != bytes.fromhex("b9111faabfc8db048dfb1d9c9e1b60")):
        return None
    # Verify all five upload routines while allowing the author to move
    # their data. Only the immediate bytes of their pointers are variable.
    control = bytearray(cpu[0xE8:0x16A])
    for at in (0xE9, 0xFE, 0x10F, 0x149, 0x15A):
        control[at-0xE8:at-0xE8+11:5] = bytes(3)
    if hashlib.sha256(control).hexdigest() != "c6dd5679267f52f39b840d95c4f60fc3415cb381207839f8b1218202fea28ebc":
        return None
    program = _address(cpu, 0xE9, high)
    if program < 0 or program + 4 > len(rom):
        return None
    size, target = struct.unpack_from("<HH", rom, program)
    if target != 0x500 or program + 4 + size > len(rom):
        return None
    table = _PROGRAMS.get(hashlib.sha256(rom[program+4:program+4+size]).hexdigest())
    if table is None:
        return None
    selector = cpu[0x1728:0x1737] + cpu[0x1738:0x1744]
    if selector != bytes.fromhex("adda0dc940b00cac9b0dc0c1d002a9 8dfb1d29bf8dda0d9cae0d9c"):
        # One hybrid has the legacy grouped uploader but no custom groups.
        # Its $20+ commands cannot be verified from this bank.
        if (selector != bytes.fromhex("adda0dc940eaeaac9b0dc0c1d002a9 8dfb1d29ff8dda0d22ab8306")
                or hashlib.sha256(rom[0x303AB:0x304AB]).hexdigest()
                != "4dfafa8e5c4cafacac325362e78bb4612970cc49e4da1e2cdc39a4fce68510bc"):
            return None
    bank = FixedBanks(_songs(rom, _address(cpu, 0x149, high), table))
    if not bank:
        return None
    bank.room_overrides = _room_overrides(rom, bank, table)
    bank.map_songs = _songs(rom, _address(cpu, 0x10F, high), table)
    bank.submaps = cpu[0x20D8A:0x20D91] if cpu[0x20D8A:0x20D91] == cpu[0x25BC8:0x25BCF] else b""
    bank.title_slot = 0
    bank.title_songs = {}
    if (cpu[0x16C3] == 0x20 and cpu[0x16C5:0x16C7] == b"\x81\xa9"
            and cpu[0x16C8:0x16CB] == b"\x8d\xfb\x1d"):
        call = cpu[0x16C4]
        if call == 0x0E:
            bank.title_songs = bank.map_songs
        elif call == 0x48:
            bank.title_songs = bank
        elif call == 0x59:
            bank.title_songs = _songs(rom, _address(cpu, 0x15A, high), table)
        if cpu[0x16C7] in bank.title_songs:
            bank.title_slot = cpu[0x16C7]
    return bank

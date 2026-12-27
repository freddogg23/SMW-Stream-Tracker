"""Read AddmusicM's table and identify its live WRAM slot without emulation.

Table, byte order and RATS format reference:
KungFuFurby/AddMusicKFF, addmusicMRemover.pl (DeleteMusic, DeleteRatsData).
The driver and upload checks below are for the $0F:C074 loader.
"""
from __future__ import annotations

import struct

from smw_music_score import legacy_score_key, score_keys


# Exact transfer fingerprints from multiple local builds. Verified against
# labeled stock AMK scores by comparing the pitch sequence of every channel
# and the timing of each arrangement. These names never depend on a slot ID.
STOCK_BY_DIGEST = {
    "76c9a12f8b4d72bc7476dbbccbb5354e38c3801a2030bc525052f2c9ea7dc30a": "Piano",
    "1fb2f635b9d5e162852d1f33915d78453908f286255de818f184c03b6f1eefde": "Here We Go!",
    "c9fffff78e5b784d9300cf006c9b7e062a40f077f3640be25f174c15d4e1e751": "Water",
    "36f33d7920b3cb44f1d5a48ce351f6d29278029ec148dc615511e205d3ef91d7": "Bowser",
    "38f83b1a4a1df0149ba4fdb32ad8900e8273b35735d3d2c1b61915a581a06155": "Boss",
    "3d289cd917feafb5083d18a5b3d66d7b62b9b13a694a0585cac1128292cd77d0": "Cave",
    "7844c2dadb35872d39354c81e135210777fc8b4424e25273e2d7a3cb38d89469": "Ghost House",
    "12c11de44c83b43ca595c98bc202b833588c8d9563d8c1fe4cc98f232d43dbbc": "Castle",
    "138ce8923c89da6c0fdc240bbfd8327c6313e559a516453b9e47114fd8aca92c": "Switch Palace",
    "ee196546773c8c9c9efa03540953be7ab8b66009988580f4c39f5e5ab67da816": "Welcome",
    "d8f32255ba6092a8ba25bae25cf778fdc7e3b86317954a57e72a948c8b80f749": "Title",
    "3cd6a25e7d73c6b5ecdf5aba4f2fb9e90dcc2bade0f9aab956b146916d252bc3": "Valley of Bowser Appears",
    "fc45cf17e8a652ae4f477145f56180b68684a29d438226b60921f996630d56c7": "Overworld",
    "aec2724dfbfbe9a4dd7e30f3f6e66e8a25e580f4c462a84e7a6e9e6f32188f86": "Yoshi's Island",
    "8d0a061e908f84c642835a50b45af76cba30a75495f6ad16603ca5b22189dd9b": "Vanilla Dome",
    "ad58e4495894ff14079e8d68b5e723a5409788957f0f16897840ebf7fba0242f": "Star Road",
    "fb1490875427ce4df6116b2516dd5f9a5935003ab628cafd7d63bb0879b4db67": "Forest of Illusion",
    "1575ebbea0bc524106f34b8abcae203ed71c600c167d39d6ba79d646cab27039": "Valley of Bowser",
    "0567bc46307965fc70f50cb14ab5e10dacedcdfa55854a6d2e5010c4b8dbcf0d": "Special World",
}


class AddmusicM(dict):
    """One slot namespace for levels, maps and the title screen."""

    def __init__(self, register):
        super().__init__()
        self.slot_address = f"{0xF50000 + register - 0x7E0000:06X}"


def _register(rom):
    # The NMI command hook must still point at this driver. Some repatched
    # ROMs retain the old table, so a RATS tag alone is insufficient.
    if (len(rom) < 0x80000 or rom[0x7FD5] not in (0x20, 0x30)
            or rom[0x78000:0x78008] != b"STAR\x00\x70\xff\x8f"
            or rom[0x179:0x17F] != b"\xad\xfb\x1d\x5c\x74\xc0"
            or rom[0x17F] not in (0x0F, 0x8F)
            or rom[0x7C074:0x7C076] != b"\xd0\x5a"):
        return None
    # The free RAM address is configurable. Require the reset, compare,
    # update and table-index instructions to agree and stay inside WRAM.
    addr = rom[0x7C0EF:0x7C0F2]
    if (addr[2] not in (0x7E, 0x7F)
            or rom[0x7C063:0x7C067] != b"\x8f" + addr
            or rom[0x7C0D0:0x7C0D4] != b"\xcf" + addr
            or rom[0x7C0EE] != 0x8F
            or rom[0x7C2E9:0x7C2F8] != bytes.fromhex("a9008504 a9e08505 a90f8506 c230 af")
            or rom[0x7C2F8:0x7C2FB] != addr
            or rom[0x7C2FB:0x7C305] != bytes.fromhex("29ff00 8508 0a 18 6508 a8")):
        return None
    return int.from_bytes(addr, "little")


def _keys(rom, address, song_keys):
    if not address & 0x8000 or address >> 16 in (0x7E, 0x7F):
        return ()
    start = ((address >> 16) & 0x7F) * 0x8000 + (address & 0x7FFF)
    if start < 8 or start + 12 > len(rom) or rom[start-8:start-4] != b"STAR":
        return ()
    size, inverse, length, base, intro, main, repeat, target = struct.unpack_from(
        "<8H", rom, start - 4)
    # The first transfer holds the sequence. A separate eight-byte upload
    # and the end command follow. Neither is part of the fingerprint.
    end = start + 4 + length
    if (size ^ inverse != 0xFFFF or size + 1 != length + 20 or end + 16 > len(rom)
            or base != 0x5400 or length > 0x2BFF
            or rom[end:end+4] != b"\x08\x00\xc9\x17" or rom[end+12:end+14] != b"\0\0"
            or repeat != 0xFF or target != base + 2 or main != base + length - 16
            or intro not in (main, main - 16) or intro <= base + 0x60):
        return ()
    data = rom[start+4:end]
    tables = [main-base] if intro == main else [intro-base, main-base]
    # Both phrase tables are at the end. An equal pair repeats a single
    # phrase. Keep the original ARAM addresses for loop and channel reads.
    starts = [ptr for table in tables for ptr in struct.unpack_from("<8H", data, table) if ptr]
    if not starts or min(starts) != base + 0x60 or max(starts) >= intro:
        return ()
    raw = song_keys(data, base)
    if not raw:
        return ()
    # Keep the strong, unmodified sequence key in both community positions.
    # The AMK relocation key assumes its channel tables precede the streams.
    with legacy_score_key("AMM", raw[0]):
        scores = score_keys(data, base, tables, data_start=0x60, data_end=intro-base)
    return (raw[0], raw[0]) + scores


def read_amm(rom, song_keys):
    """Return verified AddmusicM slots, or None for an unrecognized loader."""
    register = _register(rom)
    if register is None:
        return None
    slots = AddmusicM(register)
    # SEQOFS is $0F:E000 in LoROM. Its 24-bit entries are big-endian.
    for slot in range(1, 255):
        pos = 0x7E000 + 3 * slot
        address = int.from_bytes(rom[pos:pos+3], "big")
        if address:
            keys = _keys(rom, address, song_keys)
            if keys:
                slots[slot] = keys
    return slots or None

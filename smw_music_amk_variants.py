"""Validated transfer tables for relocated AddmusicK and compressed @AMN.

The active jump, table-index instructions and WRAM selector must agree
with the header. Only the resulting fingerprints leave this reader.
"""
import struct


# Exact fingerprints of the alternate stock arrangements. Matched against
# the stock catalog using channel pitch sequences, timings and stream
# signatures. The two Bowser scenes have distinct tempo changes.
STOCK_BY_DIGEST = {
    "bf0dfe1002868fdfdd54951d05415add79fe3f0d6fb1f5db085aa2153f97f1cd": "Piano",
    "2c1ff583318b062f4eb01f6ec63657c14ed97cb0005ca3c8170484d2bb6015f5": "Here We Go!",
    "152bd21f526eb378af6c710fdddcbbd166fe99662b2f1150f11f983553a684a4": "Water",
    "130c90e73ce58070bbeddcdc0d39805a186c1db1056bcf0be9a825e55442ecea": "Bowser",
    "a1492def64f9eb3376d726585dbb88d5a7d44b33303f48457c5c4a2def06d9c8": "Boss",
    "62c42e71d4c3342e5dcedcfd1bed6340ac40fe20c0ade10309ab7704914e322c": "Cave",
    "5272e81d33556086cc66327c0b6a53f787bd48df83ff1597f0d251f30861edd9": "Ghost House",
    "b9d81dada769279776b2c87754f571707dbf06ca1e96d23af231d14b1eba7e45": "Castle",
    "812c663098467fb30fda1da7406a75d06ea5e2a938e21fec1790af45369a77a2": "Switch Palace",
    "26a322930bedeabba602056bb64a357c63440d4919a21e7a53e425b40325c604": "Welcome",
    "ae0e86c4ebba75fed58f55cbd01fe64415ab252e6870b6acd7cc78d48bad9434": "Egg is rescued",
    "111f8ca6eb2fe4e224174360b0aaf90c83e4e183f8ba714aa3a61aa518a81565": "Title",
    "0899f6d8f5860e7ffef8d1109133659b4c835a71bf46ac0f0ccc65078be458d5": "Valley of Bowser Appears",
    "9576876c53240bab1df366364e0679190071792d68c12d976e5609197d16ddfb": "Overworld",
    "db43673525a7ecf0e5c40b1603962bd236323740910bb41ad3f79c274a16df69": "Yoshi's Island",
    "4c7cb086b36ec97a21339aebff848088f9c16e75d1dd40cb648adfdf70b8909f": "Vanilla Dome",
    "60894a46fdc012e6ab0d9800b8edbb79c01cb362ebf0803cc27a9728724da0e5": "Star Road",
    "d90f47334399360b2d45d54e8535005bbcea9ac9efc46f9f941ff7c532b252da": "Forest of Illusion",
    "292cd23215cd65ba624c14e87026e03451259721382321cf0d2275dddc5a39a9": "Valley of Bowser",
    "840d310b8c83dd9cdfbc2d1d32677bbfd43e05cb6f7f4dbcc24346908a0770d8": "Special World",
    "0ad12ee09ad334d05030a58fb602868ab56dd2797766208312d80d9aaa511b64": "Bowser Scene 2",
    "1f348301e61f8e1a0f1176ef7cf963cf02a552d877c1404e7a1664485bd33018": "Bowser Scene 3",
    "5c508f7e0b909f7dc03a516955a53ca8fb25b316ff908ba8ee8f020134426965": "Bowser Defeated",
    "70349fe55838c2517f0ead1fb45a00c7a4684bb0cb3b5c3c97d8a00e1495db0f": "Bowser Interlude",
    "b13c4b0f8fa81f63410a3fd033de2e5c2aeda437d6e1c474ccd828663ae2efe2": "Bowser Zoom In",
    "9f71cac452870dc1862d7ade4b3c2cbabb42a9751519b11d148d9c89ddde45e1": "Bowser Zoom Out",
    "24b18de13f484785de6e6052c4179f800433b14dc57a0f64a3b047116766ac0e": "Princess Rescued",
    "cb4efbfbd0007cbcb55d122b8070a80f44c0a318857407c8e683d969de88d44c": "Staff Roll",
    "01d3d0f63db3fe61c58a49c1b6faf2a0bf6b157d3f771de09eb8b282d1f71055": "Yoshis' Home",
    "bb674208c7b00ae71ea3dd65f40dddc45e32eb2035befe4d781f59004dc1169b": "Cast List",
    "89917bd6be0681fbe804be672f9cc74fe03df9e50cf04a452146723ac64db273": "Bowser Defeated",
    "0957729385e2d62bf79edd8806d993711f6d61f42f70d9312bcddcb66e40f53d": "Bowser Zoom Out",
}


class VariantSongs(dict):
    def __init__(self, address):
        super().__init__()
        self.slot_address = f"{0xF50000 + address - 0x7E0000:06X}"


def _pc(address, mapper):
    bank = address >> 16
    if mapper == 0x31:
        if bank >= 0xC0 or (0x80 <= bank < 0xC0 and address & 0x8000):
            return address & 0x3FFFFF
        raise ValueError
    if not address & 0x8000 or bank in (0x7E, 0x7F):
        raise ValueError
    if mapper == 0x23:
        if bank & 0x40:
            raise ValueError
        if bank >= 0x80:
            bank -= 0x40
    return (bank & 0x7F) * 0x8000 + (address & 0x7FFF)


def _u24(rom, pos):
    return int.from_bytes(rom[pos:pos+3], "little")


def _amk_register(driver, table, sa1):
    # The command port is mirrored at $7DFB on SA-1. The upload routine
    # indexes the header's table with that same port multiplied by three.
    command = b"\xad\xfb\x7d" if sa1 else b"\xad\xfb\x1d"
    index = command + bytes.fromhex("29ff00 8500 0a 18 6500 aa e220")
    load = b"\xbd" + table + b"\x85"
    if index + load + b"\0\xe8" + load + b"\x01\xe8" + load + b"\x02" not in driver:
        raise ValueError
    # Require both the compare and the persistent store. Do not trust a
    # register seen in an unrelated instruction or data block.
    for skip in (0x0D, 0x14):
        pos = driver.find(command + bytes((0xF0, skip, 0xCF)))
        if pos >= 0:
            addr = driver[pos+6:pos+9]
            if (len(addr) == 3 and addr[2] in (0x7E, 0x7F)
                    and command + b"\x8f" + addr in driver
                    and b"\x8d\x42\x21\x8f" + addr in driver):
                return int.from_bytes(addr, "little")
    raise ValueError


def _loader(rom):
    if rom[0x75:0x79] in (b"\x5c\x20\x80\x0e", b"\x5c\x33\x80\x0e"):
        mapper = rom[0x7FD5]
        if mapper not in (0x20, 0x30, 0x23):
            raise ValueError
        header = 0x70000
        hook = _u24(rom, 0x76)
        if hook == 0x0E8033:
            # @AMN stores slot 1 at the header pointer. Its loader indexes
            # from three bytes earlier, then expands into SA-1 BW-RAM.
            first = _u24(rom, header+4)
            if (mapper != 0x23 or rom[header:header+4] != b"@AMN"
                    or not 0x0E8600 <= first < 0x0EFD00
                    or rom[0x70039:0x7003C] != b"\xac\xfb\x7d"
                    or rom[0x70062:0x70069] != bytes.fromhex("98 f006 cf00b07f")
                    or rom[0x7009D:0x700A4] != bytes.fromhex("8f00b07f 8ded0f")):
                raise ValueError
            index = (bytes.fromhex("aded0f 29ff00 8500 0a 18 6500 aa bd")
                     + struct.pack("<H", (first & 0xFFFF)-3)
                     + bytes.fromhex("8500 e220 bd")
                     + struct.pack("<H", (first & 0xFFFF)-1)
                     + bytes.fromhex("8502 22f8810e"))
            if not rom.startswith(index, 0x700E8):
                raise ValueError
            return mapper, _pc(first, mapper), 0x7FB000, True
    elif rom[0xFFD5] == 0x31 and rom[0x8088] == 0x5C:
        # Relocated fast HiROM, with its own active JML in bank zero.
        mapper = 0x31
        hook = _u24(rom, 0x8089)
        header = _pc(hook, mapper) - 0x20
        if header < 0 or header+0x20 >= len(rom):
            raise ValueError
    else:
        raise ValueError
    if rom[header:header+5] not in (b"@AMK\0", b"@AMK\x01"):
        raise ValueError
    pointer = _u24(rom, header+8)
    table = _pc(pointer, mapper)
    if pointer >> 16 != hook >> 16 or not header+32 < table <= min(header+0x3000, len(rom)):
        raise ValueError
    register = _amk_register(rom[header+32:table], rom[header+8:header+10], mapper == 0x23)
    return mapper, table, register, False


_BIT_REVERSE = bytes(int(f"{v:08b}"[::-1], 2) for v in range(256))


def _unpack(block):
    """Read one bounded LC_LZ3 transfer. Never borrow from an adjacent slot."""
    out = bytearray()
    pos = 0
    while pos < len(block):
        control = block[pos]
        pos += 1
        if control == 0xFF:
            return out
        command = control >> 5
        length = (control & 31) + 1
        if command == 7:
            command = (control >> 2) & 7
            length = ((control & 3) << 8) + block[pos] + 1
            pos += 1
        if len(out) + length > 0x8004:
            raise ValueError
        if command == 0:
            out.extend(block[pos:pos+length])
            pos += length
        elif command == 1:
            out.extend(bytes((block[pos],)) * length)
            pos += 1
        elif command == 2:
            out.extend((block[pos:pos+2] * ((length+1)//2))[:length])
            pos += 2
        elif command == 3:
            out.extend(bytes(length))
        elif command in (4, 5, 6):
            source = block[pos]
            pos += 1
            if source & 0x80:
                source = len(out) - 1 - (source & 0x7F)
            else:
                source = (source << 8) | block[pos]
                pos += 1
            for _ in range(length):
                if source < 0 or source >= len(out):
                    raise ValueError
                value = out[source]
                out.append(_BIT_REVERSE[value] if command == 5 else value)
                source += -1 if command == 6 else 1
        else:
            raise ValueError
    raise ValueError


def _transfer(rom, start, end, compressed):
    if compressed:
        block = _unpack(rom[start:min(start+0x10000, end)])
        length, base = struct.unpack_from("<HH", block)
        if length + 4 != len(block):
            raise ValueError
        return "compressed", base, bytes(block[4:])
    length, base = struct.unpack_from("<HH", rom, start)
    kind = "untagged"
    if rom[start-8:start-4] == b"STAR":
        size, inverse = struct.unpack_from("<HH", rom, start-4)
        if size ^ inverse != 0xFFFF:
            raise ValueError
        kind = "tagged"
        if length != size - 3:
            # Some loaders use a fixed upload window, while the RATS tag
            # still identifies the exact amount of sequence data stored.
            if length != 0x2100 or not 3 <= size <= length+3:
                raise ValueError
            kind, length = "fixed", size - 3
    if start + length + 4 > end:
        raise ValueError
    return kind, base, rom[start+4:start+4+length]


def _validate(data, base):
    if not (20 <= len(data) <= 0x8000 and 0x800 <= base <= 0x10000-len(data)):
        raise ValueError
    first, second, flag, target = struct.unpack_from("<4H", data)
    if second == 0:
        header = 4
    elif second == 0xFF and flag == base:
        header = 6
    elif second == first+16 and flag in (0xFF, 0x1C0) and target in (base, base+2):
        header = 8
    else:
        raise ValueError
    # Instrument setup before the table is allowed. Every channel must be
    # inside this transfer, and the first must follow the last table.
    if first < base + header:
        raise ValueError
    count = 16 if header == 8 else 8
    starts = [v for v in struct.unpack_from(f"<{count}H", data, first-base) if v]
    if not starts or min(starts) != first+count*2 or max(starts) >= base+len(data):
        raise ValueError


def _read_bank(rom, mapper, table, register, compressed, song_keys):
    entries = {}
    for slot in range(int(compressed), 256):
        if table+3 > len(rom):
            raise ValueError
        addr = _u24(rom, table)
        table += 3
        if addr == 0xFFFFFF:
            break
        if addr:
            start = _pc(addr, mapper)
            if not 0 < slot < 255 or not 8 <= start < len(rom)-4:
                raise ValueError
            entries[slot] = start
    else:
        raise ValueError
    # Consistency across the entire table permits reading tag-stripped
    # builds without accepting one broken tag or stale pointer as valid.
    starts = sorted(set(entries.values()))
    if len(starts) < 4:
        raise ValueError
    bank = None
    by_start = {}
    for start, end in zip(starts, starts[1:] + [len(rom)]):
        kind, base, data = _transfer(rom, start, end, compressed)
        _validate(data, base)
        if bank is not None and bank != (kind, base):
            raise ValueError
        bank = kind, base
        by_start[start] = song_keys(data, base)
    slots = VariantSongs(register)
    slots.update((slot, by_start[start]) for slot, start in entries.items() if by_start[start])
    return slots or None


def read_variant(rom, song_keys):
    """Try additional verified layouts only when the standard reader failed."""
    if not 0x78000 <= len(rom) <= 0x800000 or len(rom) % 0x8000:
        return None
    try:
        return _read_bank(rom, *_loader(rom), song_keys)
    except (IndexError, ValueError, struct.error):
        return None

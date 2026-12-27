"""Opt-in, isolated game-side saving for the tested Lurn 2 Shell revision.

Only applied to a new launch copy. Never patch an installed ROM, a running
console, or a save file. The game owns both its extended SRAM and checksums.
"""

from hashlib import sha256
from pathlib import PurePosixPath
import stat
import uuid


LURN_SHA256 = "5db5cbd5db5200a695de1495dbcff3df4b0b44b3e9148cb8ebe1f19ca5dad5ea"
LEVEL_SAVE_SHA256 = "aeb39c279efa2b858e37f750b8f79866114063f8e91da3c00afa80eb1c5ea58e"
LURN_SIZE = 2 * 1024 * 1024
VARIANT_DIR = "Tracker Autosave"


def _on_map_return() -> bytes:
    """65816 subroutines in bank 04. Both hooks run in the map event
    handler. Leave the Start menu, retries and ordinary map movement alone.
    """
    code = bytearray()
    targets = {}
    branches = []

    def emit(hex_bytes):
        code.extend(bytes.fromhex(hex_bytes))

    def branch(opcode, label):
        emit(opcode)
        branches.append((len(code), label))
        code.append(0)

    def guard(test, opcode):
        emit(test)
        branch(opcode, "skip")

    # $04:A1C0. The game asks whether this tile is a save point. Use
    # its normal save-point path BEFORE Mario walks to the next tile.
    emit("08 c2 30 48 da e2 30 20 e4 a1")
    branch("90", "normal_tile")
    emit("c2 30 fa 68 a9 80 00 a2 07 00 28 6b")
    targets["normal_tile"] = len(code)
    emit("c2 30 fa 68 28 5c 10 ba 03")  # delegate to original tile check
    if len(code) > 0x24:
        raise ValueError("Overlapping tile check.")
    code.extend([0xff] * (0x24 - len(code)))

    # $04:A1E4. Carry set if a new exit can be saved. A and X are 8-bit.
    guard("ad 00 01 c9 0e", "d0")       # actual overworld
    guard("ad d5 0d 3a c9 02", "b0")    # normal or secret exit
    guard("ad 0a 01", "d0")             # tested Mario A only
    guard("ad 2e 1f", "f0")             # positive count
    guard("c9 79", "b0")                # no more than 120 map events
    guard("af 8c 00 70 cf 39 02 70", "d0")  # both native slots agree
    emit("c9 ff")
    branch("d0", "existing")
    guard("ad 2e 1f c9 01", "d0")       # only the first exit can start a file
    branch("80", "save")
    targets["existing"] = len(code)
    guard("cd 2e 1f", "b0")             # no repeat or backwards saves
    emit("a2 0e")                       # every previous event must still exist
    targets["event"] = len(code)
    emit("bf 60 00 70 3d 02 1f")
    guard("df 60 00 70", "d0")
    emit("ca")
    branch("10", "event")
    targets["save"] = len(code)
    emit("38 60")
    targets["skip"] = len(code)
    emit("18 60")
    if len(code) > 0x80:
        raise ValueError("Overlapping level save routines.")
    code.extend([0xff] * (0x80 - len(code)))

    # $04:A240. On the game's first interactive save-dialog frame only,
    # accept the default Save and Continue through its own input handler.
    # The game controls all timing, extended data, checksums and closing.
    emit("08 c2 30 48 da e2 30 20 e4 a1")
    branch("90", "prompt")
    emit("ad d9 13 c9 05")              # end of an actual map event
    branch("d0", "prompt")
    emit("ad 87 1b c9 07")              # save dialog ready
    branch("d0", "prompt")
    emit("ad 92 1b 0d 91 1b")           # default choice, first frame
    branch("d0", "prompt")
    emit("ad d5 1f cd 2e 1f")           # staged count matches live count
    branch("d0", "prompt")
    emit("a9 10 04 16")                 # Start, no other controls affected
    targets["prompt"] = len(code)
    emit("c2 30 fa 68 28 5c a8 9b 00")   # original menu handler
    for offset, label in branches:
        code[offset] = (targets[label] - offset - 1).to_bytes(1, "little", signed=True)[0]
    return bytes(code)


def make_level_save_copy(original: bytes) -> bytes:
    if len(original) != LURN_SIZE or sha256(original).hexdigest() != LURN_SHA256:
        raise ValueError("Unsupported game revision for automatic level saves.")
    output = bytearray(original)
    body = _on_map_return()
    # Reserve unused space with an eight-byte RATS tag for ROM tools.
    start = 0x221C0
    size = len(body) - 1
    if output[start - 8:start + len(body)] != b"\xff" * (8 + len(body)):
        raise ValueError("The level save routine cannot fit in this revision.")
    output[start - 8:start] = b"STAR" + size.to_bytes(2, "little") + (size ^ 65535).to_bytes(2, "little")
    output[start:start + len(body)] = body
    output[0x20f8a:0x20f8e] = bytes.fromhex("22 c0 a1 04")
    output[0x273fa:0x273fe] = bytes.fromhex("22 40 a2 04")
    checksum = sum(output) & 0xffff
    output[0x7fdc:0x7fe0] = (checksum ^ 65535).to_bytes(2, "little") + checksum.to_bytes(2, "little")
    if sha256(output).hexdigest() != LEVEL_SAVE_SHA256:
        raise ValueError("The generated level save copy does not match the tested version.")
    return bytes(output)


def is_lurn(path: str) -> bool:
    name = PurePosixPath(path).stem.casefold()
    return name == "lurn 2 shell" or name == "lurn 2 shell [smwc 33600]"


def prepare_level_save_launch(sftp, original, *, checksum, allow_install):
    """Select an existing verified sibling or install one with explicit consent.

    Called after normal cartridge resolution, only for a standard SNES launch.
    Keep the original basename so Main opens the same save on its active drive.
    """
    source = PurePosixPath(original)
    if (not is_lurn(original) or source.suffix.lower() not in (".sfc", ".smc")
            or not source.is_absolute() or ".." in source.parts
            or source.parent.name.casefold() == VARIANT_DIR.casefold()):
        return original
    info = sftp.lstat(original)
    if (not stat.S_ISREG(info.st_mode) or info.st_size != LURN_SIZE
            or checksum(original) != LURN_SHA256):
        return original
    directory = str(source.parent / VARIANT_DIR)
    destination = str(source.parent / VARIANT_DIR / source.name)
    try:
        folder = sftp.lstat(directory)
    except FileNotFoundError:
        folder = None
    if folder is not None and not stat.S_ISDIR(folder.st_mode):
        raise RuntimeError("The Tracker Autosave folder is unavailable. No files were replaced.")

    def verify(path):
        entry = sftp.lstat(path)
        if (not stat.S_ISREG(entry.st_mode) or entry.st_size != LURN_SIZE
                or checksum(path) != LEVEL_SAVE_SHA256):
            raise RuntimeError("The separate Lurn 2 Shell autosave copy could not be verified. "
                               "Check the Tracker Autosave folder. No existing files were replaced.")

    try:
        verify(destination)
    except FileNotFoundError:
        if not allow_install():
            return original
        with sftp.open(original, "rb") as handle:
            payload = make_level_save_copy(handle.read(LURN_SIZE + 1))
        if folder is None:
            sftp.mkdir(directory)
        temporary = str(PurePosixPath(directory) / (uuid.uuid4().hex + ".part"))
        # Standard SFTP rename refuses an existing destination. Never use
        # posix_rename (replacement) or open an existing file for writing.
        with sftp.open(temporary, "wx") as handle:
            handle.write(payload)
        verify(temporary)
        if checksum(original) != LURN_SHA256:
            raise RuntimeError("The original game changed while preparing the autosave copy.")
        sftp.rename(temporary, destination)
        verify(destination)
    return destination

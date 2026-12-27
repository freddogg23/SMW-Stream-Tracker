"""Identify the SNES cartridge menu entry used by the selected MiSTer RBF."""

from dataclasses import dataclass
from datetime import datetime
import hashlib
from pathlib import PurePosixPath
import re
import stat


@dataclass(frozen=True)
class SnesCore:
    rbf: str  # MiSTer Main resolves this relative prefix, without the extension.
    slot: int | None
    filename: str
    reason: str
    storage_root: str = "/media/fat"


# MiSTer-devel/SNES_MiSTer commit 7e9ec639 changed cartridges from FS0 to
# FS1 and SPCs from FS1 to FS4. The official releases on either side are
# 20250605 and 20260325. Do not infer a cartridge slot from Main's version.
# From releases/SNES_*.rbf, keyed by file size. Each tuple contains the first
# 16 hex digits of SHA-256 of the first 4096 bytes, and the release date.
# This small sample identifies renamed builds without pulling a 4 MB core
# over SFTP per game. It is not an integrity or authenticity check.
_RELEASES = {
    3752528: ("38eed690c2ab6ea3", "20181129"),
    3768984: ("98a9d0281ff84d21", "20181201"),
    3499148: ("40fa8c0b961c2fbd", "20181206"),
    3488596: ("268d3d92868d8d56", "20181207"),
    3844772: ("bb781b4451f13c4d", "20181213"),
    3808528: ("b534081ecaf5c910", "20181219"),
    3875588: ("33bb76718b3e8316", "20181223"),
    3870428: ("caa6e2d027f44ce4", "20181225"),
    3855620: ("02ec4ad0dd34a61a", "20181227"),
    3857292: ("438d3f42367ae2ef", "20181231"),
    3851160: ("f3cfca96b8061992", "20190108"),
    3922300: ("2f8d97d2eb60dee0", "20190124"),
    3944520: ("a4fe430086dfb557", "20190204"),
    4036516: ("33a4fcc8989e8015", "20190225"),
    4145656: ("ce5a79365619488b", "20190303"),
    4170768: ("e2e75ec2c36e9a23", "20190308"),
    4141476: ("91eaeb0c82808214", "20190309"),
    4154580: ("6db8e570024783f0", "20190412"),
    4200160: ("169f8836afe6e659", "20190510"),
    4188204: ("05ffc6079a2b4cc9", "20190513"),
    4190372: ("37f0a6dbbc5c9651", "20190515"),
    4201012: ("482e0de5f26753f0", "20190517"),
    4171868: ("46c7335bf9fca4fe", "20190609"),
    4230296: ("a46061f244612c86", "20190627"),
    4215740: ("8cb54c5bd2e6aa4c", "20190703"),
    4210292: ("7b860655009136fa", "20190719"),
    4220536: ("f83776dcab57da29", "20190820"),
    4226936: ("414f278c96df8efe", "20190823"),
    4231024: ("0e56608905406b7b", "20190824"),
    4226664: ("6edcfdbcdcfa865d", "20190911"),
    4196564: ("bdcbd47c817986ea", "20190912"),
    4288308: ("19ff6f0e24ec218d", "20190921"),
    4334328: ("2009bb0dc0a637ca", "20190927"),
    4334180: ("80dea7e3234ec449", "20191014"),
    4288928: ("311eb9fc536de7e3", "20191019"),
    4283736: ("2c5ddb1d921961d7", "20191117"),
    4280712: ("e168c26519b2f061", "20200106"),
    4292376: ("2372b73b3400076c", "20200108"),
    4299124: ("bd5e1865f4580535", "20200212"),
    4297328: ("14076f05553ae4f0", "20200326"),
    4298036: ("ed0c2400e17879c7", "20200511"),
    4285404: ("d2ec1ee05cb7d0e8", "20200530"),
    4316816: ("7fbccf3d3c206a65", "20200618"),
    4317744: ("fbc9d63808886c02", "20200701"),
    4317992: ("e8ab69a2627a4930", "20200908"),
    4304228: ("027f382610439b7b", "20200929"),
    4322968: ("30afa56222586791", "20201014"),
    4324420: ("78c1fc1ce335ca57", "20201027"),
    4347500: ("227795074b235f02", "20201106"),
    4339652: ("a3fb29d3cc669a62", "20210121"),
    4329648: ("24aa0ea44d95c0ad", "20210210"),
    4320828: ("6aaf1cb00901a556", "20210222"),
    4338680: ("23033889861d5e2b", "20210225"),
    4346648: ("89908d93fbdcbbf0", "20210620"),
    4342928: ("e2b46807922578c1", "20210713"),
    4345804: ("13aa0e19925a96b0", "20211126"),
    4335048: ("d79f248f73a1cb12", "20211214"),
    4349820: ("16ba61dd0e605bca", "20220105"),
    4326548: ("3f4ca792a7bb9caf", "20220202"),
    4335548: ("7aff5aec06ae2c60", "20220212"),
    4334708: ("8a3b6ad2d13d6f4c", "20220326"),
    4340652: ("07fe60bf41ee45ae", "20220517"),
    4341308: ("13a05fb2be461dba", "20220519"),
    4351640: ("1c946d583e75c83d", "20220620"),
    4348224: ("1873b024d3c05ef6", "20220624"),
    4359800: ("7f3bf7b88b6b8198", "20220712"),
    4357420: ("a2430748bfda07d5", "20220909"),
    4366308: ("2ebbc8438a7ac76a", "20230223"),
    4367248: ("a5ee2484715a57a2", "20230803"),
    4371580: ("c3478b1f5e21b726", "20231204"),
    4347948: ("c43b95830e7f33fc", "20240408"),
    4353384: ("c98a390766cafb04", "20240919"),
    4359776: ("5f93d299b855f98c", "20241228"),
    4364508: ("a9688c6297287f22", "20250525"),
    4362172: ("0fa81ed311c0ed45", "20250605"),
    4434968: ("5844df3c5653539a", "20260325"),
    4440268: ("06fbf680628597eb", "20260603"),
}


def mister_storage_root(sftp) -> str:
    """Follow FindStorage in MiSTer Main, including its SD default."""
    try:
        with sftp.open("/media/fat/config/device.bin", "rb") as stream:
            selected = stream.read(4)
    except FileNotFoundError:
        return "/media/fat"
    if len(selected) != 4:
        raise RuntimeError("Could not read MiSTer's storage selection. Check the SD card and retry.")
    if not int.from_bytes(selected, "little"):
        return "/media/fat"

    # When USB storage is selected Main uses the first non-ext mount, 0–3.
    with sftp.open("/proc/mounts", "rb") as stream:
        mounts = stream.read(65536).splitlines()
    roots = set()
    for line in mounts:
        fields = line.split()
        if (len(fields) >= 3 and re.fullmatch(rb"/media/usb[0-3]", fields[1])
                and fields[2] not in {b"ext2", b"ext3", b"ext4"}):
            roots.add(fields[1].decode("ascii"))
    if not roots:
        raise RuntimeError("MiSTer is set to USB storage. Check the USB drive or select the SD card.")
    return min(roots)


def mister_rom_search_roots(configured_root: str, storage_root: str) -> tuple[str, ...]:
    """Find the tracker's ROM folder on the active drive and the original SD card."""
    if not re.fullmatch(r"/media/(?:fat|usb[0-3])", storage_root):
        raise ValueError("Invalid MiSTer storage drive.")
    folder = PurePosixPath(configured_root)
    if (".." in folder.parts or not str(folder).isprintable()
            or not folder.is_relative_to("/media/fat/games/SNES")):
        raise ValueError("The MiSTer ROM folder must be inside /media/fat/games/SNES.")
    if storage_root == "/media/fat":
        return (str(folder),)
    active = PurePosixPath(storage_root) / folder.relative_to("/media/fat")
    return str(active), str(folder)


def _official_release(sftp, folder: PurePosixPath, entry) -> str | None:
    match = _RELEASES.get(entry.st_size)
    if not match:
        return None
    digest, date = match
    with sftp.open(str(folder / entry.filename), "rb") as stream:
        sample = stream.read(4096)
    return date if hashlib.sha256(sample).hexdigest()[:16] == digest else None


def _select(entries, stem: str):
    # support/arcade/mra_loader.cpp get_rbf(): case-insensitive prefix
    # followed by '_' or '.', then bytewise strcmp over the entire filename.
    prefixes = (stem.lower() + "_", stem.lower() + ".")
    return max(
        (entry for entry in entries if entry.filename.lower().startswith(prefixes)),
        key=lambda entry: entry.filename.encode("utf-8"),
        default=None,
    )


def detect_snes_core(sftp, *, retroachievements: bool = False) -> SnesCore:
    """Return the core Main would open and its ROM slot, or None for an unknown slot.

    No load command is sent. In particular an unknown core must not be probed
    by first sending a cartridge to what may be its SPC player.
    """
    relative = "_RA_Cores/Cores" if retroachievements else "_Console"
    storage_root = mister_storage_root(sftp)
    folder = PurePosixPath(storage_root) / relative
    missing = (
        "The RetroAchievements SNES core is missing. Run RetroAchievements Setup "
        "or choose the normal SNES core." if retroachievements else
        f"No SNES core was found in {folder}. Install the SNES core and try again."
    )
    try:
        listing = sftp.listdir_attr(str(folder))
    except FileNotFoundError as exc:
        raise RuntimeError(missing) from exc
    entries = [
        entry for entry in listing
        if entry.filename.lower().endswith(".rbf")
        and "/" not in entry.filename and "\\" not in entry.filename
        and not stat.S_ISDIR(getattr(entry, "st_mode", None) or 0)
    ]
    stem = "SNES"
    chosen = _select(entries, stem)
    if chosen is None:
        # A user may have renamed the RBF entirely. Only select a proven,
        # unambiguous match and check that Main can select it by its own stem.
        known = [(item, date) for item in entries
                 if (date := _official_release(sftp, folder, item))]
        if not known:
            raise RuntimeError(missing)
        if len(known) != 1:
            raise RuntimeError("Multiple renamed SNES cores were found. Name the desired core SNES.rbf.")
        chosen, release = known[0]
        stem = chosen.filename[:-4]
        if (not stem.strip(" .") or not stem.isprintable()
                or _select(entries, stem) is not chosen):
            raise RuntimeError("MiSTer cannot uniquely select this core. Rename it to SNES.rbf.")
    else:
        if not chosen.st_size:
            raise RuntimeError(f"The selected SNES core is empty. Reinstall {chosen.filename}.")
        release = _official_release(sftp, folder, chosen)

    rbf = f"{relative}/{stem}"
    filename = chosen.filename
    if release:
        return SnesCore(rbf, 0 if release <= "20250605" else 1, filename, f"Official SNES {release}", storage_root)

    dated = re.fullmatch(r"SNES_([0-9]{8})\.rbf", filename, re.IGNORECASE)
    if dated:
        date = dated[1]
        try:
            datetime.strptime(date, "%Y%m%d")
        except ValueError:
            pass
        else:
            if "20181129" <= date <= "20250605" or date >= "20260325":
                return SnesCore(rbf, 0 if date <= "20250605" else 1, filename, "SNES release date", storage_root)
    if retroachievements and filename.lower() == "snes.rbf":
        # The official RA distribution uses a fixed filename and FS1.
        return SnesCore(rbf, 1, filename, "RetroAchievements SNES", storage_root)

    return SnesCore(rbf, None, filename, "Unknown SNES build", storage_root)

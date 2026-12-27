"""Read-only identification when a bridge cannot supply the loaded ROM's path."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import threading
import time
import zlib


EXTENSIONS = {".sfc", ".smc", ".fig", ".bin"}
# Linear ROM offsets as exposed by usb2snes. Compare code and data banks in
# addition to the SNES header, which may be identical in unrelated hacks.
SAMPLE_OFFSETS = (0x0000, 0x2E000, 0x70000)
SAMPLE_LENGTH = 64
MAX_ROM = 8 * 1024 * 1024


def retroarch_content(status: str | None) -> tuple[str, int | None, bool]:
    """Preserve commas and periods in the content basename, including paused games."""
    status = (status or "").strip()
    if re.match(r"^GET_STATUS\s+CONTENTLESS\b", status, re.I):
        return "", None, True
    match = re.match(r"^GET_STATUS\s+(?:PAUSED|PLAYING)\s+[^,]*,(.*)$", status, re.I)
    if not match:
        return "", None, False
    value = match[1].strip()
    crc = re.search(r",\s*crc32=(?:0x)?([0-9a-f]{8})$", value, re.I)
    if crc:
        value = value[:crc.start()]
    name = value.strip().strip('"')
    if name.upper() == "CONTENTLESS":
        return "", None, True
    return name, (int(crc[1], 16) or None) if crc else None, False


def _stem(name: str) -> str:
    path = PureWindowsPath(name)
    return (path.stem if path.suffix.lower() in EXTENSIONS else path.name).casefold()


@dataclass(frozen=True)
class Match:
    path: str
    digest: str
    smwc_id: str


def _local(value) -> Path | None:
    text = str(value or "").strip()
    if not text or text.replace("\\", "/").startswith(("//", "/media/")) or "\0" in text:
        return None
    path = Path(text)
    return path if path.is_absolute() and ".." not in path.parts else None


def _candidates(config, catalog, index_loader, name, cancelled):
    """Use explicit paths and the configured library, never a filename from a remote peer."""
    candidates: dict[Path, set[str]] = {}
    wanted = _stem(name)
    tagged = re.fullmatch(r"(.+) \[smwc #?(\d+)\]", wanted)

    def add(value, smwc_id=""):
        path = _local(value)
        if not path or path.suffix.lower() not in EXTENSIONS:
            return
        if wanted and path.stem.casefold() != wanted and not (
            tagged and path.stem.casefold() == tagged[1] and str(smwc_id) == tagged[2]
        ):
            return
        ids = candidates.setdefault(path, set())
        if smwc_id and str(smwc_id).isdigit():
            ids.add(str(smwc_id))

    for game in catalog:
        add(game.get("local_rom_path"), game.get("smwc_id"))
        if PureWindowsPath(game.get("rom_path") or "").drive:
            add(game.get("rom_path"), game.get("smwc_id"))
    mappings = config.get("platform_rom_mappings")
    saved = mappings.get("RetroArch") if isinstance(mappings, dict) else None
    if isinstance(saved, dict):
        for key, value in saved.items():
            add(value, str(key).lower().removeprefix("smwc:"))

    # The patcher normally writes an ID index. Include loose ROMs in the
    # library root and its letter folders too, without walking unrelated trees.
    roots = {_local(config.get(key)) for key in ("platform_rom_library_folder", "rom_builder_library_folder")}
    for root in roots:
        if not root or not root.name or cancelled():
            continue
        if (root / "Patched ROMs").is_dir():
            root /= "Patched ROMs"
        for number, path in index_loader(root)[1].items():
            if path.is_relative_to(root):
                add(path, number)
        folders = [root]
        for folder in folders:
            if cancelled():
                return {}
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if entry.name.startswith(".") or entry.is_symlink():
                            continue
                        if folder == root and entry.is_dir(follow_symlinks=False):
                            folders.append(Path(entry.path))
                        elif entry.name.lower().endswith(tuple(EXTENSIONS)):
                            add(entry.path)
            except OSError:
                continue
    return candidates


def _check_file(path, crc, samples):
    try:
        info = path.stat()
        # Don't hydrate online-only OneDrive files to identify a cartridge.
        if (not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ROM + 512
                or getattr(info, "st_file_attributes", 0) & (0x1000 | 0x40000 | 0x400000)):
            return None
        prefix = info.st_size % 32768
        if prefix not in (0, 512) or info.st_size < 32768:
            return None
        with path.open("rb", buffering=0) as stream:
            for offset, expected in samples:
                stream.seek(prefix + offset)
                if stream.read(len(expected)) != expected:
                    return None
            stream.seek(0)
            data = stream.read(MAX_ROM + 513)
        if len(data) != info.st_size:
            return None
        if crc is not None and zlib.crc32(data) != crc:
            if not prefix or zlib.crc32(memoryview(data)[prefix:]) != crc:
                return None
        return hashlib.sha256(data).hexdigest()
    except OSError:
        return None


def identify(config, catalog, index_loader, name, crc, samples, cancelled) -> Match | None:
    """Match a live CRC and name, or a header and independent live ROM samples."""
    if not samples and (not name or crc is None):
        return None
    if samples and crc is None and not any(len(set(data)) > 1 for _, data in samples[1:]):
        return None
    candidates = _candidates(config, catalog, index_loader, name, cancelled)

    def check(path):
        return None if cancelled() else _check_file(path, crc, samples)

    found = None
    # Cold folders can have thousands of files. Bound both disk concurrency
    # and the amount queued, so a console switch cancels the work promptly.
    paths = list(candidates)
    with ThreadPoolExecutor(max_workers=6, thread_name_prefix="ROM header") as pool:
        for index in range(0, len(paths), 96):
            batch = paths[index:index + 96]
            for path, digest in zip(batch, pool.map(check, batch)):
                if cancelled():
                    return None
                if not digest:
                    continue
                ids = candidates[path]
                if len(ids) > 1:
                    return None
                match = Match(str(path), digest, next(iter(ids), ""))
                if found and (found.digest != match.digest or found.smwc_id != match.smwc_id
                              or _stem(found.path) != _stem(match.path)):
                    return None
                found = match
    return found


class RomProbe:
    """One bounded background lookup. Only the tracking thread reads the bridge."""

    def __init__(self, key, samples, config, catalog, index_loader, stop):
        self.key = key
        self.samples = samples
        self.result = Future()
        self.deadline = time.monotonic() + (4 if key[1] else 25)
        self.cancel = threading.Event()
        self.applied = False
        self.active_path = ""
        self.recheck_at = 0.0

        def cancelled():
            return self.cancel.is_set() or stop.is_set() or time.monotonic() >= self.deadline

        def run():
            try:
                match = identify(config, catalog, index_loader, key[1], key[2], samples, cancelled)
                self.result.set_result(None if cancelled() else match)
            except Exception as exc:
                self.result.set_exception(exc)

        threading.Thread(target=run, name="Identify running game", daemon=True).start()

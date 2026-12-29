"""Isolated, user-named test builds. The cartridge name also identifies its saves."""
from __future__ import annotations

from concurrent.futures import Future
from contextlib import suppress
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import secrets
import stat
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import smw_star_theme as star_theme
import smw_playtesting as playtests
import smw_test_drop
import smw_test_saves as test_saves


FOLDER = "ROM Tests"
LIMIT = 16 * 1024 * 1024 + 512
_STEM = re.compile(r"SMWTest-([0-9a-f]{20})", re.I)
_ALIAS = re.compile(r".+ \[T-([0-9a-f]{10})\](?:\.smc|\.sfc)?", re.I)


def _title(text):
    name = " ".join(str(text).split())
    if not name or len(name) > 120 or not name.isprintable():
        raise ValueError("Enter a display name of 1 to 120 characters.")
    return name


def _stem(digest):
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid test ROM identity.")
    return "SMWTest-" + digest[:20]


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _creator(text):
    name = " ".join(str(text or "").split())
    if len(name) > 100 or not name.isprintable():
        raise ValueError("Enter a creator name of up to 100 characters.")
    return name


def _snapshot(source):
    if source.suffix.lower() not in (".smc", ".sfc") or not source.is_file():
        raise ValueError("Choose an existing .smc or .sfc ROM.")
    # Always transfer one coherent snapshot of the selected revision.
    with source.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if not 0 < len(data) <= LIMIT:
        raise ValueError("This ROM is empty or larger than the supported SNES size.")
    return data


class TestLibrary:
    """Keep original files, display names and platform save names independent."""

    def __init__(self, data_dir):
        self.root = Path(data_dir) / FOLDER
        self.backup_root = Path(data_dir) / "ROM Test Backups"

    def snapshots(self, game):
        return test_saves.list_snapshots(self.backup_root, game["id"])

    def _path(self, slot, checksum, suffix):
        # Old entries use their first checksum as both slot and content ID.
        # New revisions keep that basename so the save identity never changes.
        filename = _stem(slot) + suffix
        _stem(checksum)
        if slot == checksum:
            return self.root / filename
        path = self.root / "versions" / checksum[:20] / filename
        test_saves.check_local(self.root, path)
        return path

    def _read(self, stem):
        if not _STEM.fullmatch(stem):
            raise ValueError("Invalid test ROM name.")
        metadata = self.root / (stem + ".json")
        test_saves.check_local(self.root, metadata)
        info = json.loads(metadata.read_text(encoding="utf-8"))
        if (not isinstance(info, dict) or _stem(info.get("id")) != stem
                or not isinstance(info.get("title"), str)
                or info.get("suffix") not in (".smc", ".sfc")):
            raise ValueError("Invalid test ROM information.")
        try:
            added = datetime.fromisoformat(info.get("added_at", "")).astimezone()
        except (TypeError, OSError, ValueError, OverflowError) as exc:
            raise ValueError("Invalid test ROM import date.") from exc
        checksum = info.get("sha256", info["id"])
        history = info.get("history", [])
        if not isinstance(history, list):
            raise ValueError("Invalid test ROM history.")
        for previous in history:
            _stem(previous)
        path = self._path(info["id"], checksum, info["suffix"])
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError("Test copy missing. Import the ROM again.")
        creator = _creator(info.get("creator", ""))
        return dict(
            id=info["id"], title=_title(info["title"]), filename=path.name,
            sha256=checksum, history=history, creator=creator,
            local_rom_path=str(path), file_size=path.stat().st_size,
            added_at=info["added_at"], added_label=added.strftime("%Y-%m-%d %H:%M"),
            catalog_key="test:" + info["id"],
            _test_rom=True, author=creator or "Unknown", total_exits=0, hack_type="Test ROM",
        )

    def _write_info(self, info):
        target = self.root / (_stem(info["id"]) + ".json")
        file = tempfile.NamedTemporaryFile(dir=self.root, mode="w", encoding="utf-8", delete=False)
        temporary = Path(file.name)
        try:
            with file as stream:
                json.dump(info, stream, ensure_ascii=False)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)

    def entries(self):
        records = []
        for file in self.root.glob("SMWTest-*.json"):
            try:
                records.append(self._read(file.stem))
            except (OSError, ValueError, KeyError, TypeError):
                # A damaged or externally removed build can't hide the others.
                continue
        return sorted(records, key=lambda r: r["added_at"], reverse=True)

    def find(self, observed):
        """RetroArch may report just the stem. Never match a regular hack by title."""
        name = Path(str(observed).replace("\\", "/")).name
        match = re.fullmatch(r"SMWTest-([0-9a-f]{20})(?:\.smc|\.sfc)?", name, re.I)
        try:
            if match:
                return self._read("SMWTest-" + match[1].lower())
            tag = _ALIAS.fullmatch(name)
            if tag:
                candidates = [p.stem for p in self.root.glob("SMWTest-" + tag[1].lower() + "*.json")
                              if _STEM.fullmatch(p.stem)]
                if len(candidates) == 1:
                    return self._read(candidates[0])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return None

    def add(self, source, creator=""):
        source = Path(source)
        suffix = source.suffix.lower()
        data = _snapshot(source)
        title = _title(source.stem[:120])
        creator = _creator(creator)
        digest = hashlib.sha256(data).hexdigest()
        for previous in self.entries():
            if previous["sha256"] == digest:
                self.verified_path(previous["id"])
                if creator and not previous["creator"]:
                    self.set_creator(previous["id"], creator)
                    return self._read(_stem(previous["id"]))
                return previous
        # Reimporting the *original* of a replaced game needs an independent
        # slot, even though the original checksum still identifies that game.
        slot = digest
        while True:
            try:
                self._read(_stem(slot))
            except FileNotFoundError:
                break
            slot = secrets.token_hex(32)
        path = self._path(slot, digest, suffix)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if path.is_symlink() or _digest(path) != digest:
                raise ValueError("A different file occupies this test slot.")
        else:
            output = path.open("xb")
            try:
                with output:
                    output.write(data)
            except OSError:
                path.unlink(missing_ok=True)
                raise
        self._write_info(dict(id=slot, sha256=digest, title=title, creator=creator, suffix=suffix,
                              added_at=datetime.now(timezone.utc).isoformat()))
        return self._read(_stem(slot))

    def verified_path(self, digest):
        record = self._read(_stem(digest))
        path = Path(record["local_rom_path"])
        if record["id"] != digest or path.stat().st_size > LIMIT or _digest(path) != record["sha256"]:
            raise ValueError("The test copy changed. Delete the test entry and reimport the original ROM.")
        return path

    def _update(self, digest, **changes):
        record = self._read(_stem(digest))
        if record["id"] != digest:
            raise ValueError("The selected test entry changed.")
        info = {key: record[key] for key in ("id", "sha256", "history", "title", "creator", "added_at")}
        info.update(changes, suffix=Path(record["filename"]).suffix)
        self._write_info(info)

    def rename(self, digest, title):
        self._update(digest, title=_title(title))

    def set_creator(self, digest, creator):
        self._update(digest, creator=_creator(creator))

    def stage_revision(self, app, local, data, checksum):
        """Create an inactive local copy. Activate only after remote verification."""
        test_saves.check_local(self.root, local)
        local.parent.mkdir(parents=True, exist_ok=True)
        if not local.exists():
            temp = local.with_name(secrets.token_hex(12) + ".tmp")
            try:
                app._write_verified_save_copy(temp, data)
                temp.replace(local)
            finally:
                temp.unlink(missing_ok=True)
        if local.is_symlink() or _digest(local) != checksum:
            raise RuntimeError("The local replacement failed verification.")

    def activate(self, record, checksum):
        """Switch the verified local copy with one atomic metadata change."""
        current = self._read(_stem(record["id"]))
        if current["sha256"] != record["sha256"]:
            raise RuntimeError("The test ROM changed during the update. Reopen ROM Testing.")
        if checksum != current["sha256"]:
            previous = self.verified_path(current["id"])
            history = list(dict.fromkeys([*current["history"], current["sha256"]]))
            self._update(current["id"], sha256=checksum, history=history)
            with suppress(OSError):
                previous.unlink()
        return self._read(_stem(current["id"]))

    def delete(self, digest):
        stem = _stem(digest)
        record = self._read(stem)
        if record["id"] != digest:
            raise ValueError("The selected test entry changed.")
        # Only our derived paths can be removed. Never follow user-supplied paths.
        Path(record["local_rom_path"]).unlink()
        (self.root / (stem + ".json")).unlink(missing_ok=True)


def _receive_fxpak_rom(ws, expected=None):
    """Read one bounded GetFile reply, including split USB frames."""
    response = json.loads(ws.recv())
    result = response.get("Results") if isinstance(response, dict) else None
    if (not isinstance(result, list) or len(result) != 1 or response.get("Error") or response.get("error")
            or not re.fullmatch(r"(?:0[xX])?[0-9a-fA-F]{1,8}", str(result[0]))
            or not 0 < (size := int(str(result[0]), 16)) <= LIMIT
            or (expected is not None and size != expected)):
        raise RuntimeError("Could not verify the size of the test ROM on FXPAK Pro.")
    data = bytearray()
    while size:
        chunk = ws.recv()
        if not isinstance(chunk, bytes) or not 0 < len(chunk) <= size:
            raise RuntimeError("Incomplete test ROM read from FXPAK Pro.")
        data.extend(chunk)
        size -= len(chunk)
    return bytes(data)


def verify_fxpak_copy(ws, size, digest):
    """Check a prior USB upload, including incomplete files from an interrupted test."""
    if hashlib.sha256(_receive_fxpak_rom(ws, size)).hexdigest() != digest:
        raise RuntimeError("The test ROM on FXPAK Pro differs from this build.")


def console_path(root, filename):
    folder = PurePosixPath(root)
    if (not folder.is_absolute() or ".." in folder.parts or not str(root).isprintable()
            or not re.fullmatch(r"SMWTest-[0-9a-f]{20}\.(?:smc|sfc)", filename)):
        raise ValueError("Invalid test ROM location.")
    return folder / FOLDER / filename


def console_filename(filename, title):
    """Keep the build tag stable through renames without changing the PC filename."""
    original = PurePosixPath(filename)
    match = _STEM.fullmatch(original.stem)
    if original.name != filename or not match or original.suffix not in (".smc", ".sfc"):
        raise ValueError("Invalid test ROM filename.")
    name = _title(re.sub(r"\.(smc|sfc)$", "", _title(title), flags=re.I))
    if (re.search(r'[<>:"/\\|?*]', name) or name.startswith(".") or name.endswith(".")
            or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])\..*", name, re.I)):
        raise ValueError("Choose a console filename without leading or trailing dots or reserved characters.")
    return f"{name} [T-{match[1][:10].lower()}]{original.suffix}"


def resolve_console_path(default, names, *, replacing=False):
    """Each device can have its own name. Never guess by display title alone."""
    match = _STEM.fullmatch(default.stem)
    if not match:
        raise ValueError("Invalid test build.")
    found, interrupted = [], []
    for name in names:
        # The original sits under this temporary extension during the swap.
        # Preserve even a custom name if a cable was unplugged between moves.
        pending = name.endswith(".t-old")
        if pending:
            name = name[:-6] + default.suffix
        tag = _ALIAS.fullmatch(name)
        if name.casefold() == default.name.casefold() or (
                tag and tag[1].casefold() == match[1][:10].casefold()
                and PurePosixPath(name).suffix.casefold() == default.suffix.casefold()):
            if not name.isprintable() or re.search(r'[<>:"/\\|?*]', name):
                raise RuntimeError("Unsafe test ROM filename on the console.")
            (interrupted if pending else found).append(name)
    if len(found) > 1 or len(interrupted) > 1 or (found and interrupted and found != interrupted):
        raise RuntimeError("More than one console ROM matches this build. Check the ROM Tests folder.")
    if interrupted:
        if not replacing:
            raise RuntimeError("There is an unfinished update. Choose Replace with the same file to recover it.")
        return default.with_name(interrupted[0])
    return default.with_name(found[0]) if found else default


def _destination(default, path, title):
    new = path.with_name(console_filename(default.name, title))
    if new != path and new.name.casefold() == path.name.casefold():
        raise ValueError("Use a different name first when changing only capital letters.")
    if len(str(new).encode()) > 247:
        raise ValueError("This name is too long for the console folder. Choose a shorter name.")
    return new


def _saves_for(path, folder, suffix, listing):
    files = {}
    for name in listing:
        tail = name[len(path.stem):]
        if (name[:len(path.stem)].casefold() == path.stem.casefold()
                and re.fullmatch(suffix, tail, re.I)):
            if tail.casefold() in files:
                raise RuntimeError("Ambiguous save filenames. Check the console folder.")
            files[tail.casefold()] = folder / name
    return files


def _save_pairs(old, new, groups, names):
    """Only exact stem plus the platform's save suffix can participate."""
    result = {}
    for folder, suffix in groups:
        listing = names(folder)
        files = {path: _saves_for(path, folder, suffix, listing) for path in (old, new)}
        if files[new].keys() - files[old].keys():
            raise RuntimeError("A save already uses this name. Choose another name to protect it.")
        for tail, source in files[old].items():
            destination = folder / (new.stem + source.name[len(old.stem):])
            if len(str(destination).encode()) > 247:
                raise ValueError("Choose a shorter name so the save paths fit on the console.")
            existing = files[new].get(tail)
            if existing and existing != destination:
                raise RuntimeError("A save already uses this name. Choose another name to protect it.")
            result[source] = (destination, bool(existing))
    return result


def _preserve_saves(app, backup_root, old, new, groups, names, read, put, move, check):
    """Preflight all conflicts and verify PC backups before writing to the card.

    Only create new files. If interrupted, an identical published copy is safe
    to reuse on retry. Original progress remains playable under the old name.
    """
    pairs = _save_pairs(old, new, groups, names)
    backups = {}
    for source, (dest, exists) in pairs.items():
        data = read(source)
        if exists and read(dest) != data:
            raise RuntimeError("A different save already uses this name. Choose another name.")
        # Include the save location so legacy and current SRAM cannot collide.
        location = next(i for i, (folder, _) in enumerate(groups) if folder == source.parent)
        backup = backup_root / f"{location}-{source.parent.name}" / source.name
        backup.parent.mkdir(parents=True, exist_ok=True)
        app._write_verified_save_copy(backup, data)
        backups[source] = backup
    for source, (dest, exists) in pairs.items():
        if exists:
            continue
        data = backups[source].read_bytes()
        tmp = dest.with_name("t-" + secrets.token_hex(8) + ".tmp")
        if len(str(tmp).encode()) > 247:
            raise ValueError("The console save folder path is too long for a safe rename.")
        check()
        put(tmp, data)
        if read(tmp) != data:
            raise RuntimeError("The console did not store an exact copy of the save. Check free space.")
        check()
        move(tmp, dest)
        if read(dest) != data:
            raise RuntimeError("The copied save failed verification. The original save is untouched.")
    if _save_pairs(old, new, groups, names) != {s: (d, True) for s, (d, _) in pairs.items()}:
        raise RuntimeError("The console's save files changed. Return to the menu and retry.")
    for source, backup in backups.items():
        if read(source) != backup.read_bytes():
            raise RuntimeError("The original save changed during the rename. Save and return to the menu.")


def save_operation(library, game, action, snapshot_id):
    record = library._read(_stem(game["id"]))
    if record["id"] != game["id"] or record["sha256"] != game.get("sha256", game["id"]):
        raise RuntimeError("The test ROM changed. Reopen ROM Testing and select it again.")
    return test_saves.Operation(library, record, action, snapshot_id, _saves_for)


class Replacement:
    """Swap only ROM bytes. Never rename, delete or upload a save or state."""

    def __init__(self, library, game, source):
        self.library = library
        self.record = library._read(_stem(game["id"]))
        if (self.record["id"] != game["id"]
                or self.record["sha256"] != game.get("sha256", game["id"])):
            raise RuntimeError("The test ROM changed. Reopen ROM Testing and select it again.")
        self.data = _snapshot(Path(source))
        self.checksum = hashlib.sha256(self.data).hexdigest()
        self.local = library._path(game["id"], self.checksum, Path(game["filename"]).suffix)

    def _prepare_local(self, app, root, original, path):
        test_saves.check_local(self.library.backup_root, root)
        root.mkdir(parents=True, exist_ok=False)
        app._write_verified_save_copy(root / path.name, original)
        previous = self.library.verified_path(self.record["id"])
        if self.record["sha256"] not in (self.checksum, hashlib.sha256(original).hexdigest()):
            pc = root / "PC" / previous.name
            pc.parent.mkdir()
            app._write_verified_save_copy(pc, previous.read_bytes())
        # An interrupted attempt may already have staged these exact bytes.
        self.library.stage_revision(app, self.local, self.data, self.checksum)

    def run(self, app, backup, path, groups, names, read_save, read_rom, put, move, remove, check, identity):
        # Only accept a known version of this slot, including a previous
        # version still on a second console. Never replace a title match.
        held = path.with_suffix(".t-old")
        stage = path.with_name("t-" + secrets.token_hex(8) + ".tmp")
        if any(len(str(p).encode()) > 247 for p in (held, stage, path)):
            raise ValueError("The console path is too long. Shorten the test ROM name first.")
        check()
        listing = names(path.parent)
        pending = held.name in listing
        if path.name not in listing and not pending:
            raise RuntimeError("This ROM is missing on the selected console. Use Play to upload it first.")
        if any(name.casefold() == stage.name.casefold() for name in listing):
            raise RuntimeError("The upload path is occupied. Retry the update.")
        original = read_rom(held if pending else path)
        known = {self.record["sha256"], *self.record["history"]}
        if hashlib.sha256(original).hexdigest() not in known:
            raise RuntimeError("The ROM on this console differs from the known test versions.")
        promoted = pending and path.name in listing
        if promoted and read_rom(path) != self.data:
            raise RuntimeError("A previous update is unfinished. Choose the same replacement file to finish it.")

        self._prepare_local(app, backup, original, path)

        def saves():
            return {file: backup / f"{index}-{folder.name}" / file.name
                    for index, (folder, suffix) in enumerate(groups)
                    for file in _saves_for(path, folder, suffix, names(folder)).values()}

        saved = saves()
        for file, destination in saved.items():
            destination.parent.mkdir(parents=True, exist_ok=True)
            app._write_verified_save_copy(destination, read_save(file))
        test_saves.publish(app, backup, self.record, identity, path, original, saved, "replace")

        def ready():
            if saved != saves() or any(read_save(file) != copy.read_bytes() for file, copy in saved.items()):
                raise RuntimeError("A save changed during the transfer. Return to the console menu and retry.")
            if _digest(self.local) != self.checksum:
                raise RuntimeError("The local replacement changed during the transfer.")
            check()

        # If disconnected between renames, restore the original name first.
        if pending and not promoted:
            check()
            move(held, path)
            if read_rom(path) != original:
                raise RuntimeError("Could not recover the earlier ROM. Check the console before retrying.")
        if not promoted and original != self.data:
            check()
            try:
                put(stage, self.data)
                if stage.name not in names(path.parent) or read_rom(stage) != self.data:
                    raise RuntimeError("The upload failed verification. Check the console's free space.")
                if read_rom(path) != original:
                    raise RuntimeError("The console ROM changed during the transfer.")
                ready()
                move(path, held)
                check()
                move(stage, path)
                if read_rom(path) != self.data:
                    raise RuntimeError("The replacement failed verification.")
                ready()
                result = self.library.activate(self.record, self.checksum)
            except Exception as error:
                # No blind retries on a lost connection. Restore only if we can
                # still confirm the menu, original bytes and owned file names.
                try:
                    check()
                    listing = names(path.parent)
                    if held.name in listing:
                        if read_rom(held) != original:
                            raise RuntimeError("Unexpected rollback file.")
                        if path.name in listing:
                            if stage.name in listing or read_rom(path) != self.data:
                                raise RuntimeError("Unexpected replacement file.")
                            move(path, stage)
                        move(held, path)
                        if read_rom(path) != original:
                            raise RuntimeError("Could not confirm rollback.")
                    if stage.name in names(path.parent):
                        remove(stage)
                except Exception as rollback:
                    raise RuntimeError(
                        f"Could not confirm recovery. Return to the menu, reconnect and retry Replace "
                        f"with the same file. Your PC backup is in {backup}.\n{error}"
                    ) from rollback
                raise
        else:
            ready()
            result = self.library.activate(self.record, self.checksum)
        if promoted or original != self.data:
            try:
                check()
                if read_rom(held) != original:
                    raise RuntimeError("Unexpected rollback file.")
                remove(held)
            except Exception as exc:
                raise RuntimeError(
                    f"ROM updated. Retry Replace with the same file to finish cleanup. Backup in {backup}."
                ) from exc
        return result


def change_mister_copy(app, client, sftp, default, size, digest, check_target,
                       title, backup_root, storage_root, replacement=None, device=None):
    """Verify the exact upload, including on stock Main without an SRAM marker."""
    parent = str(default.parent)

    def names(folder):
        try:
            info = sftp.lstat(str(folder))
        except FileNotFoundError:
            return []
        if not stat.S_ISDIR(info.st_mode) or sftp.normalize(str(folder)) != str(folder):
            raise RuntimeError("The MiSTer folder is not a regular folder.")
        return sftp.listdir(str(folder))

    listing = names(default.parent)
    path = resolve_console_path(default, listing, replacing=bool(replacement))
    remote = str(path)
    if not replacement and path.name not in listing:
        check_target()
        if title is not None:
            raise RuntimeError("This build is missing from the selected MiSTer. Use Play to upload it first.")
        return False

    def verify(rom):
        info = sftp.lstat(str(rom))
        if (not stat.S_ISREG(info.st_mode) or info.st_size != size
                or app._mister_rom_sha256(client, sftp, str(rom), size) != digest):
            raise RuntimeError("The test ROM on MiSTer differs from this build.")
        return info

    if not replacement:
        info = verify(path)

    def marker(name):
        return app._mister_launch_marker(sftp, "/tmp/" + name)[1]

    def unchanged():
        current = sftp.lstat(remote)
        if (not stat.S_ISREG(current.st_mode) or current.st_size != size
                or getattr(current, "st_mtime", None) != getattr(info, "st_mtime", None)
                or sftp.normalize(parent) != parent):
            raise RuntimeError("The test ROM changed on MiSTer. Check the file and try again.")
        check_target()

    if not replacement and title is None:
        mounts = marker("smw_sram_session").splitlines()
        if marker("CORENAME").upper() != "MENU":
            mounts.append(marker("FULLPATH"))
        if any(PurePosixPath(item).name.casefold() == path.name.casefold() for item in mounts):
            raise RuntimeError("This ROM is loaded. Return to the MiSTer menu or launch another game first.")
        unchanged()
        sftp.remove(remote)
        try:
            sftp.lstat(remote)
        except FileNotFoundError:
            return True
        raise RuntimeError("MiSTer still reports the test ROM on the card.")

    new = None if replacement else _destination(default, path, title)
    root = PurePosixPath(storage_root(sftp))

    def check():
        check_target()
        if not app._mister_import_menu_ready(sftp):
            raise RuntimeError("Save the game and return to the MiSTer menu first.")
        if PurePosixPath(storage_root(sftp)) != root:
            raise RuntimeError("MiSTer save storage changed. Check the device and retry.")

    def read(file):
        if not stat.S_ISREG(sftp.lstat(str(file)).st_mode):
            raise RuntimeError("The MiSTer save is not a regular file.")
        return app._mister_sftp_read(sftp, str(file), maximum_bytes=LIMIT)

    staged = set()

    def put(tmp, data):
        try:
            sftp.lstat(str(tmp))
        except FileNotFoundError:
            staged.add(tmp)
            app._mister_sftp_write(sftp, str(tmp), data)
            return
        raise RuntimeError("The temporary save path is occupied. Retry the rename.")

    def move(tmp, dest):
        sftp.rename(str(tmp), str(dest))  # Standard SFTP rename refuses overwrites.
        staged.discard(tmp)

    check()
    if new == path:
        return path.name
    groups = [(root / directory / core, suffix) for core in ("SNES", "RA_SNES")
              for directory, suffix in (("saves", r"\.sav"), ("savestates", r"(?:_\d+)?\.ss"))]
    if replacement:
        def remove(file):
            check()
            sftp.remove(str(file))
            if file.name in names(file.parent):
                raise RuntimeError("MiSTer could not remove the temporary ROM.")

        identity = test_saves.identity("MiSTer", device, path.parent, root)
        return replacement.run(app, backup_root, path, groups, names, read, read, put, move, remove, check, identity)
    try:
        _preserve_saves(app, backup_root, path, new, groups, names, read, put, move, check)
    finally:
        for tmp in staged:
            try:
                check()
                sftp.remove(str(tmp))
            except (OSError, RuntimeError):
                pass
    unchanged()
    if resolve_console_path(default, names(path.parent)) != path:
        raise RuntimeError("The MiSTer ROM folder changed. Check it and retry.")
    check()
    sftp.rename(remote, str(new))
    verify(new)
    if resolve_console_path(default, names(path.parent)) != new:
        raise RuntimeError("MiSTer did not confirm the new name. Check the console and retry.")
    return new.name


def change_fxpak_copy(app, ws, default, size, digest, check_target, title, backup_root, replacement=None, device=None):
    """Always query the actual card. The cached launch inventory may be stale."""
    def entries(folder):
        return app._fxpak_directory_entries(ws, str(folder))

    def names(folder):
        return [name for name, _ in entries(folder)]

    def present(file):
        matches = [is_dir for name, is_dir in entries(file.parent)
                   if name.casefold() == file.name.casefold()]
        if matches and matches != [False]:
            raise RuntimeError("The file on FXPAK Pro could not be uniquely identified.")
        return bool(matches)

    def info():
        app._fxpak_request(ws, "Info")
        reply = json.loads(ws.recv())
        if (not isinstance(reply, dict) or reply.get("Error") or reply.get("error")
                or not isinstance(reply.get("Results"), list) or not reply["Results"]):
            raise RuntimeError("FXPAK Pro did not confirm the card status.")
        return reply

    def verify(rom):
        app._fxpak_request(ws, "GetFile", [str(rom)])
        verify_fxpak_copy(ws, size, digest)

    path = resolve_console_path(default, names(default.parent), replacing=bool(replacement))
    if not replacement and not present(path):
        info()
        check_target()
        if title is not None:
            raise RuntimeError("This build is missing from FXPAK Pro. Use Play to upload it first.")
        return path, False
    if not replacement:
        verify(path)
    new = _destination(default, path, title) if title is not None else None

    def check():
        active = app._fxpak_info_rom_paths(info())
        if (new or replacement) and (not active or not active.issubset({"/menu.bin", "/sd2snes/menu.bin"})):
            raise RuntimeError("Could not confirm the FXPAK Pro menu. Save and return to the menu, then retry.")
        if any(path.name.casefold() == PurePosixPath(item).name for item in active):
            raise RuntimeError("This ROM is loaded. Save and return to the FXPAK Pro menu first.")
        check_target()

    check()
    if not replacement and new is None:
        app._fxpak_request(ws, "Remove", [str(path)])
        info()  # Remove has no response. Fence it before checking the directory.
        if present(path):
            raise RuntimeError("FXPAK Pro still reports the test ROM on the card.")
        return path, True
    if new == path:
        return path, path.name

    def read(file):
        return app._read_fxpak_save(ws, str(file))

    def put(tmp, data):
        if present(tmp):
            raise RuntimeError("The temporary save path is occupied. Retry the rename.")
        app._fxpak_request(ws, "PutFile", [str(tmp), format(len(data), "x")])
        for offset in range(0, len(data), 1024):
            ws.send_binary(data[offset:offset + 1024])

    def move(source, dest):
        if present(dest):
            raise RuntimeError("A file already uses this name. Choose another name.")
        check()
        # USB2SNES expects just the new basename, not a second absolute path.
        app._fxpak_request(ws, "Rename", [str(source), dest.name])
        if not present(dest) or present(source):
            raise RuntimeError("FXPAK Pro did not confirm the rename. Check the card and retry.")

    base = PurePosixPath("/sd2snes")
    groups = [(path.parent, r"\.srm")]  # Older firmware kept SRAM beside the ROM.
    for name, is_dir in entries(base):
        suffix = {"saves": r"\.srm", "states": r"\d{2,3}\.state"}.get(name.casefold())
        if suffix:
            if not is_dir:
                raise RuntimeError("FXPAK Pro save storage is not a directory.")
            groups.append((base / name, suffix))
    if replacement:
        def read_rom(file):
            if not present(file):
                raise RuntimeError("FXPAK Pro could not confirm the test ROM.")
            app._fxpak_request(ws, "GetFile", [str(file)])
            return _receive_fxpak_rom(ws)

        def remove(file):
            check()
            app._fxpak_request(ws, "Remove", [str(file)])
            info()
            if present(file):
                raise RuntimeError("FXPAK Pro could not remove the temporary ROM.")

        identity = test_saves.identity("FXPAK Pro", device, path.parent)
        result = replacement.run(app, backup_root, path, groups, names, read, read_rom, put, move, remove, check, identity)
        return path, result
    _preserve_saves(app, backup_root, path, new, groups, names, read, put, move, check)
    if resolve_console_path(default, names(path.parent)) != path or not present(path):
        raise RuntimeError("The console ROM folder changed. Check the card and retry.")
    move(path, new)
    verify(new)
    return path, new.name


class TestTab:
    """The ROM Testing tab shares the Game Library platform picker and launcher."""

    def __init__(self, app, parent, library, colors, platform, change_platform, platforms, count):
        self.app, self.parent, self.library = app, parent, library
        self.journal = playtests.Journal(library.root.parent)
        self.grouped = False
        self.colors = colors
        self.platform, self.count = platform, count
        self.records = {}
        self.sort_column, self.descending = "creator", False
        self.tr = tr = app._translate_ui_text
        self.status = tk.StringVar(parent)
        px = app._ui_px
        card = star_theme.Card(parent, bg=colors["surface"], padx=px(18), pady=px(16),
                               highlightbackground=colors["border"], highlightthickness=1)
        card.pack(fill="both", expand=True, padx=px(22), pady=px(16))
        card.columnconfigure(0, weight=1)
        card.rowconfigure(4, weight=1)
        tk.Label(card, text=tr("ROM Testing"), anchor="w", bg=colors["surface"],
                 fg=colors["text_strong"], font=("Segoe UI", 16, "bold")).grid(row=0, column=0, sticky="ew")
        picker = tk.Frame(card, bg=colors["surface"])
        picker.grid(row=0, column=1, sticky="e")
        tk.Label(picker, text=tr("Platform"), font=("Segoe UI", 10, "bold"),
                 bg=colors["surface"], fg=colors["muted"]).pack(side="left", padx=px(8))
        self.combo = ttk.Combobox(picker, textvariable=platform, values=platforms, state="readonly",
                                  justify="center", width=16, style="MyTracker.TCombobox")
        self.combo.pack(side="left")
        self.combo.bind("<<ComboboxSelected>>", change_platform, add="+")
        hint = tk.Label(card, text=tr(
            "Drop a .smc or .sfc file on an empty space to import it, or on an existing test to replace it and keep its saves."
        ), bg=colors["surface"], fg=colors["muted"], anchor="w", justify="left",
            width=1, font=("Segoe UI", 10))
        hint.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(px(4), px(14)))
        app._wrap_to_label_width(hint)
        actions = tk.Frame(card, bg=colors["surface"])
        actions.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, px(14)))
        self.buttons = {}
        for col, (label, action, normal, hover) in enumerate((
            ("Import & Play", self.import_rom, "green", "green_dark"),
            ("Play", self.play, "action", "selected"),
            ("Replace", self.replace, "action", "selected"),
            ("Rename", self.rename, "action", "selected"),
            ("Edit Creator", self.edit_creator, "action", "selected"),
            ("Delete", self.delete, "alert", "alert_hover"),
        )):
            button = app._make_action_button(actions, tr(label), action, colors[normal],
                                             colors[hover], width=14 if label in ("Import & Play", "Edit Creator") else 10)
            actions.columnconfigure(col, weight=1)
            button.grid(row=0, column=col, sticky="ew", padx=(px(8) if col else 0, 0))
            self.buttons[label] = button
        # Wrap into two or three rows so short windows retain room for the ROM list.
        columns = len(self.buttons)
        def arrange_actions(event):
            nonlocal columns
            scale = max(px(100) / 100, actions.winfo_fpixels("1i") / 96)
            count = 6 if event.width >= 900 * scale else 3 if event.width >= 530 * scale else 2
            if columns == count:
                return
            columns = count
            for i, button in enumerate(self.buttons.values()):
                row, col = divmod(i, count)
                actions.columnconfigure(i, weight=int(i < count))
                button.grid_configure(row=row, column=col, padx=(px(8) if col else 0, 0),
                                      pady=(px(6) if row else 0, 0))
        actions.bind("<Configure>", arrange_actions, add="+")
        controls = tk.Frame(card, bg=colors["surface"])
        controls.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(0, px(10)))
        self.status_picker = ttk.Combobox(
            controls, state="readonly", style="MyTracker.TCombobox", width=17,
            values=tuple(tr(s) for s in playtests.STATUSES))
        self.status_picker.bind("<<ComboboxSelected>>", self._set_status)
        self.group_button = app._make_action_button(
            controls, tr("Group by creator"), self.toggle_groups, colors["surface_alt"], colors["selected"], width=17)
        self.details_button = app._make_action_button(
            controls, tr("Test Details"), self.details, colors["blue"], colors["blue_dark"], width=13)
        self.issue_button = app._make_action_button(
            controls, tr("Report Issue"), self.report, colors["action"], colors["selected"], width=14)
        def position_controls(event=None):
            columns = 4 if event is None or event.width >= px(680) else 2
            if getattr(self, "_control_cols", 0) == columns:
                return
            self._control_cols = columns
            for i, control in enumerate((self.group_button, self.status_picker, self.details_button, self.issue_button)):
                row, col = divmod(i, columns)
                controls.columnconfigure(i, weight=int(i < columns))
                control.grid(row=row, column=col, sticky="ew", padx=(px(8) if col else 0, 0),
                             pady=(px(5) if row else 0, 0))
        controls.bind("<Configure>", position_controls)
        position_controls()
        table = tk.Frame(card, bg=colors["surface"])
        table.grid(row=4, column=0, columnspan=2, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = tree = ttk.Treeview(table, columns=("title", "creator", "build", "size", "added", "status"),
                                         displaycolumns=("title", "creator", "status", "build", "size", "added"),
                                         show="headings", selectmode="browse", height=6,
                                         style="StreamDeskLibrary.Treeview")
        app._bind_fast_vertical_scroll(tree, rows_per_notch=1)
        self.sort_labels = {"title": tr("Display name"), "creator": tr("Creator"), "added": tr("Date Added")}
        tree.column("#0", width=px(42), minwidth=px(38), stretch=False)
        tree.tag_configure("creator", background=colors["surface_alt"], foreground=colors["purple"],
                           font=("Segoe UI", 10, "bold"))
        for key, label, width in (("title", "Display name", 210), ("creator", "Creator", 155), ("status", "Status", 155),
                                  ("build", "Build", 125), ("size", "File size", 110), ("added", "Date Added", 170)):
            expand = key in ("title", "creator")
            anchor = "w" if expand else "center"
            tree.heading(key, text=tr(label), anchor=anchor)
            if key in self.sort_labels:
                tree.heading(key, command=lambda field=key: self.sort_by(field))
            tree.column(key, width=px(width), minwidth=px(145 if expand else width), stretch=expand, anchor=anchor)
        scroll = ttk.Scrollbar(table, orient="vertical", command=tree.yview)
        horizontal = ttk.Scrollbar(table, orient="horizontal", command=tree.xview)
        scroll.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        tree.configure(yscrollcommand=scroll.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky="nsew")
        tree.bind("<<TreeviewSelect>>", self.update_buttons)
        tree.bind("<Double-1>", self.double_click)
        tree.bind("<Return>", lambda event: self.play())
        tree.bind("<F2>", lambda event: self.rename())
        tree.bind("<Delete>", lambda event: self.delete())
        summary = tk.Label(card, textvariable=self.status, font=("Segoe UI", 10), width=1,
                           justify="left", anchor="w", bg=colors["surface"], fg=colors["muted"])
        summary.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(px(8), 0))
        app._wrap_to_label_width(summary)
        if not smw_test_drop.attach(tree, self._drop):
            hint.configure(text=tr("Import & Play adds a separate .smc or .sfc test copy. To update a game on MiSTer or FXPAK Pro and keep its saves, select it and choose Replace."))
        for target in (hint, self.buttons["Import & Play"]):
            smw_test_drop.attach(target, lambda files, x, y: self._drop(files, x, None))
        # The platform picker can finish switching asynchronously on another tab.
        trace = platform.trace_add("write", lambda *_: self.update_buttons())
        parent.bind("<Destroy>", lambda _event: platform.trace_remove("write", trace), add="+")
        self.update_buttons()

    def selected(self):
        selection = self.tree.selection()
        return self.records.get(selection[0]) if selection else None

    def update_buttons(self, _event=None):
        changing = bool(getattr(self.app, "test_rom_removing", False))
        selected = bool(self.selected()) and not changing
        self.buttons["Import & Play"].configure(state="disabled" if changing else "normal")
        self.combo.configure(state="disabled" if changing else "readonly")
        can_replace = selected and self.platform.get() in ("MiSTer", "FXPAK Pro")
        self.buttons["Replace"].configure(state="normal" if can_replace else "disabled")
        for label in ("Play", "Rename", "Edit Creator", "Delete"):
            self.buttons[label].configure(state="normal" if selected else "disabled")
        if hasattr(self, "status_picker"):
            game = self.selected()
            self.details_button.configure(state="normal" if selected else "disabled")
            self.issue_button.configure(state="normal" if selected else "disabled")
            self.status_picker.configure(state="readonly" if selected else "disabled")
            self.status_picker.set(self.tr(game["status"] if game else "Status"))
            if game or (not self.records and getattr(self, "_loaded", False)):
                self.app._remember_test_game(game)

    def _set_status(self, _event=None):
        game = self.selected()
        choice = self.status_picker.current()
        if not game or choice < 0 or self.busy():
            return
        try:
            self.journal.set_status(game, playtests.STATUSES[choice])
            self.refresh(game["id"])
        except (OSError, ValueError) as exc:
            self.update_buttons()
            self.error(exc)

    def details(self):
        if (game := self.selected()) and not self.busy():
            from smw_test_desk import TestDesk
            TestDesk(self, game)

    def report(self):
        if (game := self.selected()) and not self.busy():
            self.app._report_test_issue(game)

    def toggle_groups(self):
        self.grouped = not self.grouped
        self.group_button.configure(text=self.tr("Flat list" if self.grouped else "Group by creator"))
        self.tree.configure(show="tree headings" if self.grouped else "headings")
        self._show_records()

    def _drop(self, paths, x, y):
        if (not self.parent.winfo_ismapped() or self.busy()
                or self.parent.tk.call("grab", "current", self.parent._w)):
            return
        try:
            path = smw_test_drop.validate(paths)
            item = self.tree.identify_row(y) if y is not None else ""
            if item in self.records:
                if self.platform.get() not in ("MiSTer", "FXPAK Pro"):
                    raise ValueError("To replace a test ROM, choose MiSTer or FXPAK Pro first.")
                self.tree.selection_set(item)
                self.tree.focus(item)
                self._change_test_rom("Replace", path)
            else:
                self.import_rom(path)
        except (OSError, ValueError) as exc:
            self.error(exc)

    def sort_by(self, field):
        self.descending = not self.descending if self.sort_column == field else field == "added"
        self.sort_column = field
        self._show_records()

    def _sorted_records(self):
        games = list(self.records.values())
        if self.sort_column == "added":
            return sorted(games, key=lambda g: g["added_at"], reverse=self.descending)
        games.sort(key=lambda g: g["title"].casefold(), reverse=self.sort_column == "title" and self.descending)
        if self.sort_column == "creator":
            games.sort(key=lambda g: g["creator"].casefold(), reverse=self.descending)
            games.sort(key=lambda g: not g["creator"])  # Unassigned stays last in both directions.
        return games

    def refresh(self, selected=None):
        current = self.selected()
        selected = selected or (current or {}).get("id") or self.journal.selected()
        self.records = {game["id"]: self.journal.decorate(game) for game in self.library.entries()}
        self._loaded = True
        self._show_records(selected)
        self.count.set(self.tr("{count} test ROMs").format(count=len(self.records)))
        self.status.set(self.tr("Select a test ROM, then choose an action." if self.records else
                                "Choose Import & Play to test your first ROM."))

    def _show_records(self, selected=None):
        selected = selected or (self.selected() or {}).get("id")
        arrow = " ▼" if self.descending else " ▲"
        for key, label in self.sort_labels.items():
            self.tree.heading(key, text=label + (arrow if key == self.sort_column else ""))
        games = self._sorted_records()
        grouped = getattr(self, "grouped", False)
        closed = {key for key in self.tree.get_children() if grouped and key.startswith("group:")
                  and not self.tree.item(key, "open")}
        self.tree.delete(*self.tree.get_children())
        groups = {}
        if grouped:
            for game in games:
                groups.setdefault(game["creator"].casefold(), []).append(game)
            for name, members in groups.items():
                key = "group:" + name
                finished = sum(g["status"] == "Completed" for g in members)
                self.tree.insert("", "end", iid=key, open=key not in closed, tags=("creator",),
                                 values=(members[0]["creator"] or self.tr("Unassigned"),
                                         self.tr("{count} test ROMs").format(count=len(members)),
                                         "", "", "", f'{finished}/{len(members)} {self.tr("Completed")}'))
        for game in games:
            group = "group:" + game["creator"].casefold() if grouped else ""
            self.tree.insert(group, "end", iid=game["id"], values=(
                game["title"], game["creator"] or self.tr("Unassigned"), game["sha256"][:10],
                f'{game["file_size"] / 1048576:.2f} MB', game["added_label"], self.tr(game.get("status", "Not Started")),
            ))
        if games:
            key = selected if selected in self.records else games[0]["id"]
            self.tree.selection_set(key)
            self.tree.focus(key)
            self.tree.see(key)
        self.update_buttons()

    def busy(self):
        if getattr(self.app, "test_rom_removing", False):
            return True
        if self.app.game_library_launching:
            self.status.set(self.tr("Wait for the current launch to finish."))
            return True
        return False

    def double_click(self, event):
        if self.tree.identify_row(event.y) in self.records:
            self.play()

    def error(self, exc):
        message = self.tr(str(exc)) if isinstance(exc, ValueError) else str(exc)
        self.status.set(message)
        messagebox.showerror(self.tr("ROM Testing"), message, parent=self.app.root)

    def play(self):
        if self.busy():
            return
        game = self.selected()
        if not game:
            self.status.set(self.tr("Choose Import & Play to test your first ROM."))
            return
        if self.platform.get() != self.app.platform_var.get():
            self.status.set(self.tr("Wait for the platform change to finish."))
            return
        if self.app._launch_catalog_game(dict(game)):
            self.status.set(self.app.status_var.get())

    def import_rom(self, path=None):
        if self.busy():
            return
        target = self.platform.get()
        path = path or filedialog.askopenfilename(parent=self.app.root, title=self.tr("Import & Play"),
                                          filetypes=[("SNES ROM", "*.smc *.sfc")])
        if not path or not self.parent.winfo_exists() or self.busy():
            return
        try:
            creator = self._ask_creator()
            if creator is None or not self.parent.winfo_exists() or self.busy():
                return
            game = self.library.add(path, creator=creator)
            self.refresh(game["id"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.error(exc)
            return
        if self.platform.get() == target:
            self.play()

    def _ask_creator(self, initial=""):
        creators = {}
        for game in self.records.values():
            name = game["creator"]
            if name:
                creators.setdefault(name.casefold(), name)
        return self.app._ask_stream_desk_string(
            self.tr("Creator"),
            self.tr("Who are you testing for? Choose or enter a creator, or leave blank to keep this ROM unassigned."),
            initialvalue=initial, parent=self.app.root, choices=tuple(sorted(creators.values(), key=str.casefold)))

    def edit_creator(self):
        game = self.selected()
        if not game or self.busy():
            return
        creator = self._ask_creator(game["creator"])
        if creator is None or not self.parent.winfo_exists() or self.busy():
            return
        try:
            self.library.set_creator(game["id"], creator)
            self.refresh(game["id"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.error(exc)

    def rename(self):
        self._change_test_rom("Rename")

    def replace(self):
        self._change_test_rom("Replace")

    def delete(self):
        self._change_test_rom("Delete")

    def _change_test_rom(self, action, dropped=None):
        game = self.selected()
        if not game or self.busy():
            return
        app = self.app
        platform = self.platform.get()
        if action == "Replace" and platform not in ("MiSTer", "FXPAK Pro"):
            return
        if platform != app.platform_var.get():
            self.status.set(self.tr("Wait for the platform change to finish."))
            return
        build = f'{game["title"]} ({game["sha256"][:10]})'
        try:
            target = app._test_rom_target(platform)
            title = None
            source = None
            if action == "Replace":
                path = dropped or filedialog.askopenfilename(parent=app.root, title=self.tr("Replace"),
                                                  filetypes=[("SNES ROM", "*.smc *.sfc")])
                if not path or not self.parent.winfo_exists() or self.busy():
                    return
                source = Path(path)
                if source.suffix.lower() not in (".smc", ".sfc") or not source.is_file():
                    raise ValueError("Choose an existing .smc or .sfc ROM.")
            elif action == "Rename":
                title = app._ask_stream_desk_string(
                    "Rename", "Display name", initialvalue=game["title"], parent=app.root)
                if title is None or not self.parent.winfo_exists() or self.busy():
                    return
                title = _title(title)
            if platform == "RetroArch":
                prompt = None if action == "Rename" else self.tr(
                    'Delete the local test copy of "{title}"? Your original file, saves and copies already on a console will stay in place.'
                ).format(title=build)
            else:
                if platform == "MiSTer":
                    profile = app.config.get("active_mister_profile") or "MiSTer"
                    device = f"MiSTer · {profile} ({target[1]})"
                else:
                    device = f"FXPAK Pro · {target[2]}" if target[2] else platform
                if action == "Replace":
                    prompt = self.tr(
                        'Save your game and return to the console menu first.\n\nReplace "{title}" on this PC and {device} with "{filename}"?\n\nThe tracker will back up the old ROM and saves on this PC. The console filename and saves will stay in place. The new version may not support older saves.'
                    ).format(title=build, device=device, filename=source.name)
                elif action == "Rename":
                    filename = console_filename(game["filename"], title)
                    prompt = self.tr(
                        'Save your game and return to the console menu first.\n\nRename "{title}" on this PC and {device}? The console file will be "{filename}".\n\nExisting saves will be copied to the new name and backed up on this PC. Original saves will stay in place.'
                    ).format(title=build, device=device, filename=filename)
                else:
                    prompt = self.tr(
                        'Delete "{title}" from this PC and {device}? Your original file, saves and other consoles will stay untouched.'
                    ).format(title=build, device=device)
            if prompt and not app._ask_localized_yes_no(self.tr(action), prompt, parent=app.root):
                return
            if (platform == "MiSTer" and not app.mister_session_credentials_confirmed
                    and not app._prompt_mister_password(parent=app.root)):
                return
            if not self.parent.winfo_exists() or self.busy():
                return
            if (self.platform.get() != platform or app.platform_var.get() != platform
                    or app._test_rom_target(platform) != target):
                raise RuntimeError("The selected device or folder changed. Check your settings and retry.")
            if platform == "RetroArch":
                if action == "Rename":
                    self.library.rename(game["id"], title)
                    self.refresh(game["id"])
                else:
                    self.library.delete(game["id"])
                    self.refresh()
                    self.status.set(self.tr("Deleted the local test copy."))
                return
            if (getattr(app, "_mister_setup_busy", False) or app._mister_operation_busy()
                    or any(task and task.is_alive() for task in (
                        getattr(app, "fxpak_sd_scan_thread", None), getattr(app, "downloader_thread", None)))):
                raise RuntimeError("Wait for the current save or transfer to finish, then try again.")
            self._change_with_console(game, platform, target, device, title, source)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            self.error(exc)

    def _change_with_console(self, game, platform, target, device, title, source=None):
        app = self.app
        rename = title is not None
        replace = source is not None
        result = Future()
        # Share the launch lock so a profile switch, upload or second change
        # cannot take over the device while we verify the build.
        app.game_library_launching = app.test_rom_removing = True
        self.update_buttons()
        pending = self.tr("Backing up and replacing the test ROM on {device}…" if replace else
                          "Checking the test ROM on {device}…").format(device=device)
        app.status_var.set(pending)
        self.status.set(pending)

        def worker():
            try:
                if replace:
                    result.set_result(app._replace_console_test_rom(game, platform, target, source))
                elif rename:
                    result.set_result(app._rename_console_test_rom(game, platform, target, title))
                else:
                    result.set_result(app._remove_console_test_rom(game, platform, target))
            except Exception as exc:
                result.set_exception(exc)

        def finish():
            if not result.done():
                app.root.after(80, finish)
                return
            app.game_library_launching = app.test_rom_removing = False
            error = None
            message = ""
            try:
                outcome = result.result()
            except Exception as exc:
                error = self.tr("Could not confirm the replacement on {device}." if replace else
                                "Kept the local name. Check {device} and retry." if rename else
                                "Kept the local test copy. Check {device} and retry.").format(device=device)
                error += "\n\n" + (str(exc) or type(exc).__name__)
            else:
                try:
                    if replace:
                        # The verified replacement already committed the local file and record.
                        message = self.tr('Replaced "{title}" on this PC and {device}. Saves kept.').format(
                            title=game["title"], device=device)
                    elif rename:
                        self.library.rename(game["id"], title)
                        message = self.tr('Renamed the test ROM on this PC and {device} to "{filename}".').format(
                            device=device, filename=outcome)
                    else:
                        self.library.delete(game["id"])
                        message = self.tr("Deleted the test ROM from this PC and {device}." if outcome else
                                          "No test copy was found on {device}. Deleted the local copy.").format(device=device)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    error = self.tr("The console file was renamed. Could not update the local name." if rename else
                                    "The console copy is gone. Could not remove the local copy.") + "\n\n" + str(exc)
            # The user can leave the library or open it again during USB I/O.
            app.status_var.set(error or message)
            widgets = getattr(app, "game_library_widgets", {}) or {}
            tab = widgets.get("testing", self)
            if tab.parent.winfo_exists():
                tabs = widgets.get("library_tabs")
                if tabs is None or tabs.select() == str(tab.parent):
                    tab.refresh()
                    tab.status.set(error or message)
                else:
                    tab.update_buttons()
            if error:
                messagebox.showerror(self.tr("ROM Testing"), error, parent=app.root)

        try:
            threading.Thread(target=worker, name="TestRomChange", daemon=True).start()
        except RuntimeError as exc:
            result.set_exception(exc)
        finish()

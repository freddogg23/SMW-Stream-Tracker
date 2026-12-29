"""Device-bound, verified local snapshots of test builds and their save files."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import PurePosixPath
import re
import secrets


_FOLDER = re.compile(r"(?:MiSTer|FXPAK Pro)-[0-9]{8}-[0-9]{6}-[0-9a-f]{10}")
_HASH = re.compile(r"[0-9a-f]{64}")
_ACTIONS = ("backup", "fresh", "restore", "rollback")
_MAX_SIZE = 16 * 1024 * 1024 + 512
_MAX_TOTAL = 96 * 1024 * 1024


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def check_local(root, path):
    """Reject links and junctions anywhere beneath our application data folder."""
    relative = path.relative_to(root)
    if ".." in relative.parts:
        raise ValueError("Invalid test data location.")
    current = root
    for part in ("", *relative.parts):
        current = current / part
        if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
            raise ValueError("Test ROM data cannot be accessed through a link or junction.")


def identity(platform, device, folder, volume=None):
    if not device or not device[0]:
        raise RuntimeError("Could not identify the selected console.")
    scope = json.dumps([platform, *device[1:], str(folder), str(volume)]).encode()
    return {"platform": platform, "device": device[0], "scope": _hash(scope)}


def _location(folder, rom):
    if folder == rom.parent:
        return "adjacent"
    return "/".join(folder.parts[-2:]).casefold()


def _read(root, path, limit=_MAX_SIZE):
    check_local(root, path)
    if not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise RuntimeError("A backup file is missing, empty or too large.")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise RuntimeError("The backup changed while being read.")
    return data


def publish(app, backup, record, binding, path, original, saved, reason):
    """Publish last, never exposing incomplete backups as restore points."""
    if _read(backup, backup / path.name) != original:
        raise RuntimeError("The ROM backup failed verification.")
    files = []
    for remote, local in saved.items():
        files.append({
            "group": _location(remote.parent, path),
            "suffix": remote.name[len(path.stem):],
            "copy": local.relative_to(backup).as_posix(),
            "digest": _hash(_read(backup, local)),
        })
    document = {
        **binding, "slot": record["id"], "reason": reason,
        "stamp": datetime.now(timezone.utc).isoformat(),
        "rom": path.name, "sha256": _hash(original), "files": files,
    }
    payload = json.dumps(document, sort_keys=True).encode()
    leaf = record["id"][:20] + "-" + _hash(payload) + ".json"
    app._write_verified_save_copy(backup / leaf, payload)


def _manifest(root, slot, key):
    folder, _, digest = key.partition("/")
    if not _FOLDER.fullmatch(folder) or not _HASH.fullmatch(digest) or not _HASH.fullmatch(slot):
        raise ValueError("Invalid test backup selection.")
    directory = root / folder
    payload = _read(root, directory / (slot[:20] + "-" + digest + ".json"), 262144)
    if _hash(payload) != digest:
        raise ValueError("The backup manifest has changed.")
    doc = json.loads(payload)
    if (doc["slot"] != slot or not _HASH.fullmatch(doc["sha256"])
            or not isinstance(doc["files"], list) or len(doc["files"]) > 512
            or doc["reason"] not in (*_ACTIONS, "replace") or not _HASH.fullmatch(doc["scope"])):
        raise ValueError("Invalid test ROM backup.")
    return directory, doc


def list_snapshots(root, slot):
    if not _HASH.fullmatch(slot) or not root.is_dir():
        return []
    check_local(root, root)
    found = []
    for folder in root.iterdir():
        if not _FOLDER.fullmatch(folder.name):
            continue
        try:
            check_local(root, folder)
            for index in folder.glob(slot[:20] + "-*.json"):
                key = folder.name + "/" + index.stem[21:]
                _, doc = _manifest(root, slot, key)
                date = datetime.fromisoformat(doc["stamp"]).astimezone().strftime("%Y-%m-%d %H:%M:%S")
                version = doc["sha256"]
                found.append(dict(id=key, date=date, stamp=doc["stamp"], label=f"{date} · {version[:10]}",
                                  sha256=version, platform=doc["platform"], device=doc["device"],
                                  reason=doc["reason"], saves=len(doc["files"])))
        except (OSError, TypeError, ValueError, RuntimeError, KeyError, OverflowError):
            # Keep the remaining verified snapshots available after disk damage.
            continue
    return sorted(found, key=lambda item: item["stamp"], reverse=True)


def _payload(root, directory, relative, digest):
    # The manifest may only point to ordinary files directly in its own
    # backup directory or the numbered location subdirectories.
    parts = relative.split("/")
    if (len(parts) not in (1, 2) or any(
            part in ("", ".", "..") or not part.isprintable() or re.search(r'[<>:"\\|?*]', part)
            or part.rstrip(". ") != part for part in parts)):
        raise ValueError("Unsafe backup filename.")
    data = _read(root, directory.joinpath(*parts))
    if _hash(data) != digest:
        raise ValueError("The selected backup is damaged. No data was restored.")
    return data


class Operation:
    """Maintain a complete save set for one menu-idle test cartridge."""

    def __init__(self, library, record, action, snapshot_id, saves_for):
        if action not in _ACTIONS or (action in ("restore", "rollback")) != bool(snapshot_id):
            raise ValueError("Select a supported save action and its required backup.")
        self.library = library
        self.record = record
        self.action = action
        self.snapshot_id = snapshot_id
        self.saves_for = saves_for

    def _load(self, identity, path, groups, originals):
        root = self.library.backup_root
        directory, doc = _manifest(root, self.record["id"], self.snapshot_id)
        if any(doc[field] != identity[field] for field in ("platform", "scope")):
            raise RuntimeError("Choose a backup from the same console, profile and storage location.")
        digest = doc["sha256"]
        if digest not in {self.record["sha256"], *self.record["history"]}:
            raise RuntimeError("This is not a recognized version of this test ROM.")
        if self.action == "restore" and digest != self.record["sha256"]:
            raise RuntimeError("Use Rollback to restore this older ROM version and its saves together.")
        rom = _payload(root, directory, doc["rom"], digest)
        locations = {_location(folder, path): (folder, suffix) for folder, suffix in groups}
        active = {str(file).casefold(): file for file in originals}
        files = {}
        size = 0
        for item in doc["files"]:
            location = locations.get(item["group"])
            suffix = item["suffix"]
            if not location or not re.fullmatch(location[1], suffix, re.I):
                raise ValueError("The save folder or file type does not match this console.")
            # Never use a path from the manifest on a console. Derive it
            # from today's verified ROM stem, even if renamed since backup.
            dest = location[0] / (path.stem + suffix)
            key = str(dest).casefold()
            if key in files:
                raise ValueError("Duplicate save slot in the selected backup.")
            data = _payload(root, directory, item["copy"], item["digest"])
            size += len(data)
            if size > _MAX_TOTAL:
                raise ValueError("The selected save set is too large.")
            files[key] = active.get(key, dest), data
        return rom, dict(files.values())

    def run(self, app, backup, path, groups, names, read_save, read_rom, put, move, remove, check, identity):
        if path.with_suffix(".t-old").name in names(path.parent):
            raise RuntimeError("Complete the interrupted ROM update using Replace before changing saves.")
        check()
        original_rom = read_rom(path)
        if _hash(original_rom) != self.record["sha256"]:
            raise RuntimeError("The installed ROM differs from this test build. Select the correct console.")

        def scan():
            files = {}
            size = 0
            for folder, suffix in groups:
                for file in self.saves_for(path, folder, suffix, names(folder)).values():
                    data = read_save(file)
                    size += len(data)
                    if size > _MAX_TOTAL or len(files) >= 512:
                        raise RuntimeError("The current save set is too large to back up safely.")
                    files[file] = data
            return files

        original_saves = scan()
        target_rom, target_saves = original_rom, {}
        if self.snapshot_id:
            target_rom, target_saves = self._load(identity, path, groups, original_saves)
        check_local(self.library.backup_root, backup)
        backup.mkdir(parents=True, exist_ok=False)
        app._write_verified_save_copy(backup / path.name, original_rom)
        saved = {}
        for index, (file, data) in enumerate(original_saves.items()):
            local = backup / str(index) / file.name
            local.parent.mkdir()
            app._write_verified_save_copy(local, data)
            saved[file] = local

        def verify(rom, saves):
            check()
            if scan() != saves or read_rom(path) != rom:
                raise RuntimeError("The ROM or saves changed on the console. Check the game before retrying.")
            self.library.verified_path(self.record["id"])
            check()

        verify(original_rom, original_saves)
        publish(app, backup, self.record, identity, path, original_rom, saved, self.action)
        if self.action == "backup":
            return f"Backed up the test ROM and {len(saved)} save files on this PC."

        changing_rom = target_rom != original_rom
        if changing_rom:
            digest = _hash(target_rom)
            local = self.library._path(self.record["id"], digest, path.suffix.lower())
            self.library.stage_revision(app, local, target_rom, digest)

        before = {**original_saves, path: original_rom}
        after = {**target_saves, path: target_rom}
        # Move saves first. The ROM remains available until all save slots
        # are confirmed and a verified local restore point exists.
        files = [f for f in dict.fromkeys((*original_saves, *target_saves, path))
                 if before.get(f) != after.get(f)]
        stage = {f: f.with_name("t-" + secrets.token_hex(9) + ".tmp") for f in files if f in after}
        held = {f: f.with_name("t-" + secrets.token_hex(9) + ".bak") for f in files if f in before}
        if changing_rom:
            held[path] = path.with_suffix(".t-old")
        for item in (*files, *stage.values(), *held.values()):
            if len(str(item).encode()) > 247:
                raise RuntimeError("The file path is too long. Shorten the ROM name and retry.")
        for item in (*stage.values(), *held.values()):
            if item.name.casefold() in {name.casefold() for name in names(item.parent)}:
                raise RuntimeError("A temporary save path is occupied. Check the card and retry.")

        def read(file, physical):
            return (read_rom if file == path else read_save)(physical)

        def exists(file):
            return file.name in names(file.parent)

        def transfer(file, src, dst, expected):
            check()
            if read(file, src) != expected or exists(dst):
                raise RuntimeError("A file changed on the card. No unverified file was overwritten.")
            move(src, dst)
            if exists(src) or not exists(dst) or read(file, dst) != expected:
                raise RuntimeError("The console did not confirm a file move.")

        touched = []
        try:
            for file, temp in stage.items():
                check()
                put(temp, after[file])
                if not exists(temp) or read(file, temp) != after[file]:
                    raise RuntimeError("The staged file did not match the backup. Check free space.")
            verify(original_rom, original_saves)
            for file in files:
                touched.append(file)
                if file in held:
                    transfer(file, file, held[file], before[file])
                if file in stage:
                    transfer(file, stage[file], file, after[file])
            verify(target_rom, target_saves)
            if changing_rom:
                if _hash(_read(self.library.root, local)) != digest:
                    raise RuntimeError("The local version changed during rollback.")
                self.library.activate(self.record, digest)
        except Exception as error:
            try:
                for file in reversed(touched):
                    check()
                    if file in held and not exists(held[file]):
                        continue
                    if file in stage and exists(file):
                        transfer(file, file, stage[file], after[file])
                    if file in held:
                        transfer(file, held[file], file, before[file])
                verify(original_rom, original_saves)
                for file, temp in stage.items():
                    if exists(temp) and read(file, temp) == after[file]:
                        remove(temp)
            except Exception as recovery:
                raise RuntimeError(
                    f"Could not confirm recovery. Check your console before playing. "
                    f"The original ROM and saves are backed up at {backup}.\n{error}"
                ) from recovery
            raise

        # Only discard exact archived originals after console and PC agree.
        try:
            for file, temp in held.items():
                check()
                if read(file, temp) != before[file]:
                    raise RuntimeError("A temporary backup changed.")
                remove(temp)
        except Exception as exc:
            raise RuntimeError(
                f"Update verified but cleanup was interrupted. Check the card. PC backup at {backup}."
            ) from exc
        return {
            "fresh": "Ready for a fresh start. Previous saves are backed up on this PC.",
            "restore": "Restored the selected saves. Previous saves are backed up on this PC.",
            "rollback": "Restored the selected ROM and saves. The previous version is backed up on this PC.",
        }[self.action]

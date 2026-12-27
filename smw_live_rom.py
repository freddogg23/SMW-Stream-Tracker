"""Select a local music lookup candidate without touching files or devices."""

import os
from pathlib import PurePosixPath, PureWindowsPath
import re
import unicodedata


_EXTENSIONS = {".sfc", ".smc", ".fig", ".bin"}


def _text(value: object) -> str:
    return str(value or "").strip()


def platform_mapping_key(config: dict, platform: str) -> str:
    """Keep launch paths and last-game hints specific to a single console."""
    if platform != "MiSTer":
        return platform
    profile = _text(config.get("active_mister_profile")).casefold() or "mister"
    host = _text(config.get("mister_host")).casefold() or "mister"
    peer = _text(config.get("mister_ssh_fingerprint")) or f"{host}:{config.get('mister_ssh_port') or 22}"
    return f"MiSTer:{len(profile)}:{profile}:{peer}"


def platform_mapping(config: dict, mappings: dict, platform: str) -> dict:
    key = platform_mapping_key(config, platform)
    values = mappings.get(key)
    # Older releases shared one MiSTer entry. Never guess which of two
    # consoles owns it or reuse it after this installation has migrated.
    if (platform == "MiSTer" and key not in mappings
            and len(config.get("mister_profiles") or []) <= 1
            and not any(str(k).startswith("MiSTer:") for k in mappings)):
        values = mappings.get("MiSTer")
    return values if isinstance(values, dict) else {}


def _path_key(path: str) -> str:
    text = path.replace("\\", "/")
    return text.casefold() if os.name == "nt" or re.match(r"^[A-Za-z]:/", text) else text


def _local_path(path: str) -> bool:
    text = path.replace("\\", "/")
    if (
        text.startswith("//")
        or text.casefold().startswith("/media/fat/")
        or ".." in text.split("/")
        or "\x00" in text
        or ":" in text[2:]
    ):
        return False
    return bool(re.match(r"^[A-Za-z]:/", text)) or (
        os.name != "nt" and text.startswith("/")
    )


def _same_remote_path(active: str, mapped: str) -> bool:
    observed = _path_key(active).lstrip("/")
    expected = _path_key(mapped).lstrip("/")
    if "/" in observed and "/" in expected:
        return observed == expected
    return observed.rsplit("/", 1)[-1] == expected.rsplit("/", 1)[-1]


def _fxpak_paths(worker, config: dict, smwc_id: str) -> set[str]:
    """The card's saved and live aliases are separate from emulator mappings."""
    if not smwc_id:
        return set()
    return {
        _text(entries.get(key))
        for entries in (config.get("fxpak_rom_mappings"), getattr(worker, "fxpak_path_map", None))
        if isinstance(entries, dict)
        for key in ("smwc:" + smwc_id, "SMWC:" + smwc_id)
        if _text(entries.get(key))
    }


def _library_candidate(config: dict, title: str) -> str:
    """Mirror the builder's alphabetic folders for exact, unmodified titles."""
    root = _text(config.get("platform_rom_library_folder")) or _text(
        config.get("rom_builder_library_folder")
    )
    if not _local_path(root) or not title or re.search(r'[<>:"/\\|?*\x00-\x1f]', title):
        return ""
    initial = unicodedata.normalize("NFKC", title)[0]
    if unicodedata.category(initial).startswith("S") or ord(initial) > 0xFFFF:
        folder = "Emoji"
    elif initial.isascii() and initial.isalpha():
        folder = initial.upper()
    else:
        folder = "0-9" if initial.isdigit() else "#"
    path_type = PureWindowsPath if PureWindowsPath(root).drive else PurePosixPath
    return str(path_type(root) / folder / (title + ".sfc"))


def local_candidate(worker: object) -> tuple[str, str] | None:
    """Return (local path, expected SHA-256 or '') for background verification.

    Live detection can use a fuzzy title, a remote SD path or a basename.
    Never treat the catalog title alone as proof of a particular revision.
    """
    game = getattr(worker, "current_hack_record", None)
    config = getattr(worker, "config", {})
    active = _text(getattr(worker, "previous_rom_path", ""))
    if (
        not isinstance(game, dict)
        or not isinstance(config, dict)
        or getattr(worker, "live_rom_music_blocked", False) is True
        or getattr(worker, "generic_game_active", False)
        or game.get("_non_smw_rom")
        or not active
        or "://" in active
        or active.replace("\\", "/").startswith("//")
        or ".." in active.replace("\\", "/").split("/")
    ):
        return None

    digests = {
        _text(game.get(key)).casefold()
        for key in ("rom_sha256", "sha256", "file_sha256")
        if _text(game.get(key))
    }
    expected = next(iter(digests), "")
    if len(digests) > 1 or (expected and not re.fullmatch("[a-f0-9]{64}", expected)):
        return None

    platform = _text(config.get("selected_platform")) or "FXPAK Pro"
    verified = getattr(worker, "verified_live_rom", None)
    if platform in {"FXPAK Pro", "RetroArch"} and verified is not None:
        # The worker already matched this revision to the live cartridge.
        # Ignore older filename aliases, but make the background music scan
        # recheck the exact bytes in case the library file has changed.
        if (not isinstance(verified, tuple) or len(verified) != 4
                or verified[:2] != (platform, active)):
            return None
        path, digest = _text(verified[2]), _text(verified[3]).casefold()
        if (not _local_path(path) or PureWindowsPath(path).suffix.casefold() not in _EXTENSIONS
                or not re.fullmatch("[a-f0-9]{64}", digest) or (expected and expected != digest)):
            return None
        return path, digest

    title = _text(game.get("title"))
    smwc_id = _text(game.get("smwc_id"))
    normalized = re.sub(r"[^a-z0-9]+", "", title.casefold().replace("&", "and"))
    keys = {_text(game.get("catalog_key"))}
    if smwc_id:
        keys.add("smwc:" + smwc_id)
    elif normalized:
        keys.add("title:" + normalized)
    keys.discard("")

    # rom_path is frequently an FXPAK filename even on a different platform.
    # MiSTer paths and SD filenames are never paths on the streaming PC.
    paths = [_text(game.get("local_rom_path"))]
    catalog_path = _text(game.get("rom_path"))
    mapped_by_id = False
    if PureWindowsPath(catalog_path).drive:
        paths.append(catalog_path)
    if platform == "FXPAK Pro":
        card_paths = _fxpak_paths(worker, config, smwc_id)
        if catalog_path and not PureWindowsPath(catalog_path).drive:
            card_paths.add(catalog_path)
        if any(not _same_remote_path(active, remote) for remote in card_paths):
            return None
        mapped_by_id = bool(smwc_id and any(
            _path_key(active) == _path_key(remote) for remote in card_paths
        ))
    if PureWindowsPath(active).drive or (platform == "RetroArch" and _local_path(active)):
        paths.append(active)
    mappings = config.get("platform_rom_mappings")
    if isinstance(mappings, dict):
        for source in {"RetroArch", platform}:
            entries = platform_mapping(config, mappings, source)
            if not isinstance(entries, dict):
                continue
            for key in keys:
                mapped = _text(entries.get(key))
                if not mapped:
                    continue
                if source == "RetroArch":
                    paths.append(mapped)
                elif not _same_remote_path(active, mapped):
                    return None
                elif key.casefold() == "smwc:" + smwc_id and _path_key(active) == _path_key(mapped):
                    mapped_by_id = True

    candidates = {_path_key(path): path for path in paths if path}
    if len(candidates) > 1:
        return None
    name = PureWindowsPath(active).name
    tagged = None
    if platform in {"FXPAK Pro", "RetroArch"}:
        tagged = re.fullmatch(r"(.+) \[SMWC #?([0-9]{1,16})\](\.(?:sfc|smc|fig|bin))?", name, re.I)
        if tagged and tagged[2] != smwc_id:
            return None
    path = next(iter(candidates.values()), "")
    if not path:
        library_title = title
        if platform in {"RetroArch", "FXPAK Pro"}:
            # The builder replaces Windows-reserved characters with underscores.
            library_title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title)
            library_title = re.sub(r"\s+", " ", library_title).strip(" .")[:160].strip(" .")
            if tagged:
                if tagged[1].casefold() != library_title.casefold():
                    return None
                entries = getattr(worker, "database", {}).get(normalized, ())
                if not mapped_by_id or any(_text(entry.get("smwc_id")) != smwc_id for entry in entries):
                    # Collisions use the full, tagged library name. A RetroArch
                    # basename carrying an ID also needs that exact local name.
                    library_title = name[:-len(tagged[3])] if tagged[3] else name
        path = _library_candidate(config, library_title)
    local = PureWindowsPath(path)
    if not _local_path(path) or local.suffix.casefold() not in _EXTENSIONS:
        return None
    # RetroArch GET_STATUS may omit the extension. Never strip version tags.
    name = name.casefold()
    if name not in {local.name.casefold(), local.stem.casefold()}:
        if platform == "FXPAK Pro":
            # Only the exact mapped cartridge can use its untagged PC copy.
            if (mapped_by_id and tagged and tagged[3]
                    and tagged[3].casefold() == local.suffix.casefold()
                    and tagged[1].casefold() == local.stem.casefold()):
                return path, expected
            return None
        # MiSTer adds a catalog ID to keep colliding SRAM filenames separate.
        # Match only this generated suffix. Revision, extension and base name
        # must still agree, and the tag alone is not proof of a live launch.
        if (platform != "MiSTer" or not re.fullmatch(r"[0-9]{1,16}", smwc_id)
                or name != f"{local.stem} [SMWC {smwc_id}]{local.suffix}".casefold()
                or not re.match(r"^/media/(?:fat|usb[0-3])/games/SNES/", active, re.I)):
            return None
        if not mapped_by_id:
            launch = getattr(worker, "_mister_launch", None)
            if (not getattr(launch, "observed", False)
                    or launch.console != platform_mapping_key(config, "MiSTer")
                    or launch.path != active):
                return None
        if not candidates:
            # A shared title alone cannot select which local revision to scan.
            entries = getattr(worker, "database", {}).get(normalized, ())
            if any(_text(entry.get("smwc_id")) != smwc_id for entry in entries):
                return None
    return path, expected

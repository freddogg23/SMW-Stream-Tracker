"""Select a local music lookup candidate without touching files or devices."""

import os
from pathlib import PurePosixPath, PureWindowsPath
import re
import unicodedata


_EXTENSIONS = {".sfc", ".smc", ".fig", ".bin"}


def _text(value: object) -> str:
    return str(value or "").strip()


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
    if PureWindowsPath(catalog_path).drive:
        paths.append(catalog_path)
    elif platform == "FXPAK Pro" and catalog_path and not _same_remote_path(active, catalog_path):
        return None
    if PureWindowsPath(active).drive or (platform == "RetroArch" and _local_path(active)):
        paths.append(active)
    mappings = config.get("platform_rom_mappings")
    if isinstance(mappings, dict):
        for source in {"RetroArch", platform}:
            entries = mappings.get(source)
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

    candidates = {_path_key(path): path for path in paths if path}
    if len(candidates) > 1:
        return None
    path = next(iter(candidates.values()), "") or _library_candidate(config, title)
    local = PureWindowsPath(path)
    if not _local_path(path) or local.suffix.casefold() not in _EXTENSIONS:
        return None
    # RetroArch GET_STATUS may omit the extension. Never strip version tags.
    name = PureWindowsPath(active).name.casefold()
    if name not in {local.name.casefold(), local.stem.casefold()}:
        return None
    return path, expected

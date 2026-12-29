"""Local playlists of ordered SMW Central catalog entries."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from unicodedata import normalize

from smw_game_music import details_url


def normalize_track(raw: dict) -> dict:
    """Keep only the catalog metadata for display and SMW Central playback."""
    if not isinstance(raw, dict) or not details_url(raw.get("submission_id")):
        raise ValueError("Invalid SMW Central submission ID.")
    track = {"submission_id": str(raw["submission_id"])}
    for key in ("title", "author", "spc_filename"):
        value = raw.get(key, "")
        if not isinstance(value, str) or "\0" in value:
            raise ValueError("Invalid music catalog entry.")
        track[key] = value.strip() if key == "spc_filename" else " ".join(value.split())
    if not track["title"]:
        raise ValueError("A song title is required.")
    return track


def unique_tracks(tracks) -> list[dict]:
    """Keep the first entry for each playable submission in queue order."""
    seen = set()
    result = []
    for raw in tracks:
        track = normalize_track(raw)
        # details_url accepts only canonical decimal IDs. Different SPC filenames
        # in a submission still open the same preview.
        sid = track["submission_id"]
        if sid not in seen:
            seen.add(sid)
            result.append(track)
    return result


def _name(value):
    name = normalize("NFC", " ".join(value.split())) if isinstance(value, str) else ""
    if not name or not name.isprintable():
        raise ValueError("Enter a playlist name.")
    return name


def _unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate playlist field.")
    return data


class PlaylistStore:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "music_playlists.json"

    def _read(self):
        # Validate the whole document before any change. Never replace an
        # unreadable or newer library with an empty one.
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
            if (not isinstance(doc, dict) or set(doc) != {"schema", "playlists"}
                    or type(doc["schema"]) is not int or doc["schema"] != 1
                    or not isinstance(doc["playlists"], dict)):
                raise ValueError
            playlists = doc["playlists"]
            seen = set()
            for name, tracks in playlists.items():
                if (_name(name) != name or name.casefold() in seen or not isinstance(tracks, list)
                        or not tracks or any(normalize_track(track) != track for track in tracks)):
                    raise ValueError
                seen.add(name.casefold())
            return playlists
        except FileNotFoundError:
            return {}
        except (ValueError, RecursionError) as exc:
            raise ValueError("Could not read the saved playlists. The file has been left untouched.") from exc

    def _write(self, playlists):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = tempfile.NamedTemporaryFile(dir=self.path.parent, mode="w", encoding="utf-8", delete=False)
        try:
            with temp:
                json.dump({"schema": 1, "playlists": playlists}, temp, ensure_ascii=False, indent=2)
                temp.flush()
                os.fsync(temp.fileno())
            os.replace(temp.name, self.path)
        finally:
            Path(temp.name).unlink(missing_ok=True)

    @staticmethod
    def _match(playlists, name):
        key = _name(name).casefold()
        return next((n for n in playlists if n.casefold() == key), None)

    def names(self) -> list[str]:
        return sorted(self._read(), key=str.casefold)

    def load(self, name) -> list[dict]:
        playlists = self._read()
        match = self._match(playlists, name)
        if match is None:
            raise FileNotFoundError("Playlist not found.")
        # Older playlists can contain repeated submissions. Reading one must
        # not change it on disk or alter other playlists on a later save.
        return unique_tracks(playlists[match])

    def save(self, name, tracks, *, overwrite=False) -> str:
        playlists = self._read()
        match = self._match(playlists, name)
        if match is not None and not overwrite:
            raise FileExistsError("A playlist with that name already exists.")
        target = match or _name(name)
        if not isinstance(tracks, (list, tuple)) or not tracks:
            raise ValueError("Add songs to the queue before saving a playlist.")
        playlists[target] = unique_tracks(tracks)
        self._write(playlists)
        return target

    def delete(self, name) -> None:
        playlists = self._read()
        match = self._match(playlists, name)
        if match is None:
            raise FileNotFoundError("Playlist not found.")
        del playlists[match]
        self._write(playlists)

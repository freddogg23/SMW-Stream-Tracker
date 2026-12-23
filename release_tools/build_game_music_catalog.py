"""Build the online ROM sequence index from the SMW Central archive cache."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from smw_game_music import song_keys, MAX_COMPRESSED, MAX_JSON


def spc_keys(dump):
    if not dump.startswith(b"SNES-SPC700 Sound File Data") or len(dump) < 0x10180:
        return ()
    ram = dump[256:65792]
    end = dump[65792 + 0x5d] << 8  # DSP source directory follows the padded song.
    # Standard AMK driver: increasing global pointers followed by the
    # current local song. The first global follows the table immediately.
    for pos in range(0x1000, min(end - 20, 0x5000)):
        if ram[pos] != ((pos + 20) & 255) and ram[pos] != ((pos + 22) & 255):
            continue
        size = int.from_bytes(ram[pos:pos+2], "little") - pos
        if size not in (20, 22):
            continue
        pointers = struct.unpack_from("<10H" if size == 20 else "<11H", ram, pos)
        if pointers[-1] >= end or any(x >= y for x, y in zip(pointers, pointers[1:])):
            continue
        base = pointers[-1]
        return song_keys(ram[base:end], base)
    return ()


def algorithm_fingerprint():
    """Invalidate extracted keys when the SPC parser or matching code changes."""
    project = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    for path in (Path(__file__), project / "smw_game_music.py", project / "smw_music_score.py"):
        digest.update(path.read_text(encoding="utf-8").encode())
        digest.update(b"\0")
    return digest.hexdigest()


def reusable_tracks(previous, rows):
    """Reuse only complete results for a known revision, including zero tracks."""
    sources = previous.get("sources")
    if (previous.get("schema") != 1 or not isinstance(sources, dict)
            or previous.get("algorithm") != algorithm_fingerprint()):
        return {}
    grouped = {}
    for keys, sid, _, _, filename in previous["tracks"]:
        if (not isinstance(keys, list) or not keys or not isinstance(filename, str)
                or not all(isinstance(k, str) and re.fullmatch("[0-9a-f]{64}", k) for k in keys)):
            return {}
        grouped.setdefault(sid, []).append((keys, filename))
    results = {}
    for sid, row in rows.items():
        version = int(row.get("time") or 0)
        entries = grouped.get(sid, [])
        if version > 0 and sources.get(sid) == [version, len(entries)]:
            results[sid] = entries
    return results


def build(cache, output, *, rows=None, reuse=None):
    if rows is None:
        rows = json.loads((cache / "catalog.json").read_text(encoding="utf-8-sig"))["submissions"]
    reuse = reuse or {}
    tracks = []
    sources = {}
    for sid, row in sorted(rows.items()):
        version = int(row.get("time") or 0)
        title = str(row["name"]).strip()
        author = ", ".join(a["name"] for a in row.get("authors", []) if a.get("name"))
        entries = reuse.get(sid)
        if entries is None:
            entries = []
            path = cache / "archives" / f"{int(sid)}-{version}.zip"
            with zipfile.ZipFile(path) as archive:
                for entry in archive.infolist():
                    if not entry.filename.lower().endswith(".spc") or entry.file_size > 2_000_000:
                        continue
                    keys = spc_keys(archive.read(entry))
                    if keys:
                        entries.append((keys, entry.filename))
        sources[sid] = [version, len(entries)]
        for keys, filename in entries:
            tracks.append([keys, sid, title, author, filename])
    if not tracks:
        raise ValueError("No usable AMK references. Keep the last published catalog.")
    # Desktop readers use only schema and tracks. Store no ZIP or audio data.
    raw = json.dumps({"schema": 1, "tracks": tracks, "algorithm": algorithm_fingerprint(),
                      "sources": sources}, ensure_ascii=False,
                     separators=(",", ":")).encode("utf-8")
    packed = gzip.compress(raw, compresslevel=6, mtime=0)
    if len(raw) > MAX_JSON or len(packed) > MAX_COMPRESSED:
        raise ValueError("The catalog exceeds the desktop reader's size limit.")
    output.parent.mkdir(exist_ok=True, parents=True)
    output.write_bytes(packed)
    print(f"{len(tracks)} SPC references, {len(reuse)} reused submissions, {len(packed)} bytes")
    return len(tracks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.cache_dir, args.output)

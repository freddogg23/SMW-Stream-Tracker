"""Stage only a changed, complete sequence asset for the hourly release."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import time
from urllib.parse import urlsplit
import zipfile

from release_tools import build_game_music_catalog as sequences
from release_tools import build_smwc_music_index as audio
from release_tools import stage_verified_music as verified


MAX_REFILL_ARCHIVES = 120


def restore(cache, missing):
    # A restored SQLite index skips downloading unchanged submissions. Refill
    # a cold archive cache over successive runs without blocking audio updates.
    deadline = time.monotonic() + 480
    recovered = 0
    failures = 0
    for row in missing[:MAX_REFILL_ARCHIVES]:
        if time.monotonic() >= deadline:
            break
        url = row.get("download_url", "")
        source = urlsplit(url)
        if source.scheme != "https" or source.hostname != "dl.smwcentral.net":
            continue
        try:
            audio._download_archive(cache, row)
            recovered += 1
            failures = 0
        except audio.ArchivePaused:
            break
        except (OSError, RuntimeError):
            failures += 1
            if failures >= 3:
                break
    return recovered


def _retain_unavailable(rows, reuse, previous, deferred):
    """Carry forward every published variant without certifying a missing revision."""
    retained = {}
    for keys, sid, title, author, filename in previous.get("tracks", []):
        if sid in deferred:
            retained.setdefault(sid, []).append((keys, filename))
            # A zero timestamp prevents treating the unavailable ZIP as verified
            # or reusing legacy keys as the result of a new extraction algorithm.
            rows[sid] = dict(rows[sid], time=0, name=title, authors=[{"name": author}])
    for sid in deferred:
        source = previous.get("sources", {}).get(sid)
        if source and source[1] != len(retained.get(sid, [])):
            raise ValueError("Incomplete prior song data. Keeping the published catalog.")
        if sid not in retained:
            del rows[sid]
    reuse.update(retained)


def prepare(cache, output, *, allow_refill=True):
    work = output.parent
    previous = work / "previous" / output.name
    catalog = json.loads((cache / "catalog.json").read_text(encoding="utf-8-sig"))
    rows = catalog["submissions"]
    versions = audio.music_index.indexed_submission_versions(work / "SMWCentralMusicIndex.sqlite3")
    if (catalog.get("complete") is not True or not versions
            or not versions.keys() <= rows.keys()
            or any(int(rows[sid].get("time") or 0) < int(version or 0)
                   for sid, version in versions.items())):
        raise ValueError("Incomplete submission list. Keeping the published sequence catalog.")

    # Ignore checked_at and SQLite bookkeeping. A missing/replaced remote asset
    # or edits to the key algorithm must still trigger a build.
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True).encode())
    digest.update(sequences.algorithm_fingerprint().encode())
    reviewed = verified.read_source()
    digest.update(json.dumps(reviewed, sort_keys=True).encode())
    marker = cache / "sequence-build.json"
    old = previous.read_bytes() if previous.is_file() else None
    if old and marker.is_file():
        expected = [digest.hexdigest(), hashlib.sha256(old).hexdigest()]
        if marker.read_text(encoding="utf-8") == json.dumps(expected):
            print("Sequence inputs and published asset are unchanged.")
            return False

    # A truncated upstream response can make a fresh audio database and cache
    # agree on fewer IDs. Check the published asset before requesting anything.
    previous_data = None
    reuse = {}
    document = {}
    if old is not None:
        if len(old) > sequences.MAX_COMPRESSED:
            raise ValueError("Published catalog exceeds the desktop size limit.")
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(old)) as archive:
                previous_data = archive.read(sequences.MAX_JSON + 1)
        except (gzip.BadGzipFile, EOFError):
            print("::warning::Unable to verify the previous catalog. Retrying next hour.")
            return False
        if len(previous_data) > sequences.MAX_JSON:
            raise ValueError("Published catalog exceeds the desktop size limit.")
        document = json.loads(previous_data)
        previous_ids = {track[1] for track in document["tracks"]}
        previous_ids.update(document.get("sources", {}))
        if not previous_ids <= rows.keys():
            raise ValueError("Published sequence submissions are missing from the cache.")
        reuse = sequences.reusable_tracks(document, rows)

    missing = {}
    refill = []
    for sid, row in rows.items():
        if sid != str(int(row["id"])) or str(row["id"]) != sid:
            raise ValueError("Invalid catalog submission ID")
        if sid in reuse:
            continue
        path = audio._archive_path(cache, row)
        if not path.is_file() or not zipfile.is_zipfile(path):
            missing[sid] = row
            # The fingerprint builder already attempted new and changed ZIPs
            # this hour. Only refill older submissions it skipped.
            if str(row.get("time", "")) == versions.get(sid) and not audio._archive_deferred(cache, row):
                refill.append(row)
    if missing and old:
        updated = verified.update_previous(old, document, reviewed)
        if updated:
            output.write_bytes(updated)
            print("Staged reviewed metadata only. The next check will resume sequence extraction.")
            return True
    recovered = restore(cache, refill) if refill and allow_refill else 0
    print(f"Sequence archives recovered: {recovered}. Reusable submissions: {len(reuse)}.")
    deferred = {sid for sid, row in missing.items() if audio._archive_deferred(cache, row)}
    remaining = len(missing) - recovered - len(deferred)
    if remaining:
        print(f"::warning::{remaining} archives still missing. Retrying next hour.")
        return False
    if deferred:
        print(f"Retaining previous results for {len(deferred)} unavailable ZIP(s).")
        _retain_unavailable(rows, reuse, document, deferred)

    sequences.build(cache, output, rows=rows, reuse=reuse)
    new = verified.pack(output.read_bytes(), reviewed)
    output.write_bytes(new)
    changed = previous_data != gzip.decompress(new)
    # Failed uploads are retried because the remote hash then differs.
    asset = new if changed else old
    # Recheck missing ZIPs on later runs even if source timestamps never change.
    if not deferred:
        audio._atomic_bytes(marker, json.dumps([digest.hexdigest(), hashlib.sha256(asset).hexdigest()]).encode())
    if not changed:
        print("Sequence contents are unchanged.")
    return changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--no-refill", action="store_true")
    args = parser.parse_args()
    if prepare(args.cache_dir, args.output, allow_refill=not args.no_refill):
        (args.output.parent / "sequences.ready").touch()

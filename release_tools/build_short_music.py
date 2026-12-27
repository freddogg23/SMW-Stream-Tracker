"""Build exact short-cue references from local files only. No network or playback."""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import gzip
import json
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release_tools.build_arrangement_index import _local
from release_tools.build_game_music_catalog import spc_keys
from smw_game_music import MAX_COMPRESSED, MAX_ROM, _unmatched, load_catalog, read_rom
from smw_music_candidates import rows
from smw_music_patterns import title_only
from smw_music_score import collect_scores
from smw_music_short import decode, fingerprint
from smw_music_verified import decode as check_reviews
from smw_stock_music import stock_song, verified_stock_title


def _observe(reader, data):
    """Retain only a unique, complete fingerprint for each verified short row."""
    observed = {}

    def capture(first, voices):
        digest = fingerprint(voices)
        if observed.setdefault(first, digest) != digest:
            observed[first] = None

    with collect_scores(lambda *_: None, short=capture):
        result = reader(data)
    return result, observed


def archive_refs(path):
    result = []
    try:
        if not _local(path):
            return []
        sid = path.stem.partition("-")[0]
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                if not entry.filename.lower().endswith(".spc") or entry.file_size > 2_000_000:
                    continue
                keys, short = _observe(spc_keys, archive.read(entry))
                if keys and (digest := short.get(keys[0])):
                    result.append((digest, keys, sid, entry.filename))
    except (OSError, EOFError, RuntimeError, zipfile.BadZipFile):
        return []
    return result


def game_rows(path):
    try:
        if not _local(path) or path.stat().st_size > MAX_ROM + 512:
            return []
        (_, layout), short = _observe(read_rom, path.read_bytes())
        return [(keys, short.get(keys[0])) for keys in rows(layout)]
    except (OSError, ValueError, OverflowError):
        return []


def tables(catalog, archives, games):
    refs = defaultdict(set)
    for records in archives:
        for digest, keys, sid, member in records:
            track = catalog.get(keys[0])
            if (track and track["submission_id"] == sid and track["spc_filename"] == member
                    and title_only(track["title"])
                    and all(catalog[k] and catalog[k]["submission_id"] == sid for k in keys if k in catalog)):
                refs[digest].add((keys[0], sid))
            else:
                refs[digest].add(None)  # An unknown competing reference is still a competitor.

    observed = {}
    for records in games:
        eligible = _unmatched({i: keys for i, (keys, digest) in enumerate(records) if digest}, catalog)
        for keys, digest in records:
            first = keys[0]
            if digest and (stock := stock_song(keys)):
                refs[digest].add(("", stock["title"].removeprefix("Super Mario World - ")))
            if first not in eligible or observed.setdefault(first, digest) != digest:
                observed[first] = None
    # A single source only. Never resolve a tie using an arbitrary submission,
    # a majority of games, the current slot number or the apparent game title.
    references = [[digest, *next(iter(options))] for digest, options in sorted(refs.items())
                  if len(options) == 1 and None not in options and digest not in catalog]
    index = {"schema": 1, "references": references}
    valid = decode(index)
    matches = []
    for first, digest in sorted(observed.items()):
        if digest in valid:
            target, tag = valid[digest]
            matches.append([first, target, tag] if target else [first, verified_stock_title(tag)["title"]])
    review = {"schema": 1, "matches": matches}
    check_reviews(review)
    return index, review


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("catalog", "archives", "library", "output", "review"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    protected = {Path(__file__).with_name("verified_music.json").resolve(), args.catalog.resolve()}
    if ({args.output.resolve(), args.review.resolve()} & protected
            or args.output.resolve() == args.review.resolve()):
        raise SystemExit("Write a separate short index and review file.")
    with args.catalog.open("rb") as stream:
        raw = stream.read(MAX_COMPRESSED + 1)
    if len(raw) > MAX_COMPRESSED:
        raise SystemExit("Oversized reference catalog")
    catalog = load_catalog(raw)
    versions = json.loads(gzip.decompress(raw))["sources"]
    archives = []
    for path in sorted(args.archives.glob("*.zip")):
        sid, _, revision = path.stem.partition("-")
        if sid in versions and revision == str(versions[sid][0]) and versions[sid][0]:
            archives.append(path)
    games = sorted(path for path in args.library.rglob("*")
                   if path.suffix.lower() in (".smc", ".sfc") and path.is_file())
    if not archives or not games:
        raise SystemExit("A local archive cache and game library are required.")
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        index, review = tables(catalog, pool.map(archive_refs, archives, chunksize=20),
                               pool.map(game_rows, games, chunksize=8))
    if not index["references"]:
        raise SystemExit("No authenticated short references found.")
    payload = gzip.compress(json.dumps(index, separators=(",", ":")).encode("ascii"), mtime=0)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.review.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(payload)
    args.review.write_text(json.dumps(review, indent=2) + "\n", encoding="utf-8")
    print(f"{len(index['references'])} exact references. {len(review['matches'])} candidate rows for review.")


if __name__ == "__main__":
    main()

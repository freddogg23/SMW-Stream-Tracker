"""Generate whole-part reference hashes plus exact, independently backed stock titles.

Use only local authorized files and published sequence metadata. No network use.
"""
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
from smw_game_music import MAX_ROM, load_catalog, read_rom
from smw_music_candidates import rows
from smw_music_patterns import patterns, Patterns
from smw_music_score import collect_scores
from smw_stock_music import stock_song, verified_stock_title
from smw_music_verified import decode


def archive_refs(path):
    sid = path.stem.partition("-")[0]
    out = []
    try:
        if not sid.isdigit() or not _local(path):
            return []
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                if not entry.filename.lower().endswith(".spc") or entry.file_size > 2_000_000:
                    continue
                parts = {}
                with collect_scores(lambda digest, voices: parts.setdefault(digest, patterns(voices))):
                    keys = spc_keys(archive.read(entry))
                for digest, pair in parts.items():
                    if pair and digest in keys:
                        out.append((sid, keys, pair))
    except (OSError, EOFError, RuntimeError, zipfile.BadZipFile):
        pass
    return out


def game_refs(path):
    try:
        if not _local(path) or path.stat().st_size > MAX_ROM + 512:
            return []
        parts = {}
        with collect_scores(lambda digest, voices: parts.setdefault(digest, patterns(voices)),
                            extended=True, allow_arpeggios=False) as extra:
            _, layout = read_rom(path.read_bytes())
        result = []
        for keys in rows(layout):
            fulls = [k for k in keys[2:4] if k in parts]
            if keys[0] in extra:
                fulls.append(extra[keys[0]])
            for digest in fulls or [None]:
                result.append((keys, digest, parts.get(digest, ())))
        return result
    except (OSError, ValueError, OverflowError):
        return []


def make_tables(catalog, archives, games):
    refs = set()
    stock = defaultdict(set)
    known = set()
    observations = defaultdict(set)
    for found in archives:
        for sid, keys, pair in found:
            for key in (keys[1], keys[0]):
                track = catalog.get(key)
                if track and track["submission_id"] == sid:
                    refs.add((*pair, key, sid))
                    break

    for found in games:
        for keys, full, pair in found:
            if not full:
                known.add(keys[0])  # another instance could not be verified
                continue
            if full not in keys:
                # A newly readable driver setup is safe to propose only when
                # every independent occurrence verifies the same published score.
                if catalog.get(full) and not any(k in catalog for k in keys):
                    observations[keys[0]].add(full)
                else:
                    known.add(keys[0])
                continue
            original = stock_song(keys)
            if original:
                name = original["title"].removeprefix("Super Mario World - ")
                if verified_stock_title(name):
                    stock[full].add(name)
                    if pair:
                        refs.add((*pair, "", name))
            if original or any(k in catalog for k in keys):
                known.add(keys[0])
            elif keys[0] != full:
                observations[keys[0]].add(full)
            # Only published, unambiguous full scores can supplement archives.
            target = catalog.get(full)
            if target and pair:
                refs.add((*pair, full, target["submission_id"]))

    originals = {k: next(iter(v)) for k, v in stock.items() if len(v) == 1 and k not in catalog}
    data = {"schema": 1, "stock": sorted(originals.items()), "references": sorted(refs)}
    Patterns(data)
    # Only exact matches of every part, event and duration qualify for
    # automatic stock labeling. Never publish normalized or approximate guesses.
    matches = []
    for first in sorted(observations.keys() - known):
        fulls = observations[first]
        if len(fulls) != 1:
            continue
        full = next(iter(fulls))
        if name := originals.get(full):
            matches.append([first, verified_stock_title(name)["title"]])
        elif track := catalog.get(full):
            matches.append([first, full, track["submission_id"]])
    reviews = {"schema": 1, "matches": matches}
    decode(reviews)
    return data, reviews


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("catalog", "archives", "library", "output", "review"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.review.resolve() == Path(__file__).with_name("verified_music.json").resolve():
        raise SystemExit("Generate a separate candidate file for review before updating shared labels.")
    catalog = load_catalog(args.catalog.read_bytes())
    archives = sorted(args.archives.glob("*.zip"))
    games = sorted(p for p in args.library.rglob("*") if p.suffix.lower() in (".smc", ".sfc"))
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        data, reviews = make_tables(catalog, pool.map(archive_refs, archives, chunksize=16),
                                    pool.map(game_refs, games, chunksize=8))
    if not data["stock"] or not data["references"]:
        raise SystemExit("Incomplete reference data")
    args.output.parent.mkdir(exist_ok=True, parents=True)
    raw = json.dumps(data, separators=(",", ":")).encode()
    args.output.write_bytes(gzip.compress(raw, mtime=0))
    args.review.write_text(json.dumps(reviews, indent=2) + "\n", encoding="utf-8")
    print(len(data["references"]), "pattern references,", len(data["stock"]), "originals,",
          len(reviews["matches"]), "exact matches ready for review,", len(raw), "uncompressed bytes")


if __name__ == "__main__":
    main()

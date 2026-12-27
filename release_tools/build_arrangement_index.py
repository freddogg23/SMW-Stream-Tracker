"""Build the optional fingerprint search table using an existing local archive cache."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release_tools.build_game_music_catalog import spc_keys
from smw_game_music import load_catalog, read_rom, MAX_ROM
from smw_music_candidates import rows
from smw_music_score import collect_scores
from smw_music_arrangements import features, pack_index


def _local(path):
    # Skip offline or recall-on-access cloud placeholders.
    return not (getattr(path.stat(), "st_file_attributes", 0) & 0x441000)


def fingerprints(path):
    sid = path.stem.split("-", 1)[0]
    found = []
    try:
        if not sid.isdigit() or not _local(path):
            return found
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                if not member.filename.lower().endswith(".spc") or member.file_size > 2_000_000:
                    continue
                scores = {}
                with collect_scores(lambda digest, voices: scores.update({digest: voices})):
                    keys = spc_keys(archive.read(member))
                for digest, voices in scores.items():
                    if digest in keys:
                        channels = features(voices)
                        if sum(bool(c) for c in channels) >= 2:
                            found.append((sid, keys, digest, tuple(sorted(c) for c in channels)))
    except (OSError, zipfile.BadZipFile, RuntimeError, EOFError):
        pass
    return found


def init_supplement(wanted):
    global _wanted
    _wanted = wanted


def supplement(path):
    """Only a full score already in the public catalog can serve as a reference."""
    try:
        if not _local(path) or path.stat().st_size > MAX_ROM + 512:
            return []
        scores = {}
        def capture(digest, voices):
            if digest in _wanted:
                scores.setdefault(digest, voices)
        with collect_scores(capture):
            _, layout = read_rom(path.read_bytes())
    except (OSError, ValueError, OverflowError):
        return []
    active = {k for keys in rows(layout) for k in keys[2:4] if k in scores}
    return [(k, tuple(sorted(c) for c in features(scores[k]))) for k in sorted(active)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", required=True, type=Path)
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--library", type=Path, help="Optional local library for exact published scores")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    catalog = load_catalog(args.catalog.read_bytes())
    paths = sorted(args.archives.glob("*.zip"))
    refs = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for n, matches in enumerate(pool.map(fingerprints, paths, chunksize=16), 1):
            for sid, keys, digest, channels in matches:
                for key in (keys[1], keys[0]):
                    track = catalog.get(key)
                    if track and str(track["submission_id"]) == sid:
                        refs.setdefault((sid, digest), (key, sid, channels))
                        break
            if n % 1000 == 0:
                print(n, "archives scanned,", len(refs), "references", flush=True)
    if not refs:
        raise SystemExit("No verified references. Existing index unchanged.")
    if args.library:
        games = sorted(p for p in args.library.rglob("*") if p.suffix.lower() in (".smc", ".sfc"))
        wanted = {key: t["submission_id"] for key, t in catalog.items()
                  if t and (t["submission_id"], key) not in refs}
        with ProcessPoolExecutor(max_workers=args.workers, initializer=init_supplement,
                                 initargs=(wanted,)) as pool:
            for matches in pool.map(supplement, games, chunksize=8):
                for key, channels in matches:
                    if sum(bool(c) for c in channels) >= 2:
                        sid = wanted[key]
                        refs.setdefault((sid, key), (key, sid, channels))
        print("Checked", len(games), "local games for additional published references.")
    data = pack_index(refs.values())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(data)
    print(len(paths), "archives,", len(refs), "references,", len({s for s, _ in refs}), "submissions,", len(data), "bytes")


if __name__ == "__main__":
    main()

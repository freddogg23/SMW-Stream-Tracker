"""Build the offline game revision -> credited music submission table."""
import argparse
from collections import defaultdict
from pathlib import Path
import sys
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from smw_game_music import MAX_ROM, load_catalog
from smw_music_credits import _digest, archive_evidence, encode, encode_slots


def build(archives, library, catalog, *, slots=False):
    valid = {track["submission_id"] for track in catalog.values() if track}
    targets = {}
    for folder in archives:
        for path in folder.rglob("*.zip"):
            evidence = archive_evidence(path, include_slots=slots)
            if evidence:
                target, ids = evidence[:2]
                # An old release may regain a music reference later. Slot
                # evidence must agree with the live ranking before use.
                credits = evidence[2] if slots else ids & valid
                # Repeated copies can only narrow the source of evidence.
                targets[target] = targets.get(target, credits) & credits

    matched = defaultdict(set)
    for path in library.rglob("*"):
        if path.suffix.lower() not in (".smc", ".sfc"):
            continue
        try:
            stat = path.stat()
            if stat.st_size > MAX_ROM + 512 or getattr(stat, "st_file_attributes", 0) & 0x441000:
                continue
            rom = path.read_bytes()
            target = len(rom), zlib.crc32(rom)
            if targets.get(target):
                matched[target].add(_digest(rom))
        except (OSError, ValueError):
            continue

    entries = {}
    for target, digests in matched.items():
        if len(digests) != 1:
            continue  # A CRC collision cannot establish the target ROM.
        digest = next(iter(digests))
        entries[digest] = entries.get(digest, targets[target]) & targets[target]
    return {key: ids for key, ids in entries.items() if ids}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", action="append", type=Path, required=True,
                        help="Local patch ZIP cache, repeatable")
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--slot-output", type=Path, help="Optional revision-specific slot hints")
    args = parser.parse_args()
    if args.slot_output and args.output.resolve() == args.slot_output.resolve():
        parser.error("The slot and general credit indexes require separate paths.")
    catalog = load_catalog(args.catalog.read_bytes())
    entries = build(args.archives, args.library, catalog)
    if not entries:
        raise SystemExit("No confirmed credits. Existing table unchanged.")
    data = encode(entries)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(data)
    print(len(entries), "ROM revisions,", sum(map(len, entries.values())), "credits,",
          len(set().union(*entries.values())), "unique submission IDs,", len(data), "bytes")
    if args.slot_output:
        slots = build(args.archives, args.library, catalog, slots=True)
        if not slots:
            raise SystemExit("No confirmed slot credits. Existing slot table unchanged.")
        slot_data = encode_slots(slots)
        args.slot_output.parent.mkdir(parents=True, exist_ok=True)
        args.slot_output.write_bytes(slot_data)
        print(len(slots), "ROM revisions,", sum(map(len, slots.values())), "slot hints,",
              len(slot_data), "bytes")


if __name__ == "__main__":
    main()

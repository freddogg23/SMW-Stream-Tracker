"""Make a test-only variant table from an existing and a staged catalog.

No URLs, titles, or game data are bundled here. Every comparison key must
still resolve to its unique, unchanged primary reference on the live server.
"""
import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path

from smw_game_music import load_catalog
from smw_music_verified import decode


def preview(previous, staged):
    live, future = load_catalog(previous), load_catalog(staged)
    old = json.loads(gzip.decompress(previous))
    new = json.loads(gzip.decompress(staged))
    members = defaultdict(list)
    for keys, sid, _, _, name in old["tracks"]:
        members[sid, name].append(keys)
    refs, blocked = {}, set()
    for keys, sid, _, _, name in new["tracks"]:
        if old["sources"].get(sid) != new["sources"].get(sid):
            continue
        originals = [seq for seq in members[sid, name] if keys[:len(seq)] == seq]
        if len(originals) != 1:
            continue
        primary = originals[0]
        target = next((k for k in primary if live.get(k) and live[k]["submission_id"] == sid), None)
        for key in keys[len(primary):]:
            if key in live or not target or not future.get(key) or future[key]["submission_id"] != sid:
                blocked.add(key)
                continue
            if key in refs and refs[key][1] != sid:
                blocked.add(key)
            refs[key] = target, sid
    data = {"schema": 1, "matches": [[key, *refs[key]] for key in sorted(refs.keys() - blocked)]}
    if not decode(data):
        raise ValueError("No new stable cross-references in the test catalog")
    return gzip.compress(json.dumps(data, separators=(",", ":")).encode(), compresslevel=6, mtime=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--staged", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() in (args.current.resolve(), args.staged.resolve()):
        parser.error("Supply a separate output path")
    packed = preview(args.current.read_bytes(), args.staged.read_bytes())
    args.output.write_bytes(packed)
    print("Test reference asset", len(packed), "bytes")

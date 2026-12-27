"""Add reviewed title metadata to an existing sequence release without network access."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path

from smw_game_music import MAX_COMPRESSED, MAX_JSON, load_catalog
from smw_music_verified import decode


SOURCE = Path(__file__).with_name("verified_music.json")


def read_source(path=SOURCE):
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    decode(document)  # Strict on release. A malformed edit cannot replace the live asset.
    return document


def pack(raw, reviewed):
    """Rebuild the entire supplement, never append to an old set of decisions."""
    if len(raw) > MAX_COMPRESSED:
        raise ValueError("Sequence catalog exceeds the download limit.")
    decode(reviewed)
    catalog = load_catalog(raw)  # Checks the decompressed size and native sequence schema.
    entries = []
    for row in reviewed["matches"]:
        if row[0] in catalog:
            continue  # A direct result or an ambiguity supersedes this label.
        if len(row) == 3:
            target = catalog.get(row[1])
            if not target or target["submission_id"] != row[2]:
                continue  # The public port changed, disappeared or is ambiguous.
        entries.append(row)
    verified = {"schema": 1, "matches": entries}
    doc = json.loads(gzip.decompress(raw))
    if doc.get("verified") == verified and catalog.verified == decode(verified):
        return raw
    doc["verified"] = verified
    data = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    packed = gzip.compress(data, compresslevel=6, mtime=0)
    if len(data) > MAX_JSON or len(packed) > MAX_COMPRESSED:
        raise ValueError("Updated catalog exceeds the desktop reader's size limit.")
    print(f"Staged {len(entries)} reviewed fingerprints. Skipped {len(reviewed['matches']) - len(entries)} stale or conflicting rows.")
    return packed


def update_previous(raw, document, reviewed):
    """Allow a metadata-only edit while a newer extraction waits for archives."""
    sources = document.get("sources")
    if (not document.get("algorithm") or not sources or document.get("verified") == reviewed):
        return None
    # Require a complete prior release. Do not claim a new extraction version
    # or let a partial archive cache drop any previously published tracks.
    counts = Counter(track[1] for track in document["tracks"])
    if not counts.keys() <= sources.keys() or any(
            not isinstance(info, list) or len(info) != 2 or counts[sid] != info[1]
            for sid, info in sources.items()):
        return None
    packed = pack(raw, reviewed)
    return packed if packed != raw else None


def stage(source, previous, output):
    if output.resolve() in (previous.resolve(), source.resolve()):
        raise ValueError("Stage the result in a separate file.")
    with previous.open("rb") as stream:
        raw = stream.read(MAX_COMPRESSED + 1)
    packed = pack(raw, read_source(source))
    result = load_catalog(packed)
    output.parent.mkdir(exist_ok=True, parents=True)
    output.write_bytes(packed)
    print(f"{output}: {len(result.verified)} reviewed matches, {len(packed)} bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    stage(args.source, args.input, args.output)

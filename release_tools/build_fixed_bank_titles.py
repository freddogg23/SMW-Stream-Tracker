"""Validate and package the reviewed, metadata-only bank catalog."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys

SOURCE = Path(__file__).with_name("fixed_bank_titles.json")
sys.path.insert(0, str(SOURCE.resolve().parents[1]))
from smw_bank_titles import ASSET, decode


def package(source=SOURCE):
    doc = json.loads(source.read_text(encoding="utf-8"))
    raw = json.dumps(doc, separators=(",", ":"), sort_keys=True).encode("ascii")
    data = gzip.compress(raw, mtime=0)
    titles = decode(data)
    return data, titles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Output directory for the GitHub release asset")
    output = parser.parse_args().directory / ASSET
    data, titles = package()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data)
    print(f"{output}: {len(titles)} fingerprints, {len(set(titles.values()))} titles")
    print("SHA256", hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()

"""Online titles for verified entries of fixed music banks.

The public asset contains only non-reversible bank/entry IDs and titles.
Its lifetime is separate from both the SPC catalog and local ROM metadata.
"""
import gzip
import io
import json
import os
import re
import time
import zlib
from http.client import HTTPException
from urllib.request import Request, urlopen

from smw_music_banks import FixedBanks


ASSET = "SMWFixedBankTitles-v1.json.gz"
URL = "https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/music-index-latest/" + ASSET
STRATEGY = "Verified ROM music bank"
_LIMIT = 512 * 1024
_ID = re.compile(r"[0-9a-f]{64}")
_TITLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,'&!():+/?-]{2,139}")


def decode(payload):
    if len(payload) > _LIMIT:
        raise ValueError("Oversized bank catalog")
    with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
        data = stream.read(4 * _LIMIT + 1)
    if len(data) > 4 * _LIMIT:
        raise ValueError("Oversized bank catalog")
    doc = json.loads(data)
    if (type(doc) is not dict or set(doc) != {"schema", "key", "tracks"}
            or type(doc["schema"]) is not int or doc["schema"] != 1 or doc["key"] != "SMW-fixed-bank-v1"
            or not isinstance(doc.get("tracks"), list) or not doc["tracks"]):
        raise ValueError("Unknown bank catalog")
    result = {}
    for entry in doc["tracks"]:
        if not isinstance(entry, list) or len(entry) != 2:
            raise ValueError("Invalid bank entry")
        title, keys = entry
        if (not isinstance(title, str) or not _TITLE.fullmatch(title) or " - " not in title
                or "/" in title or "://" in title or re.search(r"\.[A-Za-z]{2}", title)
                or not isinstance(keys, list) or not keys):
            raise ValueError("Invalid bank title")
        for key in keys:
            if not isinstance(key, str) or not _ID.fullmatch(key) or key in result:
                raise ValueError("Invalid or duplicate bank fingerprint")
            result[key] = title
    return result


def fetch():
    with urlopen(Request(URL, headers={"User-Agent": "SMWStreamTracker"}), timeout=5) as response:
        return decode(response.read(_LIMIT + 1))


class BankTitles:
    def __init__(self):
        self.entries = {}
        self.retry_at = 0.0

    def due(self, layout):
        return (isinstance(getattr(layout, "songs", None), FixedBanks)
                and time.monotonic() >= self.retry_at
                and "SMW_STREAM_TRACKER_SEQUENCES_URL" not in os.environ)

    def refresh(self, layout):
        # Run only on GameMusic's single background scanner. Swap a complete
        # validated dictionary at once so a failed refresh cannot erase it.
        if not self.due(layout):
            return False
        try:
            entries = fetch()
        except (OSError, ValueError, EOFError, RecursionError, HTTPException, zlib.error):
            self.retry_at = time.monotonic() + 60
            return False
        self.entries = entries
        self.retry_at = time.monotonic() + 3600
        return True

    def resolve(self, keys):
        if keys and (title := self.entries.get(keys[0])):
            return {"strategy": STRATEGY, "title": title, "_bank_key": keys[0]}
        return None

    def verified(self, result):
        if not isinstance(result, dict):
            return False
        key = result.get("_bank_key")
        return isinstance(key, str) and result == self.resolve((key,))

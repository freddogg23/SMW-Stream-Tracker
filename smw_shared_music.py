"""Community answers for unknown game tracks. All network I/O is off Tk."""
from __future__ import annotations

import hashlib
import hmac
import queue
import re
import threading
import time

from smwc_music_index import _community_api_json
from smw_game_music import details_url

SHARE = "game_music_share_matches"
IGNORED = "game_music_ignored_tracks"


def valid_key(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{64}", value))


def sequence_key(keys):
    # Only exact bytes or the full pointer-normalized sequence. Never use
    # the looser score/volume keys, ROM digest, room or music slot here.
    if not keys:
        return ""
    key = keys[1] if len(keys) > 1 else keys[0]
    if not valid_key(key):
        return ""
    return hashlib.sha256(b"smw-game-song-v1\0" + bytes.fromhex(key)).hexdigest()


def client_tag(secret, sequence):
    # Scope the deduplication token to one song. It cannot serve as a
    # persistent identifier linking votes for different music.
    if not valid_key(secret) or not valid_key(sequence):
        return ""
    return hmac.digest(bytes.fromhex(secret), b"smw-game-vote-v1\0" + bytes.fromhex(sequence),
                       "sha256").hex()


def _track(raw):
    if (not isinstance(raw, dict) or not valid_key(raw.get("track_key"))
            or not details_url(raw.get("submission_id"))
            or not isinstance(raw.get("title"), str) or not raw["title"].strip()):
        return None
    return {"track_key": raw["track_key"], "submission_id": str(raw["submission_id"]),
            "title": " ".join(raw["title"].split())[:160],
            "artist": " ".join(str(raw.get("artist") or "").split())[:160]}


class SharedSongs:
    """At most one lookup and one ordered vote writer. Receipts stay in memory."""

    def __init__(self, endpoint, api=_community_api_json):
        self.endpoint = endpoint
        self.api = api
        self.cache = {}
        self.inbox = queue.SimpleQueue()
        self.pending = None
        self.visit = None
        self.backoff = 0
        self.writes = queue.SimpleQueue()
        self.writer_lock = threading.Lock()
        self.writer = None
        self.consent = threading.Event()
        self.status = ""
        self.latest = 0

    def _post(self, method, payload):
        response = self.api(self.endpoint, "v1/game-music/" + method, payload=payload,
                            response_limit=8192, timeout=3.0)
        if response.get("ok") is not True:
            raise ValueError("Game music request failed.")
        return response

    def _lookup(self, key):
        try:
            raw = self._post("lookup", {"sequence_key": key})["song"]
            self.inbox.put(("lookup", key, _track(raw), True))
        except Exception:
            self.inbox.put(("lookup", key, None, False))

    def poll(self):
        while not self.inbox.empty():
            method, identifier, track, ok = self.inbox.get()
            if method == "lookup":
                self.pending = None
                now = time.monotonic()
                if not ok:
                    self.backoff = now + 30
                self.cache[identifier] = (now + (900 if track else 90 if ok else 30), track)
                if len(self.cache) > 256:
                    self.cache.pop(next(iter(self.cache)))
            elif identifier == self.latest:
                if method == "forget":
                    self.status = ("Your contribution was withdrawn." if ok else
                                   "Forgotten on this PC. Cloud withdrawal failed.")
                else:
                    self.status = ("Match shared. Two installations must agree before others see it." if ok else
                                   "Saved on this PC. Cloud sharing failed.")

    def check(self, key, visit):
        """Return True only while a short lookup can still preempt recording."""
        if not key or not self.endpoint:
            return False
        now = time.monotonic()
        if self.pending:
            # A slow reply is still pending. The request has its own timeout
            # and always queues a result, including on connection failure.
            return True
        if self.visit == (key, visit) or now < self.backoff:
            return False
        self.visit = (key, visit)
        if self.cache.get(key, (0, None))[0] > now:
            return False
        self.pending = (key, now)
        threading.Thread(target=self._lookup, args=(key,), name="Check community song", daemon=True).start()
        return True

    def answer(self, key):
        expires, track = self.cache.get(key, (0, None))
        now = time.monotonic()
        if track and expires > now:
            # Keep a held level's song while it is in use. Recheck after
            # fifteen minutes away, never restart listening halfway through.
            if expires < now + 600:
                self.cache[key] = (now + 900, track)
            return track
        return None

    def set_consent(self, enabled):
        if enabled and not self.consent.is_set():
            self.consent = threading.Event()
            self.consent.set()
        elif not enabled:
            # A subsequent opt-in must not revive work from an earlier session.
            self.consent.clear()

    def write(self, method, sequence, track_key, secret, receipt=""):
        tag = client_tag(secret, sequence)
        if not tag or not valid_key(track_key) or not self.endpoint:
            return
        payload = {"sequence_key": sequence, "track_key": track_key, "client_tag": tag}
        consent = None
        if method == "contribute":
            if not self.consent.is_set() or not valid_key(receipt):
                return
            payload["receipt"] = receipt
            consent = self.consent
            self.status = "Sharing new match…"
        elif method == "forget":
            self.status = "Withdrawing your contribution…"
        else:
            raise ValueError(method)
        self.latest += 1
        with self.writer_lock:
            self.writes.put((self.latest, method, payload, consent))
            if self.writer is None:
                self.writer = threading.Thread(target=self._write, name="Share game music", daemon=True)
                self.writer.start()

    def _write(self):
        # A withdrawal must follow any already submitted vote for this track.
        while True:
            with self.writer_lock:
                if self.writes.empty():
                    self.writer = None
                    return
                number, method, payload, consent = self.writes.get()
            ok = False
            for delay in (0, 1, 3):
                if delay:
                    time.sleep(delay)
                if consent is not None and not consent.is_set():
                    break
                try:
                    self._post(method, payload)
                    ok = True
                    break
                except Exception:
                    pass
            self.inbox.put((method, number, None, ok))

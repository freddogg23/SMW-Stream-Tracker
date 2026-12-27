"""Fallback from an unknown, stable game music slot to the cloud audio matcher."""
from __future__ import annotations

import math
import queue
import re
import threading
import time
from typing import NamedTuple

from smw_game_music import AMK_OVERWORLD_CONTEXT, AMK_TITLE_CONTEXT, AUDIO_ONLY_SLOT, _context, details_url
from smw_legacy_music import LegacyMusic
from smw_shared_music import IGNORED, SHARE, sequence_key, valid_key


ENABLED = "game_music_auto_listen"
MEMORY = "game_music_audio_matches"
SOURCE = "streamerbot_song_reward_audio_source"
MAX_SAVED = 1024


class _Visit(NamedTuple):
    key: str
    level: int
    session: str
    source: str
    rom_context: tuple


class _Sample(NamedTuple):
    visit: _Visit
    room: int
    sequence: str
    area_generation: int
    death_generation: int


class _Retry(NamedTuple):
    visit: _Visit
    due: float
    delay: int
    reason: str


def strong_match(result):
    """Use stricter evidence for unattended learning than for a manual search."""
    try:
        confidence = float(result.get("confidence_value", result.get("confidence", 0)))
        distance = float(result.get("audio_distance", 1))
        frames = int(result.get("matching_frames", 0))
    except (TypeError, ValueError, OverflowError):
        return False
    return (85 <= confidence <= 100 and 0 <= distance <= 0.15 and frames >= 40
            and bool(details_url(result.get("submission_id")))
            and isinstance(result.get("title"), str) and bool(result["title"].strip()))


def _metadata(result):
    """Only keep title, artist and catalog ID. Rebuild links from the ID."""
    if not isinstance(result, dict) or not details_url(result.get("submission_id")):
        return None
    if not isinstance(result.get("title"), str):
        return None
    title = " ".join(result["title"].split())[:160]
    if not title:
        return None
    return {"submission_id": str(result["submission_id"]), "title": title,
            "artist": " ".join(str(result.get("artist") or "").split())[:160]}


class GameAudio:
    """Retry unknown game music without overlapping manual or reward lookups."""

    def __init__(self, app, game, save, shared=None):
        self.app, self.game, self.save = app, game, save
        self.shared = shared
        if shared is not None:
            shared.set_consent(self.sharing)
        ignored = app.config.get(IGNORED)
        self.ignored = {k: v for k, v in list(ignored.items())[-MAX_SAVED:]
                        if valid_key(k) and valid_key(v)} if isinstance(ignored, dict) else {}
        game.audio = self
        self.matches = {}
        stored = app.config.get(MEMORY)
        if isinstance(stored, dict):
            for key, value in list(stored.items())[-MAX_SAVED:]:
                if isinstance(key, str) and re.fullmatch("[a-f0-9]{64}:(?:map:|title:|room[01][a-f0-9]{2}:)?[a-f0-9]{2}", key):
                    track = _metadata(value)
                    if track:
                        if valid_key(value.get("sequence_key")) and valid_key(value.get("track_key")):
                            track.update(sequence_key=value["sequence_key"], track_key=value["track_key"])
                        self.matches[key] = track
        self.inbox = queue.SimpleQueue()
        self.scanning = False
        self.candidate = self.recording = None
        self.area_match = None
        self.blocked = {}
        self.retry = None
        self.retry_delay = 0
        self.automatic = False
        self.since = 0.0

    @property
    def enabled(self):
        return self.app.config.get(ENABLED, True) is True

    @property
    def online(self):
        return bool(self.game.catalog or self.app.music_index_details.get("cloud_only"))

    @property
    def audio_only(self):
        return self.game.uses_audio_only(getattr(self.app.worker, "current_amk_identity", None))

    def _can_auto_listen(self):
        # Only a confirmed unsupported engine or selector can skip the sequence index.
        # A timeout, pending scan or missing ROM is not a negative match.
        return (self.enabled and not self.game.pending
                and (self.audio_only or (bool(self.game.catalog)
                     and not (self.shared and self.shared.pending))))

    @property
    def sharing(self):
        return self.app.config.get(SHARE, True) is True

    def configure_sharing(self, enabled):
        self.save({**self.app.config, SHARE: enabled})
        self.app.config[SHARE] = enabled
        if self.shared:
            self.shared.set_consent(enabled)
            self.shared.status = ""

    def _sequence(self, identity):
        if self.shared and self.key(identity):
            return sequence_key(self.game.sequence(identity))
        return ""

    def wants_receipt(self):
        return bool(self.recording and self.recording.sequence and self.sharing
                    and self.capture_consent and self.capture_consent.is_set()
                    and valid_key(self.app.config.get("music_community_learning_client_secret")))

    def rejected(self, result):
        return bool(self.recording and self.recording.sequence and valid_key(result.get("track_key"))
                    and self.ignored.get(self.recording.sequence) == result["track_key"])

    def configure(self, enabled):
        self.save({**self.app.config, ENABLED: enabled})
        self.app.config[ENABLED] = enabled
        self.reset()
        if not enabled and self.automatic:
            self.app._cancel_music_identifier()

    def reset(self):
        self.candidate = None
        self.blocked.clear()
        self._clear_retry()

    def _block(self, visit, message):
        self.blocked[visit] = message
        if len(self.blocked) > 64:
            self.blocked.pop(next(iter(self.blocked)))

    def _clear_retry(self):
        if self.retry is not None:
            self.retry = None
            self.app._show_game_audio_retry("")

    def stop(self):
        """Stop this visit even between recordings or during source discovery."""
        visit = self.retry.visit if self.retry else self.recording.visit if self.recording else None
        if visit is None:
            return False
        self._block(visit, "Listening stopped for this song.")
        self.retry = None
        return True

    def retry_current(self, *, error=False):
        if (not self.automatic or self.app.music_identifier_cancel_event.is_set()
                or not self.still_current()):
            return False
        # A missing song should not continuously hit the catalog. Keep short
        # pauses for the first samples and slow down after repeated failures.
        delay = 15 if error else min(12, max(2, self.retry_delay * 2))
        reason = "Audio check failed" if error else "No clear match"
        self.retry = _Retry(self.recording.visit, time.monotonic() + delay, delay, reason)
        return True

    def key(self, identity):
        # The same slot can be used in many levels or on the map. Only an
        # actual sequence in this exact ROM revision is a durable identifier.
        if (not identity or not self.game.digest or not self.game.sequence(identity)
                or (not isinstance(self.game.slots, LegacyMusic) and identity[0] not in self.game.valid_slots)):
            return ""
        layout = self.game.slots
        prefix = ""
        if isinstance(layout, LegacyMusic) and self.game.map_bank(identity):
            bank = layout.map_songs
            if identity[1:] == AMK_TITLE_CONTEXT and layout.title_songs is not None:
                bank = layout.title_songs
            if bank is not None and bank is not layout.songs:
                prefix = "map:" if bank is layout.map_songs else "title:"
        elif isinstance(layout, LegacyMusic) and getattr(layout.songs, "room_overrides", None) is not None:
            prefix = f"room{identity[1]:03x}:"
        return f"{self.game.digest}:{prefix}{identity[0]:02x}"

    def recalled(self, identity):
        if not self.online:
            return None
        if self.game.uses_audio_only(identity):
            if not self.area_match or identity != self.app.worker.current_amk_identity:
                return None
            # Keep the last confirmed title visible across a retry, but
            # never accept an in-flight sample spanning a death.
            bound = self._binding(allow_respawn=True)
            visit, track = self.area_match
            if not bound or bound.visit != visit:
                return None
            return {**track, "author": track["artist"], "strategy": "Game audio",
                    "submission_url": details_url(track["submission_id"]), "_game_audio_key": visit.key}
        key = self.key(identity)
        track = self.matches.get(key)
        if track:
            return {**track, "author": track["artist"], "strategy": "Game audio",
                    "submission_url": details_url(track["submission_id"]), "_game_audio_key": key}
        sequence = self._sequence(identity)
        if sequence:
            answer = self.shared.answer(sequence)
            if answer and answer["track_key"] != self.ignored.get(sequence):
                return {**answer, "author": answer["artist"], "strategy": "Community game song",
                        "submission_url": details_url(answer["submission_id"]), "_community_sequence": sequence}
        return None

    def _binding(self, *, allow_respawn=False):
        w = self.app.worker
        if (self.app.shutdown_in_progress or not w or not w.amk_tracking_enabled
                or getattr(w, "_amk_unavailable", False)
                or (not allow_respawn and getattr(w, "amk_respawning", False))
                or _context(w) != self.game.context):
            return None
        identity = w.current_amk_identity
        if not identity:
            return None
        generation = getattr(w, "amk_area_generation", 0)
        if self.game.uses_audio_only(identity):
            if identity[0] != AUDIO_ONLY_SLOT or not self.game.digest:
                return None
            # Use only the current visit. Two doors can lead to the same
            # room number with different music. A respawn keeps the visit.
            key = f"{self.game.digest}:area:{identity[1]}:{generation}"
        else:
            key = self.key(identity)
            if not key:
                return None
        if identity[1:] == AMK_TITLE_CONTEXT:
            session = w.amk_title_session
        elif identity[1:] == AMK_OVERWORLD_CONTEXT:
            session = w.amk_map_session
        else:
            session = getattr(w, "streamerbot_level_session_id", "")
        visit = _Visit(key, identity[2], session, self.app.config.get(SOURCE, ""), self.game.context)
        return _Sample(visit, identity[1], self._sequence(identity),
                       generation, getattr(w, "amk_death_generation", 0))

    def begin(self, source, automatic=False):
        """Pin the sample at capture time. Never learn from unrelated manual audio."""
        self.automatic = automatic
        self.capture_consent = self.shared.consent if self.shared else None
        self.recording = None
        self.retry_delay = 0
        if automatic and not self._can_auto_listen():
            return
        if not self.enabled or not source.get("token") or source.get("is_browser"):
            return
        bound = self._binding()
        if bound and bound.visit.source == source["token"] and not self.game.current(self.app.worker):
            if automatic and bound.visit in self.blocked:
                return
            if self.retry and self.retry.visit == bound.visit:
                self.retry_delay = self.retry.delay
                self.retry = None
            self.recording = bound
            if not automatic:
                self._block(bound.visit, "Use Identify What's Playing to try another sample.")

    def still_current(self):
        return (self.recording is not None and self.recording == self._binding()
                and self.enabled
                and not self.game.current(self.app.worker))

    def finish(self):
        self.automatic = False
        self.recording = None

    def _commit(self, updated):
        self.save({**self.app.config, MEMORY: updated})
        self.app.config[MEMORY] = updated
        self.matches = updated

    def remember(self, result, receipt=""):
        if not self.still_current() or not strong_match(result):
            return False
        key = self.recording.visit.key
        sequence = self.recording.sequence
        track_key = result.get("track_key")
        metadata = _metadata(result)
        if self.rejected(result):
            self._block(self.recording.visit, "You rejected this match. Try a clearer sample.")
            return False
        if self.audio_only:
            # There is no reliable slot or sequence to save or contribute.
            self.area_match = (self.recording.visit, metadata)
            result["_game_audio_key"] = key
            return False
        share = self.wants_receipt() and valid_key(receipt) and valid_key(track_key)
        if share:
            metadata.update(sequence_key=sequence, track_key=track_key)
        updated = {**self.matches, key: metadata}
        while len(updated) > MAX_SAVED:
            updated.pop(next(iter(updated)))
        try:
            self._commit(updated)
        except OSError:
            self._block(self.recording.visit, "Matched the song, but couldn't save it. Check your tracker settings file.")
            return False
        result["_game_audio_key"] = key
        if share:
            self.shared.write("contribute", sequence, track_key,
                              self.app.config["music_community_learning_client_secret"], receipt)
        elif self.wants_receipt():
            self.shared.status = "Saved on this PC. The catalog could not verify this contribution."
        return True

    def forget(self, result):
        ignored = dict(self.ignored)
        community = result.get("_community_sequence")
        if self.shared and valid_key(community) and valid_key(result.get("track_key")):
            ignored[community] = result["track_key"]
            ignored = dict(list(ignored.items())[-MAX_SAVED:])
            self.save({**self.app.config, IGNORED: ignored})
            self.app.config[IGNORED] = self.ignored = ignored
            self.shared.status = "Community match ignored on this PC."
            self.reset()
            return
        key = result.get("_game_audio_key")
        if (self.area_match and self.area_match[0].key == key
                and self.area_match[1] == _metadata(result)):
            visit, _ = self.area_match
            self.area_match = None
            recent = getattr(self.app, "music_identifier_context_results", {})
            for context, song in list(recent.items()):
                if song.get("_game_audio_key") == key:
                    del recent[context]
            self._block(visit, "Match removed. Use Identify What's Playing to try again.")
            return
        if not key or key not in self.matches or _metadata(self.matches[key]) != _metadata(result):
            return
        updated = dict(self.matches)
        old = updated.pop(key)
        confirmed = {k: v for k, v in getattr(self.app, "music_identifier_confirmed_level_songs", {}).items()
                     if v.get("_game_audio_key") != key}
        changes = {MEMORY: updated, "music_identifier_confirmed_level_songs": confirmed}
        if self.shared and "sequence_key" in old:
            ignored[old["sequence_key"]] = old["track_key"]
            changes[IGNORED] = dict(list(ignored.items())[-MAX_SAVED:])
        self.save({**self.app.config, **changes})
        self.app.config.update(changes)
        self.matches = updated
        if IGNORED in changes:
            self.ignored = changes[IGNORED]
            self.shared.write("forget", old["sequence_key"], old["track_key"],
                              self.app.config.get("music_community_learning_client_secret"))
        # A rejected automatic match must not survive in the reward cache.
        for field in ("music_identifier_context_results", "music_identifier_confirmed_level_songs"):
            cache = getattr(self.app, field, {})
            for context, song in list(cache.items()):
                if song.get("_game_audio_key") == key:
                    del cache[context]
        self.reset()
        bound = self._binding()
        if bound and bound.visit.key == key:
            self._block(bound.visit, "Saved match removed. Use Identify What's Playing to try another sample.")

    def _scan(self, bound):
        try:
            source = self.app._resolve_streamerbot_song_audio_source()
        except Exception:
            source = None
        self.inbox.put((bound, source))

    def tick(self, state):
        """Run on Tk. Cloud checks and game audio I/O run off-thread."""
        app = self.app
        if self.shared:
            self.shared.poll()
            if not state:
                self.shared.visit = None
        ready = None
        if not self.inbox.empty():
            self.scanning = False
            ready = self.inbox.get()
        if getattr(app.worker, "amk_respawning", False):
            # Leave the existing retry deadline and community visit intact.
            # A clean sample must settle again before any recording can start.
            self.candidate = None
            return ""
        if not state or state.get("song") or not (self.audio_only or self.game.catalog):
            self.candidate = None
            self._clear_retry()
            return ""
        bound = self._binding()
        identity = getattr(app.worker, "current_amk_identity", None)
        if (not bound or not identity or state["rom"] != self.game.digest[:16]
                or state["slot"] != identity[0] or (self.audio_only and state["slot"] != AUDIO_ONLY_SLOT)):
            self._clear_retry()
            return ""
        visit = bound.visit
        if self.retry and (self.retry.visit != visit or not self.enabled):
            self._clear_retry()
        if self.game.pending and self.recording != bound:
            self.candidate = None
            return "Checking the game music index…"
        if self.shared and self.recording != bound:
            if bound.sequence and (self.recalled(app.worker.current_amk_identity)
                                   or self.shared.check(bound.sequence, visit)):
                return "Checking community songs…"
        if not self._can_auto_listen():
            self.candidate = None
            return ""
        if not visit.source:
            self.game.message = "Select your game source in Settings → Music and click Use for Game Audio."
            return "Choose game audio"
        if self.recording == bound:
            if app.music_identifier_cancel_event.is_set():
                return ""
            return "Listening to game audio…" if app.music_identifier_state == "listening" else "Identifying game music…"
        if visit in self.blocked:
            self.game.message = self.blocked[visit]
            return ""
        if self.candidate != bound:
            self.candidate = bound
            self.since = time.monotonic()
        if not app.music_index_details.get("cloud_only"):
            return "Waiting for the online audio catalog…"
        if (app.music_identifier_poll_after_id is not None
                or (app.music_identifier_thread and app.music_identifier_thread.is_alive())
                or app.music_identifier_streamerbot_request is not None
                or app.music_identifier_queued_streamerbot_request is not None):
            return ""
        if self.retry:
            seconds = math.ceil(self.retry.due - time.monotonic())
            if seconds > 0:
                message = f"{self.retry.reason}. Listening again in {seconds}s…"
                app._show_game_audio_retry(message)
                return message
        if time.monotonic() - self.since < 1.0:
            return "Waiting for the game music…"
        if ready and ready[0] == bound:
            source = ready[1]
            if not source or source.get("token") != visit.source or source.get("is_browser"):
                if not source and self.retry:
                    self.retry = _Retry(visit, time.monotonic() + 15, 15, "Game audio unavailable")
                else:
                    self._clear_retry()
                    self._block(visit, "Game audio unavailable. Check the saved source in Settings → Music.")
                return "Game audio unavailable"
            if not self.game.current(app.worker) and app._start_music_identifier(source=source, automatic=True):
                return "Listening to game audio…"
            return ""
        if not self.scanning:
            self.scanning = True
            threading.Thread(target=self._scan, args=(bound,), name="Find game audio", daemon=True).start()
        if self.retry:
            app._show_game_audio_retry("Checking game audio…")
        return "Checking game audio…"

"""Session queue for the existing SMW Central player. All calls run on the Tk thread."""
from __future__ import annotations

import random

from smw_game_music import details_url
from smw_music_playlists import PlaylistStore, unique_tracks


class MusicQueue:
    def __init__(self, app, data_dir):
        self.app = app
        self.store = PlaylistStore(data_dir)
        self.tracks = []
        self.position = None
        self.failed = False
        self._owner = None
        self._target = ""
        self._played = False
        self._starting = False
        self.shuffle = False
        self.repeat_all = False
        self._visited = set()
        self.next_index = None
        self._planned_id = None

    @property
    def current(self):
        return self.position if self._owner is not None else None

    @property
    def active(self):
        return self._owner is not None

    @property
    def has_next(self):
        return self.active and self.next_index is not None

    def toggle_shuffle(self):
        self.shuffle = not self.shuffle
        self._planned_id = None
        self._changed()

    def toggle_repeat_all(self):
        self.repeat_all = not self.repeat_all
        self._changed()

    def _choose_next(self):
        """Plan once so the Up next row, Next and natural completion agree."""
        if not self.active or not self.tracks:
            return None
        choices = [i for i, track in enumerate(self.tracks)
                   if track["submission_id"] not in self._visited]
        if not choices and self.repeat_all:
            choices = list(range(len(self.tracks)))
            if self.shuffle and len(choices) > 1 and self.current is not None:
                choices.remove(self.current)
        if not choices:
            return None
        if self.shuffle:
            # Edits and Repeat all should not reroll a still-valid Up next row.
            for i in choices:
                if self.tracks[i]["submission_id"] == self._planned_id:
                    return i
            return random.choice(choices)
        return choices[0]

    def _changed(self):
        self.next_index = self._choose_next()
        self._planned_id = (self.tracks[self.next_index]["submission_id"]
                            if self.next_index is not None else None)
        dialog = getattr(self.app, "_music_search", None)
        if dialog is not None:
            dialog.queue_changed()
        board = getattr(self.app, "_star_road", None)
        if board is not None:
            board.player_updated()

    def _attach(self, process, url, played=False):
        self._owner = process
        self._target = url
        self._played = played
        self.failed = False

    def _detach(self):
        self._owner = None
        self._target = ""
        self._played = False

    def stopped(self, *, failed=False):
        """Stopping playback keeps the list available to save, edit or play again."""
        if self.active:
            self._detach()
            self.failed = failed
            self._changed()

    def append(self, tracks):
        existing = {track["submission_id"] for track in self.tracks}
        items = [t for t in unique_tracks(tracks) if t["submission_id"] not in existing]
        if not items:
            return 0
        app = self.app
        # A first Add while listening to an individual song follows it. Never
        # take over radio, a floating player or a track that already ended.
        if not self.tracks and getattr(app, "smwcentral_spc_inline", False):
            state = app.smwcentral_spc_native_state
            owner = app.smwcentral_webview_process
            if (app.smwcentral_spc_overlay_mode == "spc_player" and owner is not None
                    and not state.get("ended") and not state.get("looping")):
                self._attach(owner, app.smwcentral_spc_overlay_target_url, played=bool(state.get("playing")))
        self.tracks.extend(items)
        # Adding the song already playing should include it in the saved list
        # without replaying it as soon as that standalone preview finishes.
        if self.active and self.current is None:
            for index, track in enumerate(self.tracks):
                if details_url(track["submission_id"]) == self._target:
                    self.position = index
                    self._visited.add(track["submission_id"])
                    break
        self._changed()
        return len(items)

    def replace(self, tracks):
        items = unique_tracks(tracks)
        self._detach()
        self.tracks = items
        self._visited.clear()
        self.position = None
        self.failed = False
        self._changed()

    def clear(self):
        self.replace([])

    def move(self, index, destination):
        if not (0 <= index < len(self.tracks) and 0 <= destination < len(self.tracks)):
            return
        playing = self.tracks[self.position] if self.position is not None else None
        self.tracks.insert(destination, self.tracks.pop(index))
        if playing is not None:
            self.position = next(i for i, item in enumerate(self.tracks) if item is playing)
        self._changed()

    def remove(self, index):
        if not 0 <= index < len(self.tracks):
            return
        following = self.next_index
        removed = self.tracks.pop(index)
        self._visited.discard(removed["submission_id"])
        if self.position == index:
            active = self.active
            self.position = None
            self.failed = False
            self._detach()
            if active:
                if following is not None and following != index:
                    self._start(following - int(following > index), advancing=True)
                    return
                self.app._stop_smwcentral_webview_process()
        elif self.position is not None and index < self.position:
            self.position -= 1
        if not self.tracks:
            self._detach()
        self._changed()

    def play(self, index=None):
        if index is None:
            index = random.randrange(len(self.tracks)) if self.shuffle and self.tracks else 0
        return self._start(index, advancing=False)

    def _start(self, index, *, advancing):
        app = self.app
        if (self._starting or getattr(app, "shutdown_in_progress", False)
                or not 0 <= index < len(self.tracks)):
            return False
        sid = self.tracks[index]["submission_id"]
        url = details_url(sid)
        if not url:
            return False
        self._starting = True
        self._detach()
        if not advancing:
            self._planned_id = None
            self._visited = set() if self.shuffle else {t["submission_id"] for t in self.tracks[:index]}
        elif sid in self._visited:
            # Commit a new pass only once playback actually wraps.
            self._visited.clear()
        self._visited.add(sid)
        self.position = index
        self.failed = False
        try:
            app._open_smwcentral_music_player(url, inline=True, queued=True)
            process = app.smwcentral_webview_process
            if (process is not None and app.smwcentral_spc_overlay_mode == "spc_player"
                    and app.smwcentral_spc_overlay_target_url == url):
                self._attach(process, url)
            else:
                self.failed = True
        finally:
            self._starting = False
            self._changed()
        return self.active

    def next(self):
        if not self.has_next:
            return False
        return self._start(self.next_index, advancing=True)

    def observe(self, process, state):
        """True when this poll handed control to a new player's own watcher."""
        if not self.active or self._owner is not process:
            return False
        app = self.app
        if (app.smwcentral_spc_overlay_mode != "spc_player"
                or app.smwcentral_spc_overlay_target_url != self._target
                or getattr(app, "shutdown_in_progress", False)):
            self.stopped()
            return False
        if not state.get("ready") or state.get("verification_required"):
            return False
        if state.get("playing"):
            self._played = True
            return False
        if not self._played or state.get("looping") or not state.get("ended"):
            return False
        if self.has_next:
            self.next()
            # The old helper was stopped even if the replacement failed.
            return True
        self.stopped()
        return False

"""Dashboard picture disc and waveform. Only the Tk thread touches the canvas."""
from __future__ import annotations

import threading
import time
from collections import deque

from smw_music_artwork import COVER_RETRY_SECONDS, load_cover, original_game
from smw_music_meter import MusicMeter
from smw_star_road_art import PictureDisc


MAX_BARS = 155
RECORD_RPM = 25


class CoverRequests:
    """At most one lookup in progress. Drop obsolete tracks even during radio skips."""

    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.Lock()
        self.wanted = ""
        self.result = None
        self.busy = False

    def select(self, game):
        with self.lock:
            self.wanted, self.result = game, None
            if game and not self.busy:
                self.busy = True
                threading.Thread(target=self._load, name="MusicCover", daemon=True).start()

    def _load(self):
        while True:
            with self.lock:
                game = self.wanted
                if not game:
                    self.busy = False
                    return
            try:
                image = load_cover(self.folder, game)
            except Exception:
                image = None  # The supplied sleeve also works without the cache.
            with self.lock:
                if self.wanted == game:
                    self.result = (game, image)
                    self.busy = False
                    return

    def poll(self):
        with self.lock:
            result, self.result = self.result, None
            return result


class Envelope:
    """Fast attack with a moving loudness reference so quieter beats still show."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.reference = .04
        self.history = deque([0.] * MAX_BARS, maxlen=MAX_BARS)
        self.quiet = MAX_BARS

    def sample(self, peak):
        peak = peak if peak > .001 else 0.
        if not peak and self.quiet >= self.history.maxlen:
            return False
        self.quiet = 0 if peak else self.quiet+1
        if self.quiet == self.history.maxlen:
            # Clear the short release tail as the last peak leaves the edge.
            self.reset()
            return True
        attack = max(0., peak - self.reference)
        self.reference = max(.008, .91*self.reference + .09*peak)
        amplitude = min(1., (.56*peak + .76*attack) / self.reference)
        self.history.appendleft(max(amplitude, .62*self.history[0]) if self.quiet < 10 else 0.)
        return True


def playing_game(app, song, url, inline):
    if not inline:
        return original_game(song)
    state = app.smwcentral_spc_native_state
    if not state.get("ready") or state.get("verification_required"):
        return ""
    game = original_game({"title": state.get("title") or ""})
    if not game and url and app.smwcentral_spc_overlay_mode != "radio" and (
            url == app.smwcentral_spc_overlay_target_url):
        game = original_game(song)
    return game


class MusicVisuals:
    def __init__(self, board, folder, meter=None):
        self.board = board
        self.requests = CoverRequests(folder) if folder else None
        self.meter = meter or MusicMeter()
        self.envelope = Envelope()
        self.game = ""
        self.cover = self.job = self.track = None
        self.cover_revision = self.phase = 0
        self.cover_retry = None
        self.pending = self.playing = self.monitoring = False
        self.last_tick = self.last_sound = 0.
        self.clear_drawing()

    def clear_drawing(self):
        self.record = None
        self.bars = []

    def wave(self, left, right, y, height):
        board = self.board
        p = board.px
        count = min(MAX_BARS, max(19, round((right-left)/p(6))))
        self.wave_height = max(1, height)
        self.wave_y = y
        tints = (("#5541b5", "#873baf", "#136987") if getattr(board, "light", False)
                 else ("#acaafa", "#d2aeff", "#93d9fa"))
        for i in range(count):
            x = left+(i+.5)*(right-left)/count
            color = tints[3*i//count]
            line = board.create_line(x, y-1, x, y+1, fill=color, width=p(3),
                                     capstyle="round", tags=board.group)
            self.bars.append((line, x))
        self._paint_wave()

    def _paint_wave(self):
        history = self.envelope.history
        # The newest sample is first. Every tick moves it one bar to the right.
        for (line, x), level in zip(self.bars, history):
            amplitude = 1 + (self.wave_height-1) * level
            self.board.coords(line, x, self.wave_y-amplitude, x, self.wave_y+amplitude)

    def _retry_if_due(self, now):
        if self.cover_retry is not None and now >= self.cover_retry:
            self.cover_retry = None
            self.pending = True
            self.requests.select(self.game)

    def select(self, app, song, url, inline, sleeve, editing):
        game = playing_game(app, song, url, inline) if sleeve and self.requests else ""
        if game != self.game:
            self.game, self.cover = game, None
            self.cover_retry = None
            self.cover_revision += 1
            self.pending = bool(game)
            self.requests.select(game)
        self._retry_if_due(time.monotonic())

        state = app.smwcentral_spc_native_state
        pid, source = 0, ""
        running = bool(inline and state.get("ready") and state.get("playing")
                       and not state.get("verification_required"))
        if not editing:
            if running:
                pid = getattr(getattr(app, "smwcentral_webview_process", None), "pid", 0) or 0
            elif not inline and app.live_music.state:
                source = app.config.get("streamerbot_song_reward_audio_source") or ""
        track = (inline, state.get("title") if inline else song.get("title"),
                 app.smwcentral_spc_overlay_target_url if inline else url, source, pid)
        if track != self.track:
            self.envelope.reset()
            self.last_sound = 0.
            if self.track is None or track[:3] != self.track[:3]:
                self.phase = 0
            self.track = track
            self._paint_wave()
        self.meter.select(player_pid=pid, source=source)
        if not (self.playing or self.monitoring) and (running or source) and not editing:
            self.last_tick = time.monotonic()
        self.playing = running and not editing
        self.monitoring = bool(pid or source)
        self._schedule()

    def _schedule(self):
        if self.job is None and (self.pending or self.playing or self.monitoring):
            interval = 33 if self.playing or self.monitoring else 100
            self.job = self.board.after(interval, self._tick)

    def _tick(self):
        self.job = None
        if not self.board.winfo_ismapped():
            self.hide()
            return
        if self.pending:
            result = self.requests.poll()
            if result and result[0] == self.game:
                self.pending = False
                self.cover = result[1]
                if self.cover is None:
                    # The worker checks the disk cache first. Confirmed misses
                    # stay local for a day, but temporary failures can recover.
                    self.cover_retry = time.monotonic() + COVER_RETRY_SECONDS
                if self.cover is not None and self.record:
                    # Don't rebuild the controls during an active seek or
                    # volume drag when an asynchronous image arrives.
                    current, photo = self.record
                    updated = PictureDisc(self.board.base, current.size, self.cover)
                    self.record = updated, photo
                    photo.paste(updated.frame(self.phase))
        now = time.monotonic()
        self._retry_if_due(now)
        if self.monitoring:
            peak = self.meter.read()
            if peak > .001:
                self.last_sound = now
            if self.envelope.sample(peak):
                self._paint_wave()
        if self.record and (self.playing or now-self.last_sound < .25):
            # Keep the fractional angle so irregular Tk frame intervals
            # don't make the label stutter. Ignore long gaps when suspended.
            elapsed = min(.1, max(0., now-self.last_tick))
            self.phase = (self.phase + elapsed * RECORD_RPM * 360 / 60) % 360
            disc, photo = self.record
            photo.paste(disc.frame(self.phase))
        self.last_tick = now
        self._schedule()

    def hide(self):
        if self.job is not None:
            self.board.after_cancel(self.job)
            self.job = None
        self.meter.select()
        self.playing = self.monitoring = False
        if self.pending:
            self.requests.select("")
            self.game, self.pending = "", False

    def close(self):
        self.hide()
        self.meter.close()
        self.clear_drawing()

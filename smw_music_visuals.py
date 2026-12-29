"""Dashboard picture disc and waveform. Only the Tk thread touches the canvas."""
from __future__ import annotations

import math
import threading
import time
from collections import deque

from PIL import Image, ImageDraw

try:
    import numpy as np
except ImportError:  # Minimal source checkouts can still use the Pillow renderer.
    np = None

from smw_music_artwork import COVER_RETRY_SECONDS, load_cover, original_game
from smw_music_meter import MusicMeter
from smw_motion import FRAME_SECONDS, frame_delay
from smw_star_road_art import PictureDisc


MAX_HISTORY_SECONDS = 18
PIXELS_PER_SECOND = 156
RECORD_RPM = 25
LEVEL_SECONDS = 1 / 30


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
    """Keep a timed level history so a late UI frame doesn't slow the wave."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.reference = .025
        self.fast = self.clock = 0.
        self.accent = self.pulse = 0.
        self.last_peak = None
        self.last_reading = None
        self.history = deque([0.], maxlen=math.ceil((MAX_HISTORY_SECONDS+.4)/(FRAME_SECONDS/2)))
        self.times = deque([0.], maxlen=self.history.maxlen)

    def sample(self, peak, elapsed=LEVEL_SECONDS):
        if elapsed > .25:
            # Don't stretch an old beat across a suspended or hidden window.
            self.reset()
            if not peak:
                return True
            elapsed = FRAME_SECONDS
        if elapsed <= 0:
            return False
        dt = elapsed
        self.clock += dt
        peak = min(1., peak) if math.isfinite(peak) and peak > .001 else 0.
        if peak:
            self.last_peak = self.clock
        elif self.last_peak is None:
            # Bound interpolation to the most recent silent frame. Otherwise
            # the first beat after a long wait lights up the whole history.
            self.times[0] = self.clock
            return False
        elif self.clock-self.last_peak > MAX_HISTORY_SECONDS+.4:
            self.reset()
            return True

        # Separate quick attacks from the sustained level. Leave headroom for
        # accents even in loud passages, and adapt to quieter recordings.
        rise = max(0., peak-self.fast)
        self.fast += (peak-self.fast) * (1-math.exp(-dt/.055))
        self.reference = max(.004, self.reference + (peak-self.reference) * (1-math.exp(-dt/.38)))
        # Preserve the fine peaks inside a sustained note. The slower
        # accent gives the whole strip a small lift on stronger attacks.
        attack = max(0., rise/self.reference - .035)
        self.accent = max(min(1., 2.5*attack), self.accent*math.exp(-dt/.085))
        self.pulse += (self.accent-self.pulse) * (1-math.exp(-dt/.042))
        # Some Windows endpoints hold the same peak for several polls.
        # Keep a single point for that reading and interpolate to the next
        # one instead of drawing a flat ledge followed by an abrupt drop.
        if peak and peak == self.last_reading and self.clock-self.times[0] < .075:
            return True
        self.last_reading = peak
        dt = self.clock-self.times[0]
        target = .28*peak/self.reference + 1.1*attack
        if target > .55:
            # Compress the tallest peaks gradually so loud passages keep
            # their outline instead of clipping against the strip edge.
            target = 1. - .45*math.exp(-1.9*(target-.55))
        previous = self.history[0]
        response = .004 if target > previous else (.0075 if peak else .038)
        level = target + (previous-target)*math.exp(-dt/response)
        self.history.appendleft(level if level > .003 else 0.)
        self.times.appendleft(self.clock)
        return True


class Waveform:
    """Mirror timestamped peaks into a continuous filled waveform."""

    def __init__(self, width, height, px, light):
        self.size = width, height
        # Sample density is a property of the display pixels. Scaling the
        # time axis with the UI enlarged each reading on high-DPI screens.
        self.duration = min(MAX_HISTORY_SECONDS, max(1.1, width/PIXELS_PER_SECOND))
        # Draw only the upper half. Mirror the same coverage on odd and
        # even strip heights so the outline stays centered.
        self.half = (height+1)//2
        self.scale = 2
        self.span = width*self.scale
        self.depth = self.half*self.scale
        strip = Image.new("RGB", (3, 1))
        strip.putdata([(85, 65, 181), (135, 59, 175), (19, 105, 135)] if light else
                      [(178, 170, 255), (232, 175, 255), (112, 238, 222)])
        self.ink = strip.resize(self.size, Image.Resampling.BILINEAR)
        self.backdrop = None
        if np is not None:
            # Sample edges as well as centers so subpixel movement doesn't
            # make a narrow peak disappear between columns.
            self.offsets = np.arange(2*width+1) * (self.duration/(2*width))
            self.rows = np.arange(self.half, dtype=np.float32)[:, None]+.5
            self.coverage = np.empty((self.half, width), dtype=np.float32)

    def _outline(self, envelope, age):
        # Place each *measured* peak at its actual time. Moving the entire
        # outline by the elapsed time preserves brief attacks between frames.
        floor = self.depth-1
        speed = self.span/self.duration
        now = envelope.clock + age
        lift = .25*envelope.pulse
        points = []
        for stamp, level in zip(envelope.times, envelope.history):
            x = round((now-stamp)*speed)
            amplitude = level**.45
            amplitude += lift*amplitude*(1-amplitude)
            y = round(floor*(1-amplitude))
            if not points and x > 0:
                points.append((0, y))
            points.append((x, y))
            if x >= self.span:
                break
        return points

    def _mask(self, envelope, age):
        # Draw the filled region directly by column. At 4K this avoids
        # redrawing and resampling a double-resolution polygon every tick.
        times = np.fromiter(reversed(envelope.times), float)
        amplitudes = np.fromiter(reversed(envelope.history), float)**.45
        amplitudes += .25*envelope.pulse*amplitudes*(1-amplitudes)
        samples = np.interp(envelope.clock+age-self.offsets, times, amplitudes, left=0.)
        top = (1-samples)*(self.half-.55)
        left, middle, right = top[:-1:2], top[1::2], top[2::2]
        low = np.minimum(middle, np.minimum(left, right))
        high = np.maximum(middle, np.maximum(left, right))
        center = .5*middle + .25*(low+high)
        # Antialias the slope over its actual vertical span in this pixel.
        coverage = self.coverage
        np.subtract(self.rows, center.astype(np.float32), out=coverage)
        coverage *= (255/(1+high-low)).astype(np.float32)
        coverage += 127.5
        np.clip(coverage, 0, 255, out=coverage)
        upper = coverage.astype(np.uint8)
        return Image.fromarray(np.concatenate((upper, upper[:self.size[1]//2][::-1])))

    def _pillow_mask(self, envelope, age):
        width, height = self.size
        half = Image.new("L", (self.span, self.depth))
        draw = ImageDraw.Draw(half)
        floor = self.depth-1
        draw.line((0, floor, self.span, floor), fill=255)
        if envelope.last_peak is not None:
            points = self._outline(envelope, age)
            draw.polygon([(0, floor), *points, (points[-1][0], floor)], fill=255)
        half = half.resize((width, self.half), Image.Resampling.BILINEAR)
        alpha = Image.new("L", self.size)
        alpha.paste(half, (0, 0))
        alpha.paste(half.transpose(Image.Transpose.FLIP_TOP_BOTTOM), (0, height-self.half))
        return alpha

    def frame(self, envelope, age=0.):
        alpha = self._mask(envelope, age) if np is not None else self._pillow_mask(envelope, age)
        if self.backdrop is not None:
            # Compositing against the original card here avoids Tk having
            # to reprocess the changing transparent region at 120 Hz.
            return Image.composite(self.ink, self.backdrop, alpha)
        frame = self.ink.copy()
        frame.putalpha(alpha)
        return frame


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
        self.last_sample = None
        self.next_frame = None
        self.surface = None
        self.clear_drawing()

    def clear_drawing(self):
        self.record = None
        self.wave_strip = None

    def wave(self, left, right, y, height):
        board = self.board
        top = math.ceil(y-height)
        strip = Waveform(max(1, round(right-left)), max(1, math.floor(y+height)-top),
                         board.px, getattr(board, "light", False))
        if self.surface is not None:
            x, y, surface = self.surface
            u, v = round(left-x), top-y
            w, h = strip.size
            strip.backdrop = surface.crop((u, v, u+w, v+h)).convert("RGB")
        self.wave_strip = strip, board._image(left, top, strip.frame(self.envelope), animation="wave")

    def _paint_wave(self, age=0.):
        if self.wave_strip:
            strip, photo = self.wave_strip
            photo.paste(strip.frame(self.envelope, age))

    def _update_wave(self, now):
        samples = self.meter.read_samples(now)
        if not samples and self.last_sample is None:
            return
        if not samples and now-self.last_sample > .035:
            # A stalled or disconnected source must not sustain the last peak.
            samples = [(now, 0.)]
        redraw = self.envelope.last_peak is not None
        for stamp, peak in samples:
            dt = stamp-self.last_sample if self.last_sample is not None else FRAME_SECONDS
            if dt <= 0:
                continue
            self.last_sample = stamp
            if peak > .001:
                self.last_sound = stamp
            redraw |= self.envelope.sample(peak, dt)
        if redraw:
            self._paint_wave(now-self.last_sample)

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
            if self.monitoring:
                # A radio skip can keep the same player process and meter.
                # Do not start the new track with its predecessor's peaks.
                self.meter.read_samples(time.monotonic())
            self.last_sample = None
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
            # Run the record and waveform on one clock, even when the
            # player is running before its audio meter becomes available.
            if self.playing or self.monitoring:
                self.next_frame, interval = frame_delay(self.next_frame, time.monotonic())
            else:
                self.next_frame = None
                interval = 100
            self.job = self.board.after(interval, self._tick)

    def _tick(self):
        self.job = None
        if not self.board.winfo_ismapped():
            self.hide()
            return
        cover_changed = False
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
                    cover_changed = True
        now = time.monotonic()
        self._retry_if_due(now)
        if self.monitoring:
            self._update_wave(now)
        spinning = self.playing or now-self.last_sound < .25
        if self.record and spinning:
            # Keep the fractional angle so irregular Tk frame intervals
            # don't make the label stutter. Ignore long gaps when suspended.
            elapsed = min(.1, max(0., now-self.last_tick))
            self.phase = (self.phase + elapsed * RECORD_RPM * 360 / 60) % 360
        if self.record and (spinning or cover_changed):
            disc, photo = self.record
            photo.paste(disc.frame(self.phase, label_only=True))
        self.last_tick = now
        self._schedule()

    def hide(self):
        self.next_frame = None
        self.last_sample = None
        if self.job is not None:
            self.board.after_cancel(self.job)
            self.job = None
        self.meter.select()
        if self.monitoring:
            self.envelope.reset()
            self._paint_wave()
        self.playing = self.monitoring = False
        self.last_sound = 0.
        if self.pending:
            self.requests.select("")
            self.game, self.pending = "", False

    def close(self):
        self.surface = None
        self.clear_drawing()
        self.hide()
        self.meter.close()

"""A local UTF-8 now-playing text source for OBS."""
from __future__ import annotations

from pathlib import Path
from string import Formatter
import tempfile
import threading
import time


FILENAME = "now_playing.txt"
DEFAULT_FORMAT = "{title}{credit}"


def track(player, game):
    """Only a currently playing SPC or radio track takes priority over the game."""
    updated = player.get("updated_at")
    fresh = updated is None or (isinstance(updated, (float, int)) and abs(time.time() - updated) < 5)
    if (fresh and player.get("ready") and player.get("playing")
            and not player.get("verification_required") and str(player.get("title") or "").strip()):
        title = player["title"]
        artist = player.get("subtitle")
    else:
        title = game.get("title")
        artist = game.get("artist") or game.get("author")
    return tuple(" ".join(str(value or "").split()) for value in (title, artist))


def valid_format(template):
    if not isinstance(template, str):
        return False
    try:
        fields = [(key, spec, conv) for _, key, spec, conv in Formatter().parse(template)
                  if key is not None]
    except ValueError:
        return False
    return (("title", "", None) in fields and
            all(key in ("title", "artist", "credit") and not spec and not conv
                for key, spec, conv in fields))


def render(template, title, artist):
    if not title:
        return ""
    if not valid_format(template):
        template = DEFAULT_FORMAT
    return template.replace("\\n", "\n").format(
        title=title, artist=artist, credit=f" — {artist}" if artist else "")


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Swap complete files so OBS never reads a partially written title.
    temp = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".smw-music-",
                                       mode="w", encoding="utf-8", delete=False)
    temporary = Path(temp.name)
    try:
        with temp:
            temp.write(text)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class NowPlayingOutput:
    """Keep only the latest requested text. Folder access never blocks Tk."""

    def __init__(self):
        self._condition = threading.Condition()
        self._desired = None
        self._closing = False
        self.error = ""
        self._worker = threading.Thread(target=self._run, name="OBSNowPlaying", daemon=True)
        self._worker.start()

    def update(self, path, text):
        with self._condition:
            if self._closing or self._desired == (path, text):
                return
            self._desired = (path, text)
            self._condition.notify()

    def close(self):
        with self._condition:
            self._closing = True
            if self._desired:
                self._desired = (self._desired[0], "")
            self._condition.notify()
        self._worker.join(timeout=.5)

    def _run(self):
        written = None
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._closing or self.error or self._desired != written)
                desired = self._desired
                if desired == written and not self.error:
                    return
            path, text = desired
            try:
                if written and written[0] != path and written[1]:
                    # Clear a previous output only if it still contains our text.
                    old, previous = written
                    try:
                        if old.read_text(encoding="utf-8") == previous:
                            _write(old, "")
                    except (OSError, UnicodeError):
                        pass
                    written = None
                _write(path, text)
            except (OSError, ValueError) as error:
                # Retry even if the track reverts while the file is locked.
                self.error = str(error)
                with self._condition:
                    if self._closing and self._desired == desired:
                        return
                    self._condition.wait_for(
                        lambda: self._closing or self._desired != desired, timeout=1)
            else:
                written = desired
                self.error = ""

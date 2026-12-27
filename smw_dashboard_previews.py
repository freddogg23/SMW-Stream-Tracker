"""Local gallery thumbnails shared by the classic and Star Road queues."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

from PIL import Image, ImageOps, ImageTk

import smwc_public


def _identity(game):
    key = str(game.get("catalog_key") or "").strip()
    number = str(game.get("smwc_id") or "").strip()
    return "SMWC:" + number if number else key


def _urls(game):
    images = game.get("screenshots")
    if not isinstance(images, (list, tuple)):
        return ()
    return tuple(url for url in images if isinstance(url, str) and url)


def _sources(games, catalog):
    """Mode snapshots omit the screenshot list. Match by ID, never by title."""
    sources = [_urls(game) for game in games]
    needed = {_identity(game) for game, source in zip(games, sources) if not source} - {""}
    if needed:
        found = {}
        for entry in catalog:
            key = _identity(entry)
            if key in needed and (images := _urls(entry)):
                found[key] = images
                needed.remove(key)
                if not needed:
                    break
        sources = [source or found.get(_identity(game), ()) for game, source in zip(games, sources)]
    return sources


def _load_thumbnail(folder, urls, gallery=None):
    """Run all disk access and decoding off the Tk thread."""
    for url in urls:
        try:
            data = (gallery or {}).get(url) or smwc_public.cached_preview(url, folder)
            if not data:
                continue
            with Image.open(BytesIO(data)) as source:
                if source.width * source.height > 16_000_000:
                    continue
                source.thumbnail((192, 168), Image.Resampling.LANCZOS)
                return source.convert("RGB")
        except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError):
            continue
    return None


class DashboardPreviews:
    """Redraw only matching rows as cached screenshots become available."""

    def __init__(self, app, folder):
        self.app, self.folder = app, folder
        self.rows = {}
        self.sources = {}
        self.images = {}
        self.pending = {}
        self.loaded = {}
        self.update_job = self.poll_job = None
        self.signature = None
        self.version = 0

    def attach(self, label, variable, collection, index):
        self.rows[collection, index] = label
        token = variable.trace_add("write", lambda *_: self.refresh())
        label.bind("<Destroy>", lambda _: variable.trace_remove("write", token), add="+")
        self.refresh()

    def refresh(self, loaded=()):
        # Use the gallery's response bytes directly for matching rows.
        # No separate download, and no second persistent image cache.
        self.loaded.update(loaded)
        if self.update_job is None:
            self.update_job = self.app.root.after_idle(self._update)

    def _update(self):
        self.update_job = None
        app = self.app
        if getattr(app, "_dashboard_previews", None) is not self or getattr(app, "shutdown_in_progress", False):
            return
        games = []
        for collection, index in self.rows:
            rows = getattr(app, f"stream_dashboard_{collection}_games", ())
            games.append(rows[index] if index < len(rows) else {})
        # The tracker can rewrite the same queue variables many times.
        # Gallery loads also notify us when metadata was added in place.
        catalog = getattr(app, "hack_catalog", ())
        signature = id(catalog), len(catalog), tuple((_identity(game), _urls(game)) for game in games)
        if signature == self.signature and not self.loaded:
            return
        self.signature = signature
        for row, urls in zip(self.rows, _sources(games, catalog)):
            changed = self.sources.get(row) != urls
            if not changed and self.loaded.keys().isdisjoint(urls):
                continue
            self.sources[row] = urls
            if row in self.pending:
                self.pending.pop(row).cancel()
            if changed and row in self.images:
                self._display(row, None)
            if urls:
                pool = getattr(app, "_hack_screenshot_pool", None)
                if pool is None:
                    pool = app._hack_screenshot_pool = ThreadPoolExecutor(
                        max_workers=2, thread_name_prefix="HackScreenshots")
                gallery = {url: self.loaded[url] for url in urls if url in self.loaded}
                self.pending[row] = pool.submit(_load_thumbnail, self.folder, urls, gallery)
        self.loaded.clear()
        if self.pending and self.poll_job is None:
            self._poll()

    def _poll(self):
        self.poll_job = None
        if getattr(self.app, "_dashboard_previews", None) is not self:
            return
        for row, future in list(self.pending.items()):
            if future.done():
                del self.pending[row]
                if not future.cancelled() and not future.exception():
                    self._display(row, future.result())
        if self.pending:
            self.poll_job = self.app.root.after(50, self._poll)

    def _display(self, row, image):
        label = self.rows[row]
        if not label.winfo_exists():
            return
        if image is None:
            self.images.pop(row, None)
            label.configure(image="")
            label.photo = None
        else:
            self.images[row] = image
            px = self.app._ui_px
            thumb = ImageOps.fit(image, (px(40), px(30)), Image.Resampling.LANCZOS)
            label.photo = ImageTk.PhotoImage(thumb, master=label)
            label.configure(image=label.photo)
        self.version += 1
        board = getattr(self.app, "_star_road", None)
        if board is not None:
            board.refresh()

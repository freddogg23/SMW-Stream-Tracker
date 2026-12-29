"""Local playtesting journal. No ROM, save file, local path or account data is exported."""
from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path
import base64
import io
import json
import os
import re
import secrets
import tempfile

STATUSES = ("Not Started", "Testing", "Awaiting Update", "Completed")
_KEY = re.compile("[0-9a-f]{64}")


def _key(value):
    if not isinstance(value, str) or not _KEY.fullmatch(value):
        raise ValueError("Invalid test ROM identity.")
    return value


def _atomic(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        tmp = Path(output.name)
        try:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        except Exception:
            output.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _json(path, obj):
    _atomic(path, json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8"))


def duration(value):
    if value is None:
        return "—"
    m, s = divmod(max(0, int(value)), 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}"


def stamp(value):
    try:
        return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OverflowError):
        return "—"


class Journal:
    """A stable local slot spans revisions. Each note belongs to one revision."""

    def __init__(self, data_dir):
        self.root = Path(data_dir) / "Playtesting"

    def remember(self, game):
        _json(self.root / "selected.json", _key(game["id"]) if game else None)

    def selected(self):
        try:
            return _key(json.loads((self.root / "selected.json").read_text(encoding="utf-8")))
        except (ValueError, OSError):
            return None

    def folder(self, game):
        return self.root / _key(game["id"])

    def _read(self, game):
        try:
            doc = json.loads((self.folder(game) / "journal.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return dict(status=STATUSES[0], entries=[])
        if (not isinstance(doc, dict) or doc.get("status") not in STATUSES
                or not isinstance(doc.get("entries"), list)
                or not all(isinstance(row, dict) and isinstance(row.get("text"), str)
                           and row.get("kind") in ("Note", "Issue")
                           and re.fullmatch("[0-9a-f]{24}", str(row.get("id", "")))
                           and _key(row.get("sha256")) for row in doc["entries"])):
            raise ValueError("The playtesting journal is damaged. It has been left untouched.")
        return doc

    def decorate(self, game):
        try:
            return dict(game, status=self._read(game)["status"])
        except (OSError, ValueError):
            return dict(game, status="Unavailable")

    def set_status(self, game, status):
        if status not in STATUSES:
            raise ValueError("Choose a testing status.")
        doc = self._read(game)
        doc["status"] = status
        _json(self.folder(game) / "journal.json", doc)

    def entries(self, game):
        return self._read(game)["entries"]

    def save(self, game, kind, text, context, image=None, *, editing=None, keep_image=True):
        text = text.strip()
        if kind not in ("Note", "Issue") or not text:
            raise ValueError("Enter a description before saving.")
        if len(text) > 16000:
            raise ValueError("Keep the description under 16,000 characters.")
        doc = self._read(game)
        entries = doc["entries"]
        previous = next((e for e in entries if e["id"] == editing), None)
        if editing and not previous:
            raise ValueError("This entry no longer exists.")
        if previous:
            entry = dict(previous)
        else:
            entry = dict(id=secrets.token_hex(12), kind=kind, sha256=_key(game["sha256"]),
                         timestamp=context.get("timestamp") or datetime.now().astimezone().isoformat(),
                         active=bool(context.get("active")), platform=str(context.get("platform") or ""))
            if entry["active"]:
                for k in ("deaths", "level_deaths", "elapsed", "exits"):
                    entry[k] = context.get(k)
        entry.update(text=text, level=str(context.get("level") or "").strip()[:120],
                     room=str(context.get("room") or "").strip()[:80])
        if image is not None and keep_image:
            buf = io.BytesIO()
            snapshot = image.convert("RGB")
            snapshot.thumbnail((1920, 1080))
            snapshot.save(buf, "PNG")
            _atomic(self.folder(game) / (entry["id"] + ".png"), buf.getvalue())
            entry["image"] = True
        if not keep_image:
            entry.pop("image", None)
        if previous:
            entries[entries.index(previous)] = entry
        else:
            entries.insert(0, entry)
        _json(self.folder(game) / "journal.json", doc)
        if previous and previous.get("image") and not entry.get("image"):
            (self.folder(game) / (entry["id"] + ".png")).unlink(missing_ok=True)
        return entry

    def delete(self, game, item_id):
        doc = self._read(game)
        entry = next((e for e in doc["entries"] if e["id"] == item_id), None)
        if entry:
            doc["entries"].remove(entry)
            _json(self.folder(game) / "journal.json", doc)
            if entry.get("image"):
                (self.folder(game) / (item_id + ".png")).unlink(missing_ok=True)

    def image(self, game, entry):
        if entry.get("image") and re.fullmatch("[0-9a-f]{24}", entry["id"]):
            path = self.folder(game) / (entry["id"] + ".png")
            if not path.is_symlink() and path.is_file() and path.stat().st_size < 10_000_000:
                from PIL import Image
                with Image.open(path, formats=["PNG"]) as img:
                    if img.width <= 1920 and img.height <= 1080:
                        return img.convert("RGB")
        return None


def builds(game, stats, entries, snapshots):
    """Include unplayed and archived builds. A return to a version reuses its row."""
    revisions = [game["sha256"], *reversed(game.get("history", []))]
    by_hash = {record["sha256"]: record for record in stats}
    revisions.extend(by_hash)
    revisions.extend(e["sha256"] for e in entries + snapshots)
    rows = []
    for checksum in dict.fromkeys(revisions):
        counts = [e["kind"] for e in entries if e["sha256"] == checksum]
        row = dict(sha256=checksum, deaths=0, elapsed=0, exits=0, sessions=0, best_time=None)
        row.update(by_hash.get(checksum, {}))
        row.update(issues=counts.count("Issue"), notes=counts.count("Note"))
        rows.append(row)
    return rows


def entry_info(entry):
    fields = [stamp(entry["timestamp"]), "Build " + entry["sha256"][:10], entry.get("platform")]
    for key, label in (("level", "Level"), ("room", "Room"), ("deaths", "Deaths"),
                       ("level_deaths", "Level deaths"), ("exits", "Exits")):
        if entry.get(key) not in (None, ""):
            fields.append(f"{label} {entry[key]}")
    if entry.get("elapsed") is not None:
        fields.append(duration(entry["elapsed"]))
    return " · ".join(str(v) for v in fields if v)


def feedback(journal, game, entries, rows, *, html=False, screenshots=False):
    """Single self-contained HTML or text report, never a transfer or upload."""
    title = game["title"]
    subtitle = " · ".join(filter(None, [game.get("creator"), game.get("status"),
                                        "Current build " + game["sha256"][:10]]))
    out = []
    if html:
        out.append('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
                   'content="width=device-width,initial-scale=1"><title>' + escape(title) + ' | Playtest</title>'
                   '<style>body{margin:36px auto;max-width:920px;padding:0 20px;font:16px/1.5 system-ui;'
                   'color:#201d36;overflow-wrap:anywhere}small{color:#544286;font-weight:650}'
                   'h1{margin:.25em 0}h2{margin-top:1.7em}article{border-top:1px solid #cecde0;padding:16px 0;'
                   'break-inside:avoid}p{white-space:pre-wrap}img{max-width:100%;height:auto;border-radius:9px}'
                   'th,td{padding:7px 10px;text-align:left;border-bottom:1px solid #cecde0}'
                   'table{border-collapse:collapse;width:100%}section{overflow:auto}</style><body>'
                   '<small>SMW STREAM TRACKER &nbsp; / &nbsp; PLAYTEST FEEDBACK</small>'
                   f'<h1>{escape(title)}</h1><p>{escape(subtitle)}</p><section><table>')
    else:
        out.extend(["PLAYTEST FEEDBACK", title, subtitle, ""])
    headers = ("Build", "Sessions", "Deaths", "Exits", "Play time", "Best finish", "Issues", "Notes")
    table = [headers] + [(r["sha256"][:10], r["sessions"], r["deaths"], r["exits"],
                         duration(r["elapsed"]), duration(r["best_time"]), r["issues"], r["notes"]) for r in rows]
    for i, fields in enumerate(table):
        if html:
            tag = "th" if i == 0 else "td"
            out.append("<tr>" + "".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in fields) + "</tr>")
        else:
            out.append(" | ".join(map(str, fields)))
    if html:
        out.append("</table></section>")
    for kind, label in (("Issue", "Issues"), ("Note", "Testing notes")):
        items = [e for e in entries if e["kind"] == kind]
        if not items:
            continue
        out.append(f"<h2>{label}</h2>" if html else "\n" + label.upper())
        for item in items:
            if html:
                out.append(f'<article><small>{escape(entry_info(item))}</small><p>{escape(item["text"])}</p>')
                if screenshots and item.get("image"):
                    picture = journal.image(game, item)
                    if picture is not None:
                        buf = io.BytesIO()
                        picture.save(buf, "PNG")
                        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
                        out.append(f'<img alt="Gameplay screenshot" src="data:image/png;base64,{encoded}">')
                out.append("</article>")
            else:
                out.extend(["", entry_info(item), item["text"]])
    if html:
        out.append("</body></html>")
    return "\n".join(out)


def export(path, *args, screenshots=False):
    suffix = Path(path).suffix.casefold()
    if suffix not in (".html", ".txt"):
        raise ValueError("Choose an HTML or text file.")
    content = feedback(*args, html=suffix == ".html", screenshots=screenshots)
    _atomic(Path(path), content.encode("utf-8"))

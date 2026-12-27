"""Resolve close releases only when their complete work and track names agree."""
import re

from smw_music_patterns import as_alternate, title_only

_ALBUM = re.compile(r"(.+?) (?:soundtrack|OST)$", re.I)
_EDITION = re.compile(r" \((?:re-?arrangement|arrangement|[^()]{1,48} (?:style|samples|remix|mix))\)$", re.I)


def _member(value):
    name = value.replace("\\", "/").rsplit("/", 1)[-1]
    if not name.lower().endswith(".spc"):
        return ""
    return " ".join(name[:-4].split())


def exact_album_member(tracks):
    """Allow known renamed single releases only on the very same sequence.

    Require both the album and the named release, with agreeing game names
    and member filenames. Never use these aliases for a similarity ranking.
    """
    game = "Super Mario World 2: Yoshi's Island"
    reviewed = {
        ("43292", "Flower Field"): "Flower Garden",
        ("43286", "Bonus Challenge"): "Bonus Game",
        ("43288", "Bowser Defeated"): "Bowser Clear",
        ("43294", "Stage Start"): "Game Start",
        ("43308", "Stage Boss"): "Mid-Boss",
        ("43310", "Yoshi Down!"): "Player Down",
        ("43311", "Powerful Mario"): "Powerful Infant",
        ("43316", "Yoshi's Island"): "Welcome To Yoshi's Island",
    }
    if not any(t["submission_id"] == "20485" and t["title"] == game + " Soundtrack"
               for t in tracks):
        return None
    members = {_member(t["spc_filename"]) for t in tracks}
    if len(members) != 1 or (member := members.pop()) not in reviewed.values():
        return None
    found = False
    for track in tracks:
        sid, title = track["submission_id"], track["title"]
        if sid == "20485" and title == game + " Soundtrack":
            continue
        if not title.startswith(game + " - "):
            return None
        label = title.removeprefix(game + " - ")
        if reviewed.get((sid, label), label) != member:
            return None
        found = True
    return title_only(game + " - " + member) if found else None


def same_work(tracks, *, linked=False):
    """Require a standalone title. An album alone cannot identify a member.

    Require every album entry to spell out the same game and track. A filename
    alone, or an unrelated release with a similar title, is insufficient.
    """
    names, releases = {}, {}
    album = False
    for track in tracks:
        title = " ".join(track.get("title", "").split())
        sid = track.get("submission_id")
        if not sid or len(title) > 160:
            return None
        if match := _ALBUM.fullmatch(title):
            member = _member(track.get("spc_filename", ""))
            if not member or not title_only(member):
                return None
            work = match[1] + " - " + member
            album = True
        elif " - " in title:
            game, part = title.rsplit(" - ", 1)
            if " / " in part:
                # A double release must name the exact member in its track list.
                member = _member(track.get("spc_filename", ""))
                if not member or member.casefold() not in {p.casefold() for p in part.split(" / ")}:
                    return None
                work = game + " - " + member
                album = True
            else:
                work = _EDITION.sub("", title)
                if work == title:
                    releases[sid] = track
        else:
            return None
        names[work.casefold()] = work
        if len(names) != 1:
            return None
    if len(names) != 1 or not releases:
        return None
    name = next(iter(releases.values()))["title"]
    if not (result := title_only(name)):
        return None
    # A single named listening alternative is useful. Never pick between
    # multiple standalone ports or present the album as an exact port match.
    if linked and album and len(releases) == 1:
        return as_alternate(next(iter(releases.values())))
    return result


def edition_tie(ranking, catalog):
    if len(ranking) < 2 or ranking[0][0] < 1:
        return None
    tracks = []
    for score, key, sid in ranking:
        if score < .8 * ranking[0][0]:
            break
        track = catalog.get(key)
        if not track or track.get("submission_id") != sid:
            return None
        tracks.append(track)
    return same_work(tracks, linked=True) if len(tracks) >= 2 else None

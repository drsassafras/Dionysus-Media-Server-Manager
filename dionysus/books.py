"""Books: an audiobook in one shape, whichever media server keeps it — so two libraries over the same files (a Shared
Folder: Plex's Audiobooks and Audiobookshelf's) can be compared and brought in line, field by field (Sync Audiobooks,
tools/audiobooks.py).

* **A book** (BOOK_KEYS) — {"key", "title", "authors", "narrators", "genres", "tags", "description", "publisher", "year",
  "date", "abridged", "fiction", "series", "isbn", "asin", "language", "files": [(path, size)], "thumb", "edited": the
  fields you edited (Plex locks them; a server with no locks: none), "unsaid": the fields whose "no" it can't tell from
  "not said" (Audiobookshelf's abridged, off by default)}. Each server with the BOOKS capability (mediaserver.py) hands
  its books over in this shape and takes changes in it: the translation between its own fields and these is its own
  (plex.py: an album and its tracks; audiobookshelf.py: a library item).
* **What Plex has no field for** rides on the album's tags, the way they're filled in by hand: its Moods are the
  narrators, and its Styles carry fixed values — Abridged or Unabridged, Fiction or Non-fiction (STYLES) — besides tags
  of your own; High Bitrate (DROPPED) is left out, the app keeping the bitrate itself. Audiobookshelf's Fiction and
  Non-fiction are genres.
* **compare()** — one book on two servers, each field the same or not, and what both are to have: a list field the two
  merged (nothing taken off either side); a field one side leaves empty, the other's; two values that differ, a
  conflict, settled by whose edits win (the tool's option, each card's arrow).
"""

import html
import re
import unicodedata

TEXT = ("title", "description", "publisher", "year")   # one value each
LISTS = ("narrators", "genres", "tags")                # a list each, merged
FLAGS = ("abridged", "fiction")                        # a fixed value each (Plex: a style)
FIELDS = TEXT + LISTS + FLAGS                          # what's compared and brought in line, in the order a card shows it
SHOWN = ("authors", "series")                          # shown on a card, never changed: a book's author is its place in Plex
BOOK_KEYS = ("key", "title", "authors", "narrators", "genres", "tags", "description", "publisher", "year", "date", "abridged", "fiction", "series",
             "isbn", "asin", "language", "files", "thumb", "edited", "unsaid")
ISSUE = {"title": "details", "description": "details", "publisher": "details", "year": "details", "narrators": "narrators",
         "genres": "tags", "tags": "tags", "abridged": "tags", "fiction": "tags"}  # each field's option (tools/audiobooks.py)

# Plex's Styles that carry a field (compared case-folded): what each says, and the name it's written with
ABRIDGED = {"abridged": True, "unabridged": False}
FICTION = {"fiction": "fiction", "non-fiction": "nonfiction", "nonfiction": "nonfiction"}
STYLE_NAME = {("abridged", True): "Abridged", ("abridged", False): "Unabridged", ("fiction", "fiction"): "Fiction", ("fiction", "nonfiction"): "Non-fiction"}
DROPPED = {"high bitrate"}   # a style left out: the app keeps each file's bitrate itself


def fold(s: str) -> str:
    """A value as compared: one Unicode form, one case, its spaces closed up."""
    return " ".join(unicodedata.normalize("NFC", str(s or "")).casefold().split())


def plain(text: str) -> str:
    """A description as plain text: Audiobookshelf's HTML (paragraphs, breaks, tags) taken out, its entities read."""
    s = re.sub(r"(?i)<\s*(br|/p|/div|/li)\s*/?>", "\n", str(text or ""))
    s = html.unescape(re.sub(r"<[^>]*>", "", s))
    return "\n".join(" ".join(line.split()) for line in s.splitlines()).strip()


def merged(*lists) -> list[str]:
    """Lists merged, in order, each value once (compared folded: the first spelling kept)."""
    out, seen = [], set()
    for lst in lists:
        for raw in lst or []:
            v = str(raw or "").strip()
            if v and fold(v) not in seen:
                seen.add(fold(v))
                out.append(v)
    return out


def styles_in(styles) -> tuple:
    """Plex's Styles read: (abridged True/False/None, fiction "fiction"/"nonfiction"/"", the styles that are tags)."""
    abridged, fiction, tags = None, "", []
    for s in styles or []:
        f = fold(s)
        if f in ABRIDGED:
            abridged = ABRIDGED[f]
        elif f in FICTION:
            fiction = FICTION[f]
        elif f not in DROPPED:
            tags.append(s)
    return abridged, fiction, tags


def styles_out(styles, labels, abridged, fiction, tags) -> tuple[list[str], list[str]]:
    """Plex's Styles and Labels for a book that's to have ``abridged``, ``fiction`` and ``tags`` — from those it has
    (``styles``, ``labels``): a tag that's a style or a label now stays where it is, a new one becomes a label; the
    fixed values are written as STYLE_NAME has them; High Bitrate, where it is, stays."""
    want = {fold(t) for t in tags or []}
    out = [s for s in styles or [] if fold(s) in DROPPED or (fold(s) not in ABRIDGED and fold(s) not in FICTION and fold(s) in want)]
    if abridged is not None:
        out.append(STYLE_NAME[("abridged", bool(abridged))])
    if fiction:
        out.append(STYLE_NAME[("fiction", fiction)])
    placed = {fold(s) for s in out}
    keep = [x for x in labels or [] if fold(x) in want and fold(x) not in placed]
    placed |= {fold(x) for x in keep}
    return merged(out), merged(keep, [t for t in tags or [] if fold(t) not in placed])


def genres_in(genres) -> tuple[list[str], str]:
    """Audiobookshelf's genres read: (the genres, fiction "fiction"/"nonfiction"/"" — Fiction and Non-fiction are genres
    there)."""
    fiction, out = "", []
    for g in genres or []:
        if fold(g) in FICTION:
            fiction = FICTION[fold(g)]
        else:
            out.append(g)
    return out, fiction


def genres_out(had, genres, fiction) -> list[str]:
    """Audiobookshelf's genres for a book that's to have ``genres`` and ``fiction``: its Fiction or Non-fiction kept as it
    spells it (``had``: the genres it has), else written as STYLE_NAME has it."""
    if not fiction:
        return merged(genres)
    same = next((g for g in had or [] if FICTION.get(fold(g)) == fiction), "")
    return merged(genres, [same or STYLE_NAME[("fiction", fiction)]])


def _value(book: dict, field: str):
    v = book.get(field)
    if field in LISTS:
        return merged(v or [])
    if field == "description":
        return plain(v or "")
    if field == "abridged":
        return v if v in (True, False) else None
    return str(v or "").strip()


def _same(field: str, a, b) -> bool:
    if field in LISTS:
        return {fold(x) for x in a} == {fold(x) for x in b}
    if field == "abridged":
        return a is b
    return fold(a) == fold(b)


def _empty(v) -> bool:
    return v is None or v == "" or v == []


def value(book: dict, field: str):
    """A book's field as compared (a description as plain text, a list merged)."""
    return _value(book, field)


def holds(book: dict, field: str, want) -> bool:
    """Whether a book's field is ``want`` now, as compared — a "no" it can't tell from "not said" taken as a "no"."""
    v = _value(book, field)
    if field == "abridged" and v is None and want is False and field in (book.get("unsaid") or []):
        return True
    return _same(field, v, want if field != "description" else plain(want or ""))


def compare(a: dict, b: dict, wins: str = "edited") -> list[dict]:
    """One book on two servers (``a``: this library's, ``b``: the other's), each field that differs: [{"field", "a", "b"
    (each side's value), "to" (what both are to have), "set": the sides it's set on ("a", "b"), "conflict": two values,
    "winner": the side whose value wins a conflict ("a" | "b"; else None), "can": the sides that can take it}], in the order
    of FIELDS. ``wins``: "edited" — a conflict goes to the side that edited the field (Plex's lock), else to the other
    server (Audiobookshelf's metadata is the richer); "a" or "b" — to that side."""
    out = []
    for f in FIELDS:
        va, vb = _value(a, f), _value(b, f)
        if f == "abridged":   # (a "no" one side can't tell from "not said" isn't a difference, unless the other says "yes")
            if va is None and vb is False and f in (a.get("unsaid") or []):
                va = False
            if vb is None and va is False and f in (b.get("unsaid") or []):
                vb = False
        if _same(f, va, vb):
            continue
        c = {"field": f, "a": va, "b": vb, "conflict": False, "winner": None}
        if f in LISTS:
            c["to"] = merged(va, vb)
        elif _empty(va) or _empty(vb):
            c["to"] = vb if _empty(va) else va
        else:
            c["conflict"] = True
            if wins in ("a", "b"):
                c["winner"] = wins
            else:
                ea, eb = f in (a.get("edited") or []), f in (b.get("edited") or [])
                c["winner"] = "a" if ea and not eb else "b"
            c["to"] = va if c["winner"] == "a" else vb
        c["set"] = [s for s, v in (("a", va), ("b", vb)) if not _same(f, v, c["to"])]
        if c["set"]:
            out.append(c)
    return out


def flipped(changes: list[dict]) -> list[dict]:
    """The same differences with each conflict won by the other side (a card's arrow)."""
    out = []
    for c in changes:
        if c.get("conflict"):
            w = "b" if c["winner"] == "a" else "a"
            out.append(dict(c, winner=w, to=c[w], set=["b" if w == "a" else "a"]))
        else:
            out.append(c)
    return out


def writes(changes: list[dict], side: str) -> dict:
    """What a side is to be given: {field: value} of each change set on it."""
    return {c["field"]: c["to"] for c in changes if side in (c.get("set") or [])}


AUDIOBOOK_AGENTS = ("audnexus", "audiobook")  # (a Plex library's agent naming audiobooks: Audnexus's, say)


def audiobooks(app, key: str) -> bool:
    """Whether a library is one of audiobooks: its server says so (Audiobookshelf's books), its agent is an audiobook one,
    its name says so ("Audiobooks (Plex)") — or it shares its folders with a library that is."""
    def own(lib: dict) -> bool:
        agent, title = fold(str(lib.get("agent") or "")), fold(str(lib.get("title") or ""))
        return lib.get("media") == "book" or any(a in agent for a in AUDIOBOOK_AGENTS) or "audiobook" in title
    if own(app.library_info(str(key)) or {}):
        return True
    return any(own(app.library_info(str(o["key"])) or {}) for o in app.shared_folders().get(str(key)) or [])


def place(path: str, locations: list[str]) -> str:
    """A file's place in its library's folders (``locations``, as its server has them), compared folded: how a book on one
    site is told from the same book on the other, whose folders are elsewhere. "" outside them."""
    for loc in sorted((str(x).rstrip("/") for x in locations), key=len, reverse=True):
        if path.startswith(loc + "/"):
            return fold(path[len(loc) + 1:])
    return ""


def partners(app, key: str, reach: bool = True) -> list[dict]:
    """The libraries a library of audiobooks can be compared with: another server's here over its folders (a Shared
    Folder, "via": "shared") — both servers with the BOOKS capability — and its declared mirror on the other site (the
    Mirror page, "via": "mirror": a Plex there, reached through the folder sync's other end). Each {"key", "title",
    "server", "via", "first": whether this is the one whose page the two are compared on (a Shared Folder's first, as the
    libraries are listed; a mirror's, always this site's), "mirror": the mirror's id ("" for a Shared Folder),
    "locations": its folders as its server has them}. ``reach``: False reads no server (the mirror's library as declared,
    its name not known yet). None of either for a library that isn't of audiobooks."""
    from .mediaserver import BOOKS
    key = str(key)
    if app.server_lacks((BOOKS,), library=key) is not None or not audiobooks(app, key):
        return []
    out = []
    libs = [str(lib["key"]) for lib in list(getattr(app, "libraries", None) or [])]
    for o in app.shared_folders().get(key) or []:
        other = str(o["key"])
        if app.server_offers(library=other).server != app.server_offers(library=key).server and app.server_lacks((BOOKS,), library=other) is None:
            first = key in libs and other in libs and libs.index(key) < libs.index(other)
            out.append({"key": other, "title": str(o.get("title") or ""), "server": str(o.get("server") or ""), "via": "shared", "first": first, "mirror": "", "locations": []})
            break
    mirrors = getattr(app, "mirrors", None)
    if mirrors is not None and mirrors.state_of(key) == "mirror":
        sid = mirrors.server_of(key)
        if sid and mirrors.configured(sid):
            if not reach:
                out.append({"key": str(mirrors.entry(key).get("key") or ""), "title": "", "server": mirrors.name_of(sid), "via": "mirror", "first": True, "mirror": sid, "locations": []})
            else:
                try:
                    there = mirrors.mirror_for(key)
                except Exception:  # noqa: BLE001 — the mirror away: as unpaired, until it's back
                    there = None
                if there is not None:
                    out.append({"key": str(there.key), "title": str(there.title), "server": mirrors.name_of(sid), "via": "mirror", "first": True, "mirror": sid,
                                "locations": [str(loc) for loc in there.locations]})
    return out


def partner(app, key: str, reach: bool = True) -> dict | None:
    """The library a library's books are compared with (partners): the one Sync Audiobooks' "Compare with" picks for it —
    a Shared Folder unless it's set to the mirror — else the other there is; None with none."""
    got = partners(app, key, reach)
    tool = (getattr(app, "tools", None) or {}).get("audiobooks")
    want = (tool.enabled(str(key)).get("with") if tool is not None else None) or "shared"
    return next((p for p in got if p["via"] == want), None) or (got[0] if got else None)

"""Sync Audiobooks: a library of audiobooks on two media servers over the same files (a Shared Folder: Plex's Audiobooks
and Audiobookshelf's, say) brought in line, field by field and both ways, as you choose — each server keeping its own
metadata as it always has, through its own API.

What it reads is the data layer's (libdata.py: both libraries' books, read with the item pages), each server's books in
one shape (books.py): Plex's Moods are the narrators, its Styles carry Abridged or Unabridged and Fiction or Non-fiction,
and the rest of them, with its Labels, are tags. A book is paired across the two by its files — the same files in the
same folder — so a book named otherwise on one side keeps its pair; one grouped another way on each side (a book's
discs a book each on one side, say) is counted, not changed. For each pair, each field that differs is a change
(books.compare): a list merged on both sides (nothing taken off either), a field one side leaves empty given the
other's, and two values that differ — a conflict — given the value of the side whose edits win: the option, and each
card's arrow, which turns that book's conflicts round.

Nothing happens until you press Apply. The Plex records it will change are backed up first (plexbackup.py); what each
book had on the other server is kept with its result; Revert puts both back. Audiobookshelf is changed through its own
editor's call — what it keeps in its database and metadata.json — never in the audio files.
"""

from typing import Any, ClassVar

from .. import books
from ..i18n import M
from ..mediaserver import BOOKS
from ..servers import MAIN, split
from . import Tool

KINDS = ("audio",)
NAMES = {"title": M("title"), "description": M("description"), "publisher": M("publisher"), "year": M("year"), "narrators": M("narrators"),
         "genres": M("genres"), "tags": M("tags"), "abridged": M("abridged"), "fiction": M("fiction or non-fiction")}
SIDE_KEYS = ("key", "title", "authors", "series", "narrators", "genres", "tags", "publisher", "year", "date", "abridged", "fiction", "isbn", "asin", "language", "thumb", "edited")
SHORT = 600  # a description as a card shows it (the change carries it whole)


def _side(book: dict) -> dict:
    """A book as its card shows it."""
    out = {k: book.get(k) for k in SIDE_KEYS}
    out["description"] = books.plain(book.get("description") or "")[:SHORT]
    out["files"] = [str(p).rsplit("/", 1)[-1] for p, _size in book.get("files") or []]
    return out


def _norm(path: str) -> str:
    return books.fold(path).replace(" ", "")


class SyncAudiobooks(Tool):
    """Sync Audiobooks: a library's books brought in line with the same books on another server."""
    name = "audiobooks"
    title = M("Sync Audiobooks")
    page = "/audiobooks"
    applies = KINDS
    requires = (BOOKS,)
    options: ClassVar[list[Any]] = [
        {"id": "wins", "name": M("When both have a value"), "kinds": KINDS, "default": "edited", "finds": True,
         "choices": [("edited", M("Where you edited it, else the other server")), ("this", M("This library’s server")), ("other", M("The other library’s server"))],
         "help": M("A field both servers fill in, differently, takes the value of this side. Where you edited it: the server where you edited the field (a server that locks a field you edit), else the other library’s server. Each book’s card can turn this round for that book alone.")},
        {"id": "details", "name": M("Title, description, publisher and year"), "kinds": KINDS, "default": True,
         "help": M("A book’s title, description, publisher and year: one side’s given the other’s where it has none, or where they differ, the value of the side that wins.")},
        {"id": "narrators", "name": M("Narrators"), "kinds": KINDS, "default": True,
         "help": M("The narrators, wherever each server keeps them. Each side given the narrators the other has; nothing is taken off either.")},
        {"id": "tags", "name": M("Genres, tags and styles"), "kinds": KINDS, "default": True,
         "help": M("Genres and tags, merged: nothing is taken off either side. Abridged or Unabridged and Fiction or Non-fiction go where each server keeps them, and High Bitrate is left out.")},
    ]
    flag_help = M("The book’s details differ from the same book on the other server: Sync Audiobooks brings them in line.")
    history: ClassVar[list[Any]] = [("what", M("Brought in line")), ("differed", M("What differed"))]

    def not_applicable(self, library: str) -> M | None:
        """No library on another server over its folders, or the two compared on the other one's page."""
        pair = books.partner(self.app, str(library))
        if pair is None:
            return M("No library on another server shares this library’s folders: this compares the books of two that do (a Shared Folder).")
        if not pair["first"]:
            return M("Synced from {library}’s page: the two libraries are compared there.", library=pair["title"])
        return None

    def names(self, key: str) -> dict:
        """How the page names the two sides: {"this", "other"} — each library's server."""
        pair = books.partner(self.app, str(key)) or {}
        return {"this": self.app.server_offers(library=str(key)).product, "other": pair.get("server") or str(M("The other server"))}

    # ------------------------------------------------------------ the scan
    def scan(self, data) -> dict:
        """The library's books against the other library's: each book they differ on."""
        key = data.key
        wins = {"edited": "edited", "this": "a", "other": "b"}.get(self.enabled(key).get("wins") or "edited", "edited")
        bk = data.books
        out: dict = {"library": key, "rows": [], "records": None, "matched": 0, "names": self.names(key), "other": "", "other_title": "", "grouped": 0, "only": 0, "flips": {}}
        if not bk or bk.get("there") is None:   # (none read yet, or the library's own books alone, read before the pair was)
            out["why"] = "error" if data.errors.get("books") else "reading"
            out["error"] = data.errors.get("books") or ""
            return out
        out.update(other=bk.get("library") or "", other_title=bk.get("title") or "")
        here, there = list(bk.get("here") or []), list(bk.get("there") or [])
        out["records"] = len(here)
        owner: dict[str, str] = {}
        for b in there:
            for p in b.get("local") or []:
                owner[_norm(p)] = b["key"]
        a_to: dict[str, set] = {}
        b_to: dict[str, set] = {}
        for a in here:
            for p in a.get("local") or []:
                k = owner.get(_norm(p))
                if k:
                    a_to.setdefault(a["key"], set()).add(k)
                    b_to.setdefault(k, set()).add(a["key"])
        by_b = {b["key"]: b for b in there}
        rows = []
        for a in here:
            got = a_to.get(a["key"]) or set()
            if not got:
                out["only"] += 1
                continue
            if len(got) > 1 or len(b_to.get(next(iter(got))) or ()) > 1:
                out["grouped"] += 1
                continue
            b = by_b[next(iter(got))]
            out["matched"] += 1
            changes = books.compare(a, b, wins)
            if not changes:
                continue
            row = {"id": "b" + a["key"], "library": key, "title": a.get("title") or b.get("title") or "", "rks": [a["key"]], "rk": a["key"],
                   "issues": sorted({books.ISSUE[c["field"]] for c in changes}), "changes": changes, "a": _side(a), "b": _side(b),
                   "poster": a.get("thumb") or b.get("thumb") or "", "other": out["other"]}
            rows.append(row)
            if any(c["conflict"] for c in changes):
                out["flips"][row["id"]] = dict(row, changes=books.flipped(changes), flipped=True)
        out["only"] += sum(1 for b in there if not b_to.get(b["key"]))
        rows.sort(key=lambda r: books.fold(r["title"]))
        out["rows"] = rows
        out["total"] = len(rows)
        return out

    def flag_lines(self, rows):
        """Each row's line for Library Health."""
        return [M("{what} differ from the other server", what=", ".join(str(NAMES.get(c["field"], c["field"])) for c in r.get("changes") or [])) for r in rows]

    # ------------------------------------------------------------ applying
    choice_keys = ("keep_key",)  # the card's arrow: "flip", the book's conflicts won by the other side

    def choose(self, row: dict, choice: dict) -> dict:
        """A row the card's arrow turned round: its conflicts won by the other side (the scan's "flips")."""
        if choice.get("keep_key") == "flip":
            flip = ((self.scan_result or {}).get("flips") or {}).get(row["id"])
            if flip:
                return dict(flip)
        return row

    def plex_keys(self, rows: list[dict]) -> list[str]:
        """The Plex albums (this site's) the rows change: backed up first."""
        out = []
        for r in rows:
            for side, lib in (("a", r.get("library")), ("b", r.get("other"))):
                if split(str(lib or ""))[0] == MAIN and any(side in (c.get("set") or []) for c in r.get("changes") or []):
                    out.append(str((r.get(side) or {}).get("key") or ""))
        return [k for k in out if k]

    def _ends(self, row: dict) -> dict:
        """The row's two sides now: {"a": (library, book key), "b": …}, the pairing checked as it stands."""
        key = str(row.get("library") or "")
        pair = books.partner(self.app, key)
        if pair is None or not pair["first"] or pair["key"] != row.get("other"):
            raise ValueError(M("This library isn’t paired with {library} any more: scan again.", library=(pair or {}).get("title") or row.get("other") or ""))
        return {"a": (key, str(row["a"]["key"])), "b": (str(row["other"]), str(row["b"]["key"]))}

    def apply_row(self, row: dict, log) -> dict:
        """A row applied: each side given what it's to have of the fields switched on, checked first against the scan (a book
        changed since isn't touched) and read back after."""
        key = str(row.get("library") or "")
        on = self.enabled(key)
        changes = [c for c in row.get("changes") or [] if on.get(books.ISSUE.get(c["field"], "")) is True]
        if not changes:
            return {"result": "failed", "reason": M("Nothing to do: what it was about is switched off.")}
        ends = self._ends(row)
        names = self.names(key)
        ms = self.app.media_server(timeout=120)
        outcome: dict = {"ends": {s: list(v) for s, v in ends.items()}, "before": {}, "done": [], "missed": []}
        nows = {}
        for side in ("a", "b"):  # (both read before either is changed — what each is given comes from both: a book changed
            now = ms.book(ends[side][1])  # since the scan, on either side, stops the row whole)
            if now is None:
                return {"result": "failed", "reason": M("{server} has no such book now: scan again.", server=names["this" if side == "a" else "other"])}
            stale = [c["field"] for c in changes if not books.holds(now, c["field"], c[side])]
            if stale:
                return {"result": "failed", "reason": M("Changed on {server} since the scan ({fields}): scan again to see it as it is now.",
                                                        server=names["this" if side == "a" else "other"], fields=", ".join(str(NAMES[f]) for f in stale))}
            if books.writes(changes, side):
                nows[side] = now
        for side, now in nows.items():
            vals = books.writes(changes, side)
            if "year" in vals:
                other = row["b" if side == "a" else "a"]
                date = next((c.get("date") for c in (other,) if c.get("date")), "")
                vals["date"] = str(date or "") if str(date or "")[:4] == str(vals["year"]) else ""
            outcome["before"][side] = {f: now.get(f) for f in vals if f != "date"} | ({"date": now.get("date") or ""} if "year" in vals else {})
            server = names["this" if side == "a" else "other"]
            ms.edit_book(ends[side][0], ends[side][1], vals)
            after = ms.book(ends[side][1]) or {}
            missed = [f for f in vals if f != "date" and not books.holds(after, f, vals[f])]
            done = [f for f in vals if f != "date" and f not in missed]
            outcome["done"] += [f for f in done if f not in outcome["done"]]
            outcome["missed"] += [f"{side}:{f}" for f in missed]
            if done:
                log(M("{fields} set on {server}", fields=", ".join(str(NAMES[f]) for f in done), server=server))
            if missed:
                log(M("{server} didn’t take {fields}", server=server, fields=", ".join(str(NAMES[f]) for f in missed)))
        if outcome["missed"]:
            return {"result": "failed", "reason": M("Not every field took: {fields}. Scan again to see the book as it is now.",
                                                    fields=", ".join(str(NAMES[x.split(":", 1)[1]]) for x in outcome["missed"])), **outcome}
        self.app.activity.event("tools", M("{title}: {what} brought in line", title=row.get("title") or "", what=", ".join(str(NAMES[f]) for f in outcome["done"])))
        return {"result": "done", **outcome}

    def history_row(self, row: dict, outcome: dict) -> dict:
        """A row as its history shows it."""
        def shown(v):
            return ", ".join(v) if isinstance(v, list) else ("—" if v in (None, "") else str(v)[:80])
        return {"what": ", ".join(str(NAMES.get(f, f)) for f in outcome.get("done") or [c["field"] for c in row.get("changes") or []]),
                "differed": "; ".join(f"{NAMES.get(c['field'], c['field'])}: {shown(c.get('a'))} → {shown(c.get('to'))}" for c in (row.get("changes") or [])[:6])}

    def revert_row(self, row: dict, outcome: dict, backup: dict, log) -> None:
        """A done row put back: a Plex album of this site's from the backup the run made first (plexbackup.py), else — and
        the other server's book — given what it had before, kept with the result."""
        from .. import plexbackup
        ends = outcome.get("ends") or {}
        before = outcome.get("before") or {}
        if not before:
            raise ValueError(M("Nothing to put back for {title}.", title=row.get("title") or row["id"]))
        ms = None
        for side, was in before.items():
            lib, book_key = (ends.get(side) or ["", ""])[:2]
            if split(str(lib))[0] == MAIN and (backup.get("plex") or {}).get("id"):
                got = plexbackup.revert(self.app, backup["plex"]["id"], keys=[book_key])
                if got["failed"] and not got["restored"]:
                    raise ValueError(M("{title} not put back: {why}", title=row.get("title") or row["id"], why="; ".join(str(x) for x in got["left"])))
                log(M("{title} put back from the backup", title=row.get("title") or row["id"]))
                continue
            ms = ms or self.app.media_server(timeout=120)
            ms.edit_book(str(lib), str(book_key), dict(was))
            log(M("{title} put back on {server}", title=row.get("title") or row["id"], server=self.app.server_offers(library=str(lib)).product))

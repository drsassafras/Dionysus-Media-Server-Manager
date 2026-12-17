"""Split Apart: a film's Plex record holding files named for different films — "Nabucco (2009)" and "Stiffelio (2012)" on
one record — made records of their own again, with Plex's own Split Apart. Why: a version added to the wrong item (by a
merge, or a file Plex matched alike) shows the wrong film's poster and metadata over it, and the tools that compare
records — Merge Duplicates, Sync Libraries — go wrong on it (Plex Checks' Dissimilar file versions stops their rows, and
points here).

The scan is the library's records as the data layer has them (each record's files): it asks nothing. A row is a record
whose files' names carry different titles or years (libhealth.plex_checks), and its card says exactly what Apply does:
the record as it is, and each record it becomes — one per file, as Plex's Split Apart makes them — with the film its file
is named for, and which of them are one film (Merge Duplicates offers to join those after). Which of the new records keeps
this record's own metadata (its edits, poster, watched state) is Plex's choice; the others are matched afresh.

Applying backs the record up first (plexbackup.py), splits it, then reads the library back until every file it held is on
a record and no record holds files named for different films (SPLIT_WAIT): Plex may join those of one film again, never
another's. Revert joins them again from the backup (plexbackup: a split is undone by a merge) and puts its metadata back.
Only this server's records, and only films' (Plex splits a show's unreliably). A record whose files are right — one film
named in two languages — is ignored on Plex Checks (or here), and it's no longer a row.
"""

import os
import time
from typing import Any, ClassVar

from ..i18n import M
from ..libhealth import _TITLE, file_title_year, plex_checks
from ..mediaserver import RECORDS, VERSIONS
from ..paging import sort_key
from . import MAX_ROWS, Tool

CHECK = "versions_named_differently"  # (Plex Checks' Dissimilar file versions: what makes a row, and what ignores one)
SPLIT_WAIT, SPLIT_POLL = 30, 3  # after a split: how long Plex gets to list each file on a record of its own


def film_of(path: str) -> dict:
    """What a file is named for, as the card says it: {"name": "Nabucco (2009)" (the name as written, its year), "key": what
    tells two films apart (file_title_year)}."""
    base = os.path.splitext(os.path.basename(path))[0]
    m = _TITLE.match(base)
    return {"name": f"{m.group('title').strip(' ._-')} ({m.group('year')})" if m else base, "key": "|".join(file_title_year(path))}


def after(paths: list[str]) -> list[dict]:
    """The records a record's files become split apart: one per file, as Plex's Split Apart makes them, each [{"file" (its
    path), "film" (the name it's named for), "same": [the other new records' numbers, from 1, named for the same film]}]."""
    films = [film_of(p) for p in paths]
    return [{"file": p, "film": f["name"], "same": [k + 1 for k, g in enumerate(films) if g["key"] == f["key"] and k != i]} for i, (p, f) in enumerate(zip(paths, films, strict=True))]


class SplitApart(Tool):
    """Split Apart: a film's record holding files of different films made records of their own."""
    name = "split"
    title = M("Split Apart")
    page = "/split"
    applies = ("movie",)
    requires = (RECORDS, VERSIONS)
    options: ClassVar[list[Any]] = [
        {"id": "named", "name": M("Files named for different films on one record"), "help": M("A film’s record whose files’ names carry different titles or years (Plex Checks: Dissimilar file versions): a version added to the wrong record, most likely. It’s split into a record for each file."), "kinds": ("movie",), "default": True}]
    flag_help = M("One Plex record holds files named for different films: a version added to the wrong record, most likely. Split Apart makes each file a record of its own again, showing first which files become which records.")
    history: ClassVar[list[Any]] = [("files", M("Files")), ("records", M("Records now")), ("films", M("Films"))]

    def evaluated_after(self) -> tuple[str, ...]:
        """Nothing first: a record split apart is what Merge Duplicates' rows wait for, never the other way round."""
        return ()

    def merge_first(self, library: str) -> set[str]:
        """None: a split comes before a merge (Merge Duplicates' rows wait for it), so its rows aren't stopped by one."""
        return set()

    def flag_lines(self, rows):
        """Each row's line for Library Health."""
        return [M("{n} files named for {films} films on one record", n=len(r.get("after") or []), films=len({a["film"] for a in r.get("after") or []})) for r in rows]

    def scan(self, data) -> dict:
        """A library's films' records whose files are named for different films, each with what it becomes split apart."""
        library = data.key
        lib = self.app.library_info(library)
        if not lib or lib.get("type") != "movie":
            raise ValueError(M("Only movie libraries have films’ records to split apart."))
        rows = []
        for rec in data.records:
            paths = [f[0] if isinstance(f, (list, tuple)) else f for f in rec.get("files") or []]
            if not any(c["id"] == CHECK for c in plex_checks({"files": paths}, {CHECK: True})):
                continue
            sizes = [f[1] if isinstance(f, (list, tuple)) else 0 for f in rec.get("files") or []]
            rows.append({"id": "rec:" + rec["key"], "library": str(library), "title": rec.get("label") or rec.get("title"), "rk": rec["key"], "issues": ["named"],
                         "poster": rec.get("thumb") or "", "year": rec.get("year") or "", "matched": bool(rec.get("matched")), "edition": rec.get("edition") or "",
                         "paths": paths, "sizes": sizes, "durations": list(rec.get("durations") or []), "after": after(paths)})
        rows.sort(key=lambda r: sort_key(r["title"]))
        return {"library": str(library), "rows": rows[:MAX_ROWS], "total": len(rows), "records": len(data.records), "mirror": self.mirrored(library)}

    def ignored_rows(self, key: str, rows: list[dict]) -> list[dict]:
        """The rows ignored here (as every tool's), and those whose Dissimilar file versions is ignored on Plex Checks: its
        files are taken as right there, so there's nothing to split."""
        from .. import libhealth
        quiet = libhealth.ignored(self.app).get(str(key)) or {}
        mine = {id(r) for r in super().ignored_rows(key, rows)}
        return [r for r in rows if id(r) in mine or CHECK in (quiet.get(str(r.get("rk") or "")) or [])]

    def plex_keys(self, rows: list[dict]) -> list[str]:
        """The records split apart, to back up first."""
        return [str(r["rk"]) for r in rows]

    def history_row(self, row: dict, outcome: dict) -> dict:
        """A row as its history shows it."""
        return {"files": len(row.get("paths") or []), "records": len(outcome.get("records") or []), "films": ", ".join(sorted({a["film"] for a in row.get("after") or []}))}

    def apply_row(self, row: dict, log) -> dict:
        """The record split apart (Plex's Split Apart), then read back: every file it held on a record, and no record
        holding files named for different films. {"result", "records": the records its files are on now, "files": n}."""
        ms = self.app.media_server()
        rk, library = str(row["rk"]), str(row.get("library") or "")
        files = [str(f) for f in ms.item_files(rk) or []]
        if sorted(files) != sorted(row.get("paths") or []):
            raise ValueError(M("Its files aren’t the ones shown any more ({n} now): scan again, and see what it becomes then.", n=len(files)))
        ms.split(rk)
        log(M("Split apart in Plex: {n} files, each a record of its own", n=len(files)))
        deadline = time.time() + SPLIT_WAIT
        while True:  # (read back until each file is on a record and none holds another film's, or the wait is over)
            held: dict[str, str] = {}
            for it in ms.library_items(library, 1):
                for p, _size in it.get("files") or []:
                    if p in files:
                        held[p] = str(it.get("key"))
            films: dict[str, set] = {}
            for p, k in held.items():
                films.setdefault(k, set()).add(film_of(p)["key"])
            missing = [os.path.basename(p) for p in files if p not in held]
            joined = [k for k, f in films.items() if len(f) > 1]
            if not missing and not joined:
                records = sorted(films, key=lambda k: (k != rk, k))
                log(M("Read back: its files are on {n} records now, none holding another film’s", n=len(records)))
                self.app.activity.event("tools", M("split {title} apart into {n} records", title=row.get("title") or rk, n=len(records)))
                return {"result": "done", "records": records, "files": len(files)}
            if time.time() >= deadline:
                why = (M("Plex doesn’t list {files} on any record yet", files=", ".join(missing)) if missing else
                       M("Plex still has files named for different films on one record (it matched them alike and joined them again): give each the right match, or an edition, in Plex"))
                raise ValueError(M("The split couldn’t be confirmed: {why}. Revert on this run puts the record back.", why=why))
            time.sleep(SPLIT_POLL)

    def revert_row(self, row: dict, outcome: dict, backup: dict, log) -> None:
        """The records joined into one again (Plex's Merge), from the backup the run made first, with the record's own
        metadata back (plexbackup.revert: a split is undone by a merge). With no backup (you back up yourself), joined as
        they are: its edits, poster and watched state aren't back."""
        from .. import plexbackup
        rk, title = str(row["rk"]), row.get("title") or str(row["rk"])
        if (backup.get("plex") or {}).get("id"):
            got = plexbackup.revert(self.app, backup["plex"]["id"], keys=[rk])
            if got["failed"] and not got["restored"]:
                raise ValueError(M("{title} not put back: {why}", title=title, why="; ".join(str(x) for x in got["left"])))
            log(M("{title} joined into one record again, with its own metadata back from the backup", title=title))
            for why in got["left"]:
                log(why)
            return
        recs = [str(k) for k in outcome.get("records") or []]
        if len(recs) < 2:
            raise ValueError(M("Nothing to put back for {title}.", title=title))
        keep = rk if rk in recs else recs[0]
        self.app.media_server().merge(keep, [k for k in recs if k != keep])
        log(M("{title} joined into one record again (its edits aren’t back: no backup was made)", title=title))

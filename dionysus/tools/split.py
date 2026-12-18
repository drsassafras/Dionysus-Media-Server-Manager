"""Split Apart: a film's Plex record holding files named for different films — "Das Rheingold (2008)" and "Der Ring des
Nibelungen (2009)" on one record — split so that the record keeps the files that are its film's, and each other film's
files go to a record of their own. Why: a version added to the wrong item (by a merge, or a file Plex matched alike) shows
the wrong film's poster and metadata over it, and the tools that compare records — Merge Duplicates, Sync Libraries — go
wrong on it (Plex Checks' Dissimilar file versions stops their rows, and points here).

The scan is the library's records as the data layer has them (each record's files): it asks nothing. A row is a record
whose files' names carry different titles or years (libhealth.plex_checks). Its files are grouped by the film each is
(libhealth.film_groups: named for, file_title_year; and the same file under two names — the same size and length — is
one film, whatever its names say): files of one film stay together, so only the films that differ are split apart. One group
stays on the record — with its edits, poster and watched state — the group whose film is the record's own (an id in the
file's name the record is matched to, then the record's year, then its title's words, then the most files), or the one
you choose with the card's arrow. Each other group becomes one new record, matched afresh by Plex.

Plex's own Split Apart makes a record of every version, and Plex chooses which of them keeps the record's own key, so
applying backs the record up first (plexbackup.py), splits it, reads the library back until every file is on a record
(SPLIT_WAIT), then joins each group's records into one (Plex's Merge): the kept group's onto the record itself where Plex
left it on one of them. Where Plex left the record on another group's file, the record's metadata is put on the kept
group's record from the backup, and the record left on the other file has its locks taken off, its match removed and its
metadata read afresh (its watched state can't move: Plex keeps that by record). Those joins and moves are part of the
split: they aren't backed up again, so Revert — joining every record holding only the record's files into one again, and
putting its metadata back (plexbackup.revert) — undoes all of it. A last read-back confirms each group on one record of
its own. Only this server's records, and only films' (Plex splits a show's unreliably). A record whose files are right —
one film named in two languages — is ignored on Plex Checks (or here), and it's no longer a row.
"""

import os
import re
import time
from typing import Any, ClassVar

from ..i18n import M
from ..libhealth import _TITLE, _file_rows, file_title_year, film_groups, plex_checks
from ..mediaserver import EDITS, RECORDS, SCAN, VERSIONS
from ..paging import sort_key
from . import MAX_ROWS, Tool

CHECK = "versions_named_differently"  # (Plex Checks' Dissimilar file versions: what makes a row, and what ignores one)
SPLIT_WAIT, SPLIT_POLL = 30, 3  # after a split (and after the joins): how long Plex gets to list each file where it should be


def film_of(path: str) -> dict:
    """What a file is named for, as the card says it: {"name": "Nabucco (2009)" (the name as written, its year), "key": what
    tells two films apart (file_title_year)}."""
    base = os.path.splitext(os.path.basename(path))[0]
    m = _TITLE.match(base)
    return {"name": f"{m.group('title').strip(' ._-')} ({m.group('year')})" if m else base, "key": "|".join(file_title_year(path))}


def groups_of(paths: list[str], sizes=(), durations=()) -> list[dict]:
    """A record's files grouped by the film each is (libhealth.film_groups: named for, or the same file under two names),
    in the record's order: [{"key", "film" (its first file's film), "files": [paths]}]. Files of one film stay together:
    only the groups are split apart. ``sizes``, ``durations``: each file's, in its order (where known)."""
    sizes, durations = list(sizes or []), list(durations or [])
    files = list(zip(paths, sizes, strict=True)) if len(sizes) == len(paths) else list(paths)
    out = []
    for group in film_groups(_file_rows({"files": files, "durations": durations})):
        f = film_of(group[0]["path"])
        out.append({"key": f["key"], "film": f["name"], "files": [x["path"] for x in group]})
    return out


def _words(text: str) -> set[str]:
    return set(re.sub(r"[\W_]+", " ", str(text or "")).lower().split())


def keeper(groups: list[dict], title: str = "", year: Any = "", guids=()) -> str:
    """The group that stays on the record: the one whose film is the record's own — a file's name carrying an id the
    record is matched to ({tmdb-603}, {imdb-tt0133093}), then the record's year, then the most of its title's words, then
    the most files, then the first."""
    ids = [g.replace("://", "-") for g in guids or [] if "://" in g]
    want = _words(title)

    def score(g):
        name, gy = g["key"].split("|", 1)
        have = set(name.split())
        tagged = any(i in os.path.basename(f) for f in g["files"] for i in ids)
        return (tagged, bool(gy) and gy == str(year or ""), len(want & have) / max(1, len(want | have)), len(g["files"]))
    return max(groups, key=score)["key"] if groups else ""


class SplitApart(Tool):
    """Split Apart: a film's record holding files of different films split, the record keeping its own film's files."""
    name = "split"
    title = M("Split Apart")
    page = "/split"
    applies = ("movie",)
    requires = (RECORDS, SCAN, VERSIONS, EDITS)  # (SCAN: a record's files read back, item_files, before it's split; EDITS: a record
    # Plex left on another film's file unlocked, unmatched and read afresh)
    choice_keys = ("keep_key",)  # the card's arrow: which film's files stay on the record
    options: ClassVar[list[Any]] = [
        {"id": "named", "name": M("Files named for different films on one record"), "help": M("A film’s record whose files’ names carry different titles or years (Plex Checks: Dissimilar file versions): a version added to the wrong record, most likely. The record keeps its own film’s files; each other film’s files go to a record of their own."), "kinds": ("movie",), "default": True}]
    flag_help = M("One Plex record holds files named for different films: a version added to the wrong record, most likely. Split Apart keeps the record’s own film’s files on it and moves each other film’s files to a record of their own, showing first which files go where.")
    history: ClassVar[list[Any]] = [("files", M("Files")), ("records", M("Records now")), ("films", M("Films"))]

    def block_ids(self) -> tuple[str, ...]:
        """None: a split comes before a merge — Merge Duplicates' rows wait for it (Dissimilar file versions stops them) —
        so its rows aren't stopped by a merge still to be done (MERGE_FIRST would hold both, each waiting on the other)."""
        return ()

    def merge_first(self, library: str) -> set[str]:
        """None: a split comes before a merge (Merge Duplicates' rows wait for it), so its rows aren't stopped by one."""
        return set()

    def flag_lines(self, rows):
        """Each row's line for Library Health."""
        return [M("{n} files named for {films} films on one record", n=len(r.get("paths") or []), films=len(r.get("groups") or [])) for r in rows]

    def scan(self, data) -> dict:
        """A library's films' records whose files are named for different films, each with its files grouped by film and
        the group that stays on it ("stays": its key)."""
        library = data.key
        lib = self.app.library_info(library)
        if not lib or lib.get("type") != "movie":
            raise ValueError(M("Only movie libraries have films’ records to split apart."))
        rows = []
        for rec in data.records:
            paths = [f[0] if isinstance(f, (list, tuple)) else f for f in rec.get("files") or []]
            sizes = [f[1] if isinstance(f, (list, tuple)) else 0 for f in rec.get("files") or []]
            durations = list(rec.get("durations") or [])
            if not any(c["id"] == CHECK for c in plex_checks({"files": list(zip(paths, sizes, strict=True)), "durations": durations}, {CHECK: True})):
                continue
            groups = groups_of(paths, sizes, durations)
            title = rec.get("label") or rec.get("title")
            rows.append({"id": "rec:" + rec["key"], "library": str(library), "title": title, "rk": rec["key"], "issues": ["named"],
                         "poster": rec.get("thumb") or "", "year": rec.get("year") or "", "matched": bool(rec.get("matched")), "edition": rec.get("edition") or "",
                         "paths": paths, "sizes": sizes, "durations": list(rec.get("durations") or []), "groups": groups,
                         "stays": keeper(groups, rec.get("title") or title or "", rec.get("year") or "", rec.get("guids") or [])})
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
        return {"files": len(row.get("paths") or []), "records": len(outcome.get("records") or []), "films": ", ".join(g["film"] for g in row.get("groups") or [])}

    def apply_row(self, row: dict, log) -> dict:
        """The record split apart (Plex's Split Apart), each film's files joined on one record again (Plex's Merge) — the
        kept film's on the record itself, with its metadata — then read back: each film's files on one record of their own.
        {"result", "records": the kept film's record first, then the others', "kept", "moved" (the record's metadata put on
        the kept film's record from the backup: Plex had left it on another film's file), "files": n}."""
        from .. import plexbackup
        ms = self.app.media_server()
        rk, library = str(row["rk"]), str(row.get("library") or "")
        files = [str(f) for f in ms.item_files(rk) or []]
        if sorted(files) != sorted(row.get("paths") or []):
            raise ValueError(M("Its files aren’t the ones shown any more ({n} now): scan again, and see what it becomes then.", n=len(files)))
        known = {p: (s, d) for p, s, d in zip(row.get("paths") or [], row.get("sizes") or [], row.get("durations") or [], strict=False)}
        groups = groups_of(files, [known.get(p, (0, 0))[0] for p in files], [known.get(p, (0, 0))[1] for p in files])
        want = str(row.get("keep_key") or row.get("stays") or "")
        kept = next((g for g in groups if g["key"] == want), None)
        if kept is None or len(groups) < 2:
            raise ValueError(M("Its files aren’t the ones shown any more ({n} now): scan again, and see what it becomes then.", n=len(files)))
        others = [g for g in groups if g is not kept]
        was = plexbackup.take(self.app, rk)  # (what the kept film's record is given, should Plex leave the record on another film's file)
        section = str((was or {}).get("section") or library)
        ms.split(rk)
        log(M("Split apart in Plex: {n} files, each a record of its own for now", n=len(files)))
        deadline = time.time() + SPLIT_WAIT
        while True:  # (read back until each file is on a record and none holds two films' files, or the wait is over)
            held = {p: str(it.get("key")) for it in ms.library_items(library, 1) for p, _size in it.get("files") or [] if p in files}
            missing = [os.path.basename(p) for p in files if p not in held]
            spans = [k for k in set(held.values()) if len({g["key"] for g in groups for p in g["files"] if held.get(p) == k}) > 1]
            if not missing and not spans:
                break
            if time.time() >= deadline:
                why = (M("Plex doesn’t list {files} on any record yet", files=", ".join(missing)) if missing else
                       M("Plex still has files named for different films on one record (it matched them alike and joined them again): give each the right match, or an edition, in Plex"))
                raise ValueError(M("The split couldn’t be confirmed: {why}. Revert on this run puts the record back.", why=why))
            time.sleep(SPLIT_POLL)
        recs = {g["key"]: list(dict.fromkeys(held[p] for p in g["files"])) for g in groups}
        target = {g["key"]: (rk if rk in recs[g["key"]] else recs[g["key"]][0]) for g in groups}
        moved = target[kept["key"]] != rk
        with plexbackup.unrecorded():  # (part of the split, undone with it: not backed up again)
            for g in groups:
                rest = [k for k in recs[g["key"]] if k != target[g["key"]]]
                if rest:
                    ms.merge(target[g["key"]], rest)
                    log(M("{film}: its {n} files joined on one record again", film=g["film"], n=len(g["files"])))
            if moved:
                if was is None:
                    raise ValueError(M("Plex left the record on another film’s file, and its metadata couldn’t be read to move it. Revert on this run puts the record back."))
                plexbackup.give(self.app, was, target[kept["key"]], section)
                log(M("Plex left the record on another film’s file: its metadata put on {film}’s record from the backup (its watched state can’t move)", film=kept["film"]))
                if rk in held.values():
                    locks = {f"{f}.locked": 0 for f in was.get("locked") or [] if f in plexbackup.EDIT_FIELDS}
                    if locks:
                        ms.edit(section, 1, rk, locks)
                    ms.unmatch(rk)
                    ms.refresh(rk)
                    log(M("The record left on another film’s file unlocked, unmatched and read afresh, to be matched as its own film"))
        deadline = time.time() + SPLIT_WAIT
        while True:  # (each film's files on its one record, every record a different one)
            held = {p: str(it.get("key")) for it in ms.library_items(library, 1) for p, _size in it.get("files") or [] if p in files}
            wrong = [g["film"] for g in groups if any(held.get(p) != target[g["key"]] for p in g["files"])]
            if not wrong and len(set(target.values())) == len(groups):
                break
            if time.time() >= deadline:
                raise ValueError(M("The split couldn’t be confirmed: Plex doesn’t have {films} each on a record of its own yet. Revert on this run puts the record back.", films=", ".join(wrong)))
            time.sleep(SPLIT_POLL)
        records = [target[kept["key"]]] + [target[g["key"]] for g in others]
        log(M("Read back: {film} on the record, {n} other films each on a record of their own", film=kept["film"], n=len(others)))
        self.app.activity.event("tools", M("split {title} apart into {n} records", title=row.get("title") or rk, n=len(records)))
        return {"result": "done", "records": records, "kept": target[kept["key"]], "moved": moved, "files": len(files)}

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

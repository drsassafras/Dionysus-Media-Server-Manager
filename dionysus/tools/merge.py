"""Merge Duplicates: the same film (or show) on several Plex records, made versions of one record
with Plex's own Merge, which keeps the record's metadata — its edits, poster, collections, watched
state — while the others' are lost. Why: a copy added before the other was matched, a second file in
another folder, a re-added film — each ends up as a record of its own, with its own poster and
history, and twice in every list.

Which files are one film is the file checks' to say, not this tool's: the very same file is libhealth._same_file
(the one finder of it, for The same file on different items too: a link, or a copy with the same size and running
time and the same bytes at both ends), and the files that are one film are libhealth.film_groups (the one finder
of it, for Dissimilar file naming and Split Apart). Two records are the same film when they hold the very same
file, whatever they're matched to — or when they share a match, or, unmatched, when their files are named for the
same title and year — and their running times agree (LEN_PCT / LEN_SECS: a little leeway for a different frame
rate or cut of the credits; two films that merely share a title and year differ by more) — and they're the same
edition (a Director's Cut and the theatrical cut are two records on purpose), unless their files are the very
same file. A match or a name never joins records whose files film_groups calls different films (a record matched
to the wrong film still holds its own film's file): merged, they'd be one record Dissimilar file naming flags, and
Split Apart would take apart again. The record kept is the one with the most edited
fields, then the most files, then the oldest. Only this server's records: a merge changes nothing on
the library's mirror (no file is touched), so its own duplicates are its own matter — or Sync Libraries', which
merges them there when this server's edits win (tools/sync.py: one item here, several there).
"""

import os
import re
from typing import Any, ClassVar

from ..i18n import M
from ..libdata import link_of
from ..libhealth import _file_rows, _same_file, file_title_year, film_groups
from ..mediaserver import RECORDS, VERSIONS
from ..paging import sort_key
from ..sync import _compare_pair, side
from . import MAX_ROWS, Tool

TOP_TYPE = {"movie": 1, "show": 2}  # the records that get duplicated: films, and shows
LEN_PCT, LEN_SECS = 4, 30  # running times may differ this much (whichever is more) and still be one film
WHAT = {"grouping": False, "matches": True, "edits": True, "art": True, "collections": True, "editions": True}


def group_key(rec: dict) -> str | None:
    """What makes two records the same film: their match; unmatched, the title and year their files
    are named for (or Plex's)."""
    if rec.get("matched") and rec.get("guid"):
        return "guid:" + rec["guid"]
    files = rec.get("files") or []
    if files:
        f = files[0][0] if isinstance(files[0], (list, tuple)) else files[0]
        title, year = file_title_year(f)
    else:
        title, year = (rec.get("title") or "").strip().lower(), ""
    year = year or str(rec.get("year") or "")
    return f"name:{title}|{year}" if title else None


def file_rows(rec: dict, file_of=None) -> list[dict]:
    """A record's files as the file checks take them (libhealth._file_rows: {"path", "size", "duration"}), each with
    what the data layer read of it on disk ({"ino", "dev", "local"}: ``file_of(path)``, where known), so the very same
    file is told as the file checks tell it — one inode, or the same bytes at both ends."""
    rows = _file_rows(rec)
    if file_of is not None:
        for r in rows:
            got = file_of(r["path"]) or {}
            r.update({k: got[k] for k in ("ino", "dev", "local") if got.get(k)})
    return rows


def same_file(a: list[dict], b: list[dict]) -> bool:
    """Whether two records hold the very same file (libhealth._same_file, the file checks' finder of it). ``a``, ``b``:
    their file_rows."""
    return any(_same_file(x, y) for x in a for y in b)


def one_film(rows: list[dict]) -> bool:
    """Whether files are all one film, as the file checks say (libhealth.film_groups: Dissimilar file naming's and Split
    Apart's finder) — what a match or a name may join, so a merge never makes a record those would take apart."""
    return len(film_groups(rows)) <= 1


def plain_title(rec: dict) -> str:
    """A record's title as Plex has it, lower-cased and without punctuation."""
    return re.sub(r"[\W_]+", " ", str(rec.get("title") or "")).strip().lower()


_PART = re.compile(r"\b(?:part|pt|vol|volume|chapter|book)\s*(\d+|[ivx]+|one|two|three|four|five)\b")
_NUMBER = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10",
           "one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}


def parts(rec: dict) -> set[str]:
    """Which part of a work in parts a record is — "Part 1", "Pt. II", "Vol 2" — from its files' names (what
    is merged), or Plex's title when no file names one: a record matched or titled for the wrong part
    still holds the part its file is."""
    def of(text):
        text = re.sub(r"[\W_]+", " ", str(text)).lower()
        return {_NUMBER.get(n, n.lstrip("0") or "0") for n in _PART.findall(text)}
    named = set()
    for f in rec.get("files") or []:
        named |= of(os.path.basename(f[0] if isinstance(f, (list, tuple)) else f))
    return named or of(rec.get("title") or "")


def other_parts(a: dict, b: dict) -> bool:
    """Two records of different parts of one work (Henry IV Part 1 and Part 2): never one film."""
    pa, pb = parts(a), parts(b)
    return bool(pa and pb and not pa & pb)


def duplicates(a: dict, b: dict, ra: list[dict] | None = None, rb: list[dict] | None = None) -> bool:
    """Whether two records of one group are one film: their files one film (one_film), running times that agree, the
    same edition, and the same title — two records matched to one entry yet titled apart were told apart on purpose: a
    work released in parts, Henry IV Part 1 and Part 2, each its own record — unless they hold the very same file.
    ``ra``, ``rb``: their file_rows (made here without what's on disk when not given)."""
    ra, rb = file_rows(a) if ra is None else ra, file_rows(b) if rb is None else rb
    if same_file(ra, rb):
        return True
    if not one_film(ra + rb):
        return False
    if other_parts(a, b):
        return False
    if plain_title(a) and plain_title(b) and plain_title(a) != plain_title(b):
        return False
    da, db = [d for d in a.get("durations") or [] if d], [d for d in b.get("durations") or [] if d]
    if da and db:
        la, lb = max(da), max(db)
        if abs(la - lb) > max(LEN_SECS * 1000, max(la, lb) * LEN_PCT / 100):
            return False
    return (a.get("edition") or "") == (b.get("edition") or "")


def keep_rank(rec: dict) -> tuple:
    """How a record ranks to be kept: the most locked fields, then the most files, then the oldest."""
    key = rec.get("key") or "0"
    return (len(rec.get("locked") or []), len(rec.get("files") or []), -int(key) if str(key).isdigit() else 0)


def clusters(recs: list[dict], file_of=None) -> list[tuple[str, list[dict]]]:
    """A library's records gathered into the films that are on more than one record: [(why, records)],
    why "file" (they hold the very same file), "matched" (the same match) or "named" (unmatched, named
    for the same title and year) — union-find over the pairs that are duplicates(). ``file_of``: a file's
    row in the data layer by its path (file_rows), so the very same file is told by its inode or bytes too."""
    rows = [file_rows(r, file_of) for r in recs]
    parent = list(range(len(recs)))
    why: dict[int, str] = {}
    grouped = {i: [i] for i in range(len(recs))}  # (each group's records, by its root)

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j, how):
        ri, rj = find(i), find(j)
        if ri != rj:
            # a match or a name joins two groups only if no two of their records are different parts: a part's
            # copies, each on a record, mustn't be pulled in with the other part's by one record titled for the wrong one
            if how != "file" and any(other_parts(recs[x], recs[y]) for x in grouped[ri] for y in grouped[rj]):
                return
            # …nor two groups whose files, together, the file checks call different films (one_film): a record matched
            # to the wrong film, holding another film's file, mustn't pull it in by its match
            if how != "file" and not one_film([f for x in grouped[ri] + grouped[rj] for f in rows[x]]):
                return
            parent[ri] = rj
            grouped[rj] += grouped.pop(ri)
        if how == "file" or rj not in why:
            why[rj] = how
    # the same file on two records: by size (then the running time), whatever they're matched to
    by_size: dict[int, list] = {}
    for i in range(len(recs)):
        for f in rows[i]:
            if f["size"]:
                by_size.setdefault(f["size"], []).append(i)
    for same in by_size.values():
        for a in range(len(same)):
            for b in range(a + 1, len(same)):
                i, j = same[a], same[b]
                if i != j and same_file(rows[i], rows[j]):
                    union(i, j, "file")
    # the same match, or the same name: with running times that agree, and the same edition
    groups: dict[str, list] = {}
    for i, r in enumerate(recs):
        k = group_key(r)
        if k:
            groups.setdefault(k, []).append(i)
    for k, members in groups.items():
        for a in range(len(members)):
            for b in range(a + 1, len(members)):
                i, j = members[a], members[b]
                if duplicates(recs[i], recs[j], rows[i], rows[j]):
                    union(i, j, "matched" if k.startswith("guid:") else "named")
    out: dict[int, list] = {}
    for i, r in enumerate(recs):
        out.setdefault(find(i), []).append(r)
    return [(why.get(root, "named"), c) for root, c in out.items() if len(c) > 1]


class MergeDuplicates(Tool):
    """Merge Duplicates: records of the same title made one."""
    name = "merge"
    choice_keys = ("keep_key",)  # the arrow on the page: which record is kept
    scan_version = 3  # (rows hold whole records now, as Sync Libraries shows them; the scan says the mirror, for the box before Apply)
    # a record whose versions are named for different films (Plex Checks: Dissimilar file naming): a file on the wrong
    # record, most likely — merged, it would be folded in for good, so the row is held until it's split apart, or ignored there
    blocking_checks = ("versions_named_differently",)

    title = M("Merge Duplicates")
    page = "/merge"
    applies = ("movie", "tv")
    requires = (RECORDS, VERSIONS)
    options: ClassVar[list[Any]] = [{"id": "file", "name": M("The same file on two records"), "help": M("Two records hold the very same file — a link, or a copy in another folder with the same size and running time — whatever each is matched to."), "kinds": ("movie", "tv"), "default": True},
               {"id": "matched", "name": M("Two records with the same match"), "help": M("Two records Plex matched to the same film or show, with running times that agree, the same edition, and files named for one film (as Dissimilar file naming tells them): a record matched to the wrong film isn’t pulled in by its match."), "kinds": ("movie", "tv"), "default": True},
               {"id": "named", "name": M("Unmatched records named alike"), "help": M("Two unmatched records whose files are named for the same title and year, with running times that agree."), "kinds": ("movie", "tv"), "default": True}]
    flag_help = M("The same film or show on several Plex records (the same match, or files named for the same title and year): twice in every list, two posters, watched on one but not the other. Merge Duplicates makes them one record with versions, keeping its edits, poster and watched state.")

    def flag_lines(self, rows):
        """Each row's line for Library Health."""
        return [M("{n} records of {title}: {why}", n=len(r.get("others") or []) + 1, title=r.get("title") or "", why={"identical": M("the very same file"), "matched": M("the same match"), "named": M("named for the same title and year")}.get(r.get("why") or "", r.get("why") or "")) for r in rows]

    def scan(self, data) -> dict:
        """A library scanned for records of the same file, match, or title and year."""
        library = data.key
        lib = self.app.library_info(library)
        if not lib or lib.get("type") not in TOP_TYPE:
            raise ValueError(M("Only movie and TV libraries have records to merge."))
        recs = data.records
        rows = []
        found = clusters(recs, lambda path: data.file(self.app.map_path(path)))
        for i, (why, cluster) in enumerate(found):
            if i % 20 == 0:
                self.step(i, len(found))
            cluster.sort(key=keep_rank, reverse=True)
            keep, others = cluster[0], cluster[1:]
            kinds: list[str] = []
            changes: list[dict] = []
            for o in others:  # what the folded records have that the kept one hasn't: lost in the merge
                _compare_pair(o, keep, WHAT, lambda kind, _a, frm, to, _b=None, kinds=kinds, changes=changes: (kinds.append(kind) if kind not in kinds else None, changes.append({"kind": kind, "from": str(frm), "to": str(to)})))
            linked = []  # files of these records that are links: merging them is unsafe until each is a file of its own
            for rec in cluster:
                for path, _ in rec.get("files") or []:
                    k, n, _t = link_of(data.file(self.app.map_path(path)))
                    if k:
                        linked.append({"name": os.path.basename(path), "kind": k, "links": n})
            rows.append({"id": "rec:" + keep["key"], "library": str(library), "title": keep.get("label") or keep.get("title"), "rks": [r["key"] for r in cluster],
                         "why": why, "issues": [why], "keep": side(keep), "others": [side(o) for o in others], "kinds": kinds, "changes": changes, "linked": linked})
        rows.sort(key=lambda r: sort_key(r["title"]))
        return {"library": str(library), "rows": rows[:MAX_ROWS], "total": len(rows), "records": len(recs),
                "mirror": self.mirrored(library)}  # (what the page says before Apply: how a mirror's records follow, if they can)

    history: ClassVar[list[Any]] = [("merged", M("Records merged")), ("kept", M("Record kept")), ("why", M("Why"))]

    def history_row(self, row: dict, outcome: dict) -> dict:
        """A row as its history shows it."""
        chosen = str(row.get("keep_key") or (row.get("keep") or {}).get("key") or "")
        kept = next((r for r in [row.get("keep")] + list(row.get("others") or []) if r and str(r.get("key")) == chosen), row.get("keep") or {})
        return {"merged": int(outcome.get("merged") or 0) + 1, "kept": kept.get("label") or kept.get("title") or chosen,
                "why": {"identical": M("the very same file"), "matched": M("the same match"), "named": M("named for the same title and year")}.get(row.get("why") or "", row.get("why") or "")}

    def plex_keys(self, rows: list[dict]) -> list[str]:
        """The Plex records the rows change, to back up first."""
        return [str(k) for r in rows for k in r.get("rks") or []]

    def revert_row(self, row: dict, outcome: dict, backup: dict, log) -> None:
        """The kept record split apart again (Plex's Split Apart): records of their own — and, from the backup of the records
        the run made first (plexbackup.py), each given its own metadata back. With no such backup, matched afresh: the
        folded ones' own edits are gone with the merge."""
        from .. import plexbackup
        chosen = str(row.get("keep_key") or row["keep"]["key"])
        if (backup.get("plex") or {}).get("id"):
            got = plexbackup.revert(self.app, backup["plex"]["id"], keys=[chosen])
            if got["failed"] and not got["restored"]:
                raise ValueError(M("{title} not put back: {why}", title=row.get("title") or chosen, why="; ".join(got["left"])))
            log(M("{title} split into records of its own again, each with its own metadata back from the backup", title=row.get("title") or chosen))
            for why in got["left"]:
                log(why)
            return
        self.app.media_server().split(chosen)
        log(M("{title} split into records of its own again (the folded records’ edits aren’t back: Plex matches them afresh)", title=row.get("title") or chosen))

    def apply_row(self, row: dict, log) -> dict:
        """A row applied: the others merged into the record chosen to keep."""
        records = [row["keep"]] + list(row.get("others") or [])
        chosen = str(row.get("keep_key") or row["keep"]["key"])  # (the arrow on the page: another record kept instead)
        keep = next((r for r in records if str(r["key"]) == chosen), row["keep"])
        others = [r["key"] for r in records if r is not keep]
        self.app.media_server().merge(keep["key"], others)
        log(M("{n} records merged into {title}", one="{n} record merged into {title}", n=len(others), title=keep["label"]))
        self.app.activity.event("tools", M("merged {n} records into {title}", n=len(others) + 1, title=keep["label"]))
        return {"result": "done", "merged": len(others)}

"""Organize Folders: a film's files moved into a folder of their own, named as Plex recommends —
``Title (Year)``, with ``{edition-…}`` for an edition and, only when two films share a title and
year, ``{tmdb-…}`` to tell them apart. Loose files (in the library folder itself) by default; with
Clean Up, folders holding one film whose name doesn't carry its title and year are renamed too (a
folder the user named, with the title and year in it, is left as it is).

Plex never loses anything: each file is given its new path first (a hard link: the same file, no
copying), Plex asked to scan the new folder, and — once it lists the new path — the record it made for
it merged into the original (keeping its edits, poster, watched state), then the old path removed and
Plex asked to scan again. Sidecar files (subtitles, artwork) move along. With a mirror, the
synced folder carries the change there, and the same merge is done there once its Plex has the new
path (tick: followed until it has).

Audiobooks, on a server that keeps a book by its folder (FOLDER_ITEMS: Audiobookshelf), are looked at the way that server
groups files into books (its scanner: the first folder down holding an audio file is one book, everything under it with it,
a ``CD 1`` or ``Disc 2`` subfolder its own; Author/Series/Title read from the path). Three fixes, each a row:

* **layout** — a book whose path doesn't name it (or a loose file in the library folder): to ``Author/Series/Book N -
  Title`` (``Author/Title`` with no series), from the book's own details. A path that already names its author, series and
  title as the server reads them is left as it is, however it's written.
* **join** — one book split across folders (``Part 1``, ``Part 2`` under one folder: a book each): the parts made ``Disc 1``,
  ``Disc 2``, so the folder above is the one book.
* **separate** — books lumped into one (audio files in a folder above other books' folders: the server makes one book of
  them all): each folder under it a book of its own again.

These rows are found and counted, and flagged on Library Health; moving them isn't built yet (apply_row says so).
"""

import os
import re
import time
from typing import Any, ClassVar

from ..i18n import M
from ..libhealth import file_title_year
from ..mediaserver import BOOKS, FOLDER_ITEMS, RECORDS, SCAN, VERSIONS, MediaServerError
from ..paging import sort_key
from . import MAX_ROWS, Tool

WAIT, POLL = 600, 10  # how long Plex gets to list a moved file, checked every POLL seconds
MIRROR_SCAN_EVERY, MIRROR_GIVE_UP = 15 * 60, 3 * 86400
SIDECAR = (".srt", ".ass", ".ssa", ".sub", ".idx", ".sup", ".vtt", ".nfo", ".jpg", ".jpeg", ".png", ".tbn", ".xml", ".txt")
_BAD = re.compile(r'[\\/:*?"<>|]+')
DISC = re.compile(r"^(cd|dis[ck])\s*\d{1,3}$", re.I)   # (a book's subfolder the server takes as part of it: its scanner's own rule)
PART = re.compile(r"^(?:part|pt\.?)\s*(\d{1,3})$", re.I)   # (a folder that is one part of a book, and nothing else)
BOOK_KINDS = ("loose_book", "layout", "join", "separate")


def clean(s: str) -> str:
    """A name fit for a folder: the characters file systems refuse replaced, spaces tidied."""
    s = _BAD.sub(" ", s or "").replace("…", "").strip(" .")
    return re.sub(r"\s+", " ", s)


def folder_name(rec: dict) -> str:
    """A film's folder name: its title, (year) and edition."""
    title = clean(rec.get("title") or "")
    name = f"{title} ({rec['year']})" if rec.get("year") else title
    if rec.get("edition"):
        name += " {edition-" + clean(rec["edition"]).replace("{", "").replace("}", "") + "}"
    return name


def id_tag(rec: dict) -> str:
    """A film's id tag for its folder name ({tmdb-…}, {imdb-…} or {tvdb-…}), or ""."""
    for g in rec.get("guids") or []:
        site, _, ident = g.partition("://")
        if site in ("tmdb", "imdb", "tvdb") and ident:
            return "{" + site + "-" + ident + "}"
    return ""


def _named_for(folder: str, rec: dict) -> bool:
    """Whether a folder's name carries the record's title and year (named by hand, and uniquely)."""
    ft, fy = file_title_year(folder)
    rt, _ = file_title_year(f"{rec.get('title') or ''} ({rec.get('year') or ''})")
    return bool(ft) and ft == rt and (not rec.get("year") or fy == str(rec["year"]))


# ------------------------------------------------------------ audiobooks (a book is its folder)
_SEQ = re.compile(r"^(?P<label>vol\.? |volume |book )?(?P<seq>\d{0,3}(?:\.\d{1,2})?)(?P<dot>\.?)(?: (?P<suffix>.*))?$", re.I)
_YEAR = re.compile(r"^ *\(?[0-9]{4}\)? * - *(.+)")
_ASIN = re.compile(r"^(.*?)\s*\[[A-Z0-9]{10}\]\s*$")
_NARRATOR = re.compile(r"^(.*) \{.*\}$")
_SERIES = re.compile(r"^(.*?)(?:\s+#(\S+))?$")


def _norm(s: str) -> str:
    """A name as two are compared: case, accents' marks aside, and everything but letters and digits left out."""
    return "".join(c for c in (s or "").casefold() if c.isalnum())


def book_series(book: dict) -> tuple[str, str]:
    """A book's first series and its number in it ("" each where it has none; a number the server couldn't read back
    from a folder name, "1-3" say, left out)."""
    for x in book.get("series") or []:
        m = _SERIES.match(str(x).strip())
        if m and m.group(1).strip():
            seq = m.group(2) or ""
            return m.group(1).strip(), seq if re.fullmatch(r"\d{1,3}(\.\d{1,2})?", seq) else ""
    return "", ""


def book_folder(book: dict) -> str:
    """Where a book belongs, within its library folder: ``Author/Series/Book N - Title``, ``Author/Title`` with no series
    — its first author, first series and title, as the server reads them back from a path. "" without an author or title."""
    authors = [a for a in book.get("authors") or [] if str(a).strip()]
    title = clean(str(book.get("title") or "")).replace("{", "").replace("}", "").strip(" .-")
    author = clean(str(authors[0])) if authors else ""
    if not author or not title:
        return ""
    series, seq = book_series(book)
    series = clean(series)
    if not series:
        return f"{author}/{title}"
    return f"{author}/{series}/" + (f"Book {seq} - {title}" if seq else title)


def read_path(rel: str) -> dict:
    """What the server reads from a book's folder (its path within the library folder), as its scanner does: the last folder
    the title (its ASIN, {narrator}, series number and year taken off it), the one above it the series when there are two
    more above, and the next the author. {"author", "series", "title"} ("" where the path says none)."""
    parts = [p for p in rel.split("/") if p]
    title = parts.pop() if parts else ""
    series = parts.pop() if len(parts) > 1 else ""
    author = parts.pop() if parts else ""
    m = _ASIN.match(title)
    title = m.group(1) if m else title
    m = _NARRATOR.match(title)
    title = m.group(1) if m else title
    if series:
        bits = title.split(" - ")
        for i, b in enumerate(bits):
            m = _SEQ.match(b)
            if m and not (m["suffix"] and not (m["label"] or m["dot"])):   # ("101 Dalmatians" a title; "101. Dalmatians" number 101)
                bits[i] = m["suffix"] or ""
                bits = [x for x in bits if x]
                break
        title = " - ".join(bits)
    m = _YEAR.match(title)
    title = m.group(1) if m else title
    return {"author": author, "series": series, "title": title.strip()}


def named_for(rel: str, book: dict) -> bool:
    """Whether a book's folder already names it as the server reads it: its author (one of the path's names), its series
    (where it has one) and its title (or its title with a subtitle after it) — however each is written."""
    got = read_path(rel)
    authors = [_norm(str(a)) for a in book.get("authors") or [] if str(a).strip()]
    if not got["author"] or not authors or authors[0] not in _norm(got["author"]):
        return False
    series, _seq = book_series(book)
    if series and _norm(got["series"]) != _norm(series):
        return False
    have, want = _norm(got["title"]), _norm(str(book.get("title") or ""))
    return bool(want) and (have == want or have.startswith(want))


def book_place(rels: list[str]) -> tuple[str, list[str]] | None:
    """Where the server has a book, from its files' paths within the library folder: (its folder — "" for a file loose
    in the library folder — and the subfolders under it that aren't its own CD or Disc folders: other books lumped into
    it). None where the files don't make one book of one folder."""
    dirs = sorted({os.path.dirname(r) for r in rels}, key=lambda d: (d.count("/") if d else -1, d))
    if not dirs:
        return None
    base = dirs[0]
    if base == "":
        return ("", []) if len(rels) == 1 and dirs == [""] else None
    subs = set()
    for d in dirs[1:]:
        if not d.startswith(base + "/"):
            return None
        rest = d[len(base) + 1:]
        if "/" in rest or not DISC.match(rest):
            subs.add(rest.split("/")[0])
    return base, sorted(subs, key=sort_key)


class OrganizeFolders(Tool):
    """Organize Folders: each film in a folder of its own, named for it; each audiobook in Author/Series/Title."""
    name = "folders"
    title = M("Organize Folders")
    page = "/folders"
    applies = ("movie", "audio")
    requires = (RECORDS, SCAN, VERSIONS)   # (each film's record read, its new folder scanned, the record it makes merged back)
    requires_by_kind: ClassVar[dict[str, tuple[str, ...]]] = {"audio": (BOOKS, FOLDER_ITEMS)}   # (each book's details read; a folder moved keeps its book)
    options: ClassVar[list[Any]] = [{"id": "loose", "name": M("Loose files into folders of their own"), "help": M("A film in the library folder itself rather than in a folder of its own: Plex matches it less reliably, and its subtitles and artwork have nowhere to belong. It’s moved into a folder named as Plex recommends; its sidecars go with it."), "kinds": ("movie",), "default": True},
               {"id": "books", "name": M("Books into Author/Series/Title folders"), "help": M("A book whose folders don’t name its author, series and title, or a book loose in the library folder: Audiobookshelf reads a book’s author, series and title from its folders, so a book in the wrong place can come up with the wrong ones. It’s moved to <code>Author/Series/Book 1 - Title</code> (<code>Author/Title</code> with no series), named from the book’s own details. A folder that already names them, however it’s written, is left as it is."), "kinds": ("audio",), "default": True},
               {"id": "join", "name": M("Join a book split across folders"), "help": M("A book in <code>Part 1</code> and <code>Part 2</code> folders is two books to Audiobookshelf. Its parts become <code>Disc 1</code> and <code>Disc 2</code>, which Audiobookshelf takes as one book. Listening progress on the parts doesn’t carry over to the joined book."), "kinds": ("audio",), "default": True},
               {"id": "separate", "name": M("Separate books lumped together"), "help": M("Audio files in a folder above other books’ folders (an author’s folder, say) make Audiobookshelf take everything under it as one book. The files of the book itself move into a folder of their own, so each folder under it is a book again. The book keeps its progress; the books separated out start fresh."), "kinds": ("audio",), "default": True},
               {"id": "rename", "name": M("Clean up folder names too"), "help": M("Folders that already hold one film are looked at: one whose name doesn’t carry the film’s title and year — <code>movie.2010.1080p</code>, say, or a folder named for another film — is renamed to <code>Title (Year)</code>, everything in it moving along. A folder you named with the title and year in it is left as it is."), "kinds": ("movie",), "default": False}]
    flag_help = M("A film loose in the library folder rather than in a folder of its own, or (with Clean up folder names) a folder not named for its film: Plex matches a film by its folder as much as by its file name, and a folder of its own is where subtitles, artwork and a second version belong. An audiobook whose folders don’t name its author, series and title, split across Part folders, or lumped in with other books: Audiobookshelf makes one book of each folder, and reads its details from the path. Organize Folders moves and renames without the server losing anything.")

    def flag_lines(self, rows):
        """Each row's line for Library Health."""
        def line(r):
            k, folder = r.get("kind"), r.get("folder") or ""
            if k == "loose":
                return M("{file} is loose in the library folder: to {folder}", file=os.path.basename((r.get("moves") or [{}])[0].get("from") or ""), folder=folder)
            if k == "loose_book":
                return M("{file} is loose in the library folder: to {folder}", file=os.path.basename(r.get("from_folder") or ""), folder=folder)
            if k == "layout":
                return M("Folder {old} doesn’t name its book: to {folder}", old=r.get("from_folder") or "", folder=folder)
            if k == "join":
                return M("{title} is split across {n} folders in {folder}: joined as one book", title=r.get("title") or "", n=len(r.get("parts") or []), folder=folder)
            if k == "separate":
                return M("{folder} holds {n} other books’ folders: each a book of its own again", one="{folder} holds another book’s folder: a book of its own again", folder=r.get("from_folder") or "", n=len(r.get("subs") or []))
            return M("Folder {old} isn’t named for its film: to {folder}", old=r.get("from_folder") or "", folder=folder)
        return [line(r) for r in rows]

    def not_applicable(self, library: str) -> M | None:
        """A podcast library: its episodes are in their podcast's folder already."""
        if (self.app.library_info(library) or {}).get("media") == "podcast":
            return M("Podcasts aren’t organized: each podcast’s episodes are in its folder already.")
        return None

    # ------------------------------------------------------------ the plan
    def scan(self, data) -> dict:
        """A film library scanned: its loose files and the folders not named for their film."""
        library = data.key
        lib = self.app.library_info(library)
        if lib and lib.get("kind") == "audio":
            return self._scan_books(data, lib)
        if not lib or lib.get("type") != "movie":
            raise ValueError(M("Only movie libraries are organized: TV and music have folder layouts of their own."))
        recs = data.records
        roots = sorted((loc.rstrip("/") for loc in lib.get("locations") or []), key=len, reverse=True)
        named: dict[str, list] = {}
        for r in recs:
            named.setdefault(folder_name(r).lower(), []).append(r)
        target = {}
        for rs in named.values():
            for r in rs:
                tag = id_tag(r) if len(rs) > 1 else ""
                target[r["key"]] = folder_name(r) + (" " + tag if tag else "")
        by_key = {r["key"]: r for r in recs}
        folder_recs: dict[tuple, set] = {}
        rows = []
        for i, r in enumerate(recs):
            if i % 50 == 0:
                self.step(i, len(recs))
            for path, _size in r.get("files") or []:
                root = next((x for x in roots if path.startswith(x + "/")), None)
                if not root:
                    continue
                rel = path[len(root) + 1:]
                if "/" in rel:
                    folder_recs.setdefault((root, rel.split("/")[0]), set()).add(r["key"])
                    continue
                to = f"{root}/{target[r['key']]}"
                moves = [{"from": path, "to": f"{to}/{os.path.basename(path)}", "media": True}]
                moves += [{"from": f"{root}/{n}", "to": f"{to}/{n}", "media": False} for n in self._sidecars(data, root, os.path.basename(path))]
                rows.append({"id": "loose:" + path, "library": str(library), "kind": "loose", "issues": ["loose"], "title": r.get("label") or r.get("title"), "rk": r["key"],
                             "ptitle": r.get("title") or "", "guid": r.get("guid") or "", "thumb": r.get("thumb"), "poster": r.get("thumb") or "", "root": root,
                             "folder": target[r["key"]], "moves": moves})
        if True:  # folders whose names don't carry the title and year (the "rename" switch says whether they're live)
            for (root, top), keys in folder_recs.items():
                if len(keys) != 1:
                    continue  # (several films in one folder: not a film's own folder)
                r = by_key[next(iter(keys))]
                want = target[r["key"]]
                if top == want or _named_for(top, r):
                    continue
                old = f"{root}/{top}"
                names = self._listing(data, old)
                moves = [{"from": f"{old}/{n}", "to": f"{root}/{want}/{n}", "media": any(f"{old}/{n}" == p for p, _ in r["files"])} for n in names]
                if not any(m["media"] for m in moves):
                    continue
                rows.append({"id": "folder:" + old, "library": str(library), "kind": "rename", "issues": ["rename"], "title": r.get("label") or r.get("title"), "rk": r["key"],
                             "ptitle": r.get("title") or "", "guid": r.get("guid") or "", "thumb": r.get("thumb"), "poster": r.get("thumb") or "", "root": root,
                             "from_folder": top, "folder": want, "moves": moves})
        rows.sort(key=lambda x: (x["kind"] != "loose", sort_key(x["title"])))
        there = self.mirror(library)
        return {"library": str(library), "rows": rows[:MAX_ROWS], "total": len(rows), "records": len(recs),
                "folders": len(folder_recs), "mirror": {"name": self.mirror_name(library)} if there is not None else None}

    def _scan_books(self, data, lib: dict) -> dict:
        """An audiobook library scanned (the server's books as the data layer read them, each with its files): the books
        whose folder doesn't name them, those split across Part folders, and those other books are lumped into."""
        library = str(data.key)
        out: dict = {"library": library, "rows": [], "total": 0, "records": None, "folders": 0, "mirror": None, "books": True}
        bk = data.books
        if not bk:
            out["why"] = "error" if data.errors.get("books") else "reading"
            out["error"] = data.errors.get("books") or ""
            return out
        books_here = list(bk.get("here") or [])
        roots = sorted((loc.rstrip("/") for loc in lib.get("locations") or []), key=len, reverse=True)
        placed = []   # (book, root, its folder, lumped subfolders)
        for i, b in enumerate(books_here):
            if i % 50 == 0:
                self.step(i, len(books_here))
            paths = [str(p) for p, _size in b.get("files") or []]
            root = next((x for x in roots if paths and all(p.startswith(x + "/") for p in paths)), None)
            if not root:
                continue
            got = book_place([p[len(root) + 1:] for p in paths])
            if got is not None:
                placed.append((b, root, got[0], got[1]))
        rows: list[dict] = []
        common = lambda b, root: {"library": library, "title": b.get("title") or "", "rk": str(b.get("key") or ""), "thumb": b.get("thumb") or "",  # noqa: E731
                                  "poster": b.get("thumb") or "", "root": root}
        # one book split across Part folders: each part a book of its own under one folder
        parts: dict[tuple, list] = {}
        for b, root, base, subs in placed:
            m = PART.match(os.path.basename(base)) if base and not subs else None
            if m and "/" in base:
                parts.setdefault((root, os.path.dirname(base)), []).append((int(m.group(1)), base, b))
        bases = {(root, base) for _b, root, base, _s in placed}
        joined = set()
        for (root, parent), got in parts.items():
            if len(got) < 2 or (root, parent) in bases or len({n for n, _base, _b in got}) != len(got):
                continue   # (one part alone, a book in the folder above already, or two parts of one number: not one book's parts)
            got.sort(key=lambda x: x[0])
            first = got[0][2]
            rows.append(dict(common(first, root), id="join:" + f"{root}/{parent}", kind="join", issues=["join"], rks=[str(b.get("key") or "") for _n, _base, b in got],
                             folder=parent, parts=[{"from": base, "to": f"{parent}/Disc {n}", "book": b.get("title") or ""} for n, base, b in got]))
            joined.update(str(b.get("key") or "") for _n, _base, b in got)
        taken = {f"{root}/{base}".casefold() for _b, root, base, _s in placed}
        for b, root, base, subs in placed:
            key = str(b.get("key") or "")
            if key in joined:
                continue
            if subs:
                own = clean(str(b.get("title") or "")).replace("{", "").replace("}", "").strip(" .-")
                if own and own.casefold() not in {x.casefold() for x in subs}:   # (its own files into a folder of its own, named for it)
                    rows.append(dict(common(b, root), id="separate:" + f"{root}/{base}", kind="separate", issues=["separate"], folder=f"{base}/{own}", from_folder=base, subs=subs))
                continue
            want = book_folder(b)
            if not want:
                continue   # (no author or title to name its folder by)
            if base == "":
                rel = os.path.basename(str((b.get("files") or [[""]])[0][0]))
                if f"{root}/{want}".casefold() in taken:
                    continue
                rows.append(dict(common(b, root), id="loose:" + f"{root}/{rel}", kind="loose_book", issues=["books"], folder=want, from_folder=rel,
                                 moves=[{"from": f"{root}/{rel}", "to": f"{root}/{want}/{rel}", "media": True}]))
                continue
            if named_for(base, b) or f"{root}/{want}".casefold() in taken:
                continue   # (named for it already, however it's written; or another book is where it would go)
            rows.append(dict(common(b, root), id="layout:" + f"{root}/{base}", kind="layout", issues=["books"], folder=want, from_folder=base,
                             inside=want.startswith(base + "/"), moves=[{"from": f"{root}/{base}", "to": f"{root}/{want}", "media": True}]))
        order = {"separate": 0, "join": 1, "loose_book": 2, "layout": 3}
        rows.sort(key=lambda x: (order.get(x["kind"], 9), sort_key(x["title"])))
        out.update(rows=rows[:MAX_ROWS], total=len(rows), records=len(books_here), folders=len(bases))
        return out

    def _sidecars(self, data, root: str, media_name: str) -> list[str]:
        """Files next to a loose film that belong to it (its subtitles, artwork): the same stem (from the folder tree as gathered)."""
        stem = os.path.splitext(media_name)[0]
        names = data.names_in(self.app.map_path(root))
        return sorted(n for n in names if n != media_name and n.startswith(stem) and n.lower().endswith(SIDECAR))

    def _listing(self, data, folder: str) -> list[str]:
        """A film's folder's files, with their paths within it (a subfolder's too), from the folder tree as gathered."""
        return data.listing(self.app.map_path(folder))

    def needed_bytes(self, rows: list[dict]) -> int:
        """The space Apply needs: none (the files are hard links)."""
        return 0  # (hard links: nothing written; a file system without them copies, said when it happens)

    history: ClassVar[list[Any]] = [("what", M("What was done")), ("folder", M("Folder")), ("files", M("Files"))]

    def history_row(self, row: dict, outcome: dict) -> dict:
        """A row as its history shows it."""
        if row.get("kind") in BOOK_KINDS:
            return {"what": M("Book moved"), "folder": row.get("folder") or "", "files": len(row.get("moves") or row.get("parts") or row.get("subs") or [])}
        return {"what": M("Loose file moved") if row.get("kind") == "loose" else M("Folder renamed"), "folder": row.get("folder") or "",
                "files": len(row.get("moves") or [])}

    def plex_keys(self, rows: list[dict]) -> list[str]:
        """The Plex records the rows change, to back up first."""
        return [str(r["rk"]) for r in rows if r.get("rk") and r.get("kind") not in BOOK_KINDS]  # (the record the new one is merged into; a book: no Plex record)

    def revert_row(self, row: dict, outcome: dict, backup: dict, log) -> None:
        """Each file given its old path again (a link: the same file), the new path removed, Plex asked to scan both folders."""
        for mv in row["moves"]:
            self.file_action("link", self.app.map_path(mv["to"]), to=self.app.map_path(mv["from"]))
        for mv in row["moves"]:
            self.file_action("unlink", self.app.map_path(mv["to"]), to=self.app.map_path(mv["from"]))
        log(M("{n} files back at their old paths", one="{n} file back at its old path", n=len(row["moves"])))
        try:
            plex = self.app.media_server()
            for folder in sorted({os.path.dirname(mv["from"]) for mv in row["moves"]} | {f"{row['root']}/{row['folder']}"}):
                plex.scan(row["library"], folder)
        except Exception as e:  # noqa: BLE001
            log(M("Plex wasn’t asked to scan: {why}", why=str(e)))

    # ------------------------------------------------------------ doing it
    def apply_row(self, row: dict, log) -> dict:
        """A row applied: each file linked at its new path, the old one removed, Plex asked to scan."""
        if row.get("kind") in BOOK_KINDS:
            raise ValueError(M("Moving books isn’t built yet: Organize Folders shows what it would do, and nothing was moved."))
        library, rk, moves = row["library"], row["rk"], row["moves"]
        plex = self.app.media_server()
        for mv in moves:
            self.file_action("link", self.app.map_path(mv["from"]), to=self.app.map_path(mv["to"]))
        log(M("{n} files given their new path in {folder} (the same files: nothing copied)", one="{n} file given its new path in {folder} (the same file: nothing copied)",
              n=len(moves), folder=row["folder"]))
        new_folder = f"{row['root']}/{row['folder']}"
        plex.scan(library, new_folder)
        media = {mv["to"] for mv in moves if mv["media"]}
        holders = self._wait_for(plex, library, row["ptitle"], media)
        if not holders:
            for mv in moves:  # undone: the new paths removed again, the old ones untouched
                try:
                    self.file_action("unlink", self.app.map_path(mv["to"]), to=self.app.map_path(mv["from"]))
                except ValueError:
                    pass
            raise ValueError(M("Plex didn’t list the new folder within {n} minutes: the new paths were removed again and nothing changed.", n=WAIT // 60))
        log(M("Plex lists the new path"))
        new_keys = sorted({k for k in holders.values() if k != rk})
        if new_keys:
            plex.merge(rk, new_keys)
            log(M("Plex made a new record for it: merged into the original (its edits, poster and watched state kept)"))
        for mv in moves:
            self.file_action("unlink", self.app.map_path(mv["from"]), to=self.app.map_path(mv["to"]))
        old_folders = sorted({os.path.dirname(mv["from"]) for mv in moves})
        for folder in old_folders:
            plex.scan(library, folder)
        try:
            plex.empty_trash(library)
        except MediaServerError:
            pass
        log(M("The old paths removed, and Plex asked to scan again"))
        self.app.activity.event("tools", M("{title} moved into {folder}", title=row["title"], folder=row["folder"]))
        there = self.mirror(library)
        if there is not None:
            with self.lock:
                self.extra.setdefault("pending", []).append({"library": library, "title": row["title"], "folder": row["folder"], "at": time.time(), "scanned": 0.0,
                                                            "old": [mv["from"] for mv in moves if mv["media"]], "new": sorted(media)})
            log(M("{name}: followed until its Plex has the new path (its synced folder brings the files)", name=self.mirror_name(library)))
        return {"result": "done", "moved": len(moves), "merged": bool(new_keys)}

    def _wait_for(self, plex, library: str, title: str, paths: set) -> dict:
        """Until Plex lists every one of ``paths``: {path: the record holding it}."""
        deadline = time.time() + WAIT
        while True:
            try:
                recs = plex.items_titled(library, 1, title)
            except MediaServerError:
                recs = []
            got = {p: r["key"] for r in recs for p, _ in r.get("files") or [] if p in paths}
            if len(got) == len(paths):
                return got
            if time.time() >= deadline:
                return {}
            time.sleep(POLL)

    # ------------------------------------------------------------ the mirror, followed
    def waiting(self) -> bool:
        """Whether moves wait for the mirror to follow."""
        return bool(self.extra.get("pending"))

    def tick(self) -> None:
        """The mirror's moves followed up: each one waiting checked again."""
        other, now, changed = self.app.mirrors, time.time(), False
        for e in list(self.extra.get("pending") or []):
            there = self.mirror(e["library"])
            if there is None:
                continue
            try:
                idx = other.index(there, fresh=True)
                new = [c for p in e["new"] for c in other.paths_there(e["library"], p, there) if c in idx]
                old = [c for p in e["old"] for c in other.paths_there(e["library"], p, there) if c in idx]
                if new:
                    keep = {idx[c] for c in old}
                    extra = {idx[c] for c in new} - keep
                    if keep and extra:
                        k = min(keep)
                        other.run(there.server, lambda c, k=k, extra=extra: c.merge(k, sorted(extra)))
                        self.app.activity.event("tools", M("{title}: its new record on {name} merged into the old one", title=e["title"], name=self.mirror_name(e["library"])))
                    if not old:
                        self._done(e, M("{name} has it at its new path", name=self.mirror_name(e["library"])) if keep or not extra else
                                   M("{name} has it at its new path, as a new record (the old one had gone first)", name=self.mirror_name(e["library"])))
                        changed = True
                        continue
                if now - e["scanned"] >= MIRROR_SCAN_EVERY:
                    e["scanned"] = now
                    other.run(there.server, lambda c, there=there, e=e: c.scan(there.key, next(iter(other.paths_there(e["library"], e["new"][0], there)), "").rsplit("/", 1)[0]))
                    changed = True
                if now - e["at"] > MIRROR_GIVE_UP and not e.get("stuck"):
                    e["stuck"] = True
                    changed = True
            except MediaServerError as err:
                e["note"] = str(err)
                changed = True
        if changed:
            self.save()

    def _done(self, e: dict, how: str) -> None:
        with self.lock:
            self.extra["pending"] = [x for x in self.extra.get("pending") or [] if x is not e]
            self.results.append({"result": "done", "id": "mirror:" + e["folder"], "title": e["title"], "at": time.time(), "steps": [how], "mirror": True})

    def stuck(self) -> list[dict]:
        """The moves the mirror hasn't followed in time."""
        return [dict(e) for e in self.extra.get("pending") or [] if e.get("stuck")]

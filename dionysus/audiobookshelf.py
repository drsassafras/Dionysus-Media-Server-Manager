"""Audiobookshelf as a media server of the layer (mediaserver.py): audiobooks and podcasts, their files read ahead as
music's are.

A book is the layer's album and each of its audio files a track: the book's id is the album's (``parent_rating_key``),
a file's the book's with the file's own id after it (``<book>:<ino>``), the first author's the artist's — so Prefetch's
ladder for music (the next track, the rest of the album, the artist's other albums) is the next file of the book, the
rest of it, and the author's other books. A podcast is an album too, its episodes the tracks, oldest first.

What's playing (/api/sessions/open, an admin's to ask) is told in the book's time, across all its files; here it's
made the file that's playing and how far into that file, which is what the cache goes by. The server doesn't say that
something is paused: a session it hasn't heard from in a while is taken as paused.

What it gives of the layer: the core, the play order (album_tracks, artist_albums), POSTERS (a book's cover) and BOOKS
(its books' details, read and set: Sync Audiobooks — each written through its own editor's call, so it keeps them over a
rescan as it keeps its editor's; never into the audio files) and FOLDER_ITEMS (a book is its folder — the first folder down
that holds an audio file, its CD or Disc subfolders with it — and a folder renamed on disk keeps its book, found again by
the folder's inode at the next scan: its id, progress and edits with it; Organize Folders' books). Not SCAN — it watches its folders itself, and has no scan
of one folder to ask for — nor RECORDS, VERSIONS, EDITS, PREFS or MIRRORS: the tools built on those count "doesn't apply"
here, the standard way. It holds no id of its own for the
install; the oldest library's stands for it (ping).
"""

import re
import time
from typing import ClassVar

from . import mediaserver
from .i18n import M
from .mediaserver import BACKUPS, BOOKS, FOLDER_ITEMS, POSTERS, Library, MediaFile, MediaServerError, Session
from .restserver import RestServer, kbps_of, local_address, number, quoted

PAGE_SIZE = 200   # a page of a library's listing (ids only: the files come with the batch)
BATCH = 100       # items asked whole at once
QUIET_MS = 90_000  # a session not heard from for this long is paused (a player reports every few seconds while it plays)
TRANSCODE = 2     # the server's playMethod for a transcoded stream
COVER = re.compile(r"/api/items/[0-9a-fA-F-]{1,64}/cover(\?ts=\d{1,20})?")


def seconds_ms(seconds) -> int:
    """The server's seconds (a fraction and all) as milliseconds."""
    try:
        return int(float(seconds or 0) * 1000)
    except (TypeError, ValueError):
        return 0


def tracks_of(item: dict) -> list[dict]:
    """A book's or podcast's audio files in the order they play: [{"rating_key", "title", "path", "size", "kbps",
    "duration_ms", "start_ms" (where it starts in the book's time; a podcast's episode: 0), "episode" (its id, a
    podcast's)}]. A book's files the server left out of it (excluded) aren't among them."""
    media = item.get("media") or {}
    out = []
    if item.get("mediaType") == "podcast":
        eps = sorted((e for e in media.get("episodes") or [] if (e.get("audioFile") or {}).get("metadata")), key=lambda e: (number(e.get("publishedAt")), number(e.get("index"))))
        rows = [(e["audioFile"], str(e.get("title") or ""), str(e.get("id") or "")) for e in eps]
    else:
        files = sorted((f for f in media.get("audioFiles") or [] if not f.get("exclude") and f.get("metadata")), key=lambda f: number(f.get("index")))
        rows = [(f, "", "") for f in files]
    start = 0
    for f, title, episode in rows:
        meta = f.get("metadata") or {}
        if not meta.get("path"):
            continue
        size, length = number(meta.get("size")), seconds_ms(f.get("duration"))
        out.append({"rating_key": f"{item.get('id', '')}:{f.get('ino', '')}", "title": title or str(meta.get("filename") or ""), "path": str(meta["path"]), "size": size,
                    "kbps": kbps_of(f.get("bitRate"), size, length), "duration_ms": length, "start_ms": 0 if episode else start, "episode": episode})
        start += length
    return out


def title_of(item: dict) -> str:
    """A book's or podcast's title."""
    return str(((item.get("media") or {}).get("metadata") or {}).get("title") or "")


def book_of(item: dict) -> dict:
    """A library item as books.py has a book: its Fiction or Non-fiction a genre there (books.genres_in); its abridged
    switch "not said" when it's off — off is what every book has until it's set."""
    from . import books
    meta = (item.get("media") or {}).get("metadata") or {}
    genres, fiction = books.genres_in([str(g) for g in meta.get("genres") or []])
    names = lambda xs: [str(x.get("name") if isinstance(x, dict) else x or "") for x in xs or [] if (x.get("name") if isinstance(x, dict) else x)]  # noqa: E731
    return {"key": str(item.get("id") or ""), "title": str(meta.get("title") or ""), "authors": names(meta.get("authors")), "narrators": [str(n) for n in meta.get("narrators") or [] if n],
            "genres": genres, "tags": [str(t) for t in (item.get("media") or {}).get("tags") or [] if t], "description": str(meta.get("description") or ""),
            "publisher": str(meta.get("publisher") or ""), "year": str(meta.get("publishedYear") or ""), "date": str(meta.get("publishedDate") or ""),
            "abridged": True if meta.get("abridged") else None, "fiction": fiction,
            "series": [(str(x.get("name") or "") + (f" #{x['sequence']}" if x.get("sequence") else "")) if isinstance(x, dict) else str(x) for x in meta.get("series") or []],
            "isbn": str(meta.get("isbn") or ""), "asin": str(meta.get("asin") or ""), "language": str(meta.get("language") or ""),
            "files": [(t["path"], t["size"]) for t in tracks_of(item)], "thumb": cover_of(item), "edited": [], "unsaid": [] if meta.get("abridged") else ["abridged"],
            "all_genres": [str(g) for g in meta.get("genres") or []]}  # (as they are: where edit_book keeps its Fiction's spelling)


def cover_of(item: dict) -> str:
    """The server's cover for a book or podcast (a path on it, with a stamp that changes when the item does), or ""."""
    if not item.get("id") or not (item.get("media") or {}).get("coverPath"):
        return ""
    return f"/api/items/{item['id']}/cover?ts={number(item.get('updatedAt'))}"


@mediaserver.register
class AudiobookshelfClient(RestServer):
    """A client for an Audiobookshelf server's API."""
    kind = "audiobookshelf"
    poster_path = COVER
    product = "Audiobookshelf"
    capabilities = frozenset((POSTERS, BOOKS, FOLDER_ITEMS, BACKUPS))
    ports = (30067, 13378)   # TrueNAS's Audiobookshelf app's web port, then its own
    # As released it serves plain http alone, so its key may go so on the home network, once asked. One that answers https
    # (behind a reverse proxy, or a build that serves it itself, with a certificate of its own made) is found at https first
    # (App.find_server) and held to its pinned certificate like every keyed service (Trust This Certificate): the switch
    # is then never needed.
    plain_http_ok = True
    metadata_search = True   # its Match tab can be given Dionysus's providers (bookmatch.py): find_book, metadata_providers, provider_search
    CALLS: ClassVar[dict[str, str]] = {"the server's status": "/status", "the libraries": "/api/libraries", "a library's items": "/api/libraries/{library}/items?limit=1&minified=1",
             "an item": "/api/items/{item}?expanded=1", "what's playing": "/api/sessions/open"}
    OPEN = ("/status",)

    @classmethod
    def key_steps(cls, url: str) -> M | None:
        """Its API Keys page (2.26 and later: Settings, then API Keys, an admin's alone): a key acting for an admin, since
        only an admin is told what's playing; with no expiry (its "Expires in (seconds)" left empty: none, the server's
        ApiKeyController); shown once, when it's made."""
        return M("In Audiobookshelf, sign in as an admin and open Settings, then API Keys ({page}). Press Add API Key and name it Dionysus. Leave “Expires in (seconds)” empty, so the key never expires, and keep Enable on. Under “Act on behalf of user”, choose an admin or the root user (on a new install, root is the only one; only an admin is told what’s playing), then press Submit. Copy the key at once, since it’s shown only once, and paste it under API key or token below.",
                 page=(url.rstrip("/") + "/config/api-keys") if url else "/config/api-keys")

    def _auth(self) -> tuple[str, str]:
        """The key: a bearer token (an API key, or a user's token on a release before those)."""
        return "Authorization", f"Bearer {self.key}"

    # --------------------------------------------------------------- server
    def identity(self) -> dict:
        """Is an Audiobookshelf answering here? Works without the key. It holds no id of its own to give ("machine_id":
        ""): ping has what stands for one."""
        start = time.monotonic()
        try:
            info = self._json("/status", auth=False)
        except MediaServerError as e:
            if e.code or "JSON" in str(e):
                raise MediaServerError(M("Something answered at {url}, but it isn’t {server}", url=self.url, server=self.product), e.code) from None
            raise
        took = int((time.monotonic() - start) * 1000)
        if not isinstance(info, dict) or info.get("app") != "audiobookshelf":
            raise MediaServerError(M("Something answered at {url}, but it isn’t {server}", url=self.url, server=self.product))
        return {"version": str(info.get("serverVersion") or ""), "machine_id": "", "ms": took}

    def ping(self) -> dict:
        """The server's identity and how long it took to answer (with the key: the key is tried). Its ``machine_id`` is
        its oldest library's id — the one key of the install's own that stays wherever it's reached."""
        start = time.monotonic()
        libs = self._libraries()
        took = int((time.monotonic() - start) * 1000)
        oldest = min(libs, key=lambda d: number(d.get("createdAt")), default={})
        return {"name": self.product, "version": self.identity()["version"], "machine_id": str(oldest.get("id") or ""), "ms": took}

    def _sample(self, name: str) -> str | None:
        """Something to try a call on: the first library, the first item of one."""
        for lib in self._libraries():
            if name == "library":
                return str(lib.get("id") or "") or None
            got = self._json(f"/api/libraries/{quoted(lib.get('id'))}/items", {"limit": 1, "minified": 1}) or {}
            for item in got.get("results") or []:
                return str(item.get("id") or "") or None
        return None

    def _libraries(self) -> list[dict]:
        got = self._json("/api/libraries") or {}
        return [d for d in (got.get("libraries") if isinstance(got, dict) else None) or [] if isinstance(d, dict) and d.get("id")]

    def libraries(self) -> list[Library]:
        """The server's libraries: each an "artist" one of audio, books and podcasts alike — which, its ``media`` says
        (the server's mediaType: "book" or "podcast"), so Prefetch reads ahead in the library's own terms."""
        return [Library(key=str(d["id"]), title=str(d.get("name") or ""), type="artist", kind="audio",
                        locations=[f["fullPath"] for f in d.get("folders") or [] if f.get("fullPath")], changed=str(d.get("lastUpdate") or d.get("lastScan") or ""),
                        media=str(d.get("mediaType") or "") if d.get("mediaType") in ("book", "podcast") else "")
                for d in self._libraries()]

    def _whole(self, ids: list[str]) -> list[dict]:
        """Items whole (with their files), in the order asked."""
        out: dict[str, dict] = {}
        for i in range(0, len(ids), BATCH):
            got = self._json("/api/items/batch/get", method="POST", body={"libraryItemIds": ids[i:i + BATCH]}) or {}
            out.update({str(item.get("id")): item for item in got.get("libraryItems") or [] if isinstance(item, dict)})
        return [out[i] for i in ids if i in out]

    def _item(self, item_id: str) -> dict | None:
        """One item whole, or None if the server has none such."""
        try:
            got = self._json(f"/api/items/{quoted(item_id)}", {"expanded": 1})
        except MediaServerError as e:
            if e.code in (400, 404):
                return None
            raise
        return got if isinstance(got, dict) else None

    def library_files(self, lib: Library, limit: int | None = None) -> list[MediaFile]:
        """Every audio file in a library with its bitrate: the library's items listed (paged), then asked whole a batch
        at a time — a listing leaves the files out."""
        out: list[MediaFile] = []
        page = 0
        while limit is None or len(out) < limit:
            got = self._json(f"/api/libraries/{quoted(lib.key)}/items", {"limit": PAGE_SIZE, "page": page, "minified": 1}) or {}
            ids = [str(i["id"]) for i in got.get("results") or [] if isinstance(i, dict) and i.get("id")]
            for item in self._whole(ids):
                meta = (item.get("media") or {}).get("metadata") or {}
                tracks = tracks_of(item)
                for t in tracks:
                    title = title_of(item) if len(tracks) == 1 and not t["episode"] else " · ".join(x for x in (title_of(item), t["title"]) if x)
                    out.append(MediaFile(t["path"], t["kbps"], t["size"], lib.kind or "audio", lib.title, lib.key, cover_of(item),
                                         bool(meta.get("asin") or meta.get("isbn") or meta.get("itunesId")), title, t["rating_key"], t["duration_ms"],
                                         item=str(item.get("id") or ""), item_title=title_of(item)))
            page += 1
            if len(ids) < PAGE_SIZE or page * PAGE_SIZE >= number(got.get("total"), page * PAGE_SIZE + 1):
                break
        return out[:limit] if limit else out

    # -------------------------------------------------------------- BOOKS
    def books(self, section_key: str, pause=None) -> list[dict]:
        """A library's books (book_of; a podcast library's none): listed a page at a time, then asked whole a batch at a time."""
        out: list[dict] = []
        page = 0
        while True:
            got = self._json(f"/api/libraries/{quoted(section_key)}/items", {"limit": PAGE_SIZE, "page": page, "minified": 1}) or {}
            ids = [str(i["id"]) for i in got.get("results") or [] if isinstance(i, dict) and i.get("id")]
            out += [book_of(item) for item in self._whole(ids) if item.get("mediaType") == "book"]
            page += 1
            if len(ids) < PAGE_SIZE or page * PAGE_SIZE >= number(got.get("total"), page * PAGE_SIZE + 1):
                return out

    def book(self, key: str) -> dict | None:
        """One book, read now."""
        item = self._item(key)
        return book_of(item) if item and item.get("mediaType") == "book" else None

    def find_book(self, title: str, author: str = "") -> dict | None:
        """The book whose title (and author, where given) is closest to these, among every book library's own search,
        if one is close enough: {"id", "duration": seconds, "narrators", "cover": its cover's path or ""} — for
        bookmatch.py's score."""
        from .bookmatch import clean_name, clean_title, similarity
        want_t, want_a = clean_title(title), clean_name(author)
        best, best_score = None, 0.8
        for lib in self._libraries():
            if lib.get("mediaType") != "book":
                continue
            got = self._json(f"/api/libraries/{quoted(lib['id'])}/search", {"q": title[:200], "limit": 10}) or {}
            for hit in (got.get("book") if isinstance(got, dict) else None) or []:
                item = (hit or {}).get("libraryItem") if isinstance(hit, dict) else None
                meta = ((item or {}).get("media") or {}).get("metadata") or {}
                if not item or not meta.get("title"):
                    continue
                names = [str(a.get("name") or "") for a in meta.get("authors") or [] if isinstance(a, dict)]
                t = similarity(want_t, clean_title(str(meta["title"])))
                a = max((similarity(want_a, clean_name(n)) for n in names), default=0.0) if want_a else 1.0
                s = 0.7 * t + 0.3 * a
                if s > best_score:
                    best, best_score = item, s
        if not best:
            return None
        media = best.get("media") or {}
        length = float(media.get("duration") or 0) or sum(t["duration_ms"] for t in tracks_of(best)) / 1000   # (its total, else its files': a book scanned without one)
        return {"id": str(best.get("id") or ""), "duration": length,
                "narrators": [str(n) for n in (media.get("metadata") or {}).get("narrators") or [] if n], "cover": cover_of(best)}

    def metadata_providers(self) -> list[str]:
        """The providers its Match tab offers for books (its own, and custom ones: "custom-…")."""
        got = self._json("/api/search/providers") or {}
        books = ((got.get("providers") or {}).get("books") if isinstance(got, dict) else None) or []
        return [str(p["value"]) for p in books if isinstance(p, dict) and p.get("value")]

    def provider_search(self, provider: str, title: str, author: str = "") -> list[dict]:
        """One provider's results for a title, as its Match tab gets them."""
        params = {"provider": provider, "title": title[:500]}
        if author:
            params["author"] = author[:500]
        got = self._json("/api/search/books", params)
        return [r for r in got if isinstance(r, dict)] if isinstance(got, list) else []

    def edit_book(self, section_key: str, key: str, values: dict) -> None:
        """A book's fields set through the server's own editor's call (PATCH /api/items/<id>/media: it saves them in its
        database and its metadata.json, never in the audio files): a list given whole; Fiction or Non-fiction among its genres."""
        from . import books
        now = self.book(key)
        if now is None:
            raise MediaServerError(M("{server} has no book {key} now.", server=self.product, key=key), 404)
        meta: dict = {}
        for f, name in (("title", "title"), ("description", "description"), ("publisher", "publisher"), ("year", "publishedYear")):
            if f in values:
                meta[name] = str(values[f] or "") or None
        if "year" in values and values.get("date") and str(values["date"])[:4] == str(values["year"]):
            meta["publishedDate"] = str(values["date"])
        if "narrators" in values:
            meta["narrators"] = books.merged(values["narrators"])
        if "genres" in values or "fiction" in values:
            meta["genres"] = books.genres_out(now["all_genres"], values.get("genres", now["genres"]), values.get("fiction", now["fiction"]))
        if "abridged" in values:   # (its switch off: "not said" — what None is here)
            meta["abridged"] = bool(values["abridged"])
        body: dict = {"metadata": meta} if meta else {}
        if "tags" in values:
            body["tags"] = books.merged(values["tags"])
        if body:
            self._json(f"/api/items/{quoted(key)}/media", method="PATCH", body=body)

    # -------------------------------------------------------------- BACKUPS
    # (an admin's alone, as the key is: its Settings, then Backups. Each one is its database with every item's metadata and
    # cover, zipped; past "Backups to keep", making one deletes its oldest, whoever made it — BackupManager.runBackup)
    @staticmethod
    def _backup_of(b: dict) -> dict:
        return {"id": str(b.get("id") or ""), "at": float(b.get("createdAt") or 0) / 1000, "size": int(b.get("fileSize") or 0)}

    def backups(self) -> list[dict]:
        """Its backups (GET /api/backups), the oldest first."""
        got = self._json("/api/backups") or {}
        return sorted((self._backup_of(b) for b in got.get("backups") or [] if isinstance(b, dict) and b.get("id")), key=lambda b: b["at"])

    def make_backup(self) -> dict:
        """A backup made now (POST /api/backups: answered once it's written): the newest it lists after."""
        before = {b["id"] for b in self.backups()}
        got = self._json("/api/backups", method="POST", body={}) or {}
        made = sorted((self._backup_of(b) for b in got.get("backups") or [] if isinstance(b, dict) and b.get("id") and str(b["id"]) not in before), key=lambda b: b["at"])
        if not made:
            raise MediaServerError(M("{server} made no backup.", server=self.product), 500)
        return made[-1]

    def remove_backup(self, backup_id: str) -> None:
        """A backup deleted (DELETE /api/backups/<id>)."""
        self._json(f"/api/backups/{quoted(backup_id)}", method="DELETE")

    def backups_kept(self) -> int:
        """Its "Backups to keep" (its server settings, as signing in reads them: POST /api/authorize)."""
        got = self._json("/api/authorize", method="POST", body={}) or {}
        return int(((got.get("serverSettings") or {}).get("backupsToKeep")) or 2)

    def keep_backups(self, n: int) -> None:
        """Its "Backups to keep" set (PATCH /api/settings)."""
        self._json("/api/settings", method="PATCH", body={"backupsToKeep": int(n)})

    # -------------------------------------------------------------- playback
    def sessions(self) -> list[Session]:
        """What's playing on the server now: each open session as the file that's playing and how far into it."""
        try:
            got = self._json("/api/sessions/open") or {}
        except MediaServerError as e:
            if e.code in (403, 404):  # (the server's answer to a user who isn't an admin)
                raise MediaServerError(M("{server} only tells an admin what’s playing: use the API key of an admin user.", server=self.product), e.code) from None
            raise
        out = []
        now = time.time() * 1000
        items: dict[str, dict | None] = {}
        for s in got.get("sessions") or []:
            item_id = str(s.get("libraryItemId") or "") if isinstance(s, dict) else ""
            if not item_id:
                continue
            if item_id not in items:
                items[item_id] = self._item(item_id)
            item = items[item_id]
            if not item:
                continue
            tracks = tracks_of(item)
            at = seconds_ms(s.get("currentTime"))
            if s.get("episodeId"):
                playing = next((t for t in tracks if t["episode"] == s["episodeId"]), None)
            else:  # (the book's time: the file it falls in — the last one when it's at the very end)
                playing = next((t for t in tracks if t["start_ms"] <= at < t["start_ms"] + t["duration_ms"]), tracks[-1] if tracks else None)
            if playing is None:
                continue
            device = s.get("deviceInfo") or {}
            author = next(iter(((item.get("media") or {}).get("metadata") or {}).get("authors") or []), {})
            out.append(Session(
                session_key=str(s.get("id") or ""),
                rating_key=playing["rating_key"],
                type="track",
                title=str(s.get("displayTitle") or title_of(item)),
                grandparent_title=str(s.get("displayAuthor") or author.get("name") or ""),
                grandparent_rating_key=str(author.get("id") or ""),
                season=None,
                episode=None,
                view_offset_ms=max(0, min(at - playing["start_ms"], playing["duration_ms"])),
                duration_ms=playing["duration_ms"],
                kbps=playing["kbps"],
                files=[(playing["path"], playing["size"])],
                player=str(device.get("deviceName") or device.get("clientName") or s.get("mediaPlayer") or ""),
                state="playing" if now - number(s.get("updatedAt"), int(now)) < QUIET_MS else "paused",
                local=local_address(str(device.get("ipAddress") or "")),
                transcoding=s.get("playMethod") == TRANSCODE,
                credits_start_ms=None,
                library_key=str(s.get("libraryId") or item.get("libraryId") or ""),
                parent_rating_key=item_id,
                poster=cover_of(item),
            ))
        return out

    # -------------------------------------------------------------- the play order
    def album_tracks(self, album_rating_key: str) -> list[dict]:
        """A book's files (a podcast's episodes) in the order they play."""
        item = self._item(album_rating_key)
        return [{"rating_key": t["rating_key"], "title": t["title"], "duration_ms": t["duration_ms"], "files": [(t["path"], t["size"])]} for t in tracks_of(item or {})]

    def artist_albums(self, artist_rating_key: str) -> list[str]:
        """The ids of an author's books, in the server's order."""
        try:
            got = self._json(f"/api/authors/{quoted(artist_rating_key)}", {"include": "items"}) or {}
        except MediaServerError as e:
            if e.code in (400, 404):
                return []
            raise
        return [str(i["id"]) for i in got.get("libraryItems") or [] if isinstance(i, dict) and i.get("id")]

    # -------------------------------------------------------------- POSTERS
    def image(self, path: str, limit: int = 32 * 1024 * 1024) -> bytes:
        """A cover the server keeps (its path from MediaFile.poster), as it has it."""
        if not COVER.fullmatch(path):
            raise MediaServerError(M("{server} returned HTTP {code} for {path}", server=self.product, code="404", path=path), 404)
        data = self._request(path, {"raw": 1}, accept="image/*")
        if len(data) > limit:
            raise MediaServerError(M("{server}’s poster is too large ({size})", server=self.product, size=f"{len(data) // (1024 * 1024)} MB"))
        return data

    def thumb(self, path: str, width: int = 120, height: int = 180) -> bytes:
        """A small copy of a cover, made by the server: for lists."""
        if not COVER.fullmatch(path):
            raise MediaServerError(M("{server} returned HTTP {code} for {path}", server=self.product, code="404", path=path), 404)
        return self._request(path, {"width": width, "format": "jpeg"}, accept="image/*")

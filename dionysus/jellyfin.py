"""Jellyfin and Emby as media servers of the layer (mediaserver.py): one client for the API the two share, and what
each does its own way.

Emby and Jellyfin (a fork of it) answer the same paths with the same JSON — the libraries (/Library/VirtualFolders),
their items with each file's path, size and bitrate (/Items), what's playing with its position (/Sessions) — and differ
in a few things, each one method here: how the key is sent (Jellyfin: the Authorization header, the only way its
releases still take one; Emby: X-Emby-Token), how the server says which it is (/System/Info/Public), and where the
credits start (Jellyfin: its media segments; Emby: a chapter marked as such).

What they give of the layer: the core, the play order (a show's episodes, an album's tracks, an artist's albums, a
film's collections), SCAN (a changed folder reported: /Library/Media/Updated) and POSTERS. Not RECORDS, VERSIONS, EDITS,
PREFS or MIRRORS: the tools built on Plex's records count "doesn't apply" with these servers, the standard way.

The names: an item's Id is its ``rating_key``, a library's ItemId its ``key``; a library's ``type`` is said in the
layer's words (movie, show, artist — a library of audiobooks is an artist's too: albums of tracks), whatever the server
calls it, so the rest of the app reads one vocabulary. Times are the server's ticks (100 ns), made milliseconds here.
"""

import re
import time
from typing import ClassVar

from . import mediaserver
from .i18n import M
from .mediaserver import POSTERS, SCAN, Library, MediaFile, MediaServerError, Session
from .restserver import CLIENT, RestServer, kbps_of, local_address, number, quoted

TICKS_PER_MS = 10_000
PAGE_SIZE = 500
# a library's CollectionType, as the layer says it (Library.type): the kind of each follows (KIND_OF)
LIBRARY_TYPES = {"movies": "movie", "tvshows": "show", "music": "artist", "books": "artist"}
KIND_OF = {"movie": "movie", "show": "tv", "artist": "audio"}
# the playable items of a library of each type (/Items' IncludeItemTypes)
LEAVES = {"movie": "Movie", "show": "Episode", "artist": "Audio,AudioBook"}
SESSION_TYPES = {"Movie": "movie", "Episode": "episode", "Audio": "track", "AudioBook": "track"}
FIELDS = "Path,MediaSources,ProviderIds"
POSTER = re.compile(r"/Items/[0-9A-Za-z-]{1,64}/Images/Primary(\?tag=[0-9A-Za-z]{1,64})?")
_credits: dict[tuple[str, str], int | None] = {}  # {(server address, item): where its credits start}: asked once an item


def ms(ticks) -> int:
    """The server's ticks as milliseconds."""
    return number(ticks) // TICKS_PER_MS


def files_of(item: dict) -> list[tuple[str, int, int]]:
    """An item's files as (path, size, kbps): each version it has on disk (its media sources that are files), else its
    own path."""
    out = []
    for src in item.get("MediaSources") or []:
        if src.get("Path") and (src.get("Protocol") or "File") == "File":
            size = number(src.get("Size"))
            out.append((src["Path"], size, kbps_of(src.get("Bitrate"), size, ms(src.get("RunTimeTicks") or item.get("RunTimeTicks")))))
    if not out and item.get("Path"):
        size = number(item.get("Size"))
        out.append((item["Path"], size, kbps_of(item.get("Bitrate"), size, ms(item.get("RunTimeTicks")))))
    return out


def title_of(item: dict) -> str:
    """How an item is named: a movie "Title (year)", an episode "Show · S01E05", a track "Album · Track"."""
    name = item.get("Name") or ""
    if item.get("Type") == "Episode":
        season, episode = item.get("ParentIndexNumber"), item.get("IndexNumber")
        if item.get("SeriesName") and season is not None and episode is not None:
            return f"{item['SeriesName']} · S{number(season):02d}E{number(episode):02d}"
        return " · ".join(x for x in (item.get("SeriesName") or "", name) if x)
    if item.get("Type") in ("Audio", "AudioBook"):
        return " · ".join(x for x in (item.get("Album") or "", name) if x)
    return f"{name} ({item['ProductionYear']})" if item.get("ProductionYear") else name


def poster_of(item: dict) -> str:
    """The server's poster for an item (a path on it, with the tag that changes when the poster does): a movie's own, an
    episode's show's, a track's album's — or "" when it has none."""
    if item.get("Type") == "Episode" and item.get("SeriesId") and item.get("SeriesPrimaryImageTag"):
        return f"/Items/{item['SeriesId']}/Images/Primary?tag={item['SeriesPrimaryImageTag']}"
    if item.get("AlbumId") and item.get("AlbumPrimaryImageTag"):
        return f"/Items/{item['AlbumId']}/Images/Primary?tag={item['AlbumPrimaryImageTag']}"
    tag = (item.get("ImageTags") or {}).get("Primary")
    return f"/Items/{item['Id']}/Images/Primary?tag={tag}" if tag and item.get("Id") else ""


@mediaserver.register
class JellyfinClient(RestServer):
    """A client for a Jellyfin server's API."""
    kind = "jellyfin"
    poster_path = POSTER
    product = "Jellyfin"
    capabilities = frozenset((SCAN, POSTERS))
    ports = (30013, 8096)   # TrueNAS's Jellyfin app's web port, then its own
    CALLS: ClassVar[dict[str, str]] = {"the server itself": "/System/Info", "the server's identity": "/System/Info/Public", "the libraries": "/Library/VirtualFolders",
             "what's playing": "/Sessions", "a library's items": "/Items?ParentId={library}&Recursive=true&Limit=1",
             "an item": "/Items?Ids={item}&Fields=Path,MediaSources", "a show's episodes": "/Shows/{show}/Episodes?Limit=1"}
    OPEN = ("/System/Info/Public",)

    def _auth(self) -> tuple[str, str]:
        """Jellyfin's key: in the Authorization header, the one way every release of it takes."""
        return "Authorization", f'MediaBrowser Client="{CLIENT}", Device="{CLIENT}", DeviceId="dionysus", Version="1", Token="{self.key}"'

    def _is_this(self, info: dict) -> bool:
        """Whether a server's public word about itself is a Jellyfin's."""
        return bool(info.get("Id")) and "jellyfin" in str(info.get("ProductName") or "").lower()

    # --------------------------------------------------------------- server
    def identity(self) -> dict:
        """Is a server of this kind answering here? Works without the key."""
        start = time.monotonic()
        try:
            info = self._json("/System/Info/Public", auth=False)
        except MediaServerError as e:
            if e.code or "JSON" in str(e):
                raise MediaServerError(M("Something answered at {url}, but it isn’t {server}", url=self.url, server=self.product), e.code) from None
            raise
        took = int((time.monotonic() - start) * 1000)
        if not isinstance(info, dict) or not self._is_this(info):
            raise MediaServerError(M("Something answered at {url}, but it isn’t {server}", url=self.url, server=self.product))
        return {"version": str(info.get("Version") or ""), "machine_id": str(info.get("Id") or ""), "ms": took}

    def ping(self) -> dict:
        """The server's name and identity and how long it took to answer (with the key: the key is tried)."""
        start = time.monotonic()
        info = self._json("/System/Info") or {}
        took = int((time.monotonic() - start) * 1000)
        return {"name": str(info.get("ServerName") or ""), "version": str(info.get("Version") or ""), "machine_id": str(info.get("Id") or ""), "ms": took}

    def _sample(self, name: str) -> str | None:
        """Something to try a call on: the first library, the first item of one, the first show."""
        libs = self.libraries()
        if name == "library":
            return libs[0].key if libs else None
        want = "Series" if name == "show" else "Movie,Episode,Audio,AudioBook"
        for lib in libs:
            if name == "show" and lib.type != "show":
                continue
            got = self._items({"ParentId": lib.key, "Recursive": "true", "IncludeItemTypes": want, "Limit": 1})
            if got:
                return str(got[0].get("Id") or "") or None
        return None

    def _items(self, params: dict, path: str = "/Items") -> list[dict]:
        """A listing's items."""
        got = self._json(path, params)
        return [i for i in (got.get("Items") if isinstance(got, dict) else None) or [] if isinstance(i, dict)]

    def _changed(self, key: str) -> str:
        """A library's stamp of its last change: how many items it has and when the newest was added (the server keeps
        no stamp of its own), so the data layer reads again when either moves."""
        got = self._json("/Items", {"ParentId": key, "Recursive": "true", "SortBy": "DateCreated", "SortOrder": "Descending", "Limit": 1,
                                    "IncludeItemTypes": "Movie,Episode,Audio,AudioBook", "Fields": "DateCreated"}) or {}
        newest = ((got.get("Items") or [{}])[0] or {}).get("DateCreated") or ""
        return f"{number(got.get('TotalRecordCount'))}:{newest}"

    def libraries(self) -> list[Library]:
        """The server's libraries."""
        out = []
        for d in self._json("/Library/VirtualFolders") or []:
            key = str(d.get("ItemId") or "")
            if not key:
                continue
            kind = LIBRARY_TYPES.get(str(d.get("CollectionType") or "").lower())
            out.append(Library(key=key, title=str(d.get("Name") or ""), type=kind or str(d.get("CollectionType") or "mixed").lower(), kind=KIND_OF.get(kind or ""),
                               locations=[loc for loc in d.get("Locations") or [] if loc], changed=self._changed(key) if kind else "",
                               media="book" if str(d.get("CollectionType") or "").lower() == "books" else ""))
        return out

    def library_files(self, lib: Library, limit: int | None = None) -> list[MediaFile]:
        """Every playable file in a library with its bitrate (paged)."""
        if lib.kind is None:
            return []
        out: list[MediaFile] = []
        start = 0
        while True:
            size = PAGE_SIZE if limit is None else min(PAGE_SIZE, limit - len(out))
            if size <= 0:
                break
            got = self._json("/Items", {"ParentId": lib.key, "Recursive": "true", "IncludeItemTypes": LEAVES[lib.type], "Fields": FIELDS,
                                        "SortBy": "SortName", "StartIndex": start, "Limit": size, "EnableTotalRecordCount": "true"}) or {}
            items = [i for i in got.get("Items") or [] if isinstance(i, dict)]
            for item in items:
                matched = bool(item.get("ProviderIds")) if "ProviderIds" in item else None
                for path, fsize, kbps in files_of(item):
                    out.append(MediaFile(path, kbps, fsize, lib.kind, lib.title, lib.key, poster_of(item), matched, title_of(item),
                                         str(item.get("Id") or ""), ms(item.get("RunTimeTicks"))))
            total = number(got.get("TotalRecordCount"), -1)
            start += len(items)
            if not items or len(items) < size or (total >= 0 and start >= total):
                break
        return out[:limit] if limit else out

    # -------------------------------------------------------------- playback
    def _credits(self, item: dict) -> int | None:
        """Where an item's credits start, in ms (Jellyfin's media segments: the outro, on a release that has them), or None."""
        key = (self.url, str(item.get("Id") or ""))
        if key not in _credits:
            start: int | None = None
            try:
                got = self._json(f"/MediaSegments/{quoted(key[1])}", {"includeSegmentTypes": "Outro"}) or {}
                starts = [ms(s.get("StartTicks")) for s in got.get("Items") or [] if s.get("Type") == "Outro" and s.get("StartTicks") is not None]
                start = min(starts) if starts else None
            except MediaServerError:
                start = None  # (a release without segments, or none for this item: no credits known)
            while len(_credits) >= 400:
                _credits.pop(next(iter(_credits)))
            _credits[key] = start
        return _credits[key]

    def sessions(self) -> list[Session]:
        """What's playing on the server now."""
        out = []
        for s in self._json("/Sessions") or []:
            item = s.get("NowPlayingItem") if isinstance(s, dict) else None
            if not isinstance(item, dict) or item.get("Type") not in SESSION_TYPES:
                continue
            state = s.get("PlayState") or {}
            if not files_of(item) and item.get("Id"):  # (a release that leaves the files out of what's playing: the item asked)
                item = dict(item, **(next(iter(self._items({"Ids": item["Id"], "Fields": FIELDS})), {})))
            files = files_of(item)
            playing = [f for src, f in zip(item.get("MediaSources") or [], files, strict=False) if src.get("Id") and src.get("Id") == state.get("MediaSourceId")]
            files = playing or files  # (the version that's playing, where the server says which)
            kind = SESSION_TYPES[item["Type"]]
            artist = next(iter(item.get("AlbumArtists") or item.get("ArtistItems") or []), {}) if kind == "track" else {}
            out.append(Session(
                session_key=str(s.get("Id") or ""),
                rating_key=str(item.get("Id") or ""),
                type=kind,
                title=str(item.get("Name") or ""),
                grandparent_title=str(item.get("SeriesName") or "") if kind == "episode" else str(artist.get("Name") or item.get("AlbumArtist") or "") if kind == "track" else "",
                grandparent_rating_key=str(item.get("SeriesId") or "") if kind == "episode" else str(artist.get("Id") or "") if kind == "track" else "",
                season=item.get("ParentIndexNumber") if kind == "episode" else None,
                episode=item.get("IndexNumber") if kind == "episode" else None,
                view_offset_ms=ms(state.get("PositionTicks")),
                duration_ms=ms(item.get("RunTimeTicks")),
                kbps=files[0][2] if files else 0,
                files=[(p, size) for p, size, _ in files],
                player=str(s.get("DeviceName") or s.get("Client") or ""),
                state="paused" if state.get("IsPaused") else "playing",
                local=local_address(str(s.get("RemoteEndPoint") or "")),
                transcoding=state.get("PlayMethod") == "Transcode" or (not state.get("PlayMethod") and bool(s.get("TranscodingInfo"))),
                credits_start_ms=self._credits(item) if kind in ("movie", "episode") else None,
                library_key=self.library_of(files[0][0]) if files else "",
                parent_rating_key=str((item.get("SeasonId") if kind == "episode" else item.get("AlbumId") if kind == "track" else "") or ""),
                poster=poster_of(item),
            ))
        return out

    # -------------------------------------------------------------- the play order
    def show_episodes(self, show_rating_key: str) -> list[dict]:
        """Every episode of a show by season, then episode, specials included."""
        eps = self._items({"Fields": FIELDS}, f"/Shows/{quoted(show_rating_key)}/Episodes")
        eps.sort(key=lambda e: (number(e.get("ParentIndexNumber")), number(e.get("IndexNumber"))))
        return [{"rating_key": str(e.get("Id") or ""), "season": number(e.get("ParentIndexNumber")), "episode": number(e.get("IndexNumber")),
                 "title": str(e.get("Name") or ""), "files": files_of(e)} for e in eps]

    def album_tracks(self, album_rating_key: str) -> list[dict]:
        """An album's (or audiobook's) tracks by disc, then track."""
        tracks = self._items({"ParentId": album_rating_key, "IncludeItemTypes": "Audio,AudioBook", "Fields": FIELDS, "SortBy": "ParentIndexNumber,IndexNumber,SortName"})
        return [{"rating_key": str(t.get("Id") or ""), "title": str(t.get("Name") or ""), "duration_ms": ms(t.get("RunTimeTicks")),
                 "files": [(p, size) for p, size, _ in files_of(t)]} for t in tracks]

    def artist_albums(self, artist_rating_key: str) -> list[str]:
        """The ids of an artist's (or author's) albums, oldest first."""
        albums = self._items({"AlbumArtistIds": artist_rating_key, "IncludeItemTypes": "MusicAlbum", "Recursive": "true", "SortBy": "ProductionYear,SortName"})
        return [str(a["Id"]) for a in albums if a.get("Id")]

    def movie_collections(self, rating_key: str, section_key: str) -> list[list[dict]]:
        """The collections (box sets) a movie is in, each as its movies by release (the server has no order of its own
        for a collection's films: the one a series of films is watched in)."""
        out = []
        for box in self._items({"IncludeItemTypes": "BoxSet", "Recursive": "true", "SortBy": "SortName"}):
            if not box.get("Id"):
                continue
            movies = self._items({"ParentId": box["Id"], "IncludeItemTypes": "Movie", "Fields": FIELDS, "SortBy": "PremiereDate,ProductionYear,SortName"})
            if any(str(m.get("Id")) == str(rating_key) for m in movies):
                out.append([{"rating_key": str(m.get("Id") or ""), "title": str(m.get("Name") or ""), "collection": str(box.get("Name") or ""),
                             "files": files_of(m)} for m in movies])
        return out

    # -------------------------------------------------------------- SCAN
    def scan(self, section_key: str, folder: str) -> None:
        """One folder of a library scanned now: reported to the server as changed, which reads it again."""
        self._request("/Library/Media/Updated", method="POST", body={"Updates": [{"Path": folder, "UpdateType": "Modified"}]})

    def empty_trash(self, section_key: str) -> None:
        """Items whose files are gone dropped from a library. Nothing to ask: the server keeps no trash, and drops an item
        as its scan finds the file gone."""

    def item_files(self, rating_key: str) -> list[str] | None:
        """Every file of an item, or None if the server has no such item."""
        try:
            items = self._items({"Ids": rating_key, "Fields": FIELDS})
        except MediaServerError as e:
            if e.code in (400, 404):  # (an id it can't read is an item it hasn't got)
                return None
            raise
        return [p for p, _, _ in files_of(items[0])] if items else None

    # -------------------------------------------------------------- POSTERS
    def image(self, path: str, limit: int = 32 * 1024 * 1024) -> bytes:
        """An image the server keeps (a poster's path from MediaFile.poster), as it has it."""
        if not POSTER.fullmatch(path):
            raise MediaServerError(M("{server} returned HTTP {code} for {path}", server=self.product, code="404", path=path), 404)
        data = self._request(path, accept="image/*")
        if len(data) > limit:
            raise MediaServerError(M("{server}’s poster is too large ({size})", server=self.product, size=f"{len(data) // (1024 * 1024)} MB"))
        return data

    def thumb(self, path: str, width: int = 120, height: int = 180) -> bytes:
        """A small copy of an image the server keeps (a poster), made by the server: for lists."""
        if not POSTER.fullmatch(path):
            raise MediaServerError(M("{server} returned HTTP {code} for {path}", server=self.product, code="404", path=path), 404)
        return self._request(path, {"maxWidth": width, "maxHeight": height, "quality": 80}, accept="image/*")


@mediaserver.register
class EmbyClient(JellyfinClient):
    """A client for an Emby server's API: Jellyfin's, but for how the key is sent, how the server names itself and where
    it keeps the start of the credits."""
    kind = "emby"
    product = "Emby"
    ports = (9096, 8096)   # TrueNAS's Emby app's web port, then its own

    def _auth(self) -> tuple[str, str]:
        """Emby's key: in its own header."""
        return "X-Emby-Token", self.key

    def _is_this(self, info: dict) -> bool:
        """Whether a server's public word about itself is an Emby's: an id, and not a Jellyfin's name for itself."""
        return bool(info.get("Id")) and "jellyfin" not in str(info.get("ProductName") or "").lower()

    def _credits(self, item: dict) -> int | None:
        """Where an item's credits start, in ms: the chapter Emby marks as their start, or None."""
        starts = [ms(c.get("StartPositionTicks")) for c in item.get("Chapters") or [] if c.get("MarkerType") == "CreditsStart"]
        return min(starts) if starts else None

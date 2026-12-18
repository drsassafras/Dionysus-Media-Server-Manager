"""Several media servers read as one (mediaserver.py): what the app asks when it doesn't name a server.

The Plex in the plex section is the first server (MAIN), and its keys are its own, as they always were. Every server
added beside it (settings "servers": Plex, Jellyfin, Emby or Audiobookshelf, each under an id the app gave it, "s1",
"s2"…) has its id put before each key it hands over — a library's, an item's, a player's, a poster's path — so two
servers that count their libraries from 1 never answer for each other: "s2_3" is library 3 of the server s2. Every call
that takes a key goes to the server the key names, with the key as that server knows it.

What an added server gives is what every server has, the play order, and the capabilities that take nothing but a
key or a path (ADDED: a folder scanned, a poster fetched, its audiobooks read and set). The tools that work on Plex's own records (its versions, its
edits, its preferences, its mirrors) read records whose keys the tools hand back, and so work on the first Plex alone:
asked of an added server's key they refuse (Unsupported), never reach another server with it.
"""

from __future__ import annotations

import dataclasses
import re

from .i18n import M, msg
from .mediaserver import (
    BOOKS,
    CALLS_OF,
    FOLDER_ITEMS,
    NAMES,
    POSTERS,
    SCAN,
    Library,
    MediaFile,
    MediaServer,
    MediaServerError,
    Session,
    Unsupported,
)

MAIN = "plex"          # the first server's id: the plex section's, its keys its own
ADDED = frozenset({SCAN, POSTERS, BOOKS, FOLDER_ITEMS})   # the capabilities an added server gives through here, where its class has them
_KEY = re.compile(r"(s[1-9][0-9]{0,3})_(.+)", re.S)


def join(server: str, key: str) -> str:
    """``key`` of ``server`` as the app holds it: the first server's as it is, an added server's with its id before it."""
    key = str(key or "")
    return key if server == MAIN or not key else f"{server}_{key}"


def split(key: str) -> tuple[str, str]:
    """The server a key names and the key as that server knows it: (MAIN, key) for one with no server's id before it."""
    m = _KEY.fullmatch(str(key or ""))
    return (m.group(1), m.group(2)) if m else (MAIN, str(key or ""))


class Offered:
    """What a server set up here offers, as mediaserver.missing() asks it: its product (or the name it's given) and the
    capabilities that can be used of it — its class's for the first server, those of ADDED its class has for an added one."""

    def __init__(self, server: str, cls: type[MediaServer], name: str = "", gone: bool = False):
        """What ``server`` (its id), of class ``cls``, offers; ``name``: how the pages call it; ``gone``: a server that
        isn't set up here (a key left from one that was), which offers nothing."""
        self.server, self.cls, self.kind, self.gone = server, cls, cls.kind, gone
        self.product = name or cls.product
        self.capabilities = cls.capabilities if server == MAIN else cls.capabilities & ADDED

    def lacks(self, capabilities) -> list[str]:
        """Which of ``capabilities`` can't be used of it, in the order given."""
        return [c for c in capabilities if c not in self.capabilities]

    def missing(self, requires) -> M | None:
        """Why something that needs ``requires`` doesn't apply to it, or None when it has them all."""
        lacks = self.lacks(requires)
        if not lacks:
            return None
        what = NAMES.get(lacks[0], lacks[0])
        if self.gone:
            return M("The media server this was on isn’t set up here any more.")
        if lacks[0] in self.cls.capabilities:  # (its kind has it: an added server's records aren't worked on yet)
            return M("{server} was added beside the first Plex, and this works on the first Plex only.", server=self.product)
        return M("{server} doesn’t offer {what}, which this needs.", server=self.product, what=what)


class Servers(MediaServer):
    """The media servers set up here, asked as one. ``clients``: {id: its client}, the first server (MAIN) among them
    when it's set up; ``names``: {id: how the pages call it}. ``errors`` holds, after sessions() or libraries(), the
    servers that couldn't be asked ({id: (its name, why)}) while another could."""
    kind = "servers"
    product = "Media servers"

    def __init__(self, clients: dict[str, MediaServer], names: dict[str, str] | None = None):
        """The servers ``clients`` read as one."""
        self.clients = dict(clients)
        self.names = dict(names or {})
        self.errors: dict[str, tuple] = {}

    def name(self, server: str) -> str:
        """How the pages call a server of these."""
        c = self.clients.get(server)
        return self.names.get(server) or (c.product if c is not None else server)

    def _of(self, key: str, capability: str = "") -> tuple[MediaServer, str, str]:
        """The client a key's server has, the server's id and the key as it knows it. ``capability``: what the call is
        of, refused for an added server where it isn't one of ADDED."""
        server, native = split(key)
        client = self.clients.get(server)
        if client is None:
            raise MediaServerError(M("No media server is set up here for this ({key}).", key=str(key)))
        if capability and server != MAIN and capability not in ADDED:
            raise Unsupported(self.name(server), capability)
        return client, server, native

    # ------------------------------------------------------------ the core
    def identity(self) -> dict:
        """The first server's (each server answers for itself: App.media_server(server=…))."""
        return self._first().identity()

    def ping(self) -> dict:
        """The first server's."""
        return self._first().ping()

    def verify_api(self) -> dict:
        """The first server's."""
        return self._first().verify_api()

    def _first(self) -> MediaServer:
        if not self.clients:
            raise MediaServerError(M("No media server is set up here."))
        return self.clients.get(MAIN) or next(iter(self.clients.values()))

    def libraries(self) -> list[Library]:
        """Every server's libraries, each key naming its server. Two libraries titled alike on different servers say
        whose they are: "Movies (Jellyfin)". A server that can't be asked while another can is left out and said in
        ``errors`` (as for sessions()); when none can, the first one's error is raised."""
        got: list[tuple[str, Library]] = []
        self.errors = {}
        first: MediaServerError | None = None
        for sid, c in self.clients.items():
            try:
                got += [(sid, lib) for lib in c.libraries()]
            except MediaServerError as e:
                self.errors[sid] = (self.name(sid), msg(e))
                first = first or e
        if first is not None and len(self.errors) == len(self.clients):
            raise first
        titles: dict[str, set] = {}
        for sid, lib in got:
            titles.setdefault(lib.title, set()).add(sid)
        return [dataclasses.replace(lib, key=join(sid, lib.key), title=f"{lib.title} ({self.name(sid)})" if len(titles[lib.title]) > 1 else lib.title)
                for sid, lib in got]

    def library_files(self, lib: Library, limit: int | None = None) -> list[MediaFile]:
        """Every playable file in a library, from its server."""
        client, sid, native = self._of(lib.key)
        files = client.library_files(dataclasses.replace(lib, key=native), limit)
        if sid == MAIN:
            return files
        return [dataclasses.replace(f, library=lib.title, library_key=lib.key, rating_key=join(sid, f.rating_key), poster=join(sid, f.poster),
                                    item=join(sid, f.item) if f.item else "") for f in files]

    def sessions(self) -> list[Session]:
        """What's playing on every server. A server that can't be asked while another can is left out and said in
        ``errors``; when none can, the first one's error is raised."""
        out: list[Session] = []
        self.errors = {}
        first: MediaServerError | None = None
        for sid, c in self.clients.items():
            try:
                got = c.sessions()
            except MediaServerError as e:
                self.errors[sid] = (self.name(sid), msg(e))
                first = first or e
                continue
            out += got if sid == MAIN else [dataclasses.replace(
                s, session_key=join(sid, s.session_key), rating_key=join(sid, s.rating_key), grandparent_rating_key=join(sid, s.grandparent_rating_key),
                parent_rating_key=join(sid, s.parent_rating_key), library_key=join(sid, s.library_key), poster=join(sid, s.poster)) for s in got]
        if first is not None and len(self.errors) == len(self.clients):
            raise first
        return out

    # ------------------------------------------------------------ the play order
    @staticmethod
    def _keyed(sid: str, rows: list[dict]) -> list[dict]:
        return rows if sid == MAIN else [dict(r, rating_key=join(sid, r.get("rating_key") or "")) for r in rows]

    def show_episodes(self, show_rating_key: str) -> list[dict]:
        """Every episode of a show, from its server."""
        client, sid, native = self._of(show_rating_key)
        return self._keyed(sid, client.show_episodes(native))

    def album_tracks(self, album_rating_key: str) -> list[dict]:
        """An album's tracks, from its server."""
        client, sid, native = self._of(album_rating_key)
        return self._keyed(sid, client.album_tracks(native))

    def artist_albums(self, artist_rating_key: str) -> list[str]:
        """The ids of an artist's albums, from their server."""
        client, sid, native = self._of(artist_rating_key)
        return [join(sid, k) for k in client.artist_albums(native)]

    def movie_collections(self, rating_key: str, section_key: str) -> list[list[dict]]:
        """The collections a movie is in, from its server."""
        client, sid, native = self._of(rating_key)
        return [self._keyed(sid, group) for group in client.movie_collections(native, split(section_key)[1])]

    # ------------------------------------------------------------ SCAN
    def scan(self, section_key: str, folder: str) -> None:
        """One folder of a library scanned now, on its server."""
        client, _, native = self._of(section_key, SCAN)
        client.scan(native, folder)

    def empty_trash(self, section_key: str) -> None:
        """Items whose files are gone dropped from a library, on its server."""
        client, _, native = self._of(section_key, SCAN)
        client.empty_trash(native)

    def item_files(self, rating_key: str) -> list[str] | None:
        """Every file of an item, from its server."""
        client, _, native = self._of(rating_key, SCAN)
        return client.item_files(native)

    # ------------------------------------------------------------ POSTERS
    def image(self, path: str, limit: int = 32 * 1024 * 1024) -> bytes:
        """An image a server keeps, from the server its path names."""
        client, _, native = self._of(path, POSTERS)
        return client.image(native, limit)

    def thumb(self, path: str, width: int = 120, height: int = 180) -> bytes:
        """A small copy of an image a server keeps, from the server its path names."""
        client, _, native = self._of(path, POSTERS)
        return client.thumb(native, width, height)

    # ------------------------------------------------------------ BOOKS
    def books(self, section_key: str, pause=None) -> list[dict]:
        """A library's audiobooks, from its server, each book's key naming it."""
        client, sid, native = self._of(section_key, BOOKS)
        got = client.books(native, pause)
        return got if sid == MAIN else [dict(b, key=join(sid, b.get("key") or ""), thumb=join(sid, b.get("thumb") or "")) for b in got]

    def book(self, key: str) -> dict | None:
        """One audiobook, from its server."""
        client, sid, native = self._of(key, BOOKS)
        got = client.book(native)
        return got if got is None or sid == MAIN else dict(got, key=join(sid, got.get("key") or ""), thumb=join(sid, got.get("thumb") or ""))

    def edit_book(self, section_key: str, key: str, values: dict) -> None:
        """An audiobook's fields set, on its server."""
        client, _, native = self._of(key, BOOKS)
        client.edit_book(split(section_key)[1], native, values)

    # ------------------------------------------------------------ the first server's alone
    def __getattr__(self, name: str):
        """Everything else — the records, versions, edits and preferences, and what's Plex's own — is the first
        server's: asked with a key that names an added server it's refused, never sent to another server."""
        if name.startswith("_") or name in ("clients", "names", "errors"):
            raise AttributeError(name)
        return _First(self, name)


class _First:
    """One call of the first server's, held back from any key that names an added server."""

    def __init__(self, servers: Servers, name: str):
        self.servers, self.name = servers, name

    def __call__(self, *args, **kwargs):
        capability = next((cap for cap, calls in CALLS_OF.items() if self.name in calls), "")
        keys = [*args[:1], *[k for a in args[1:] if isinstance(a, (list, tuple)) for k in a]]  # (the key it's asked with, and a list of keys after it: merge's)
        for k in keys:
            if isinstance(k, str) and split(k)[0] != MAIN:
                raise Unsupported(self.servers.name(split(k)[0]), capability or self.name)
        main = self.servers.clients.get(MAIN)
        if main is None:
            first = next(iter(self.servers.clients.values()), None)
            raise Unsupported(first.product if first is not None else "Plex", capability or self.name)
        return getattr(main, self.name)(*args, **kwargs)


def shared_folders(libraries, where, server_name) -> dict[str, list[dict]]:
    """Libraries that share a folder (a Shared Folder): two libraries — of two servers, say Plex's Audiobooks and
    Audiobookshelf's — over the same files, each server with its own metadata. ``libraries``: the app's ({"key", "title",
    "locations", "kind", "excluded"}); ``where(path, key)``: where a path of the library ``key``'s server is here (App.map_path), so two servers that
    see the folder under different paths are matched; ``server_name(key)``: how the pages name a library's server. {key:
    [{"key", "title", "server", "folder"}: each other library one of its folders is, holds or is inside, the folder as
    it's seen here]} — only libraries that share one. Known, not guessed: each server's folders are mapped to where
    they are here (its card's Folders), so two that come to one folder here are the same files — nothing to ask."""
    def under(path: str, top: str) -> bool:
        return path == top or path.startswith(top.rstrip("/") + "/")
    folders = [(str(lib["key"]), lib, [where(str(loc).rstrip("/") or "/", str(lib["key"])) for loc in lib.get("locations") or []])
               for lib in libraries or [] if lib.get("kind") and not lib.get("excluded")]
    out: dict[str, list[dict]] = {}
    for key, _lib, mine in folders:
        for other, olib, theirs in folders:
            if other == key:
                continue
            hit = next((a if len(a) >= len(b) else b for a in mine for b in theirs if under(a, b) or under(b, a)), None)
            if hit is not None:
                out.setdefault(key, []).append({"key": other, "title": str(olib.get("title") or ""), "server": server_name(other), "folder": hit})
    return out


def _first_only(call: str):
    def asked(self, *args, **kwargs):
        return _First(self, call)(*args, **kwargs)
    asked.__name__ = call
    asked.__doc__ = f"The first server's {call}: refused for a key that names an added server."
    return asked


for _cap, _calls in CALLS_OF.items():
    if _cap not in ADDED:
        for _call in _calls:
            setattr(Servers, _call, _first_only(_call))

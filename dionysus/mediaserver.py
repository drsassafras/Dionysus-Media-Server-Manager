"""The media-server layer: what Dionysus asks of a media server, apart from which server answers.

Plex was the only server and its client (plex.py) the only way to one; this is the seam between the two. Everything the
app needs of a server is said here once — the data it hands over (MediaFile, Library, Session), the calls it answers
(MediaServer), and what a server may not be able to do (its ``capabilities``) — and each server is one class that
fills it in, registered under its kind in KINDS: PlexClient (plex.py), JellyfinClient and EmbyClient (jellyfin.py),
AudiobookshelfClient (audiobookshelf.py) — the last three asked the one way restserver.py has for them.

* **The core** — what every server gives, and all the caching features need: who it is (identity, ping), its libraries
  and their folders, every playable file with its bitrate (library_files), and what's playing now with the file, the
  position, and whether it's transcoded (sessions). A server that can't give these can't be one of Dionysus's.
* **The play order** — what plays after what (a show's episodes, an album's tracks, an artist's albums, a film's
  collections): Prefetch's ladders. A server with nothing to say answers with an empty list, and Prefetch reads less.
* **Capabilities** — the rest, each a named group of calls a server either has or hasn't (SCAN, RECORDS, VERSIONS,
  EDITS, POSTERS, PREFS, MIRRORS, BOOKS, FOLDER_ITEMS, BACKUPS; CALLS_OF says which calls belong to which). A call of a capability the server lacks
  raises Unsupported, and what's built on it says so before it gets that far: a tool names what it needs (Tool.requires)
  and its count is "doesn't apply" with the reason (evaluate.py) — the one standard way, the same on every page, so no
  tool is exempted from the shared code to leave a server out.

The names the data carries are Plex's where they were Plex's (``rating_key``, a library's ``key``): each is the server's
own id for the thing, whatever the server calls it, and they stay as they are — they're in every saved file.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from .i18n import M

# ---------------------------------------------------------------- capabilities
SCAN = "scan"          # a folder of a library scanned now, its trash emptied, an item's files listed
RECORDS = "records"    # the library's records as the server keeps them: titles, matches, edited fields, collections
VERSIONS = "versions"  # several files on one record: merged into one, split apart again
EDITS = "edits"        # a record's fields, tags, match and chosen images changed
POSTERS = "posters"    # the server's artwork for an item, as it has it and as a thumbnail
PREFS = "prefs"        # the server's own preferences read and set
MIRRORS = "mirrors"    # the account's other servers listed, so a mirror can be chosen among them
BOOKS = "books"        # a library's audiobooks with their metadata (books.py's shape), read and set: Sync Audiobooks
BACKUPS = "backups"    # its own backups of its database, made, listed and removed, and how many it keeps: Sync Audiobooks' before Apply
FOLDER_ITEMS = "folder_items"  # an item is its folder: the server makes one of each folder of files, and follows a folder renamed on disk (by its inode), keeping the item

CAPABILITIES = (SCAN, RECORDS, VERSIONS, EDITS, POSTERS, PREFS, MIRRORS, BOOKS, FOLDER_ITEMS, BACKUPS)

# How each is said in a "doesn't apply" reason: what the server would have to be able to do
NAMES = {
    SCAN: M("scanning a library folder on request"),
    RECORDS: M("its library records, with their edits"),
    VERSIONS: M("several versions on one record"),
    EDITS: M("changing a record’s fields"),
    POSTERS: M("its artwork"),
    PREFS: M("its preferences"),
    MIRRORS: M("listing the account’s other servers"),
    BOOKS: M("its audiobooks’ details, read and set"),
    FOLDER_ITEMS: M("keeping a book when its folder is renamed"),
    BACKUPS: M("backups of its own, made and removed"),
}

# The calls of each capability (MediaServer's methods): a server that declares one answers all of its calls
CALLS_OF = {
    SCAN: ("scan", "empty_trash", "item_files"),
    RECORDS: ("library_items", "item_detail", "items_titled", "library_count"),
    VERSIONS: ("merge", "split"),
    EDITS: ("edit", "set_tags", "refresh", "match", "matches", "unmatch", "images", "set_image", "upload_image", "image_data"),
    POSTERS: ("image", "thumb"),
    PREFS: ("prefs", "set_pref"),
    MIRRORS: (),   # (not a call on the server: its account's list of servers — plex.servers, plex2.Mirrors)
    BOOKS: ("books", "book", "edit_book"),
    BACKUPS: ("backups", "make_backup", "remove_backup", "backups_kept", "keep_backups"),
    FOLDER_ITEMS: (),   # (not a call: how the server keeps its items — what a tool that moves a book's folder counts on)
}

# What every server answers, whatever its capabilities
CORE = ("identity", "ping", "verify_api", "libraries", "library_files", "sessions")
PLAY_ORDER = ("show_episodes", "album_tracks", "artist_albums", "movie_collections")


class MediaServerError(Exception):
    """A media server couldn't be asked, or refused. ``code``: the HTTP status when it answered with one (0 otherwise)."""

    def __init__(self, why, code: int = 0, seen: str = "", block: str = ""):
        """The error ``why``, with the server's HTTP status ``code``; ``seen``: what answered in front of the server when
        its answer said (reachvia.edge: "cloudflare"), else ""; ``block``: why that turned the request away, as its answer
        said (reachvia.block: Cloudflare's error number, "challenge" or "access"), else ""."""
        super().__init__(why)
        self.code = code
        self.seen = seen
        self.block = block


class Unsupported(MediaServerError):
    """A call of a capability the server doesn't have. ``capability``: which."""

    def __init__(self, server: str, capability: str):
        """The error for ``server`` (its name) asked for ``capability``."""
        super().__init__(M("{server} can’t do this: it needs {what}.", server=server, what=NAMES.get(capability, capability)))
        self.capability = capability


# ---------------------------------------------------------------- the data a server hands over
@dataclass
class MediaFile:
    """A media file as the server lists it: its path, bitrate, size and kind."""
    path: str
    kbps: int
    size: int
    kind: str  # movie | tv | audio
    library: str = ""
    library_key: str = ""
    # The server's poster for it (a path on the server, with a stamp that changes when the poster
    # does): a movie's own, an episode's season poster (the show's when the season has none)
    poster: str = ""
    # Whether the server matched it to an online entry (False: unmatched, an item of its own — Plex's
    # "local://"; None: the server didn't say)
    matched: bool | None = None
    # How the server names it: "Title (year)", "Show · S01E05", "Album · Track"
    title: str = ""
    # The server's item it belongs to (a movie, an episode): a second version of it shares this
    rating_key: str = ""
    duration_ms: int = 0  # the file's running time, as the server has it
    # The record it's part of, where that isn't the file's own item (an Audiobookshelf book, whose files are its chapters,
    # each an item of the play order): the book's id and title — what Library Health takes for one item. "": its own.
    item: str = field(default="", kw_only=True)
    item_title: str = field(default="", kw_only=True)


@dataclass
class Library:
    """A library of the server's: its key, title, type and kind."""
    key: str
    title: str
    type: str
    kind: str | None
    locations: list[str] = field(default_factory=list)
    changed: str = ""  # the server's stamp of the last change to the library's content (Plex: contentChangedAt, else updatedAt): the data layer reads again when it moves
    # (the two below by name only: what's built on a Library — a mirror's, plex2.Mirror — adds its own after ``changed``)
    agent: str = field(default="", kw_only=True)     # what the server matches the library's new items with, as it names it (Plex: "tv.plex.agents.movie"; an older one "com.plexapp.agents.imdb")
    language: str = field(default="", kw_only=True)  # the language the library's metadata is asked for in ("en-US"), where the server has one per library
    media: str = field(default="", kw_only=True)     # what its items are, where the server says so beyond its kind: "book" (audiobooks) or "podcast" — Audiobookshelf's mediaType, Jellyfin's books


@dataclass
class Session:
    """Something playing on the server: what, who's watching, where and how far in."""
    session_key: str
    rating_key: str
    type: str  # movie | episode | track | ...
    title: str
    grandparent_title: str
    grandparent_rating_key: str
    season: int | None
    episode: int | None
    view_offset_ms: int
    duration_ms: int
    kbps: int
    files: list[tuple[str, int]]  # (path, size)
    player: str
    state: str
    local: bool
    transcoding: bool
    credits_start_ms: int | None
    library_key: str = ""
    parent_rating_key: str = ""  # the season, or for music and audiobooks the album
    poster: str = ""  # the server's poster (the show's or album's for an episode or track)

    @property
    def progress(self) -> float:
        """How far in it is, from 0 to 1."""
        return (self.view_offset_ms / self.duration_ms) if self.duration_ms else 0.0

    @property
    def label(self) -> str:
        """Its name as the page says it: the show and episode, the album and track, or the title."""
        if self.type == "episode" and self.season is not None and self.episode is not None:
            return f"{self.grandparent_title} · S{self.season:02d}E{self.episode:02d}"
        if self.grandparent_title:
            return f"{self.grandparent_title} · {self.title}"
        return self.title


# ---------------------------------------------------------------- the server itself
class MediaServer:
    """A media server as Dionysus asks it: the core every server answers, the play order, and the calls of each
    capability it declares. A server's class says its ``kind`` (how the settings and KINDS name it), its ``product``
    (how a page names it) and its ``capabilities``, and gives the core; the rest it gives as far as it can."""
    kind = ""
    product = ""
    capabilities: frozenset[str] = frozenset()
    poster_path: re.Pattern | None = None   # what a poster's path looks like (MediaFile.poster): the only paths image() and thumb() are asked for
    ports: tuple[int, ...] = ()   # where one of its kind usually answers (TrueNAS's app's web port, then its own): looked at when it's added with no address (App.find_server)

    @classmethod
    def key_steps(cls, url: str) -> M | None:
        """Where to make the key this app needs on a server of this kind at ``url`` (its card's "API key needed" light),
        step by step; None where the settings' help says it well enough."""
        return None

    @classmethod
    def can(cls, capability: str) -> bool:
        """Whether the server has ``capability``."""
        return capability in cls.capabilities

    @classmethod
    def lacks(cls, capabilities) -> list[str]:
        """Which of ``capabilities`` the server hasn't, in the order given."""
        return [c for c in capabilities if c not in cls.capabilities]

    def _unsupported(self, capability: str):
        return Unsupported(self.product or self.kind, capability)

    # ------------------------------------------------------------ the core
    def identity(self) -> dict:
        """Is a server of this kind answering here? {"version", "machine_id" (the id the server itself holds), "ms"}.
        Works without the secret."""
        raise NotImplementedError

    def ping(self) -> dict:
        """The server's name and identity and how long it took to answer: {"name", "version", "machine_id", "ms"}."""
        raise NotImplementedError

    def verify_api(self) -> dict:
        """Every read the app makes tried against this server: {what: True answered, False not there, None not tried}."""
        raise NotImplementedError

    def libraries(self) -> list[Library]:
        """The server's libraries."""
        raise NotImplementedError

    def library_files(self, lib: Library, limit: int | None = None) -> list[MediaFile]:
        """Every playable file in a library with its bitrate."""
        raise NotImplementedError

    def sessions(self) -> list[Session]:
        """What's playing on the server now."""
        raise NotImplementedError

    # ------------------------------------------------------------ the play order (nothing to say: an empty list)
    def show_episodes(self, show_rating_key: str) -> list[dict]:
        """Every episode of a show in the server's order: [{"rating_key", "season", "episode", "title", "files":
        [(path, size, kbps)]}]."""
        return []

    def album_tracks(self, album_rating_key: str) -> list[dict]:
        """An album's (or audiobook's) tracks in the server's order: [{"rating_key", "title", "duration_ms", "files":
        [(path, size)]}]."""
        return []

    def artist_albums(self, artist_rating_key: str) -> list[str]:
        """The ids of an artist's (or author's) albums, in the server's order."""
        return []

    def movie_collections(self, rating_key: str, section_key: str) -> list[list[dict]]:
        """The collections a movie is in, each as its movies in the collection's order: [[{"rating_key", "title",
        "collection", "files": [(path, size, kbps)]}]]."""
        return []

    # ------------------------------------------------------------ SCAN
    def scan(self, section_key: str, folder: str) -> None:
        """One folder of a library scanned now."""
        raise self._unsupported(SCAN)

    def empty_trash(self, section_key: str) -> None:
        """Items whose files are gone dropped from a library."""
        raise self._unsupported(SCAN)

    def item_files(self, rating_key: str) -> list[str] | None:
        """Every file of an item, or None if the server has no such item."""
        raise self._unsupported(SCAN)

    # ------------------------------------------------------------ RECORDS
    def library_items(self, section_key: str, leaf: int, limit: int | None = None) -> list[dict]:
        """A library's records of one type, with what the tools and Sync Libraries read of them."""
        raise self._unsupported(RECORDS)

    def item_detail(self, rating_key: str) -> dict | None:
        """One record's own page: its streams and the fields locked."""
        raise self._unsupported(RECORDS)

    def items_titled(self, section_key: str, leaf: int, title: str) -> list[dict]:
        """The records of one type named ``title``."""
        raise self._unsupported(RECORDS)

    def library_count(self, section_key: str) -> int:
        """How many records a library has."""
        raise self._unsupported(RECORDS)

    # ------------------------------------------------------------ VERSIONS
    def merge(self, keep: str, others: list[str]) -> None:
        """Several records made one: ``others`` become versions of ``keep``."""
        raise self._unsupported(VERSIONS)

    def split(self, rating_key: str) -> None:
        """A record's versions split into records of their own again."""
        raise self._unsupported(VERSIONS)

    # ------------------------------------------------------------ EDITS
    def edit(self, section_key: str, type_no: int, rating_key: str, values: dict) -> None:
        """A record's fields set."""
        raise self._unsupported(EDITS)

    def set_tags(self, section_key: str, type_no: int, rating_key: str, field: str, tags: list[str],
                 remove: list[str] | tuple[str, ...] = (), locked: bool | None = None) -> None:
        """A tag field given ``tags`` and ``remove`` taken off."""
        raise self._unsupported(EDITS)

    def match(self, rating_key: str, guid: str, name: str = "") -> None:
        """A record matched to an online entry."""
        raise self._unsupported(EDITS)

    def matches(self, rating_key: str, title: str, year: str = "", agent: str = "", language: str = "") -> list[dict]:
        """What a record could be matched to, as the server's own search for a match finds it (``agent``: asked of that
        one of its agents): [{"guid", "title", "year", "score"}], the best first. Nothing changes."""
        raise self._unsupported(EDITS)

    def unmatch(self, rating_key: str) -> None:
        """A record's match removed."""
        raise self._unsupported(EDITS)

    def refresh(self, rating_key: str) -> None:
        """A record's metadata read again from its agent: the fields not locked filled in."""
        raise self._unsupported(EDITS)

    def images(self, rating_key: str, kind: str = "posters") -> list[dict]:
        """The images the server has for a record."""
        raise self._unsupported(EDITS)

    def set_image(self, rating_key: str, image_id: str, kind: str = "poster") -> None:
        """One of a record's images chosen."""
        raise self._unsupported(EDITS)

    def upload_image(self, rating_key: str, data: bytes, kind: str = "posters") -> None:
        """An image added to a record and chosen."""
        raise self._unsupported(EDITS)

    def image_data(self, path: str) -> bytes:
        """One of a record's images, whole (images()' "thumb"): what upload_image() takes to put it back."""
        raise self._unsupported(EDITS)

    # ------------------------------------------------------------ POSTERS
    def image(self, path: str, limit: int = 32 * 1024 * 1024) -> bytes:
        """An image the server keeps (MediaFile.poster), as it has it."""
        raise self._unsupported(POSTERS)

    def thumb(self, path: str, width: int = 120, height: int = 180) -> bytes:
        """A small copy of an image the server keeps."""
        raise self._unsupported(POSTERS)

    # ------------------------------------------------------------ PREFS
    def prefs(self) -> dict[str, str]:
        """The server's preferences: {id: value}."""
        raise self._unsupported(PREFS)

    def set_pref(self, pref: str, value: str) -> None:
        """One preference set."""
        raise self._unsupported(PREFS)

    # ------------------------------------------------------------ BOOKS
    def books(self, section_key: str, pause: Callable[[], object] | None = None) -> list[dict]:
        """A library's audiobooks, each as books.py has a book (BOOK_KEYS), in the server's own keys. ``pause``: called
        between the requests made one per book, where the server needs them (the data layer's pace)."""
        raise self._unsupported(BOOKS)

    def book(self, key: str) -> dict | None:
        """One audiobook as books.py has it, read now; None if the server has no such book."""
        raise self._unsupported(BOOKS)

    def edit_book(self, section_key: str, key: str, values: dict) -> None:
        """An audiobook's fields set (books.FIELDS, in books.py's shape: a list field given whole, as it's to be), each
        written as the server keeps it — the rest left as they are."""
        raise self._unsupported(BOOKS)

    # ------------------------------------------------------------ BACKUPS
    def backups(self) -> list[dict]:
        """The server's own backups: [{"id", "at" (epoch seconds), "size" (bytes)}], the oldest first."""
        raise self._unsupported(BACKUPS)

    def make_backup(self) -> dict:
        """A backup of the server's own made now (it waits until it's written): the new one, as backups() lists it."""
        raise self._unsupported(BACKUPS)

    def remove_backup(self, backup_id: str) -> None:
        """One of the server's own backups deleted."""
        raise self._unsupported(BACKUPS)

    def backups_kept(self) -> int:
        """How many backups the server keeps: past that, each one it makes deletes its oldest, whoever made it."""
        raise self._unsupported(BACKUPS)

    def keep_backups(self, n: int) -> None:
        """How many backups the server keeps, set (a write to its own settings)."""
        raise self._unsupported(BACKUPS)


# ---------------------------------------------------------------- the kinds of server there are
KINDS: dict[str, type[MediaServer]] = {}


def register[T: MediaServer](cls: type[T]) -> type[T]:
    """A server's class added to KINDS under its kind (a decorator). Held to the layer as it's added: a kind and a
    product named, only capabilities there are, and every call of each one it declares given by the class itself."""
    if not cls.kind or not cls.product:
        raise TypeError(f"{cls.__name__}: a media server names its kind and its product")
    unknown = sorted(set(cls.capabilities) - set(CAPABILITIES))
    if unknown:
        raise TypeError(f"{cls.__name__}: no such capability: {', '.join(unknown)}")
    missing = [call for cap in (*cls.capabilities, None) for call in (CORE if cap is None else CALLS_OF[cap])
               if getattr(cls, call, None) is getattr(MediaServer, call)]
    if missing:
        raise TypeError(f"{cls.__name__}: declared but not given: {', '.join(missing)}")
    KINDS[cls.kind] = cls
    return cls


def kind(name: str) -> type[MediaServer]:
    """The class of the servers of kind ``name`` (KINDS), Plex's for a name there's none for: what an install from before
    the layer has."""
    from . import audiobookshelf as audiobookshelf  # (each registers its kinds as it loads: imported for that alone)
    from . import jellyfin as jellyfin
    from . import plex as plex
    return KINDS.get(name) or KINDS["plex"]


def missing(server: type[MediaServer] | MediaServer, requires) -> M | None:
    """Why something that needs ``requires`` (capabilities) doesn't apply with ``server`` — an M naming the server and the
    first thing it can't do — or None when it has them all."""
    lacks = server.lacks(requires)
    if not lacks:
        return None
    return M("{server} doesn’t offer {what}, which this needs.", server=server.product or server.kind, what=NAMES.get(lacks[0], lacks[0]))

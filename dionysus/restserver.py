"""What the media servers that answer in JSON over REST have in common (Jellyfin and Emby: jellyfin.py; Audiobookshelf:
audiobookshelf.py): one way to ask, held to the rules every keyed service of the app follows.

* **The key goes nowhere unencrypted** — never over plain http across the network (https, or this machine: loopback, or
  the TrueNAS host the app's container runs on, whose traffic goes container to host and never onto the network), never along
  a redirect — but where a kind can't be given https (``plain_http_ok``: Audiobookshelf, which has none of its own) and
  its card's switch says so (``plain_http``): then to an address on the home network too (home_network), and an https connection is verified the way the app's other keyed services are (tlspin.py: the pinned
  certificate or full verification, App.media_server's context). Only a keyless look (identity) goes unchecked.
* **One error** — MediaServerError, naming the server by its product, with the HTTP status when it answered with one.
* **The API light** — verify_api tries each read of the class's ``CALLS`` ({what: path}), a ``{placeholder}`` in a path
  filled from the server itself (``_sample``: its first library, an item of it), so the light counts what the app
  really asks.
* **Which library a file is in** — for a server whose sessions don't say (``library_of``): the library whose folder
  the path is under, the folders asked once every few minutes and not at every look at what's playing.
"""

import ipaddress
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import ClassVar

from . import __version__, tlspin
from .i18n import M
from .mediaserver import Library, MediaServer, MediaServerError

CLIENT = "Dionysus"
FOLDERS_FOR = 300  # seconds a server's library folders are gone by, for library_of
_folders: dict[str, tuple[float, list[tuple[str, list[str]]]]] = {}  # {server address: (when asked, [(library key, its folders)])}


def kbps_of(bits_per_second, size: int = 0, duration_ms: int = 0) -> int:
    """A bitrate in kbps from the server's (bits a second), or from the size and running time when it has none."""
    try:
        kbps = int(float(bits_per_second or 0)) // 1000
    except (TypeError, ValueError):
        kbps = 0
    if kbps <= 0 and size > 0 and duration_ms > 0:
        kbps = int(size * 8 / duration_ms)  # bytes*8 / ms == kbit/s
    return kbps


def number(value, default: int = 0) -> int:
    """A value of the server's as a whole number, ``default`` when it isn't one."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def quoted(part) -> str:
    """One part of a path (an id of the server's), so that whatever it holds stays one part."""
    return urllib.parse.quote(str(part), safe="")


def local_address(address: str) -> bool:
    """Whether a player's address (as the server saw it, a port after it or not) is on a private network or this
    machine. One that can't be read counts as local: nothing is held back from a player the server didn't place."""
    host = (address or "").strip()
    if host.startswith("["):
        host = host[1:].split("]", 1)[0]
    elif host.count(":") == 1:
        host = host.split(":", 1)[0]
    if host.lower().startswith("::ffff:"):
        host = host[7:]
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True
    return ip.is_private or ip.is_loopback or ip.is_link_local


def home_network(url: str) -> bool:
    """Whether an address's host is an IP address on a private network (192.168.x.x, 10.x.x.x, fd00::…), link-local or
    this machine: where a kind with no https of its own may be sent its key over plain http, once that's asked for. A name
    isn't one (it could resolve anywhere)."""
    try:
        ip = ipaddress.ip_address((urllib.parse.urlsplit(url).hostname or "").strip("[]"))
    except ValueError:
        return False
    return ip.is_private or ip.is_link_local or ip.is_loopback


class RestServer(MediaServer):
    """A media server asked in JSON over REST with an API key. A server's class gives ``_auth`` (the header its key goes
    in), ``CALLS`` and ``_sample`` (the API light), and the layer's calls."""
    CALLS: ClassVar[dict[str, str]] = {}
    OPEN: tuple[str, ...] = ()  # the paths asked without the key (the identity)
    plain_http_ok = False   # a kind with no https of its own: its key may go over plain http on the home network, when its card says so

    def __init__(self, url: str, key: str, timeout: float = 30, tls: ssl.SSLContext | None = None, plain_http: bool = False,
                 this_machine: bool = False):
        """The server at ``url``, asked with ``key``. An https connection that carries the key is verified with ``tls``
        (the app's context for it: the pinned certificate, or full verification), else fully; a keyless one isn't.
        ``plain_http``: its card's switch for a kind that can't be given https (plain_http_ok) — the key sent over plain
        http to an address on the home network too. ``this_machine``: its address is this machine's, though not loopback
        (the App's: the TrueNAS host its container runs on — App.on_this_machine), so plain http never leaves it."""
        if not url:
            raise MediaServerError(M("{server}’s address is not set", server=self.product))
        self.url = url.rstrip("/")
        self.key = key
        self.plain_http = plain_http and self.plain_http_ok
        self.this_machine = this_machine
        self.timeout = timeout
        self.after_tls: Callable[[bool], object] | None = None  # told how each request's TLS went (App: the pin kept, or the change noted)
        self._samples: dict[str, str | None] = {}
        if tls is not None:
            self._ctx: ssl.SSLContext = tls
        elif key:
            self._ctx = tlspin.context(True)
        else:
            self._ctx = ssl.create_default_context()
            self._ctx.check_hostname = False
            self._ctx.verify_mode = ssl.CERT_NONE

    # ------------------------------------------------------------------ http
    def _auth(self) -> tuple[str, str]:
        """The header the key goes in: (name, value)."""
        raise NotImplementedError

    def _told(self, ok: bool) -> None:
        if self.after_tls is not None:
            self.after_tls(ok)

    def _request(self, path: str, params: dict | None = None, auth: bool = True, method: str = "GET", body: dict | None = None,
                 accept: str = "application/json") -> bytes:
        """``path`` asked of the server: its answer's bytes, or MediaServerError."""
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
        url = f"{self.url}{path}" + (("&" if "?" in path else "?") + query if query else "")
        req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None)
        req.add_header("Accept", accept)
        req.add_header("User-Agent", f"{CLIENT}/{__version__}")
        if body is not None:
            req.add_header("Content-Type", "application/json")
        if self.key and auth:
            if url.lower().startswith("http://") and not (tlspin.on_this_machine(url) or self.this_machine) and not (self.plain_http and home_network(url)):
                # the key is the whole server to whoever holds it: it crosses the network only on an encrypted connection
                # (a kind with no https of its own: on the home network too, once its card's switch says so)
                if self.plain_http_ok and home_network(url):
                    raise MediaServerError(M("{server} is at a plain http address, so its API key goes there only when you turn on “Send the key over plain http” on its card. If it answers https, use its https:// address instead.", server=self.product))
                raise MediaServerError(M("{server}’s API key isn’t sent over plain http across the network: use an https:// address, or a localhost address.", server=self.product))
            req.add_unredirected_header(*self._auth())  # (never carried along by a redirect, to wherever it points)
        shown = path.split("?", 1)[0]
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as resp:
                got = resp.read()
            self._told(True)
            return got
        except urllib.error.HTTPError as e:
            e.close()  # it holds the connection open
            self._told(True)  # (an answer: the connection itself was made and verified)
            if e.code == 401:
                raise MediaServerError(M("{server} rejected the API key (401 Unauthorized)", server=self.product), 401) from None
            raise MediaServerError(M("{server} returned HTTP {code} for {path}", server=self.product, code=str(e.code), path=shown), e.code) from None
        except urllib.error.URLError as e:
            self._told(False)
            raise MediaServerError(M("Can’t reach {server} at {url}: {why}", server=self.product, url=self.url, why=str(e.reason))) from None
        except (TimeoutError, OSError) as e:
            self._told(False)
            raise MediaServerError(M("Can’t reach {server} at {url}: {why}", server=self.product, url=self.url, why=str(e))) from None

    def _json(self, path: str, params: dict | None = None, auth: bool = True, method: str = "GET", body: dict | None = None):
        """``path`` asked, its JSON read (an empty answer: None)."""
        got = self._request(path, params, auth, method, body)
        if not got.strip():
            return None
        try:
            return json.loads(got)
        except ValueError:
            raise MediaServerError(M("{server} returned something that isn’t JSON for {path}", server=self.product, path=path.split("?", 1)[0])) from None

    # ------------------------------------------------------------------ the API light
    def _sample(self, name: str) -> str | None:
        """Something of the server's to try a call on (``name``: a placeholder of CALLS), or None when it has none."""
        return None

    def verify_api(self) -> dict:
        """Every read of CALLS tried against this server: {what: True answered, False not there (404), None not tried — a
        path that needs a library or an item where there is none}. An error other than 404 is left as None: not this light's."""
        out: dict = {}
        for what, template in self.CALLS.items():
            path = template
            try:
                for name in re.findall(r"\{(\w+)\}", path):
                    if name not in self._samples:
                        self._samples[name] = self._sample(name)
                    got = self._samples[name]
                    if not got:
                        path = ""
                        break
                    path = path.replace("{" + name + "}", quoted(got))
                if not path:
                    out[what] = None
                    continue
                self._request(path, auth=not path.endswith(self.OPEN))
                out[what] = True
            except MediaServerError as e:
                out[what] = False if e.code == 404 else None
        return out

    # ------------------------------------------------------------------ which library a file is in
    def library_of(self, path: str) -> str:
        """The key of the library ``path`` is in — the one whose folder it's under, the deepest when folders nest — or ""."""
        now = time.monotonic()
        had = _folders.get(self.url)
        if had is None or now - had[0] > FOLDERS_FOR:
            had = (now, [(lib.key, [loc.rstrip("/") or "/" for loc in lib.locations]) for lib in self.libraries()])
            _folders[self.url] = had
        best, depth = "", -1
        for key, folders in had[1]:
            for folder in folders:
                if (path == folder or path.startswith(folder.rstrip("/") + "/")) and len(folder) > depth:
                    best, depth = key, len(folder)
        return best

    def libraries(self) -> list[Library]:
        """The server's libraries."""
        raise NotImplementedError

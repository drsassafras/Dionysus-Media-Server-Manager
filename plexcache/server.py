"""HTTP server: the web UI plus a small JSON API (standard library only)."""

import base64
import hashlib
import ipaddress
import json
import logging
import mimetypes
import os
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import filehistory, ownhttps, plexbackup, routes, safewrites, secureheaders, themes
from .auth import SESSION_DAYS, Auth, trusted_proxy
from .config import SettingsError
from .i18n import M, jsonable, msg
from .plex import PlexError, check_pin, create_pin

log = logging.getLogger("plexcache")
WEB_DIR = os.path.join(os.path.dirname(__file__), "web")
SETTINGSLIB_DIR = os.path.join(os.path.dirname(__file__), "settingslib")   # (the settings library's drawer, settings.js, is served from here)
PAGES = {"/", "/health", "/caching", "/ssd", "/library", "/tools", "/optimizer", "/convert", "/dataset", "/merge", "/versions", "/folders", "/unlink", "/filechecks", "/plexchecks", "/mirrorchecks", "/processes", "/sync", "/mirrors", "/activity", "/system", "/features", "/settings", "/mirror"}  # the last three: links from before (0.15; Mirror Checks, once Mirror Health)
MAX_BODY = 1024 * 1024
# Everything that can be asked of this server, declared (routes: MyStandards' library, the app's copy; routes.json: each
# route, its inputs with their kinds and limits, what it changes). The door in front of the handler holds every request
# to it. For now it only says what it would refuse (the log, "routes") and lets the request on, until the table
# has been proven against the app in use; then what isn't declared is refused before any of the code here runs.
with open(os.path.join(os.path.dirname(__file__), "routes.json"), encoding="utf-8") as _fh:
    TABLE = routes.load(_fh.read())
# routes that send a saved token to an address the request names: refused with the login off, when every request is
# anyone's on the network (F-1-2026-052)
SIGNED_ONLY = {"/api/plex2/address"}
HEALTH_WAIT = 120  # seconds a library's first Library Health answer is waited for (the evaluator's: evaluate.py)
# The refusal page's own look (_refuse): a page that may not load the stylesheet, so its one <style>, allowed by its hash
REFUSED_CSS = "p{font:16px system-ui;margin:3em auto;max-width:36em}"
# What every response sends is the shared standard's (secureheaders: MyStandards' library, the app's copy), with what this
# app is: only its own files run or load, nothing else at all (default-src 'none'). A script or stylesheet runs only from
# a tag that carries its page's nonce (tagged: each page's own, never 'self'), and each <script src> carries its file's
# integrity hash too (Integrity-Policy). style-src takes no 'unsafe-inline' (F-1-2026-058): the pages' looks are app.css's,
# what a script works out is set through the CSSOM (app.js setHtml), and the one <style> is allowed by its hash. A script
# hands the page HTML or another script's address only through a Trusted Types policy named here (i18n.js: dionysus, which
# app.js uses too; decor.js: dionysus-decor; theme.js: dionysus-theme). The one browser feature the pages use is copying a
# command (clipboard-write).
SOURCES = {"style": ("'sha256-" + base64.b64encode(hashlib.sha256(REFUSED_CSS.encode()).digest()).decode() + "'",),
           "img": ("'self'", "data:"), "font": ("'self'",), "connect": ("'self'",), "manifest": ("'self'",), "form": "'self'",
           "policies": ("dionysus", "dionysus-decor", "dionysus-theme")}
ALLOW = ("clipboard-write",)
CSP = secureheaders.csp(**SOURCES, sandbox=True)   # (what every answer that isn't a page says: sandboxed)


def page_csp(nonce: str = "") -> str:
    """What a page says: its own nonce for its script and styles, never sandboxed."""
    return secureheaders.csp(nonce, **SOURCES)
MOST_BYTES = 10 ** 15  # the most a request's count of bytes is taken as (the routes' table says the same): a number with no end is no fault
REPORTS = secureheaders.Reports()  # what the pages' browsers report of that policy: a few a minute noted, the rest counted
_SENT: dict[tuple[str, bool, bool], list[tuple[str, str]]] = {}


def sent(cache: str = "no-store", https: bool = False, page: bool = False, nonce: str = "") -> list[tuple[str, str]]:
    """What every response sends (secureheaders), with its Cache-Control: built once for each. ``https``: the request
    came over HTTPS (the app's own, or a reverse proxy's), where the Reporting API is told where reports go too.
    ``page``: it's a page (HTML), never sandboxed, with ``nonce``, its own, for its script and style tags (built for it
    alone)."""
    if nonce:
        return secureheaders.headers(nonce, cache=cache, allow=ALLOW, https=https, page=True, **SOURCES)
    if (cache, https, page) not in _SENT:
        _SENT[cache, https, page] = secureheaders.headers(cache=cache, allow=ALLOW, https=https, page=page, **SOURCES)
    return _SENT[cache, https, page]


# A page's own tags: each <script> and stylesheet <link> given the response's nonce, and each <script src> its file's
# integrity hash with crossorigin (the page's Integrity-Policy refuses a script without both). ``served(path)`` is what
# the server serves at a script's path (its integrity hash), or None for one it serves nothing at.
_SCRIPT_TAG = re.compile(r'<script(?=[\s>])([^>]*)>')
_SRC = re.compile(r'\ssrc="(/[^"?#]*)[^"]*"')


def tagged(page: str, nonce: str, served) -> str:
    """``page`` with ``nonce`` on its script tags and stylesheet links, and each script file's integrity hash."""
    def script(m: re.Match) -> str:
        attrs = m.group(1)
        src = _SRC.search(attrs)
        if src:
            hashed = served(src.group(1))
            if hashed:
                attrs += f' integrity="{hashed}" crossorigin="anonymous"'
        return f'<script nonce="{nonce}"{attrs}>'
    return _SCRIPT_TAG.sub(script, page).replace('<link rel="stylesheet"', f'<link rel="stylesheet" nonce="{nonce}"')


def over_https(connection, headers, address: str) -> bool:
    """Whether a request came over HTTPS: on the app's own (PLEXCACHE_HTTPS), as a reverse proxy named in
    PLEXCACHE_TRUSTED_PROXY says (X-Forwarded-Proto, believed from it alone), or asked of the https:// name
    PLEXCACHE_URL gives (a proxy's own, which only it answers to)."""
    if secureheaders.https(connection, headers, proxied=trusted_proxy(address)):
        return True
    proxied = urllib.parse.urlsplit(os.environ.get("PLEXCACHE_URL", ""))
    return proxied.scheme == "https" and bool(proxied.netloc) and (headers.get("Host") or "").strip().lower() == proxied.netloc.lower()


def _plex_urls(app) -> list:
    """Add URLs to Plex: this NAS's tailnet address into Plex's Custom server access URLs (App.plex_add_custom_urls)."""
    try:
        return app.plex_add_custom_urls()
    except PlexError as e:
        raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None


def _integration_actions(app, path: str, body: dict) -> dict | None:
    """The System cards' buttons on Plex and Syncthing: Add Subnets to Plex LAN, Answer on All Networks, Add URLs to Plex, Syncthing's Test Again and
    Add Its Address. None when ``path`` isn't one of them."""
    if path == "/api/plex/lan":
        return {"networks": _plex_lan(app)}
    if path == "/api/plex/urls":
        return {"urls": _plex_urls(app)}
    if path == "/api/plex/interface":
        try:
            app.plex_any_interface()
        except PlexError as e:
            raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
        return {"started": True}
    if path == "/api/syncthing/address":
        return {"address": _syncthing_address(app, str(body.get("device") or ""))}
    if path == "/api/syncthing/test":
        app.syncthing.tick_async(force=True)
        return {"started": True}
    return None


def _syncthing_address(app, device: str) -> str:
    """Add Its Address: the mirror's host given to its Syncthing device (Syncthing.add_device_address), a refusal said the settings' way."""
    try:
        return app.syncthing.add_device_address(device)
    except ValueError as e:
        raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None


def _plex_lan(app) -> list:
    """Add Subnets to Plex LAN: this NAS's networks and the tailnet into Plex's LAN Networks (App.plex_add_lan_networks), Plex's
    refusal said the settings' way."""
    try:
        return app.plex_add_lan_networks()
    except PlexError as e:
        raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None


def _build_id() -> str:
    """A short fingerprint of the web UI's files. It changes whenever they do (after devtools or an
    update), so pages ask for the new files by name and open tabs know to reload themselves."""
    h = hashlib.sha1(usedforsecurity=False)
    for root, dirs, files in os.walk(WEB_DIR):
        dirs.sort()
        for name in sorted(files):
            try:
                with open(os.path.join(root, name), "rb") as fh:
                    h.update(name.encode() + b"\0" + fh.read())
            except OSError:
                pass
    return h.hexdigest()[:12]


BUILD = _build_id()
# In the HTML pages, /static/x.js and /static/x.css get "?v=<build>" so a browser can't keep using
# the files from before.
_ASSET = re.compile(r'(/static/[A-Za-z0-9_.-]+\.(?:js|css))"')


# Reachable without signing in: the sign-in page's own files and the container health check.
_UNMATCHED = object()   # (a part of do_POST that doesn't know the path: the next one is asked)
OPEN_PATHS = {"/healthz", "/login", "/theme.css", "/theme.js", "/favicon.ico"}  # (the sign-in page wears the theme too;
# a browser asks for /favicon.ico before anyone signs in)
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("application/manifest+json", ".webmanifest")


# The local network: private and link-local addresses, this machine, and the shared range VPNs such as
# Tailscale use (100.64.0.0/10 is never routed on the internet). Docker's own networks are private too.
LOCAL_NETS = [ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16", "100.64.0.0/10",
    "::1/128", "fc00::/7", "fe80::/10")]


def local_address(address: str) -> bool:
    """Is ``address`` (a client's IP) on the local network?"""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in n for n in LOCAL_NETS)


def host_allowed(host_header: str | None) -> bool:
    """Without a sign-in, answer only to this app's IP address or a local name. A public name could be
    DNS rebinding: someone else's web page pointing its own name at the NAS, so a browser on the
    network sends the page's requests here. (With a sign-in, such requests carry no session.)"""
    from .app import _is_local_name
    h = (host_header or "").strip().lower()
    if h.startswith("["):
        h = h[1:h.find("]")] if "]" in h else ""
    elif h.count(":") == 1:
        h = h.split(":")[0]
    if not h:
        return True  # (HTTP/1.0 sends none: not a browser)
    proxied = urllib.parse.urlsplit(os.environ.get("PLEXCACHE_URL", "")).hostname
    return h in ("localhost", proxied) or _is_local_name(h)


def _no_constants(name):
    raise ValueError(f"{name} isn't allowed")


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _plex2_call(app, path: str, body: dict) -> dict:
    """The mirrors (plex2.py): the account's servers; a library's mirror chosen on the Mirror page (its server reached first,
    said in the log); an address for a server entered by hand; a server (or every one) forgotten; read again."""
    mirrors = app.mirrors
    if path == "/api/plex2/servers":
        return {"servers": mirrors.list_servers()}
    if path == "/api/plex2/choose":
        app.activity.event("settings", mirrors.choose(str(body.get("key") or ""), str(body.get("state") or ""), str(body.get("server") or ""), str(body.get("their_key") or "")))
        sy = getattr(app, "syncthing", None)
        if sy is not None:  # (which Syncthing folder covers each mirrored library: looked at now, not at its next pass, REFRESH later)
            sy.tick_async(force=True)
    elif path == "/api/plex2/address":
        mirrors.set_address(str(body.get("server") or ""), str(body.get("url") or ""))
    elif path == "/api/plex2/forget":
        mirrors.forget(str(body.get("server") or ""))
    else:
        mirrors.refresh()
    app.run_checks_async()  # (Health follows the mirrors as they are now: nothing left about a server that's no longer one)
    return mirrors.snapshot()


def make_handler(app):
    """The HTTP handler for ``app``, its login checked."""
    auth = getattr(app, "auth", None) or Auth()
    refused, refused_lock = {}, threading.Lock()  # address -> when a refusal from it was last logged

    @secureheaders.quiet("PlexCache")  # no answer says what serves it: no Python, no version, no stock error page
    class Handler(BaseHTTPRequestHandler):
        timeout = 30  # drop connections that go quiet, so idle sockets can't pile up

        def log_message(self, format, *args):  # noqa: A002 — quiet access log unless debugging
            log.debug("%s - %s", self.address_string(), format % args)

        # ------------------------------------------------------------ utils
        def _https(self) -> bool:
            """Whether this request came over HTTPS (over_https): what its cookie is called and its headers say."""
            return over_https(self.connection, self.headers, self.client_address[0])

        def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None, nonce: str = ""):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            # Only this app's own files may run or load; nothing may frame the page (clickjacking), no other site's
            # window keeps a hold on it; never kept by a shared cache (no-store, unless the response says its own).
            # A page's script and styles run by its own nonce; what isn't a page is sandboxed.
            extra = dict(extra or {})
            page = ctype.split(";")[0].strip().lower() == "text/html"
            for k, v in sent(extra.pop("Cache-Control", "no-store"), self._https(), page, nonce):
                self.send_header(k, v)
            for k, v in extra.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data, status: int = 200):
            # Messages (M) go out as {"_t": template, "_p": values}, for each browser to translate.
            self._send(status, json.dumps(jsonable(data), default=str).encode(), "application/json", {"Cache-Control": "no-store"})

        def _error(self, message, status: int = 400):
            self._json({"error": message}, status)

        def _file(self, path: str):
            try:
                with open(path, "rb") as fh:
                    body = fh.read()
            except OSError:
                return self._error("not found", 404)
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            if ctype == "text/html":
                # (a page: its tags given this response's nonce and their files' hashes, so it's never kept: a copy
                # kept would carry a nonce no later response says)
                nonce = secrets.token_urlsafe(18)
                body = tagged(_ASSET.sub(lambda m: f'{m.group(1)}?v={BUILD}"', body.decode("utf-8")), nonce, self._integrity).encode("utf-8")
                return self._send(200, body, "text/html; charset=utf-8", {"Cache-Control": "no-store"}, nonce)
            if ctype.startswith("text/") or ctype in ("application/javascript",):
                ctype += "; charset=utf-8"
            # Always checked with the server; unchanged files are answered with a short 304.
            etag = '"' + hashlib.sha1(body, usedforsecurity=False).hexdigest()[:16] + '"'
            if etag in (self.headers.get("If-None-Match") or ""):
                return self._send(304, b"", ctype, {"Cache-Control": "no-cache", "ETag": etag})
            self._send(200, body, ctype, {"Cache-Control": "no-cache", "ETag": etag})

        def _theme_js(self) -> str:
            """The theme's script as it's served now: the settings' look, the build, and the hash of each file it loads."""
            # (each __SRI_<name>__ put in here, not by themes.py: the style sample's Before runs this server with the
            # approved themes.py, whose script() is all it may ask of it)
            text = themes.script(app.settings.section("themes")).replace("?v=__BUILD__", "?v=" + BUILD)
            for name in themes.ASSETS:
                text = text.replace(f"__SRI_{name}__", secureheaders.integrity(os.path.join(WEB_DIR, name)))
            return text

        def _integrity(self, path: str) -> str | None:
            """The integrity hash of the script served at ``path``: a file of the app's own, or the theme's script."""
            if path == "/theme.js":
                return secureheaders.integrity_of(self._theme_js().encode("utf-8"))
            name = path[len("/static/"):] if path.startswith("/static/") else ""
            if not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.js", name):
                return None
            try:
                return secureheaders.integrity(os.path.join(SETTINGSLIB_DIR if name == "settings.js" else WEB_DIR, name))
            except OSError:
                return None

        def _back(self) -> str:
            """Where the plex.tv sign-in window comes back to, to close itself (app.js): this app, at the address the
            browser asking has it at (its Origin, taken only where it's the Host it asked), "" where it doesn't say."""
            origin = urllib.parse.urlsplit(self.headers.get("Origin") or "")
            if origin.scheme not in ("http", "https") or not origin.netloc or origin.netloc.lower() != (self.headers.get("Host") or "").strip().lower():
                return ""
            return f"{origin.scheme}://{origin.netloc}/?plexauth=done"

        def _body(self) -> dict:
            # Only JSON is accepted, which also stops cross-site form posts.
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                raise SettingsError("expected application/json")
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise SettingsError("bad Content-Length") from None
            if n < 0 or n > MAX_BODY:
                raise SettingsError("request too large" if n > 0 else "bad Content-Length")
            raw = self.rfile.read(n) if n else b"{}"
            try:
                data = json.loads(raw or b"{}", parse_constant=_no_constants)  # NaN / Infinity aren't JSON
            except ValueError:
                raise SettingsError("invalid JSON") from None
            if not isinstance(data, dict):
                raise SettingsError("expected a JSON object")
            return data

        # ----------------------------------------------------------- routes
        def routes_refused(self, status: int, message: str):
            """The door's refusal (routes), answered this server's way: its headers, and never to who it doesn't answer at all."""
            if self._allowed(self.path.split("?", 1)[0]):
                self._error(message, status)

        def do_HEAD(self):
            self.do_GET()

        def _allowed(self, path: str) -> bool:
            """Refuse what this app shouldn't answer at all: devices outside the local network (when
            System → Local network only is on), and, without a sign-in, names that aren't local."""
            if path == "/healthz":
                return True
            if app.settings.section("general").get("lan_only") and not local_address(self.client_address[0]):
                self._refuse(path, M("outside the local network"),
                             M("Dionysus only answers devices on your local network. To use it from elsewhere, turn off "
                               "“Local network only” in System, from a device on your network."))
                return False
            if not auth.enabled and not host_allowed(self.headers.get("Host")):
                self._refuse(path, M("not a local name"),
                             M("Without a sign-in, Dionysus only answers to its IP address or a local name. Open it by "
                               "its IP address, set PLEXCACHE_URL to the address you use, or set PLEXCACHE_USERNAME and "
                               "PLEXCACHE_PASSWORD in the app’s YAML."))
                return False
            return True

        def _refuse(self, path: str, reason, why):
            # noted in the activity log once an hour per address (so scanners from the internet can't flood it)
            now, address = time.time(), self.client_address[0]
            with refused_lock:
                logged = now - refused.get(address, 0) < 3600
                refused[address] = refused.get(address, 0) if logged else now
            if not logged:
                app.activity.event("settings", M("refused a request from {address}: {why}", address=address, why=reason), "warn")
            if path in PAGES or path == "/login":
                page = "<!doctype html><meta charset=utf-8><title>Dionysus</title><style>" + REFUSED_CSS + "</style><p>"
                return self._send(403, (page + _html(str(why)) + "</p>").encode(), "text/html; charset=utf-8")
            return self._error(why, 403)

        def _signed_in(self, path: str) -> bool:
            """Let the request through, or answer it with the sign-in page / a 401."""
            # (and, where the app answers HTTPS of its own, its authority's certificate: a device needs it before it can sign in untroubled)
            if not auth.enabled or path in OPEN_PATHS or (path == "/authority.crt" and app.https) or path.startswith("/static/") or auth.request_ok(self.headers, auth.client(self.headers, self.client_address[0]), self._https()):
                return True
            if path in PAGES:
                self._file(os.path.join(WEB_DIR, "login.html"))
            else:
                self._error("sign in first", 401)
            return False

        def _peer(self, method: str):
            """The other Dionysus's requests (peerlink.py): open for its hello and its pairing, signed with the pairing's
            key for the rest — never the web UI's sign-in."""
            raw = b""
            if method == "POST":
                if not self._same_origin():  # (the other Dionysus is no browser: a page of another site never asks for it)
                    return self._error("requests from other sites aren't accepted", 403)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    return self._error("bad Content-Length", 400)
                if n < 0 or n > MAX_BODY:
                    return self._error("request too large", 400)
                raw = self.rfile.read(n) if n else b""
            links = getattr(app, "peerlinks", None)
            if links is None:
                return self._error("not found", 404)
            status, answer = links.handle(method, self.path, self.headers, raw, self.client_address[0])
            return self._json(answer, status)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path.startswith("/peer/"):
                return self._peer("GET") if self._allowed(path) else None
            if not self._allowed(path) or not self._signed_in(path):
                return
            # (how the browser reached us is noted from a sign-in or a change it sends, never from a read: noting it keeps
            # web.json and can fill in Plex's and TrueNAS's addresses, and a read changes nothing — safewrites)
            if path in PAGES:
                return self._file(os.path.join(WEB_DIR, "index.html"))
            if path == "/login":
                return self._file(os.path.join(WEB_DIR, "login.html" if auth.enabled else "index.html"))
            if path == "/favicon.ico":  # where a browser without SVG favicons looks (dev/icons.js makes it)
                return self._file(os.path.join(WEB_DIR, "favicon.ico"))
            if path.startswith("/static/"):
                name = path[len("/static/"):]
                if not re.fullmatch(r"(i18n/|fonts/)?[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", name):
                    return self._error("not found", 404)
                if name == "settings.js":   # (the settings' drawer: the app's copy of the shared library, beside its reader)
                    return self._file(os.path.join(SETTINGSLIB_DIR, name))
                return self._file(os.path.join(WEB_DIR, name))
            if path == "/healthz":
                return self._json({"ok": True, "version": app.version})
            if path == "/authority.crt":
                # the app's own HTTPS (ownhttps): the authority's certificate, for a browser's computer to trust — what
                # every HTTPS answer shows anyone already, never a key; open then, so it can be had before signing in
                body = app.https.authority() if app.https else None
                if body is None:
                    return self._error("not found", 404)
                return self._send(200, body, "application/x-x509-ca-cert", {"Content-Disposition": 'attachment; filename="dionysus-authority.crt"'})
            if path in ("/theme.css", "/theme.js"):
                # the themes' colours, and which one shows (themes.py): asked for again on every page load, never kept
                ts = app.settings.section("themes")
                body, ctype = (themes.css(ts), "text/css") if path == "/theme.css" else (self._theme_js(), "application/javascript")
                return self._send(200, body.encode("utf-8"), ctype + "; charset=utf-8", {"Cache-Control": "no-store"})
            if path == "/api/themes/download":
                # a theme as a file (System → Themes): a built-in one as a copy to rename and change
                tid = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]
                theme = next((t for t in themes.everything((app.settings.section("themes")).get("custom")) if t["id"] == tid), None)
                if theme is None:
                    return self._error("no such theme", 404)
                name = theme["id"] + ("-copy" if theme.get("builtin") else "")
                return self._send(200, themes.download(theme).encode("utf-8"), "application/json",
                                  {"Content-Disposition": f'attachment; filename="dionysus-theme-{name}.json"', "Cache-Control": "no-store"})
            if path == "/api/settings/catalog":
                # every setting settings.toml says, for the drawer: each one's definition and info, and each as it stands
                return self._json(app.settings.page())
            if path == "/api/state":
                # the page open and its library ("focus=<page>:<library>"): evaluated first, its data read first (evaluate.py)
                focus = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("focus") or [""])[0]
                if ":" in focus:
                    app.evaluator.focus(*focus.split(":", 1))
                return self._json(dict(app.state(), build=BUILD))  # (build: see app.js load())
            if path == "/api/tools/readiness":  # before files change: room for it, and a recent snapshot (safety.py)
                from .safety import readiness
                rq = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                key, need = (rq.get("key") or [""])[0], (rq.get("needed") or ["0"])[0]
                if not app.library_info(key):
                    return self._error("not found", 404)
                if need != "largest":
                    try:
                        need = min(max(0, int(need)), MOST_BYTES)
                    except ValueError:
                        need = 0
                try:
                    retained = min(max(0, int((rq.get("retained") or ["0"])[0])), MOST_BYTES)
                except ValueError:
                    retained = 0
                tool = (rq.get("tool") or [""])[0]
                if tool == "optimizer":  # (what a snapshot keeps of a library's rewrite: the files still to do)
                    retained = retained or int(((app.optimizing.summary or {}).get(key) or {}).get("todo_bytes") or 0)
                return self._json(jsonable(readiness(app, key, need, keeps=(rq.get("keeps") or [""])[0] == "1", retained=retained, tool=tool)))
            if path == "/api/optimizer/files":  # the Optimizer page: a page of one library's files to optimize, each a card
                q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                arg = lambda k, d="": (q.get(k) or [d])[0]  # noqa: E731
                if not app.library_info(arg("key")):
                    return self._error("not found", 404)
                try:
                    off, lim = int(arg("offset") or 0), max(1, min(200, int(arg("limit") or 25)))
                except ValueError:
                    return self._error("bad offset", 400)
                return self._json(jsonable(app.optimizing.files_todo(arg("key"), off, lim)))
            if path.startswith("/api/library"):
                # The Library Health page: a library's files with their layouts, or one file in full
                q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                arg = lambda k, d="": (q.get(k) or [d])[0]  # noqa: E731
                if path == "/api/library":
                    try:
                        off, lim = max(0, int(arg("offset", "0"))), min(1000, max(1, int(arg("limit", "100"))))
                    except ValueError:
                        return self._error("bad request", 400)
                    if not app.library_info(arg("key")):
                        return self._error("not found", 404)
                    return self._json(jsonable(app.library_view(arg("key"), off, lim, arg("q"))))
                if path == "/api/library/blocks":
                    try:
                        numbers = [int(x) for x in arg("n").split(",") if x]
                        got = app.block_estimates(arg("path"), numbers)
                    except (ValueError, OSError) as e:
                        return self._error(str(e), 400)
                    return self._json({"blocks": got}) if got is not None else self._error("not found", 404)
                if path == "/api/library/health":  # Library Health: one library's items through the content checks
                    key = arg("key")
                    if not app.library_info(key):
                        return self._error("not found", 404)
                    ev = app.evaluator
                    if ev.started and not app.health_current(key):
                        # worked out by the evaluator, never here: the answer kept meanwhile (the page's counts say they're
                        # still to come, and it asks again once they're in), or the first one waited for
                        kept = app.health_kept(key)
                        if kept is not None:
                            return self._json(jsonable(kept))
                        try:
                            ev.bring("health", key, timeout=HEALTH_WAIT)
                        except ValueError as e:
                            return self._error(e.args[0] if e.args else str(e), 503)
                    return self._json(jsonable(app.library_health(key)))
                if path == "/api/library/file":
                    try:
                        got = app.file_view(arg("path"))
                    except OSError as e:
                        return self._error(str(e), 404)
                    return self._json(jsonable(got)) if got else self._error("not found", 404)
                return self._error("not found", 404)
            if path == "/api/match":
                # a Plex match (plex://…), looked up on Plex's metadata service: what it is, and its poster
                qs = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                try:
                    got = app.match_info((qs.get("guid") or [""])[0], image=bool((qs.get("image") or [""])[0]))
                except Exception:  # noqa: BLE001 — plex.tv unreachable, or no such entry
                    return self._error("not found", 404)
                if got is None:
                    return self._error("not found", 404)
                if isinstance(got, bytes):
                    return self._send(200, got, "image/jpeg", {"Cache-Control": "private, max-age=86400"})
                return self._json(got)
            if path == "/api/poster":
                # a small poster beside a file or what plays (from Plex, through this app: the browser has no Plex token)
                qs = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                p = (qs.get("path") or [""])[0]
                if not re.fullmatch(r"/library/metadata/\d+/(thumb|art)/\d+", p):
                    return self._error("not found", 404)
                try:
                    data = app.poster_thumb(p, (qs.get("server") or [""])[0])
                except Exception:  # noqa: BLE001 — Plex unreachable, or no such poster: no thumbnail
                    return self._error("not found", 404)
                return self._send(200, data, "image/jpeg", {"Cache-Control": "private, max-age=86400"})
            if path.startswith("/api/processes"):
                # The Processes page: the job running now, every job in the log, a job's files, and the export
                q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                arg = lambda k, d="": (q.get(k) or [d])[0]  # noqa: E731
                if path == "/api/processes":
                    return self._json({"job": app.jobs.snapshot(), "queue": app.jobs.queued(), "jobs": app.jobs.log.jobs(),
                                       "plex_backups": plexbackup.listing(app)})  # (the backups of Plex's records: each with its Revert)
                if path == "/api/processes/files":
                    try:
                        off, lim = max(0, int(arg("offset", "0"))), min(1000, max(1, int(arg("limit", "200"))))
                    except ValueError:
                        return self._error("bad request", 400)
                    d = app.jobs.log.files(arg("job"), off, lim, sort=arg("sort") or "file", fill=lambda rows: app.optimizing.describe(rows, arg("job")))
                    for f in d["files"]:  # each written file's chart: what caching keeps of it, just before and after
                        f["views"] = filehistory.file_views(f.pop("mix_before", None), f.pop("mix_after", None))
                    tool = app.tools.get(str(d.get("tool") or "")) if d.get("kind") == "tool" else None
                    d["columns"] = [{"id": cid, "name": name} for cid, name in tool.history] if tool else []  # (a tool's run: its own columns)
                    return self._json(jsonable(d))
                if path == "/api/processes/export":
                    fmt = "json" if arg("format") == "json" else "csv"
                    body, ctype = app.jobs.log.export(fmt)
                    return self._send(200, body, ctype, {"Content-Disposition": f'attachment; filename="plex-cache-jobs.{fmt}"',
                                                         "Cache-Control": "no-store"})
                return self._error("not found", 404)
            if path == "/api/coverage":
                # How much of each library was cached, hour by hour (asked for when the card is shown)
                return self._json(app.coverage.series({lib["key"]: lib.get("title") for lib in app.libraries}))
            if path == "/api/cachelog/export":
                # The whole cache log (what was cached when, and every count), to look into problems
                body = json.dumps(jsonable(app.diagnostics()), indent=1, default=str).encode()
                return self._send(200, body, "application/json",
                                  {"Content-Disposition": 'attachment; filename="plex-cache-cachelog.json"', "Cache-Control": "no-store"})
            if path == "/api/export":
                body = json.dumps(app.settings.export(), indent=2).encode()
                return self._send(200, body, "application/json",
                                  {"Content-Disposition": 'attachment; filename="plex-cache-settings.json"'})
            return self._error("not found", 404)

        def _themes(self, path: str, body: dict):
            """System → Themes (themes.py): a theme file added, or an added one taken away."""
            try:
                tid = themes.upload(app.settings, body.get("theme")) if path.endswith("upload") else themes.remove(app.settings, body.get("id"))
            except themes.ThemeError as e:
                raise SettingsError(e.args[0]) from None
            return self._json(dict({"settings": app.settings.public()}, **({"id": tid} if tid else {})))

        def _same_origin(self) -> bool:
            """A browser says which page a request came from (Origin). Changes are only
            taken from this app's own pages; scripts and tools send no Origin at all."""
            # (and says when another site's page sent it, whatever else it carries: Sec-Fetch-Site)
            if (self.headers.get("Sec-Fetch-Site") or "").strip().lower() == "cross-site":
                return False
            origin = self.headers.get("Origin")
            if not origin:
                return True
            # Behind a reverse proxy the browser's address is the proxy's: accept that too.
            ours = {(self.headers.get("Host") or "").lower(), (self.headers.get("X-Forwarded-Host") or "").lower(),
                    urllib.parse.urlsplit(os.environ.get("PLEXCACHE_URL", "")).netloc.lower()}
            return urllib.parse.urlsplit(origin).netloc.lower() in ours - {""}

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if not self._allowed(path):
                return
            if path.startswith("/peer/"):
                return self._peer("POST")
            if not self._same_origin():
                return self._error("requests from other sites aren't accepted", 403)
            if path == "/csp-report":  # (secureheaders.REPORTS)
                return self._report(path)
            try:
                body = self._body()
            except SettingsError as e:
                return self._error(msg(e), 415 if "json" in str(e) else 400)
            if path == "/login":
                return self._login(body)
            if path == "/logout":
                auth.revoke(auth.cookie_value(self.headers, self._https()), auth.client(self.headers, self.client_address[0]))
                # (and the browser told to drop what it kept of the app's pages and its cookies — not its own storage: the
                # theme picked is the browser's, not the session's. A browser heeds it over HTTPS and on this computer)
                return self._send(200, b'{"ok": true}', "application/json", {"Set-Cookie": auth.cookie("", 0, secure=self._https()), "Clear-Site-Data": '"cache", "cookies"'})
            if not self._signed_in(path):
                return
            app.note_host(self.headers.get("Host"))
            try:
                for part in (self._post_settings, self._post_tools, self._post_migration, self._post_library, self._post_job,
                             self._post_plex):   # (in turn: the first that knows the path answers it)
                    if part(path, body) is not _UNMATCHED:
                        return
            except SettingsError as e:
                return self._error(msg(e), 400)
            return self._error("not found", 404)

        def _report(self, path: str):
            """A browser's own report of something a page did that its security policy stopped (the policy's
            report-uri): noted in the activity log, a line of what was stopped and where. It carries no token of the
            page's (the browser sends it by itself), so it's taken from a signed-in browser, small, and a few a minute."""
            if not self._signed_in(path):
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > secureheaders.REPORT_MAX:
                return self._error("request too large", 413)
            line = REPORTS.take(self.rfile.read(n) if n else b"")
            if line:
                app.activity.event("settings", M("A page’s security policy stopped something, and the browser reported it: {what}", what=line), "warn")
            self._send(204, b"", "text/plain")

        def _login(self, body: dict):
            """The sign-in page's POST: the username and password checked, a session's cookie when they're right."""
            if not auth.enabled:
                return self._json({"ok": True})
            user, pw = body.get("username", ""), body.get("password", "")
            if not isinstance(user, str) or not isinstance(pw, str) or len(user) > 256 or len(pw) > 1024:
                return self._error(M("username and password must be text"), 400)
            user = user.strip()  # (a space from autofill or a paste shouldn't refuse the sign-in)
            address = auth.client(self.headers, self.client_address[0])
            if auth.locked_out(address):
                return self._error(M("Too many wrong passwords from this device. Try again in 15 minutes."), 429)
            ok = auth.check_password(user, pw)
            auth.note_attempt(address, ok)
            if ok:
                if auth.default_password:
                    app.activity.event("settings", M("sign-in refused: the default password hasn’t been changed"), "warn")
                    return self._error(M("The default password can’t be used. Set your own PLEXCACHE_PASSWORD (and "
                                         "username) in the app’s YAML in TrueNAS — Apps → plex-cache → Edit — then sign "
                                         "in with it."), 403)
                app.activity.event("settings", M("signed in to the web UI"))
                app.note_host(self.headers.get("Host"))   # (signed in now: how the browser reached us, noted)
                return self._send(200, b'{"ok": true}', "application/json",
                                  {"Set-Cookie": auth.cookie(auth.new_session(address), SESSION_DAYS * 86400, secure=self._https())})
            app.activity.event("settings", M("failed sign-in from {address}", address=self.address_string()), "warn")
            return self._error(M("wrong username or password"), 401)

        def _post_settings(self, path: str, body: dict):
            """do_POST's settings and the runs it starts: Settings, Test, Run Checks, MQTT, the benchmark, warm-up, the cache log, an optimizer run."""
            if path == "/api/settings":
                libs = (body.get("nextepisode") or {}).get("libraries") if isinstance(body.get("nextepisode"), dict) else None
                if libs is not None:
                    app.check_prefetch_libraries(libs)
                for feature in ("warmup", "nowplaying"):
                    sec = body.get(feature)
                    if isinstance(sec, dict) and sec.get("enabled") is True:
                        ok, why = app.feature_available(feature)
                        if not ok:
                            raise SettingsError(why)
                app.settings.update(body, api=True)
                moved = list(app.settings.moved)
                if moved:  # (a service moved to another host: its secret and pin went with the old one, F-1-2026-035)
                    app.activity.event("settings", M("{services} moved to another address: sign in or enter the key again, for the new one",
                                                     services=", ".join(moved)), "warn")
                if getattr(app, "ha", None):
                    app.ha.wake.set()  # Home Assistant shows the change straight away
                if (body.get("general") or {}).get("update_check") is True and getattr(app, "updates", None):
                    app.updates.wake.set()  # check now, rather than in a few hours
                # Re-run the checks this setting affects, so the page shows whether it worked.
                if any(k in body for k in ("plex", "truenas")):
                    app.test_connections_async(then_checks=True, rescan="plex" in body)
                elif "syncthing" in body:  # (its card's lights: asked again now, nothing else re-run)
                    app.syncthing.tick_async(force=True)
                    if any(k.startswith(("throttle", "giveway")) for k in body["syncthing"]):
                        app.syncthing.throttle_tick()  # (what's held follows the settings at once)
                elif set(body) != {"themes"}:  # (a theme changes nothing a check looks at)
                    app.run_checks_async(rescan="excluded_libraries" in body.get("general", {}))
                return self._json({"settings": app.settings.public(), "moved": moved})
            if path in ("/api/themes/upload", "/api/themes/remove"):
                return self._themes(path, body)
            if path == "/api/test":
                app.test_connections_async(then_checks=True, rescan=True)
                return self._json({"started": True})
            if path == "/api/tls/trust":  # Trust New Certificate: the one the service answers with now pinned in the old one's place
                service = str(body.get("service") or "")
                if not re.fullmatch(r"(plex|truenas|syncthing|mqtt|plex2:[A-Za-z0-9_-]{1,64})", service):
                    raise SettingsError(M("unknown service"))
                fp = str(body.get("fingerprint") or "").lower()
                if not re.fullmatch(r"[0-9a-f]{64}", fp):
                    raise SettingsError(M("the certificate’s fingerprint is missing"))
                got = app.trust_certificate(service, fp)
                if "error" not in got:
                    app.test_connections_async(then_checks=False)
                return self._json(got)
            if path == "/api/checks":
                rescan = body.get("rescan", True)
                if not isinstance(rescan, bool):
                    raise SettingsError(M("rescan must be true or false"))
                app.run_checks_async(rescan=rescan)
                return self._json({"started": True})
            if path == "/api/mqtt/reconnect":
                app.ha.retry()
                return self._json({"started": True})
            if path == "/api/benchmark":
                app.run_benchmark()
                return self._json({"started": True})
            if path == "/api/warmup/run":
                return self._json({"started": app.start_warmup(manual=True)})
            if path == "/api/cachelog/reset":
                app.cachelog.reset_stats()
                app.cachelog.save(force=True)
                app.activity.event("settings", M("“How Long Cached Data Lasts” started again"))
                return self._json({"reset": True})
            if path == "/api/optimize/adopt":
                # a library's optimizer choices made the same as another Dionysus's that shares its folders (its marker: peers.py)
                key, inst = body.get("library"), body.get("instance")
                if not isinstance(key, str) or not app.library_info(key) or not isinstance(inst, str) or not inst:
                    raise SettingsError(M("library and instance are needed"))
                from . import peers
                got = peers.adopt_choices(app, key, inst)
                if got["changed"]:
                    app.activity.event("settings", M("{library}: the optimizer’s choices are now {name}’s", library=(app.library_info(key) or {}).get("title") or key, name=got["name"]))
                    threading.Thread(target=app.publish_peers, name="peers", daemon=True).start()  # (the other side hears of it; Health and the Optimizer page follow)
                    app.run_checks_async()
                return self._json({"changed": got["changed"], "settings": app.settings.public()})
            if path == "/api/optimize/library":
                key = body.get("library")
                if not isinstance(key, str) or not app.library_info(key):
                    raise SettingsError(M("unknown library: {key}", key=str(key)))
                mode = body.get("mode", "optimize")
                if mode not in ("optimize", "covers"):
                    raise SettingsError(M("mode must be optimize or covers"))
                from . import peers, safety
                why = peers.optimizer_conflict(app, key) or app.mirror_health.hold(key)
                if why:
                    raise SettingsError(why)  # (another Dionysus would undo it, or wouldn't see the claims: said on Health / Mirror Checks too)
                if mode == "optimize":  # files are rewritten: room for the largest (and what a snapshot keeps of the rewritten), and a backup that can be made
                    sums = (app.optimizing.summary or {}).get(key) or {}
                    ready = safety.readiness(app, key, "largest", retained=int(sums.get("todo_bytes") or 0), tool="optimizer")
                    if not ready["ready"]:
                        raise SettingsError(M("Not yet: {why}", why=safety.why_not(ready)))
                files = body.get("files")  # (the files ticked on the page, their Plex paths; none: every file that needs it)
                if files is not None and (mode != "optimize" or not isinstance(files, list) or not all(isinstance(f, str) for f in files) or not files):
                    raise SettingsError(M("files must be a list of the files to optimize"))
                got = app.optimizing.queue(key, mode, files)  # now, or after the jobs before it
                return self._json({"started": got == "started", "queued": got == "queued"})
            return _UNMATCHED

        def _post_tools(self, path: str, body: dict):
            """do_POST's cards and tools: Plex and Syncthing, a mirror's link, updates, snapshots, a tool's scan and apply, trash, conversions."""
            got = _integration_actions(app, path, body)  # (System → Plex and Syncthing: the cards' buttons)
            if got is not None:
                return self._json(got)
            if path.startswith("/api/peer/"):
                # System → Mirror Dionysus (peerlink.py): Pair Now and Unpair on a mirror's link ({"server": its id}), Test Again on every one
                link = app.peerlinks.for_server(str(body.get("server") or ""))
                if path == "/api/peer/test":
                    app.peerlinks.tick_async(force=True, asked=True)
                elif link is None:
                    raise SettingsError(M("Which mirror: name its server."))
                elif path == "/api/peer/pair":
                    link.pair_now(str(body.get("code") or ""))  # (the code read off the other side's page, if one was typed)
                elif path == "/api/peer/unpair":
                    link.unpair()
                else:
                    raise SettingsError(M("unknown action"))
                return self._json(jsonable(app.peerlinks.snapshot()))
            if path == "/api/sync/discover":  # the Mirror page's Look for Mirrors: the account's servers that may be mirrors (sync.py)
                app.sync.discover_async()
                return self._json({"started": True})
            if path == "/api/updates/check":  # Check Now: GitHub asked for the newest version (and, on dev, commit)
                app.updates.check_async()
                return self._json(app.updates.status())
            if path == "/api/updates/apply":  # Update Now: the newer image pulled and the app redeployed by TrueNAS
                try:
                    return self._json(app.update_now())
                except ValueError as e:
                    raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
            if path == "/api/tools/snapshot":  # a snapshot of the library's datasets, "I've made a backup", or the last error dismissed: {"library", "action": "take" | "ack" | "dismiss"}
                from . import safety
                key = str(body.get("library") or "")
                if not app.library_info(key):
                    raise SettingsError(M("unknown library: {key}", key=key))
                try:
                    if body.get("action") == "dismiss":
                        safety.errors(app).pop(key, None)
                    else:
                        safety.take_snapshot(app, key, str(body.get("tool") or ""))
                except ValueError as e:
                    raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
                return self._json(jsonable(safety.readiness(app, key)))
            if path.startswith("/api/tools/"):
                # a tool (tools/): {"action": "scan", "library", "options"} or {"action": "apply", "ids": [...]}
                tool = app.tools.get(path[len("/api/tools/"):])
                if tool is None:
                    raise SettingsError(M("unknown tool"))
                action = body.get("action")
                if action == "scan":
                    started = tool.scan_async(str(body.get("library") or ""), body.get("options") if isinstance(body.get("options"), dict) else {},
                                              refresh=bool(body.get("refresh", True)))  # (Scan Again gathers the data again; the page's own first scan takes it as it is)
                elif action == "apply":
                    choices = c if isinstance(c := body.get("choices"), dict) else {}
                    try:
                        started = tool.apply_async([str(i) for i in body.get("ids") or []], {str(k): v for k, v in choices.items() if isinstance(v, dict)})
                    except ValueError as e:
                        raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
                else:
                    raise SettingsError(M("unknown action"))
                return self._json(dict(jsonable(tool.snapshot()), started=started))
            if path == "/api/trash":
                # a file a tool set aside (trash.py): {"path", "action": "purge" | "restore" | "keep"}
                try:
                    app.trash.act(str(body.get("path") or ""), str(body.get("action") or ""))
                except ValueError as e:
                    raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
                return self._json(jsonable(app.trash.snapshot()))
            if path == "/api/conversions":
                # A converted file's original (converting.py): {"original", "action": "delete" | "keep" | "check"}
                try:
                    app.conversions.act(str(body.get("original") or ""), str(body.get("action") or ""))
                except ValueError as e:
                    why = e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))
                    raise SettingsError(why) from None
                return self._json(jsonable(app.conversions.snapshot()))
            return _UNMATCHED

        def _post_migration(self, path: str, body: dict):
            """do_POST's library folder made a dataset (migrating.py): one action at a time."""
            if path == "/api/migration":
                # Turning a library folder into a dataset (migrating.py): one action at a time
                mig, action = app.migration, body.get("action")
                try:
                    if action == "plan":
                        return self._json(jsonable(mig.plan(str(body.get("library") or ""), str(body.get("folder") or ""))))
                    if action == "check":
                        return self._json(jsonable(mig.refresh(force=True)))
                    if action == "scope":  # both servers, or this one only
                        return self._json(jsonable(mig.set_scope(str(body.get("scope") or ""))))
                    if action in ("sync_paused", "sync_resumed", "sync_checked", "sync_ignore", "sync_pause", "sync_resume", "files_checked", "plex_restarted"):  # what you've done where the app can't see; or done through Syncthing's API
                        return self._json(jsonable(mig.confirm(action)))
                    if action in ("copy", "catchup"):
                        if action == "copy":  # the folder copied into the new dataset: a recent snapshot first (room is among its own checks)
                            from . import safety
                            ready = safety.readiness(app, str((mig.state or {}).get("library") or ""), 0, keeps=True, tool="dataset")
                            if not ready["ready"]:
                                raise SettingsError(M("Not yet: {why}", why=safety.why_not(ready)))
                        return self._json(jsonable(mig.start_copy(mirror=action == "catchup")))
                    if action in ("pause", "resume"):
                        app.jobs.pause(action == "pause")
                        return self._json(jsonable(mig.refresh()))
                    if action == "stop":
                        app.jobs.cancel()
                        return self._json(jsonable(mig.refresh()))
                    if action == "pass_then_move":
                        return self._json(jsonable(mig.pass_then_move()))
                    if action == "rename_old":
                        return self._json(jsonable(mig.rename_old()))
                    if action == "undo_rename":
                        return self._json(jsonable(mig.undo_rename()))
                    if action == "delete_old":
                        return self._json(jsonable(mig.delete_old()))
                    if action == "restart":
                        return self._json(jsonable(mig.restart()))
                    if action == "plex_restart":  # Plex restarted through TrueNAS
                        return self._json(jsonable(mig.restart_plex()))
                    if action == "cancel":  # what was cancelled, for the page to say (None: a finished one closed)
                        return self._json(jsonable({"cancelled": mig.cancel()}))
                    if action == "dismiss":  # the note that a conversion was cancelled, closed
                        return self._json(jsonable(mig.dismiss()))
                except ValueError as e:
                    why = e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))  # (translated, when it can be)
                    raise SettingsError(why) from None
                raise SettingsError(M("unknown action"))
            return _UNMATCHED

        def _post_library(self, path: str, body: dict):
            """do_POST's Library Health and the optimizer's scans: ignored issues, a check page's Scan Again, a survey."""
            if path == "/api/library/health/ignore":
                # an item's Library Health issues ignored (greyed out, kept for good) or brought back:
                # {"library", "item", "action": "ignore" | "restore", "ids": [check ids]}
                from .libhealth import set_ignored
                key = str(body.get("library") or "")
                if not app.library_info(key) or not body.get("item"):
                    raise SettingsError(M("unknown library: {key}", key=key))
                from .libhealth import ignored, scanning
                busy = scanning(app, key, [str(i) for i in body.get("ids") or []] or ((ignored(app).get(key) or {}).get(str(body["item"])) or []))
                if busy:
                    raise SettingsError(busy)
                if body.get("action") == "ignore":
                    set_ignored(app, key, str(body["item"]), [str(i) for i in body.get("ids") or []])
                elif body.get("action") == "restore":  # (``ids``: those only; none: every one)
                    ids = [str(i) for i in body.get("ids") or []]
                    set_ignored(app, key, str(body["item"]), ids or None, restore=True)
                else:
                    raise SettingsError(M("unknown action"))
                return self._json({"ok": True})
            if path in ("/api/library/health/scan", "/api/library/health/action"):
                # a check page whose findings are worked out in the background (Mirror Checks, libhealth.SOURCES): Scan
                # Again {"library", "category"}; a finding's action (Scan Folder) {"library", "item", "check"}
                from . import libhealth
                key = str(body.get("library") or "")
                if not app.library_info(key):
                    raise SettingsError(M("unknown library: {key}", key=key))
                try:
                    if path == "/api/library/health/scan":
                        return self._json({"started": libhealth.scan(app, key, str(body.get("category") or ""))})
                    if not body.get("item") or not body.get("check"):
                        raise SettingsError(M("item and check must name the finding"))
                    return self._json({"said": jsonable(libhealth.act(app, key, str(body["item"]), str(body["check"])))})
                except (ValueError, PlexError) as e:
                    raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
            if path == "/api/library/survey":
                # read the layout of a library's files (Library Health): {"library", "force"?, "pause"?}.
                # One library at a time: starting one pauses the other, which carries on when started again.
                key = body.get("library")
                if not isinstance(key, str) or not app.library_info(key):
                    raise SettingsError(M("unknown library: {key}", key=str(key)))
                if body.get("pause"):
                    app.inspector.pause(key)
                    return self._json(app.inspector.snapshot())
                # "force": every file again; otherwise only files new or changed since they were inspected
                return self._json(app.inspector.start(key, force=bool(body.get("force"))))
            if path == "/api/optimizer/survey":  # the Optimizer page's Scan Again: every library's files looked at again now
                app.optimizing.survey_soon()
                return self._json({"started": True})
            if path == "/api/optimizer/check":
                # The optimizer's setup steps, checked again now (the Optimizer page's "Check again")
                return self._json(jsonable(app.optimizing.diagnose()))
            return _UNMATCHED

        def _post_job(self, path: str, body: dict):
            """do_POST's file job running now (pause, resume, cancel, retry, revert…)."""
            if path == "/api/job":
                # The file job running now, whatever kind: {"action": "pause" | "resume" | "cancel"}
                a = body.get("action")
                if a == "dismiss":
                    app.jobs.dismiss()
                    return self._json({"ok": True})
                if a == "retry":  # a failed file (from the job log), tried again after the file in hand
                    got = app.optimizing.retry(str(body.get("job") or ""), str(body.get("file") or ""))
                    return self._json({"ok": got is not None})
                if a == "remove":  # queued work, taken off the queue
                    return self._json({"ok": app.jobs.remove(str(body.get("id") or ""))})
                if a == "plex_revert":  # Plex's records put back from a backup of them (plexbackup.py): {"id"}
                    try:
                        return self._json(plexbackup.revert(app, str(body.get("id") or "")))
                    except ValueError as e:
                        raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
                if a in ("revert", "rollback"):  # a tool's run undone: its changed files put back from the backup, or the whole snapshot rolled back
                    from .tools import revert_job, rollback_job
                    try:
                        return self._json((revert_job if a == "revert" else rollback_job)(app, str(body.get("job") or "")))
                    except ValueError as e:
                        raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
                ok = app.jobs.pause(a == "pause") if a in ("pause", "resume") else app.jobs.cancel() if a == "cancel" else None
                if ok is None:
                    raise SettingsError(M("unknown action"))
                return self._json({"ok": ok})
            return _UNMATCHED

        def _post_plex(self, path: str, body: dict):
            """do_POST's warm-up stop and the Plex sign-ins (a PIN, the second server's calls)."""
            if path == "/api/warmup/stop":
                app.stop_warmup()
                return self._json({"stopping": True})
            # Has the Plex sign-in been approved yet? (A POST: it saves the token when it has.)
            # /api/plex2/pin/<id>: the second Plex server's sign-in (its account's token, to list its servers)
            m = re.fullmatch(r"/api/plex(2?)/pin/(\d{1,12})", path)
            if m:
                try:
                    token = check_pin(app.settings.section("general")["client_id"], int(m.group(2)))
                except PlexError as e:
                    return self._error(msg(e), 502)
                if token and m.group(1):
                    app.settings.update({"plex2": {"account_token": token}})
                    app.activity.event("settings", M("signed in with Plex for the second server"))
                elif token:
                    app.settings.update({"plex": {"token": token}})
                    app.activity.event("settings", M("signed in with Plex"))
                    app.test_connections_async(then_checks=True, rescan=True)
                return self._json({"done": bool(token)})
            if path in ("/api/plex2/servers", "/api/plex2/address", "/api/plex2/forget", "/api/plex2/refresh", "/api/plex2/choose"):
                if path in SIGNED_ONLY and not auth.enabled:
                    raise SettingsError(M("Entering an address by hand needs a sign-in: set PLEXCACHE_USERNAME and PLEXCACHE_PASSWORD in the app’s YAML."))
                try:
                    return self._json(jsonable(_plex2_call(app, path, body)))
                except ValueError as e:
                    raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
            if path in ("/api/plex/pin", "/api/plex2/pin"):
                try:
                    return self._json(create_pin(app.settings.section("general")["client_id"], self._back()))
                except PlexError as e:
                    return self._error(msg(e), 502)
            return _UNMATCHED

    # (each request said, so a read that writes is caught: safewrites; and before that, held to the table: routes)
    return routes.handler(TABLE, refuse=False)(safewrites.handler(Handler))


def serve(app, host: str, port: int):
    """The web server run for ``app`` at ``host``:``port``."""
    safewrites.install()   # (every write made while a GET is answered is seen from here on)
    # (bounded: a sender that sends nothing, or a byte at a time, is dropped, and no more connections than its most are held at once)
    # (PLEXCACHE_HTTPS: over TLS with the app's own certificate, where it could be made — ownhttps; else plain HTTP, said)
    tls = None
    if ownhttps.asked():
        app.https = ownhttps.Own(app.config_dir, note=lambda said, level="info": app.activity.event("settings", said, level))
        app.https.renew(app.https_hosts())
        tls = app.https.current   # (asked each connection: a certificate made later is served without a restart)
        threading.Thread(target=app.https.keep_fresh, args=(app.stopping,), daemon=True).start()
    httpd = secureheaders.bounded(ThreadingHTTPServer, tls=tls)((host, port), make_handler(app))
    httpd.daemon_threads = True
    log.info("Dionysus %s listening on %s://%s:%d", app.version, "https" if app.https and app.https.current() else "http", host, port)
    return httpd

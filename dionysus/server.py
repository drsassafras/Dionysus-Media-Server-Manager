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
from typing import Any

from . import envvar, filehistory, howto, ownhttps, plexbackup, routes, safewrites, secureheaders, themes
from .auth import (
    CBOR_MOST,
    CLIENT_DATA_MOST,
    CODE_ALONE,
    CODE_FAILS,
    CREDENTIAL_ID_MOST,
    DEFAULT_PASSWORD,
    ES256,
    PASSKEY_CHALLENGE_SECONDS,
    PASSKEY_RP_NAME,
    PASSKEY_USER,
    RS256,
    SIGNATURE_MOST,
    Auth,
    PasskeyError,
    passkey_site,
    recovery_digest,
    totp_uri,
    trusted_proxy,
    unb64url,
)
from .config import SettingsError
from .i18n import M, jsonable, msg
from .peerlink import ANSWER, answer_signature
from .plex import PlexError, check_pin, create_pin

log = logging.getLogger("dionysus")
WEB_DIR = os.path.join(os.path.dirname(__file__), "web")
SETTINGSLIB_DIR = os.path.join(os.path.dirname(__file__), "settingslib")   # (the settings library's drawer, settings.js, is served from here)
PAGES = {"/", "/health", "/caching", "/ssd", "/library", "/tools", "/optimizer", "/convert", "/dataset", "/merge", "/agents", "/declared", "/split", "/versions", "/folders", "/unlink", "/filechecks", "/plexchecks", "/mirrorchecks", "/processes", "/sync", "/audiobooks", "/mirrors", "/activity", "/system", "/features", "/settings", "/mirror"}  # the last three: links from before (0.15; Mirror Checks, once Mirror Health)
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
# app.js uses too; decor.js: dionysus-decor; theme.js: dionysus-theme; app.js and login.js: dionysus-trust, for the one
# worker, /trust/sw.js, registered and taken away again to tell whether the browser trusts the page's certificate:
# worker-src 'self'). The browser features the pages use: copying a command (clipboard-write), and passkeys, made and
# used on System → Access and the sign-in page (publickey-credentials-create and -get, for the app's own pages alone).
SOURCES: dict = {"style": ("'sha256-" + base64.b64encode(hashlib.sha256(REFUSED_CSS.encode()).digest()).decode() + "'",),
           "img": ("'self'", "data:"), "font": ("'self'",), "connect": ("'self'",), "manifest": ("'self'",), "form": "'self'",
           "worker": ("'self'",), "policies": ("dionysus", "dionysus-decor", "dionysus-theme", "dionysus-trust")}
ALLOW = ("clipboard-write", "publickey-credentials-create", "publickey-credentials-get")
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
    """Whether a request came over HTTPS: on the app's own (DIONYSUS_HTTPS), as a reverse proxy named in
    DIONYSUS_TRUSTED_PROXY says (X-Forwarded-Proto, believed from it alone), or, from that proxy too, asked of the
    https:// name DIONYSUS_URL gives (a proxy's own, which only it answers to). The name alone, from anyone else, isn't
    HTTPS: a client reaching the app directly by that name would have a password taken over plain HTTP."""
    if secureheaders.https(connection, headers, proxied=trusted_proxy(address)):
        return True
    if not trusted_proxy(address):
        return False
    proxied = urllib.parse.urlsplit(envvar("URL", ""))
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
_UNMATCHED = object()   # (a part of do_GET or do_POST that doesn't know the path: the next one is asked)
OPEN_PATHS = {"/healthz", "/login", "/theme.css", "/theme.js", "/favicon.ico"}  # (the sign-in page wears the theme too;
# a browser asks for /favicon.ico before anyone signs in)
# What plain HTTP is given where the app answers HTTPS of its own (ownhttps): the trust page in place of every page (it
# sees whether this device trusts the app's authority, sends it on to https:// where it does, and helps it trust it where
# it doesn't), the files that page loads, the authority, and the container's health check. Everything else is sent on
# to https://, and nothing signed in is ever taken over it. (The other Dionysus's requests, /peer/, are signed with the
# pairing's key, as over plain HTTP without the app's own HTTPS.) This computer's own requests (loopback, by a loopback
# name) are answered as ever: they never cross the network, and a browser counts them secure. All of that is for the
# local network: plain HTTP from outside it is refused whatever the app's HTTPS (_allowed).
TRUST_WORKER = b"// Dionysus: a service worker that does nothing (System \xe2\x86\x92 Access registers it to tell whether this browser trusts the certificate, then removes it)\n"
PLAIN_FILES = {"/healthz", "/theme.css", "/theme.js", "/favicon.ico", "/authority.crt", "/authority.mobileconfig", "/trust/seen"}
TRUST_OPEN = {"/authority.crt", "/authority.mobileconfig", "/trust/seen", "/trust/probe", "/trust/sw.js"}   # (open where the app's own HTTPS is on)
_PLAIN_HOST = re.compile(r"[A-Za-z0-9.-]+(:\d{1,5})?|\[[0-9A-Fa-f:.]+\](:\d{1,5})?")
_LOOPBACK_NAMES = ("localhost", "127.0.0.1", "::1")


def signin_block(auth: Auth, private: bool, lan: bool = True, passkey: bool = False, https: str = "") -> str:
    """The sign-in page's data block (``<script type="application/json" id="signin">``): ``password``, one is chosen;
    ``temporary``, the YAML's temporary one is waiting; ``private``, a password may be typed here (HTTPS, or this computer);
    ``lan``, a code may be typed here over plain HTTP (private, or a device on the local network: the ``lan`` given is
    whether it's on the local network, this computer among it); ``away``, the temporary one waits but this device is
    outside the local network, where it isn't taken (``temporary`` is said only where it is); ``code``, a code from the
    authenticator app signs in here on its own (it's on, codes haven't gone wrong too often, and this is HTTPS with
    CODE_ALONE, or plain HTTP on the local network); ``codes``, where they would, how they stand ("ok", "paused" for an
    hour, "stopped": Auth.codes_state); ``recovery``, a recovery key is kept and may be typed here (over HTTPS, or this
    computer); ``passkey``, a passkey may sign in here (there's one, and this is HTTPS at a name it can be used at:
    passkey_site); ``passkeys``, one is kept, whether or not it can be used here (the page says where it could be; not
    said over plain HTTP from outside the local network, where nothing signs in); ``https``, the https:// address where
    what this page can't take would be taken (the password, the recovery key, a passkey), where one is known and this
    isn't it (""). Codes stand by this side's count (Auth.codes_where: the local network's, or outside it). The
    page offers each of them, none presumed, and with none, how to get back in in place of the form."""
    waiting, codes = auth.temporary_state() == "waiting", auth.codes_where(not lan)
    data = {"password": auth.has_password, "temporary": waiting and bool(lan), "away": waiting and not lan, "private": bool(private),
            "lan": bool(private or lan), "code": bool(codes == "ok" and (CODE_ALONE if private else lan)),
            "codes": codes if (CODE_ALONE if private else lan) else "", "https": https,
            "recovery": bool(private and auth.recovery_state in ("ok", "unconfirmed")),
            "passkey": bool(passkey and auth.passkeys), "passkeys": bool((private or lan) and auth.passkeys)}
    return '<script type="application/json" id="signin">' + json.dumps(data, separators=(",", ":"), sort_keys=True) + "</script>"


def password_problem(problem: str) -> M:
    """Why a password can't be the account's (Auth.password_problem's word), said."""
    return {"short": M("Choose a password of at least 8 characters."),
            "long": M("That password is too long."),
            "example": M("That’s the example password, which anyone could read. Choose your own."),
            "temporary": M("That’s the temporary password, which is in the app’s YAML for anyone who opens it. Choose another."),
            "common": M("That password is one of the most commonly used. Choose another."),
            "unsaved": M("The password couldn’t be saved: the app’s config folder can’t be written."),
            }.get(problem, M("a password must be text"))


def passkey_problem(problem: str) -> M:
    """Why a passkey made in the browser wasn't kept (Auth.passkey_add's word), said."""
    return {"challenge": M("That took too long, or the page was open elsewhere. Press Add a Passkey again."),
            "verified": M("The device didn’t check your fingerprint or face. Add the passkey again and use Touch ID or Face ID."),
            "key": M("This device made a kind of passkey Dionysus doesn’t take. Try another device or browser."),
            "exists": M("This device’s passkey is added already."),
            "full": M("Dionysus keeps 20 passkeys at most. Remove one first."),
            "unsaved": M("The passkey couldn’t be saved: the app’s config folder can’t be written."),
            }.get(problem, M("The browser’s answer for the passkey wasn’t right. Press Add a Passkey again."))


PASSKEY_HERE = M("Passkeys work only over HTTPS, with Dionysus opened by its name (such as truenas.starlit), in a browser that trusts its certificate.")
PASSKEY_NO = M("That passkey didn’t sign you in. Sign in another way.")
# (a new recovery key's first group typed back wrong RECOVERY_TRIES times: it's shown again, to be sure it was saved)
RECOVERY_AGAIN = M("That didn’t match a few times. Look at the recovery key again and check it’s saved, then type its first four characters.")


def loopback(address: str, host_header: str | None) -> bool:
    """A request from this computer to itself: from a loopback address, by a loopback name."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback and (urllib.parse.urlsplit("//" + (host_header or "")).hostname or "") in _LOOPBACK_NAMES


class TrustProbes:
    """The trust page's probes: each a random word the page asks for over HTTPS (/trust/probe), then asks over plain HTTP
    whether it arrived (/trust/seen). It arrives only where the device's browser trusts the app's certificate (a
    browser that doesn't drops the connection at the handshake), so that's the answer. Kept a minute or two, a few
    hundred at most: nothing of the device is kept."""
    KEEP, MOST = 120, 256
    WORD = re.compile(r"[0-9a-f]{32}")

    def __init__(self):
        """None arrived yet."""
        self._at: dict[str, float] = {}
        self._lock = threading.Lock()

    def arrived(self, word: str) -> None:
        """``word`` asked for over HTTPS."""
        if not self.WORD.fullmatch(word):
            return
        now = time.monotonic()
        with self._lock:
            self._at = {w: t for w, t in self._at.items() if now - t < self.KEEP}
            if len(self._at) < self.MOST:
                self._at[word] = now

    def seen(self, word: str) -> bool:
        """Whether ``word`` arrived over HTTPS lately."""
        with self._lock:
            at = self._at.get(word)
        return at is not None and time.monotonic() - at < self.KEEP


mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("application/manifest+json", ".webmanifest")


# The local network: private and link-local addresses, this machine, and the shared range VPNs such as
# Tailscale use (100.64.0.0/10 is never routed on the internet). Docker's own networks are private too.
LOCAL_NETS = [ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16", "100.64.0.0/10",
    "::1/128", "fc00::/7", "fe80::/10")]


def local_address(address: str, own6=None) -> bool:
    """Is ``address`` (a client's IP) on the local network? ``own6()``: the global IPv6 networks this NAS's own
    interfaces are on (App.lan6_networks), asked only for a global IPv6 address: a device in one is at home too."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if any(ip in n for n in LOCAL_NETS):
        return True
    return ip.version == 6 and own6 is not None and any(ip in n for n in (own6() or ()))


# What a reverse proxy adds to say who it's passing a request on for. From a proxy DIONYSUS_TRUSTED_PROXY doesn't name,
# the request comes from someone the app can't see: counted as outside the local network (_Handler._lan). A device
# that adds one itself only makes itself an outsider. (X-Forwarded-For is read here from anyone, only for whether it's
# there: it lowers trust, never names a client. Everywhere else the X-Forwarded-* headers are read only behind
# trusted_proxy: F-1-2026-051's rule, LockoutKeyTests.)
FORWARDED = ("X-Forwarded-For", "Forwarded", "X-Real-IP", "CF-Connecting-IP", "True-Client-IP")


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
    proxied = urllib.parse.urlsplit(envvar("URL", "")).hostname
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


@secureheaders.quiet("Dionysus")  # no answer says what serves it: no Python, no version, no stock error page
class _Handler(BaseHTTPRequestHandler):
    """The handler for one app: its attributes (app, auth, refused, refused_lock, probes) set on the subclass make_handler makes."""

    app: Any
    auth: Auth
    refused: dict[str, float]  # address -> when a refusal from it was last logged
    refused_lock: threading.Lock
    probes: TrustProbes
    timeout = 30  # drop connections that go quiet, so idle sockets can't pile up

    def log_message(self, format, *args):  # noqa: A002 — quiet access log unless debugging
        log.debug("%s - %s", self.address_string(), format % args)

    # ------------------------------------------------------------ utils
    def _https(self) -> bool:
        """Whether this request came over HTTPS (over_https): what its cookie is called and its headers say."""
        return over_https(self.connection, self.headers, self.client_address[0])

    def _private(self) -> bool:
        """Whether what this request carries can't be read on the way: it came over HTTPS, or from this computer to
        itself. A password is taken, and chosen, only there."""
        return self._https() or loopback(self.client_address[0], self.headers.get("Host"))

    def _own6(self):
        """The global IPv6 networks this NAS is on (App.lan6_networks), for local_address."""
        got = getattr(self.app, "lan6_networks", None)
        return got() if callable(got) else []

    def _unknown_proxy(self) -> bool:
        """Whether this request came through a reverse proxy DIONYSUS_TRUSTED_PROXY doesn't name: it carries what a
        proxy adds (FORWARDED), from an address that isn't one it trusts."""
        return not trusted_proxy(self.client_address[0]) and any((self.headers.get(h) or "").strip() for h in FORWARDED)

    def _lan(self) -> bool:
        """Whether this request came from this computer or a device on the local network (local_address, the NAS's own
        IPv6 networks among it): the client a trusted reverse proxy names, else the connection's own address. One
        through a proxy the app doesn't trust (_unknown_proxy) counts as from outside: who sent it can't be seen."""
        address = self.client_address[0]
        if loopback(address, self.headers.get("Host")):
            return True
        if self._unknown_proxy():
            return False
        return local_address(self.auth.client(self.headers, self.client_address[0]), self._own6)

    def _login_page(self):
        """The sign-in page, told how the sign-in stands (its ``signin`` block, read by login.js): whether a password
        is chosen yet, whether the YAML's temporary one is waiting, whether a password may be typed here, whether
        this device is on the local network (where plain HTTP may use the temporary one, and only there it's taken at
        all), and the https:// address where what isn't taken here would be."""
        private, lan = self._private(), self._lan()
        site = self._passkey_site()
        return self._file(os.path.join(WEB_DIR, "login.html"), head=signin_block(self.auth, private, lan, site is not None,
                                                                                 "" if site else self._https_address(lan)))

    def _https_address(self, lan: bool) -> str:
        """The https:// address (at this request's port) where a passkey and the password would be taken: a name the
        app's certificate is for (on the local network only: it's signed by an authority the network's devices trust)
        or the YAML gives (DIONYSUS_HTTPS_NAMES, DIONYSUS_URL's host), as passkey_site takes it. "" where none is known."""
        own = getattr(self.app, "https", None)
        names = [*ownhttps.said_names(), *(own.names if own and lan and own.current() else [])]
        try:
            port = urllib.parse.urlsplit("//" + (self.headers.get("Host") or "").strip()).port
        except ValueError:
            port = None
        proxied = urllib.parse.urlsplit(envvar("URL", ""))
        for name in names:
            # (DIONYSUS_URL's own name at its own port; any other at this one)
            at = proxied.port if proxied.scheme == "https" and proxied.hostname == name else port
            host = f"{name}:{at}" if at and at != 443 else name
            site = passkey_site(host, names)
            if site:
                return site[1]
        return ""

    def _passkey_site(self) -> tuple[str, str] | None:
        """Where this request may make or use a passkey (auth.passkey_site): over HTTPS, at a name the app's
        certificate is for or the YAML gives (DIONYSUS_HTTPS_NAMES, DIONYSUS_URL's host) — (RP ID, origin) — else None."""
        if not self._https():
            return None
        own = getattr(self.app, "https", None)
        return passkey_site(self.headers.get("Host"), [*(own.names if own else []), *ownhttps.said_names()])

    def _plain(self) -> bool:
        """Whether this is plain HTTP to an app that answers HTTPS of its own (PLAIN_FILES): not from a reverse proxy
        it trusts, and not this computer asking itself."""
        return (bool(self.app.https and self.app.https.current()) and not self._https() and not trusted_proxy(self.client_address[0])
                and not loopback(self.client_address[0], self.headers.get("Host")))

    def _send_on(self):
        """Plain HTTP sent on to https:// at the same host and path; one that names no host a browser could be sent
        to is told why."""
        host, path = self.headers.get("Host") or "", self.path
        if _PLAIN_HOST.fullmatch(host) and path.startswith("/") and not path.startswith("//") and re.fullmatch(r"[!-~]+", path):
            return self._send(308, b"This server answers over HTTPS.\n", "text/plain; charset=utf-8", {"Location": f"https://{host}{path}"})
        return self._send(400, b"This server answers over HTTPS only.\n", "text/plain; charset=utf-8")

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

    def _file(self, path: str, signed_in: bool = False, head: str = ""):
        """A file of the web UI's. A page is served with its nonce and the instructions in other software (howto.py),
        with the versions read from that software only for someone ``signed_in``; ``head``: a data block more for it."""
        try:
            with open(path, "rb") as fh:
                body = fh.read()
        except OSError:
            return self._error("not found", 404)
        ctype = mimetypes.guess_file_type(path)[0] or "application/octet-stream"   # (guess_type() takes URLs: a path to it is deprecated from 3.16)
        if ctype == "text/html":
            # (a page: its tags given this response's nonce and their files' hashes, so it's never kept: a copy
            # kept would carry a nonce no later response says)
            nonce = secrets.token_urlsafe(18)
            page = _ASSET.sub(lambda m: f'{m.group(1)}?v={BUILD}"', body.decode("utf-8")).replace("</head>", howto.page_block(signed_in) + head + "</head>", 1)
            body = tagged(page, nonce, self._integrity).encode("utf-8")
            return self._send(200, body, "text/html; charset=utf-8", {"Cache-Control": "no-store"}, nonce)
        if ctype.startswith("text/") or ctype == "application/javascript":
            ctype += "; charset=utf-8"
        # Always checked with the server; unchanged files are answered with a short 304.
        etag = '"' + hashlib.sha1(body, usedforsecurity=False).hexdigest()[:16] + '"'
        if etag in (self.headers.get("If-None-Match") or ""):
            return self._send(304, b"", ctype, {"Cache-Control": "no-cache", "ETag": etag})
        self._send(200, body, ctype, {"Cache-Control": "no-cache", "ETag": etag})
        return None

    def _theme_js(self) -> str:
        """The theme's script as it's served now: the settings' look, the build, and the hash of each file it loads."""
        # (each __SRI_<name>__ put in here, not by themes.py: the style sample's Before runs this server with the
        # approved themes.py, whose script() is all it may ask of it)
        text = themes.script(self.app.settings.section("themes")).replace("?v=__BUILD__", "?v=" + BUILD)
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
        System → Local network only is on: the connection's own address, a proxy's where there is one), plain HTTP
        from outside it (_lan: a password or a session could be read on the way, and the app's own certificate is for
        the local network's names, so it isn't sent on to https://), anything from outside it without a sign-in, and,
        without a sign-in, names that aren't local. The other Dionysus's requests (/peer/) are signed with the pairing's
        key, so only the first holds them."""
        if path == "/healthz":
            return True
        if self.app.settings.section("general").get("lan_only") and not local_address(self.client_address[0], self._own6):
            self._refuse(path, M("outside the local network"),
                         M("Dionysus only answers devices on your local network. To use it from elsewhere, turn off "
                           "“Local network only” in System, from a device on your network."))
            return False
        outside = not path.startswith("/peer/") and not self._lan()
        if outside and self._unknown_proxy() and not self._https():
            self._refuse(path, M("through a reverse proxy it doesn’t trust"),
                         M("This request came through a reverse proxy at {address} that Dionysus doesn’t trust, so it can’t tell "
                           "who sent it. Add that address to DIONYSUS_TRUSTED_PROXY in the app’s YAML.", address=self.client_address[0]))
            return False
        if outside and not self._https():
            self._refuse(path, M("plain HTTP from outside the local network"),
                         M("From outside your local network, Dionysus answers over HTTPS only. Open it by its https:// address."))
            return False
        if outside and not self.auth.enabled:
            self._refuse(path, M("no sign-in, from outside the local network"),
                         M("Without a sign-in, Dionysus only answers devices on your local network. From a device on your "
                           "network, set DIONYSUS_TEMPORARY_PASSWORD in the app’s YAML and choose a password."))
            return False
        if not self.auth.enabled and not host_allowed(self.headers.get("Host")):
            self._refuse(path, M("not a local name"),
                         M("Without a sign-in, Dionysus only answers to its IP address or a local name. Open it by "
                           "its IP address, set DIONYSUS_URL to the address you use, or set "
                           "DIONYSUS_TEMPORARY_PASSWORD in the app’s YAML and choose a password."))
            return False
        return True

    def _refuse(self, path: str, reason, why):
        # noted in the activity log once an hour per address (so scanners from the internet can't flood it)
        now, address = time.time(), self.client_address[0]
        with self.refused_lock:
            logged = now - self.refused.get(address, 0) < 3600
            self.refused[address] = self.refused.get(address, 0) if logged else now
        if not logged:
            self.app.activity.event("settings", M("refused a request from {address}: {why}", address=address, why=reason), "warn")
        if (path in PAGES or path == "/login") and self.command in ("GET", "HEAD"):   # (a sign-in sent: said as its answer is)
            page = "<!doctype html><meta charset=utf-8><title>Dionysus</title><style>" + REFUSED_CSS + "</style><p>"
            return self._send(403, (page + _html(str(why)) + "</p>").encode(), "text/html; charset=utf-8")
        return self._error(why, 403)

    def _signed_in(self, path: str) -> bool:
        """Let the request through, or answer it with the sign-in page / a 401."""
        # (and, where the app answers HTTPS of its own, its authority's certificate: a device needs it before it can sign in untroubled)
        if not self.auth.enabled or path in OPEN_PATHS or (path in TRUST_OPEN and self.app.https) or path.startswith("/static/") or self.auth.request_ok(self.headers, self.auth.client(self.headers, self.client_address[0]), self._https(), self._private()):
            return True
        if path in PAGES:
            self._login_page()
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
        links = getattr(self.app, "peerlinks", None)
        if links is None:
            return self._error("not found", 404)
        status, answer, key = links.answer(method, self.path, self.headers, raw, self.client_address[0])
        body = json.dumps(jsonable(answer), default=str).encode()
        extra = {"Cache-Control": "no-store"}
        if key is not None:   # (a signed request's answer, signed in turn with the pairing's key: nothing on the way can stand in for it)
            extra[ANSWER] = answer_signature(key, self.headers.get("X-Plexcache-Nonce") or "", status, body)
        return self._send(status, body, "application/json", extra)

    def _provider(self, path: str):
        """Audiobookshelf's searches of the app's providers for its Match tab (bookmatch.py): from the local network
        alone, with the key made for that server as their Authorization header — never the web UI's sign-in. Over plain
        HTTP too, as /peer/ is: Audiobookshelf doesn't trust the app's own authority."""
        from . import bookmatch
        which = {"/provider/librivox/search": "librivox", "/provider/best/search": "best"}.get(path)
        if not which:
            return self._error("not found", 404)
        if not self._lan():
            return self._error("only from the local network", 403)
        sid = bookmatch.server_for(self.app, self.headers.get("Authorization"))
        if not sid:
            return self._error("wrong or missing key", 401)
        q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
        title, author = (q.get("query") or [""])[0].strip(), (q.get("author") or [""])[0].strip()
        if (q.get("mediaType") or ["book"])[0] != "book" or not title:
            return self._send(200, b'{"matches": []}', "application/json", {"Cache-Control": "no-store"})
        try:
            matches = bookmatch.answer(self.app, sid, which, title, author)
        except Exception:   # (Audiobookshelf shows no results for it; what went wrong stays here)
            log.exception("a match provider's search failed")
            return self._error("the search failed", 502)
        return self._send(200, json.dumps({"matches": jsonable(matches)}, default=str).encode(), "application/json", {"Cache-Control": "no-store"})

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path.startswith("/peer/"):
            return self._peer("GET") if self._allowed(path) else None
        if path.startswith("/provider/"):
            return self._provider(path) if self._allowed(path) else None
        if self._plain() and not path.startswith("/static/") and path not in PLAIN_FILES:
            if not self._allowed(path):
                return None
            # (a page: the trust page in its place, which sends a device that trusts the app on to it over HTTPS)
            return self._file(os.path.join(WEB_DIR, "trust.html")) if path in PAGES or path == "/login" else self._send_on()
        if not self._allowed(path) or not self._signed_in(path):
            return None
        # (how the browser reached us is noted from a sign-in or a change it sends, never from a read: noting it keeps
        # web.json and can fill in Plex's and TrueNAS's addresses, and a read changes nothing — safewrites)
        for part in (self._get_files, self._get_trust, self._get_looks, self._get_tools, self._get_library, self._get_media, self._get_processes, self._get_exports):
            got = part(path)   # (in turn: the first that knows the path answers it)
            if got is not _UNMATCHED:
                return got
        return self._error("not found", 404)

    def _get_files(self, path: str):
        """The app's pages and the files they load, and its health check."""
        if path in PAGES:
            return self._file(os.path.join(WEB_DIR, "index.html"), signed_in=True)
        if path == "/login":
            return self._login_page() if self.auth.enabled else self._file(os.path.join(WEB_DIR, "index.html"), signed_in=True)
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
            return self._json({"ok": True, "version": self.app.version})
        return _UNMATCHED

    def _get_trust(self, path: str):
        """The app's own HTTPS: its authority to trust (ownhttps), and the trust page's probe."""
        if path == "/authority.crt":
            # the app's own HTTPS (ownhttps): the authority's certificate, for a browser's computer to trust — what
            # every HTTPS answer shows anyone already, never a key; open then, so it can be had before signing in
            body = self.app.https.authority() if self.app.https else None
            if body is None or self.app.https is None:
                return self._error("not found", 404)
            self.app.https.give()   # (handed out: from now on a new one is made only when asked, System → Access)
            return self._send(200, body, "application/x-x509-ca-cert", {"Content-Disposition": 'attachment; filename="dionysus-authority.crt"'})
        if path == "/authority.mobileconfig":
            # the same authority as an Apple configuration profile (an iPhone or iPad installs it from Settings)
            body = self.app.https.profile() if self.app.https else None
            if body is None or self.app.https is None:
                return self._error("not found", 404)
            self.app.https.give()
            return self._send(200, body, "application/x-apple-aspen-config", {"Content-Disposition": 'attachment; filename="dionysus-authority.mobileconfig"'})
        if path == "/trust/sw.js":
            # what a page over HTTPS registers as a service worker, and takes away again, to tell whether this browser
            # trusts the certificate it was given (trustcheck.js): a browser registers none on a page it warned about,
            # even one gone on past the warning. It does nothing, and its scope (/trust/) holds no page.
            if not self.app.https:
                return self._error("not found", 404)
            return self._send(200, TRUST_WORKER, "text/javascript; charset=utf-8")
        if path in ("/trust/probe", "/trust/seen"):
            # the trust page's probe (TrustProbes): asked for over HTTPS, arriving only from a browser that trusts the
            # certificate; then asked after over plain HTTP, with what a careful person compares before trusting it
            word = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("n") or [""])[0]
            if not self.app.https:
                return self._error("not found", 404)
            if path == "/trust/probe":
                if self._https():
                    self.probes.arrived(word)
                    self.app.https.give()   # (a device that trusts it: it isn't made again unasked)
                return self._send(204, b"", "text/plain; charset=utf-8")
            return self._json({"seen": self.probes.seen(word), "fingerprint": self.app.https.fingerprint()})
        return _UNMATCHED

    def _get_looks(self, path: str):
        """The themes, the settings' catalog, and the app's state."""
        if path in ("/theme.css", "/theme.js"):
            # the themes' colours, and which one shows (themes.py): asked for again on every page load, never kept
            ts = self.app.settings.section("themes")
            body, ctype = (themes.css(ts), "text/css") if path == "/theme.css" else (self._theme_js(), "application/javascript")
            return self._send(200, body.encode("utf-8"), ctype + "; charset=utf-8", {"Cache-Control": "no-store"})
        if path == "/api/themes/download":
            # a theme as a file (System → Themes): a built-in one as a copy to rename and change
            tid = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]
            theme = next((t for t in themes.everything((self.app.settings.section("themes")).get("custom")) if t["id"] == tid), None)
            if theme is None:
                return self._error("no such theme", 404)
            name = theme["id"] + ("-copy" if theme.get("builtin") else "")
            return self._send(200, themes.download(theme).encode("utf-8"), "application/json",
                              {"Content-Disposition": f'attachment; filename="dionysus-theme-{name}.json"', "Cache-Control": "no-store"})
        if path == "/api/settings/catalog":
            # every setting settings.toml says, for the drawer: each one's definition and info, and each as it stands
            return self._json(self.app.settings.page())
        if path == "/api/state":
            # the page open and its library ("focus=<page>:<library>"): evaluated first, its data read first (evaluate.py)
            focus = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("focus") or [""])[0]
            if ":" in focus:
                self.app.evaluator.focus(*focus.split(":", 1))
            return self._json(dict(self.app.state(), build=BUILD))  # (build: see app.js load())
        return _UNMATCHED

    def _get_tools(self, path: str):
        """Before a tool changes files, and the Optimizer page's files."""
        if path == "/api/tools/readiness":  # before files change: room for it, and a recent snapshot (safety.py)
            from .safety import readiness
            rq = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            key, need = (rq.get("key") or [""])[0], (rq.get("needed") or ["0"])[0]
            if not self.app.library_info(key):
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
                retained = retained or int(((self.app.optimizing.summary or {}).get(key) or {}).get("todo_bytes") or 0)
            return self._json(jsonable(readiness(self.app, key, need, keeps=(rq.get("keeps") or [""])[0] == "1", retained=retained, tool=tool)))
        if path == "/api/optimizer/files":  # the Optimizer page: a page of one library's files to optimize, each a card
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            arg = lambda k, d="": (q.get(k) or [d])[0]  # noqa: E731
            if not self.app.library_info(arg("key")):
                return self._error("not found", 404)
            try:
                off, lim = int(arg("offset") or 0), max(1, min(200, int(arg("limit") or 25)))
            except ValueError:
                return self._error("bad offset", 400)
            return self._json(jsonable(self.app.optimizing.files_todo(arg("key"), off, lim)))
        return _UNMATCHED

    def _get_library(self, path: str):
        """The Library Health page."""
        if path.startswith("/api/library"):
            # The Library Health page: a library's files with their layouts, or one file in full
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            arg = lambda k, d="": (q.get(k) or [d])[0]  # noqa: E731
            if path == "/api/library":
                try:
                    off, lim = max(0, int(arg("offset", "0"))), min(1000, max(1, int(arg("limit", "100"))))
                except ValueError:
                    return self._error("bad request", 400)
                if not self.app.library_info(arg("key")):
                    return self._error("not found", 404)
                return self._json(jsonable(self.app.library_view(arg("key"), off, lim, arg("q"))))
            if path == "/api/library/blocks":
                try:
                    numbers = [int(x) for x in arg("n").split(",") if x]
                    got = self.app.block_estimates(arg("path"), numbers)
                except (ValueError, OSError) as e:
                    return self._error(str(e), 400)
                return self._json({"blocks": got}) if got is not None else self._error("not found", 404)
            if path == "/api/library/health":  # Library Health: one library's items through the content checks
                key = arg("key")
                if not self.app.library_info(key):
                    return self._error("not found", 404)
                ev = self.app.evaluator
                if ev.started and not self.app.health_current(key):
                    # worked out by the evaluator, never here: the answer kept meanwhile (the page's counts say they're
                    # still to come, and it asks again once they're in), or the first one waited for
                    kept = self.app.health_kept(key)
                    if kept is not None:
                        return self._json(jsonable(kept))
                    try:
                        ev.bring("health", key, timeout=HEALTH_WAIT)
                    except ValueError as e:
                        return self._error(e.args[0] if e.args else str(e), 503)
                return self._json(jsonable(self.app.library_health(key)))
            if path == "/api/library/file":
                try:
                    got = self.app.file_view(arg("path"))
                except OSError as e:
                    return self._error(str(e), 404)
                return self._json(jsonable(got)) if got else self._error("not found", 404)
            return self._error("not found", 404)
        return _UNMATCHED

    def _get_media(self, path: str):
        """A Plex match, and a poster."""
        if path == "/api/match":
            # a Plex match (plex://…), looked up on Plex's metadata service: what it is, and its poster
            qs = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            try:
                got = self.app.match_info((qs.get("guid") or [""])[0], image=bool((qs.get("image") or [""])[0]))
            except Exception:  # noqa: BLE001 — plex.tv unreachable, or no such entry
                return self._error("not found", 404)
            if got is None:
                return self._error("not found", 404)
            if isinstance(got, bytes):
                return self._send(200, got, "image/jpeg", {"Cache-Control": "private, max-age=86400"})
            return self._json(got)
        if path == "/api/poster":
            # a small poster beside a file or what plays (from Plex, through this app: the browser has no Plex token);
            # size=large, the bigger copy a record card's poster is enlarged to when clicked
            qs = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            p = (qs.get("path") or [""])[0]
            if not self.app.poster_known(p, (qs.get("server") or [""])[0]):
                return self._error("not found", 404)
            try:
                data = self.app.poster_thumb(p, (qs.get("server") or [""])[0], large=(qs.get("size") or [""])[0] == "large")
            except Exception:  # noqa: BLE001 — Plex unreachable, or no such poster: no thumbnail
                return self._error("not found", 404)
            return self._send(200, data, "image/jpeg", {"Cache-Control": "private, max-age=86400"})
        return _UNMATCHED

    def _get_processes(self, path: str):
        """The Processes page."""
        if path.startswith("/api/processes"):
            # The Processes page: the job running now, every job in the log, a job's files, and the export
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            arg = lambda k, d="": (q.get(k) or [d])[0]  # noqa: E731
            if path == "/api/processes":
                return self._json({"job": self.app.jobs.snapshot(), "queue": self.app.jobs.queued(), "jobs": self.app.jobs.log.jobs(),
                                   "plex_backups": plexbackup.listing(self.app)})  # (the backups of Plex's records: each with its Revert)
            if path == "/api/processes/files":
                try:
                    off, lim = max(0, int(arg("offset", "0"))), min(1000, max(1, int(arg("limit", "200"))))
                except ValueError:
                    return self._error("bad request", 400)
                d = self.app.jobs.log.files(arg("job"), off, lim, sort=arg("sort") or "file", fill=lambda rows: self.app.optimizing.describe(rows, arg("job")))
                for f in d["files"]:  # each written file's chart: what caching keeps of it, just before and after
                    f["views"] = filehistory.file_views(f.pop("mix_before", None), f.pop("mix_after", None))
                tool = self.app.tools.get(str(d.get("tool") or "")) if d.get("kind") == "tool" else None
                d["columns"] = [{"id": cid, "name": name} for cid, name in tool.history] if tool else []  # (a tool's run: its own columns)
                return self._json(jsonable(d))
            if path == "/api/processes/export":
                fmt = "json" if arg("format") == "json" else "csv"
                body, ctype = self.app.jobs.log.export(fmt)
                return self._send(200, body, ctype, {"Content-Disposition": f'attachment; filename="dionysus-jobs.{fmt}"',
                                                     "Cache-Control": "no-store"})
            return self._error("not found", 404)
        return _UNMATCHED

    def _get_exports(self, path: str):
        """The coverage chart, and the cache log and settings as files."""
        if path == "/api/coverage":
            # How much of each library was cached, hour by hour (asked for when the card is shown)
            return self._json(self.app.coverage.series({lib["key"]: lib.get("title") for lib in self.app.libraries}))
        if path == "/api/cachelog/export":
            # The whole cache log (what was cached when, and every count), to look into problems
            body = json.dumps(jsonable(self.app.diagnostics()), indent=1, default=str).encode()
            return self._send(200, body, "application/json",
                              {"Content-Disposition": 'attachment; filename="dionysus-cachelog.json"', "Cache-Control": "no-store"})
        if path == "/api/export":
            body = json.dumps(self.app.settings.export(), indent=2).encode()
            return self._send(200, body, "application/json",
                              {"Content-Disposition": 'attachment; filename="dionysus-settings.json"'})
        return _UNMATCHED

    def _themes(self, path: str, body: dict):
        """System → Themes (themes.py): a theme file added, or an added one taken away."""
        try:
            tid = themes.upload(self.app.settings, body.get("theme")) if path.endswith("upload") else themes.remove(self.app.settings, body.get("id"))
        except themes.ThemeError as e:
            raise SettingsError(e.args[0]) from None
        return self._json(dict({"settings": self.app.settings.public()}, **({"id": tid} if tid else {})))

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
                urllib.parse.urlsplit(envvar("URL", "")).netloc.lower()}
        return urllib.parse.urlsplit(origin).netloc.lower() in ours - {""}

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if not self._allowed(path):
            return None
        if path.startswith("/peer/"):
            return self._peer("POST")
        if not self._same_origin():
            return self._error("requests from other sites aren't accepted", 403)
        if self._plain():
            # (over plain HTTP the one change taken: the trust page showing the name or address it opened the app by,
            # so the certificate is for it — where the authority already signs for it, ownhttps.see)
            if path == "/trust/name":
                try:
                    self._body()
                except SettingsError as e:
                    return self._error(e.args[0] if e.args else "bad request", 400)
                host = urllib.parse.urlsplit("//" + (self.headers.get("Host") or "")).hostname or ""
                # (ok: the certificate is for it now; signable: the authority may sign for it — a name it can't is
                # one the trust page says needs System → Access's Use {name}, as every browser warns there)
                return self._json({"ok": bool(self.app.https and self.app.https.see(host)), "signable": bool(self.app.https and self.app.https.signs(host))})
            return self._error(M("Dionysus takes this over HTTPS only."), 403)
        if path == "/csp-report":  # (secureheaders.REPORTS)
            return self._report(path)
        try:
            body = self._body()
        except SettingsError as e:
            return self._error(msg(e), 415 if "json" in str(e) else 400)
        if path in ("/login", "/login/passkey", "/login/passkey/options"):
            return self._login(body, path)
        if path == "/logout":
            self.auth.revoke(self.auth.cookie_value(self.headers, self._https()), self.auth.client(self.headers, self.client_address[0]))
            # (and the browser told to drop what it kept of the app's pages and its cookies — not its own storage: the
            # theme picked is the browser's, not the session's. A browser heeds it over HTTPS and on this computer)
            return self._send(200, b'{"ok": true}', "application/json", {"Set-Cookie": self.auth.cookie("", 0, secure=self._https()), "Clear-Site-Data": '"cache", "cookies"'})
        if not self._signed_in(path):
            return None
        self.app.note_host(self.headers.get("Host"))
        try:
            for part in (self._post_account, self._post_settings, self._post_tools, self._post_migration, self._post_library, self._post_job,
                         self._post_plex):   # (in turn: the first that knows the path answers it)
                if part(path, body) is not _UNMATCHED:
                    return None
        except SettingsError as e:
            return self._error(msg(e), 400)
        return self._error("not found", 404)

    def _report(self, path: str):
        """A browser's own report of something a page did that its security policy stopped (the policy's
        report-uri): noted in the activity log, a line of what was stopped and where. It carries no token of the
        page's (the browser sends it by itself), so it's taken from a signed-in browser, small, and a few a minute."""
        if not self._signed_in(path):
            return None
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > secureheaders.REPORT_MAX:
            return self._error("request too large", 413)
        line = REPORTS.take(self.rfile.read(n) if n else b"")
        if line:
            self.app.activity.event("settings", M("A page’s security policy stopped something, and the browser reported it: {what}", what=line), "warn")
        self._send(204, b"", "text/plain")
        return None

    def _login(self, body: dict, path: str = "/login"):
        """The sign-in page's POST: one password field. The saved password signs in; the YAML's temporary one, typed
        in the same field, asks for a new password first (``{"ok": false, "choose": true}``, no cookie, nothing used
        up) and, sent again with ``new_password``, chooses it and signs in. A password itself is taken only where it
        can't be read on the way (_private). Over plain HTTP only the temporary password is checked, and only from a
        device on the local network (local_address, the client a trusted reverse proxy names counted as the client):
        it signs in for that visit alone, and chooses nothing."""
        if not self.auth.enabled:
            return self._json({"ok": True})
        pw, new, code = body.get("password", ""), body.get("new_password", ""), body.get("code", "")
        if not all(isinstance(v, str) and len(v) <= 1024 for v in (pw, new, code, body.get("username", ""))) or \
                not isinstance(body.get("totp_off", False), bool):
            return self._error(M("a password must be text"), 400)
        address, private, lan = self.auth.client(self.headers, self.client_address[0]), self._private(), self._lan()
        if path != "/login":   # (the passkey's: its challenge, or its answer)
            return self._login_passkey(path, body, address)
        if self.auth.locked_out(address):
            return self._error(M("Too many wrong passwords from this device. Try again in 15 minutes."), 429)
        if pw == DEFAULT_PASSWORD and (private or lan):
            # (compose.yaml's example, typed: said under the form, whatever's set — it's public, so saying it gives
            # nothing away — and counted as a wrong guess. 400, not 403: the page's help box isn't opened for it)
            self.auth.note_attempt(address, False)
            self.app.activity.event("settings", M("sign-in refused: the example password hasn’t been changed") if self.auth.default_password
                               else M("failed sign-in from {address}", address=self.address_string()), "warn")
            return self._error(howto.say("truenas.default_password"), 400)
        if not private:
            if not lan:
                # (plain HTTP from outside the local network: refused before anything is checked)
                return self._error(M("Over plain HTTP, Dionysus signs in only devices on your local network. Open it by its "
                                     "https:// address."), 403)
            # (plain HTTP on the local network: the temporary password is checked, or with the authenticator on, a code of
            # it — never the saved password, nor the recovery key (nothing could be made in its place here, so it isn't
            # spent on a visit); a code in its own field, or typed in the password's. Wrong codes count
            # for every address together: _code_sign)
            temporary = not code and self.auth.check_temporary(pw)
            if code or (not temporary and self.auth.totp_on):
                refused = self._code_sign(code or pw, address)
                if refused is not None and refused[1] == 401 and not code:
                    # (typed in the password's field: perhaps the saved password, which isn't taken here — said so)
                    return self._error(M("Over plain HTTP, only a temporary password or a code from your authenticator app signs in. "
                                         "Open Dionysus by its https:// address to sign in with your password."), 403)
                if refused is not None:
                    return self._error(*refused)
                self.app.activity.event("settings", M("signed in to the web UI with an authenticator code, over plain HTTP"), "warn")
            else:
                self.auth.note_attempt(address, temporary)
                if not temporary:
                    self.app.activity.event("settings", M("failed sign-in from {address}", address=self.address_string()), "warn")
                    return self._error(M("Over plain HTTP, only a temporary password signs in. Open Dionysus by its https:// "
                                         "address to sign in with your password."), 403)
                self.auth.temporary_used_plain()
                self.auth.codes_reset()
                self.app.activity.event("settings", M("signed in to the web UI with the temporary password, over plain HTTP"), "warn")
            self.app.note_host(self.headers.get("Host"))
            return self._send(200, b'{"ok": true, "visit": true}', "application/json",
                              {"Set-Cookie": self.auth.cookie(self.auth.new_session(address, plain=True), self.auth.session_seconds(True), secure=False)})
        if CODE_ALONE and code and not pw:
            # (the authenticator's code alone, in place of the password: _code_sign)
            refused = self._code_sign(code, address)
            if refused is not None:
                return self._error(*refused)
            self.app.activity.event("settings", M("signed in to the web UI with an authenticator code"))
            self.app.note_host(self.headers.get("Host"))
            return self._send(200, b'{"ok": true}', "application/json",
                              {"Set-Cookie": self.auth.cookie(self.auth.new_session(address), self.auth.session_seconds(), secure=self._https())})
        saved = self.auth.check_password(pw, rehash=True, wait=False)
        # (a wrong one waits here, once. The temporary password is for whoever can edit the YAML, who is at home: from
        # outside the local network it isn't taken, even over HTTPS, and is answered as any wrong password is, so the
        # answer says nothing of it; the page says it isn't taken there: signin_block's "away")
        temporary = not saved and self.auth.check_temporary(pw, taken=lan)
        # (the recovery key, typed in the password's field: a step of its own before anything signs in or is spent —
        # at least one way in set anew, and a new key shown and its first group typed back: _login_recover)
        if not saved and not temporary and recovery_digest(pw) and self.auth.recovery_ok(pw):
            return self._login_recover(body, pw, new, address)
        if saved and self.auth.totp_on and not CODE_ALONE:
            # (the authenticator: the right password asks for its code, with no session and nothing counted — the
            # address's wrong guesses aren't cleared by a right password alone; the code is sent with it again)
            if not code:
                return self._json({"ok": False, "code": True})
            if not self._code_ok(code, address):
                self.app.activity.event("settings", M("failed sign-in from {address}: a wrong authenticator code", address=self.address_string()), "warn")
                return self._json({"error": M("That code isn’t right."), "code": True}, 401)
            self.auth.codes_reset()
        else:
            self.auth.note_attempt(address, saved or temporary)
        if saved:
            self.auth.codes_reset()
            self.app.activity.event("settings", M("signed in to the web UI"))
            self.app.note_host(self.headers.get("Host"))   # (signed in now: how the browser reached us, noted)
            return self._send(200, b'{"ok": true}', "application/json",
                              {"Set-Cookie": self.auth.cookie(self.auth.new_session(address), self.auth.session_seconds(), secure=self._https())})
        if not temporary:
            self.app.activity.event("settings", M("failed sign-in from {address}", address=self.address_string()), "warn")
            return self._error(M("wrong password"), 401)
        if not new:
            # (the temporary password: a new one is chosen before anything signs in; nothing is used up yet)
            return self._json({"ok": False, "choose": True, "totp": self.auth.totp_on, "passkeys": bool(self.auth.passkeys)})
        problem = self.auth.set_password(new, spend_temporary=True)
        if problem:
            return self._error(password_problem(problem), 400)
        self.app.activity.event("settings", M("the password was chosen with the temporary password; every other browser is signed out"))
        self.auth.codes_reset()
        if body.get("totp_off") is True and (self.auth.totp_on or self.auth.passkeys):
            # (the phone or device lost: whoever can edit the YAML may turn the authenticator off and remove the
            # passkeys with the new password)
            had = (self.auth.totp_on, bool(self.auth.passkeys))
            if not self.auth.lost_device():
                return self._error(password_problem("unsaved"), 400)
            if had[0]:
                self.app.activity.event("settings", M("the authenticator was turned off with the temporary password"), "warn")
            if had[1]:
                self.app.activity.event("settings", M("the passkeys were removed with the temporary password"), "warn")
        self.app.note_host(self.headers.get("Host"))
        return self._send(200, b'{"ok": true}', "application/json",
                          {"Set-Cookie": self.auth.cookie(self.auth.new_session(address), self.auth.session_seconds(), secure=self._https())})

    def _login_recover(self, body: dict, key: str, new: str, address: str):
        """A sign-in with the recovery key (over HTTPS), in steps — the key sent again with each (a wrong one, a wrong
        password) — none signing in or keeping anything until the last: the key alone answers ``{"recover": true}``
        (no cookie, nothing spent, whether a passkey can be made here, and whether the authenticator is on); ``recover``: "key", a new recovery key to
        follow it (shown once); "totp", the authenticator set up again (a new secret and its setup link); "totp-code", a
        code of it taken ahead, so the new key is shown and typed back after it without the code asked again; "passkey-
        options" and "passkey", a passkey made on this device; "done", with the new key's first group typed back
        (``key``; "again" where it's been wrong too often: the key to be shown again) and at
        least one way in set anew — a new password, the new authenticator's ``code`` (or, ``coded``, the one taken
        ahead at "totp-code"), or the passkey made (with
        ``others_out``, the other passkeys removed) — all kept at once and the old key spent (Auth.recover_finish),
        then it signs in."""
        step = body.get("recover")
        site = self._passkey_site()
        if step == "key":
            fresh = self.auth.recover_begin(key)
            return self._send(200, json.dumps({"ok": False, "recover": True, "key": fresh}).encode(), "application/json", {"Cache-Control": "no-store"})
        if step == "totp":
            secret = self.auth.recover_totp(key) or ""
            return self._send(200, json.dumps({"ok": False, "recover": True, "secret": secret, "uri": totp_uri(secret)}).encode(),
                              "application/json", {"Cache-Control": "no-store"})
        if step == "totp-code":
            code = body.get("code", "")
            got = self.auth.recover_code(key, code if isinstance(code, str) else "")
            if got:
                return self._json({"error": M("That code isn’t right. Type the code your authenticator app shows now.") if got == "code"
                                   else M("Sign in with the recovery key again: what was shown has run out."), "recover": got == "code"}, 400)
            return self._json({"ok": False, "recover": True, "coded": True})
        if step in ("passkey-options", "passkey"):
            if site is None:
                return self._error(PASSKEY_HERE, 403)
            if step == "passkey-options":
                return self._json({"ok": False, "recover": True, "challenge": self.auth.passkey_challenge("create", address, site[1]),
                                   "rp": {"id": site[0], "name": PASSKEY_RP_NAME}, "user": {"id": self.auth.passkey_user(), "name": PASSKEY_USER, "displayName": PASSKEY_USER},
                                   "algs": [ES256, RS256], "exclude": [], "timeout": PASSKEY_CHALLENGE_SECONDS * 1000})
            texts = ("client", "attestation", "name")
            if not all(isinstance(body.get(k, ""), str) and len(body.get(k, "")) <= 24000 for k in texts):
                return self._error(M("a password must be text"), 400)
            try:
                made = self.auth.passkey_made(unb64url(body.get("client"), CLIENT_DATA_MOST), unb64url(body.get("attestation"), CBOR_MOST),
                                         address, site, body.get("name", ""))
            except PasskeyError:
                made = "data"
            if isinstance(made, str) or not self.auth.recover_passkey(key, made):
                return self._error(passkey_problem(made if isinstance(made, str) else "data"), 400)
            return self._json({"ok": False, "recover": True, "passkey": made["name"]})
        if step != "done":
            return self._json({"ok": False, "recover": True, "passkey": site is not None, "totp": self.auth.totp_on})
        typed, code = body.get("key", ""), body.get("code", "")
        had = {k["id"] for k in self.auth.passkeys}
        got = self.auth.recover_finish(key, typed if isinstance(typed, str) else "", new, code, body.get("others_out") is True, body.get("coded") is True)
        said = {"wrong": M("That isn’t how the new recovery key begins. Type its first four characters as you saved them."),
                "again": RECOVERY_AGAIN,
                "nothing": M("Set at least one way to sign in anew: a new password, the authenticator, or a passkey."),
                "code": M("That code isn’t right. Type the code your authenticator app shows now."),
                "none": M("Sign in with the recovery key again: what was shown has run out.")}
        if got:
            return self._json({"error": said.get(got) or (passkey_problem(got) if got in ("exists", "full") else password_problem(got)),
                               "recover": got != "none", "again": got == "again", "at": "key" if got in ("wrong", "again") else "ways"}, 400)
        self.app.activity.event("settings", M("signed in to the web UI with the recovery key: a new one was made and kept"), "warn")
        if new:
            self.app.activity.event("settings", M("the password was chosen with the recovery key; every other browser is signed out"), "warn")
        if code:
            self.app.activity.event("settings", M("the authenticator was set up again with the recovery key"), "warn")
        if any(k["id"] not in had for k in self.auth.passkeys):
            self.app.activity.event("settings", M("a passkey was added with the recovery key") if body.get("others_out") is not True
                               else M("a passkey was added with the recovery key, and the others removed"), "warn")
        self.auth.note_attempt(address, True)
        self.auth.codes_reset()
        self.app.note_host(self.headers.get("Host"))
        return self._send(200, b'{"ok": true}', "application/json",
                          {"Set-Cookie": self.auth.cookie(self.auth.new_session(address), self.auth.session_seconds(), secure=self._https())})

    def _login_passkey(self, path: str, body: dict, address: str):
        """The sign-in page's passkey: a challenge for it (``/login/passkey/options``), then the passkey's answer
        (``/login/passkey``) checked (Auth.passkey_sign_in), which signs in in place of the password and the
        authenticator's code. Only at a passkey_site; locked out as wrong passwords are, and counted with them; every
        refusal the same answer."""
        site = self._passkey_site()
        if site is None:   # (a challenge answered whether or not one's kept: every refusal reads the same)
            return self._error(PASSKEY_HERE, 403)
        if self.auth.locked_out(address):
            return self._error(M("Too many wrong passwords from this device. Try again in 15 minutes."), 429)
        if path == "/login/passkey/options":
            return self._json({"challenge": self.auth.passkey_challenge("get", address, site[1]), "rpId": site[0],
                               "timeout": PASSKEY_CHALLENGE_SECONDS * 1000, "userVerification": "required"})
        got = self._passkey_ok(body, address, site)
        if got is None:
            self.app.activity.event("settings", M("failed sign-in from {address}: a passkey that didn’t check out", address=self.address_string()), "warn")
            return self._error(PASSKEY_NO, 401)
        self.auth.codes_reset()
        self.app.activity.event("settings", M("signed in to the web UI with a passkey ({name})", name=got["name"]))
        self.app.note_host(self.headers.get("Host"))
        return self._send(200, b'{"ok": true}', "application/json",
                          {"Set-Cookie": self.auth.cookie(self.auth.new_session(address), self.auth.session_seconds(), secure=self._https())})

    def _post_passkey(self, path: str, body: dict, address: str):
        """System → Access's passkeys, for someone signed in, at a passkey_site only (removing one: over HTTPS, or this
        computer, anywhere): options for one to be made (a challenge, nothing asked: the page has them ready for the
        browser's box); one made, or one removed, each with any one proof (_proof) — or with nothing kept, none; a
        passkey's answer ahead of adding one (``prove``: its own press opens the browser's box, so the proof comes first,
        held for that session's next step). Wrong passwords, codes and answers count against the lockout."""
        texts = ("current", "code", "client", "attestation", "name", "id")
        if not all(isinstance(body.get(k, ""), str) and len(body.get(k, "")) <= 24000 for k in texts):
            raise SettingsError(M("a password must be text"))
        site = self._passkey_site()
        if path not in ("/api/account/passkey/options", "/api/account/passkey/add", "/api/account/passkey/remove", "/api/account/passkey/proof",
                        "/api/account/passkey/prove"):
            return self._error("not found", 404)
        if site is None and not (path == "/api/account/passkey/remove" and self._private()):
            return self._error(PASSKEY_HERE, 403)
        if self.auth.locked_out(address):
            return self._error(M("Too many wrong passwords from this device. Try again in 15 minutes."), 429)
        if path == "/api/account/passkey/proof":   # (a step's challenge, for a passkey kept to answer: proof enough, _proof)
            if site is None or not self.auth.passkeys:
                return self._error(PASSKEY_HERE, 403)
            return self._json({"challenge": self.auth.passkey_challenge("get", address, site[1]), "rpId": site[0],
                               "timeout": PASSKEY_CHALLENGE_SECONDS * 1000, "userVerification": "required"})
        if path == "/api/account/passkey/prove":   # (a passkey's answer, ahead of a step that opens a box of its own)
            if site is None or not self.auth.passkeys:
                return self._error(PASSKEY_HERE, 403)
            if self._passkey_ok(body.get("passkey"), address, site) is None:
                return self._error(PASSKEY_NO, 403)
            self.auth.prove(self.auth.cookie_value(self.headers, self._https()))
            return self._json({"ok": True})
        if path == "/api/account/passkey/options" and site is not None:
            return self._json({"challenge": self.auth.passkey_challenge("create", address, site[1]), "rp": {"id": site[0], "name": PASSKEY_RP_NAME},
                               "user": {"id": self.auth.passkey_user(), "name": PASSKEY_USER, "displayName": PASSKEY_USER},
                               "algs": [ES256, RS256], "exclude": [k["id"] for k in self.auth.passkeys if k["rp"] == site[0]],
                               "timeout": PASSKEY_CHALLENGE_SECONDS * 1000})
        # (a passkey's answer proves a removal; adding one, its box opened straight from the press, takes a typed proof
        # or a passkey's given ahead: passkey/prove)
        refused = self._proof(body.get("current", ""), body.get("code", ""), address,
                              passkey=body.get("passkey") if path == "/api/account/passkey/remove" else None)
        if refused is not None:
            return self._error(*refused)
        if path == "/api/account/passkey/remove":
            gone = self.auth.passkey_remove(body.get("id", ""))
            if gone is None:
                raise SettingsError(M("That passkey isn’t there any more."))
            self.app.activity.event("settings", M("a passkey was removed: {name}", name=gone["name"]))
            return self._json({"ok": True})
        if site is None:   # (not reached: refused above)
            return self._error(PASSKEY_HERE, 403)
        try:
            got = self.auth.passkey_add(unb64url(body.get("client"), CLIENT_DATA_MOST), unb64url(body.get("attestation"), CBOR_MOST),
                                   address, site, body.get("name", ""))
        except PasskeyError:
            got = "data"
        self.auth.note_attempt(address, isinstance(got, dict))
        if not isinstance(got, dict):
            raise SettingsError(passkey_problem(got))
        self.app.activity.event("settings", M("a passkey was added: {name}", name=got["name"]))
        return self._json({"ok": True})

    # Proving who you are, the one check of each way, for the sign-in (_login, _login_passkey) and every step of
    # System → Access (_proof): each counted against the lockout, right or wrong.
    def _code_ok(self, code, address: str) -> bool:
        """The authenticator's code (taken once: check_code keeps its step)."""
        via = self.auth.check_code(code)
        self.auth.note_attempt(address, bool(via))
        return bool(via)

    def _code_sign(self, code, address: str):
        """A code to sign in with, or to prove it's you on System → Access (None), or the refusal: (message, status). Codes are
        few figures to guess, so wrong ones count for every address together (Auth.code_failed): CODE_FAILS pause
        codes for an hour, as many more stop them until a sign-in another way (Auth.codes_reset), each said in Recent
        Events; while paused or stopped, none is checked. Each counts against the address's lockout too."""
        outside = not self._lan()   # (wrong codes from outside the local network count apart: Auth.codes_where)
        state = self.auth.codes_where(outside)
        if state == "paused":
            return M("Too many wrong codes: codes are paused for an hour. Use your password or a passkey."), 429
        if state == "stopped":
            return M("Too many wrong codes: codes no longer sign in. Sign in with your password or a passkey (or the "
                     "temporary password) to turn them back on."), 429
        if self._code_ok(code, address):
            return None
        got = self.auth.code_failed(outside)
        self.app.activity.event("settings", M("failed sign-in from {address}: a wrong authenticator code", address=self.address_string()), "warn")
        if got == "paused":
            self.app.activity.event("settings", M("authenticator codes were paused for an hour: {n} wrong codes in a row", n=CODE_FAILS), "warn")
        elif got == "stopped":
            self.app.activity.event("settings", M("authenticator codes were stopped: {n} more wrong codes after the pause. A sign-in with "
                                             "the password or a passkey turns them back on", n=CODE_FAILS), "warn")
        return M("That code isn’t right. Type the code your authenticator app shows now."), 401

    def _passkey_ok(self, said, address: str, site) -> dict | None:
        """A passkey's answer ({id, client, auth, signature, user}: prove.js passkey) to a challenge given to ``address``
        (Auth.passkey_sign_in): the passkey, or None — every refusal alike, after the same delay."""
        said = said if isinstance(said, dict) else {}
        try:
            got = self.auth.passkey_sign_in(unb64url(said.get("id"), CREDENTIAL_ID_MOST), unb64url(said.get("client"), CLIENT_DATA_MOST),
                                       unb64url(said.get("auth"), CBOR_MOST), unb64url(said.get("signature"), SIGNATURE_MOST),
                                       unb64url(said.get("user") or "", 64), address, site)
        except PasskeyError:
            self.auth._wrong()
            got = None
        self.auth.note_attempt(address, got is not None)
        return got

    def _proof(self, current: str, code: str, address: str, passkey=None):
        """Whether someone signed in has proved it's them again (None), or the refusal, (message, status) for _error: any
        one way that's kept, none presumed — a passkey's answer (where one is kept and may be used here, or one given
        ahead for this session: passkey/prove), the password or the recovery key (in ``current``: the key is used up),
        the authenticator's code (_code_sign, its wrong ones counted with the sign-in's). One of them only, the first
        given: a request is one guess. With no way in kept, nothing to prove: no sign-in is asked of anyone."""
        if not self.auth.signs_in:
            return None
        if self.auth.locked_out(address):
            return M("Too many wrong passwords from this device. Try again in 15 minutes."), 429
        if passkey is not None and self.auth.passkeys:
            site = self._passkey_site()
            if site is None:
                return PASSKEY_HERE, 403
            return None if self._passkey_ok(passkey, address, site) is not None else (PASSKEY_NO, 403)
        if not current and not code and self.auth.proved(self.auth.cookie_value(self.headers, self._https())):
            return None
        if current:
            ok = self.auth.check_password(current)
            if not ok and self.auth.use_recovery(current, wait=False):
                # (the recovery key: proof enough, once — then a new one is to be made)
                self.app.activity.event("settings", M("the recovery key was used to prove a change to the sign-in: it’s used up, and a new one is to be made"), "warn")
                return None
            if not ok:   # (a right one proves this step, and doesn't clear what else this address got wrong: what it does next counts)
                self.auth.note_attempt(address, False)
            return None if ok else (M("That isn’t your password."), 403)
        if code and self.auth.totp_on:
            refused = self._code_sign(code, address)
            return refused if refused is None or refused[1] == 429 else (refused[0], 403)
        return M("Confirm it’s you first: your password, a code from your authenticator app, your recovery key or a passkey."), 400

    def _post_account(self, path: str, body: dict):
        """do_POST's account: a password set or changed, the password deleted, another way in deleted (forget), a new
        recovery key, the authenticator set up (again) or turned off — each by someone signed in who proves it again with
        any one way that's kept (_proof; with none kept, nothing to prove), and only where what's typed can't be read on
        the way. The sign-in is off once no way in is kept."""
        address = self.auth.client(self.headers, self.client_address[0])
        if path.startswith("/api/account/passkey/"):
            return self._post_passkey(path, body, address)
        if path not in ("/api/account/password", "/api/account/remove", "/api/account/recovery", "/api/account/recovery/confirm",
                        "/api/account/forget") and not path.startswith("/api/account/totp/"):
            return _UNMATCHED
        current, new, code = body.get("current", ""), body.get("new_password", ""), body.get("code", "")
        if not all(isinstance(v, str) and len(v) <= 1024 for v in (current, new, code)):
            raise SettingsError(M("a password must be text"))
        what = body.get("what", "")
        if path == "/api/account/forget" and (not isinstance(what, str) or what not in self.auth.FORGET):
            raise SettingsError(M("Nothing to delete by that name."))
        if not self._private():
            return self._error(M("Your password is taken over HTTPS only, so nobody on the network can read it. Open Dionysus "
                                 "by its https:// address."), 403)
        if self.auth.locked_out(address):
            return self._error(M("Too many wrong passwords from this device. Try again in 15 minutes."), 429)
        if path == "/api/account/recovery/confirm":
            # (the new recovery key's first group typed back, showing it was saved: no proof asked — it was just shown
            # here, to someone who proved it, and keeping it grants nothing more)
            got = self.auth.recovery_confirm(body.get("key", "") if isinstance(body.get("key", ""), str) else "")
            if got == "wrong":
                return self._error(M("That isn’t how the recovery key begins. Type its first four characters as you saved them."), 403)
            if got == "again":
                return self._json({"error": RECOVERY_AGAIN, "again": True}, 403)
            if got == "none":
                raise SettingsError(M("No recovery key is waiting to be typed back. Make a new one."))
            if got:
                raise SettingsError(password_problem("unsaved"))
            self.app.activity.event("settings", M("a new recovery key was made and kept; the old one no longer works"))
            return self._json({"ok": True})
        if path in ("/api/account/totp/cancel", "/api/account/totp/finish"):
            # (the authenticator set up and not finished, forgotten: nothing to prove, nothing turned on; or finished by
            # its code — set up already with a proof, its secret shown only to whoever gave it)
            if path == "/api/account/totp/finish":
                return self._post_totp(path, body, address)
            # (the authenticator set up and not finished, forgotten: nothing to prove, nothing turned on)
            if not self.auth.totp_cancel():
                raise SettingsError(password_problem("unsaved"))
            return self._json({"ok": True})
        # (a new password first held to the rules, so a proof isn't spent on one that would be refused)
        if path == "/api/account/password" and self.auth.password_problem(new):
            raise SettingsError(password_problem(self.auth.password_problem(new)))
        refused = self._proof(current, code, address, body.get("passkey"))
        if refused is not None:
            return self._error(*refused)
        if path == "/api/account/recovery":
            key = self.auth.recovery_new()
            return self._send(200, json.dumps({"ok": True, "key": key}).encode(), "application/json", {"Cache-Control": "no-store"})
        if path.startswith("/api/account/totp/"):
            return self._post_totp(path, body, address)
        if path == "/api/account/forget":
            return self._forget(what)
        if path == "/api/account/remove":
            if not self.auth.remove_password():   # (the password only: the other ways in stay, each signing in on its own)
                raise SettingsError(password_problem("unsaved"))
            self.app.activity.event("settings", M("the password was deleted; every other browser is signed out"), "warn")
            return self._signed_off_or_on(address)
        had = self.auth.has_password
        problem = self.auth.set_password(new)
        if problem:
            raise SettingsError(password_problem(problem))
        self.app.activity.event("settings", M("the password was changed; every other browser is signed out") if had
                                else M("a password was set; every other browser is signed out"))
        return self._send(200, b'{"ok": true}', "application/json",
                          {"Set-Cookie": self.auth.cookie(self.auth.new_session(address), self.auth.session_seconds(), secure=self._https())})

    def _forget(self, what: str):
        """_post_account's Disable and Delete for one way in besides the password (Auth.forget), proved already: deleted,
        and said in the activity log (and the sign-in turned off, where it was the last way in)."""
        if not self.auth.forget(what):
            raise SettingsError(password_problem("unsaved"))
        said = {"totp": M("the authenticator was deleted"), "recovery": M("the recovery key was deleted"),
                "passkeys": M("every passkey was deleted")}[what]
        self.app.activity.event("settings", said, "warn")
        self._signed_off()
        return self._json({"ok": True})

    def _signed_off(self) -> bool:
        """Whether the last way in just went: said in the activity log — the web UI is open to the network."""
        if self.auth.enabled:
            return False
        self.app.activity.event("settings", M("the sign-in was turned off: the web UI is open to the network"), "warn")
        return True

    def _signed_off_or_on(self, address: str):
        """The answer once the password's gone (every session ended): with another way in kept, this browser signed in
        again (it just proved it's them); with none, the sign-in off and its cookie cleared."""
        if self._signed_off():
            return self._send(200, b'{"ok": true}', "application/json", {"Set-Cookie": self.auth.cookie("", 0, secure=self._https())})
        return self._send(200, b'{"ok": true}', "application/json",
                          {"Set-Cookie": self.auth.cookie(self.auth.new_session(address), self.auth.session_seconds(), secure=self._https())})

    def _post_totp(self, path: str, body: dict, address: str):
        """_post_account's authenticator: set up (or set up again, in its place) with any one proof (_proof: a secret,
        waiting), then turned on by a code of it; turned off with any one proof. The recovery key isn't the
        authenticator's: neither touches it. Wrong codes count against the same lockout as wrong passwords."""
        code = body.get("code", "")
        if path == "/api/account/totp/setup":
            secret = self.auth.totp_begin()
            if not secret:
                raise SettingsError(password_problem("unsaved"))
            return self._send(200, json.dumps({"ok": True, "secret": secret, "uri": totp_uri(secret)}).encode(), "application/json",
                              {"Cache-Control": "no-store"})
        if path == "/api/account/totp/finish":
            got = self.auth.totp_finish(code)
            if got == "none":
                raise SettingsError(M("Set up the authenticator again: what was set up has run out."))
            self.auth.note_attempt(address, got != "wrong")
            if got == "wrong":
                return self._error(M("That code isn’t right. Type the code your authenticator app shows now."), 403)
            if got:
                raise SettingsError(password_problem("unsaved"))
            self.app.activity.event("settings", M("the authenticator was turned on: a code from it now signs in in place of the password; every other browser is signed out"))
            return self._send(200, b'{"ok": true}', "application/json",
                              {"Set-Cookie": self.auth.cookie(self.auth.new_session(address), self.auth.session_seconds(), secure=self._https())})
        if path != "/api/account/totp/off":
            return self._error("not found", 404)
        if not self.auth.totp_on:
            raise SettingsError(M("The authenticator is off."))
        if not self.auth.totp_off():
            raise SettingsError(password_problem("unsaved"))
        self.app.activity.event("settings", M("the authenticator was turned off"), "warn")
        self._signed_off()
        return self._json({"ok": True})

    def _post_settings(self, path: str, body: dict):
        """do_POST's settings and the runs it starts: Settings, Test, Run Checks, MQTT, the benchmark, warm-up, the cache log, an optimizer run."""
        if path == "/api/settings":
            libs = (body.get("nextepisode") or {}).get("libraries") if isinstance(body.get("nextepisode"), dict) else None
            if libs is not None:
                self.app.check_prefetch_libraries(libs)
            for feature in ("warmup", "nowplaying"):
                sec = body.get(feature)
                if isinstance(sec, dict) and sec.get("enabled") is True:
                    ok, why = self.app.feature_available(feature)
                    if not ok:
                        raise SettingsError(why)
            self.app.settings.update(body, api=True)
            moved = list(self.app.settings.moved)
            if moved:  # (a service moved to another host: its secret and pin went with the old one, F-1-2026-035)
                self.app.activity.event("settings", M("{services} moved to another address: sign in or enter the key again, for the new one",
                                                 services=", ".join(moved)), "warn")
            if getattr(self.app, "ha", None):
                self.app.ha.wake.set()  # Home Assistant shows the change straight away
            if (body.get("general") or {}).get("update_check") is True and getattr(self.app, "updates", None):
                self.app.updates.wake.set()  # check now, rather than in a few hours
            # Re-run the checks this setting affects, so the page shows whether it worked.
            if any(k in body for k in ("plex", "servers", "truenas")):
                self.app.test_connections_async(then_checks=True, rescan="plex" in body or "servers" in body)
            elif "syncthing" in body:  # (its card's lights: asked again now, nothing else re-run)
                self.app.syncthing.tick_async(force=True)
                if any(k.startswith(("throttle", "giveway")) for k in body["syncthing"]):
                    self.app.syncthing.throttle_tick()  # (what's held follows the settings at once)
            elif set(body) != {"themes"}:  # (a theme changes nothing a check looks at)
                self.app.run_checks_async(rescan="excluded_libraries" in body.get("general", {}))
            return self._json({"settings": self.app.settings.public(), "moved": moved})
        if path in ("/api/themes/upload", "/api/themes/remove"):
            return self._themes(path, body)
        if path == "/api/test":
            self.app.test_connections_async(then_checks=True, rescan=True)
            return self._json({"started": True})
        if path == "/api/servers/add":  # the System page's Add a Media Server: a card of its kind, to be filled in
            sid = self.app.settings.add_server(str(body.get("kind") or ""))
            self.app.activity.event("settings", M("{server} added as a media server", server=self.app.server_offers(sid).product))
            self.app.server_added(sid)   # (looked for as Plex is, then tested)
            return self._json({"id": sid, "settings": self.app.settings.public()})
        if path == "/api/servers/remove":  # its card's Remove: the server, its key and its pin gone, its libraries with the next scan
            sid = str(body.get("id") or "")
            name = "Plex" if sid == "plex" else self.app.server_offers(sid).product
            self.app.settings.remove_server(sid)
            self.app.tls_changed.pop("plex" if sid == "plex" else f"server:{sid}", None)
            self.app.server_looks.pop(sid, None)   # (where it was looked for: not a later server's with its id)
            self.app.activity.event("settings", M("{server} removed from the media servers", server=name))
            self.app.test_connections_async(then_checks=True, rescan=True)
            return self._json({"settings": self.app.settings.public()})
        if path == "/api/https/remake":  # System → Access's Use {name}: a new authority that signs for the NAS's name on the network's domain
            if not self.app.https:
                raise SettingsError(M("the app’s own HTTPS is off"))
            done = self.app.https.remake(str(body.get("name") or ""))   # (its Recent Events note: ownhttps's, as for any new authority)
            return self._json({"ok": done, "names": self.app.https.names})
        if path == "/api/tls/trust":  # Trust New Certificate: the one the service answers with now pinned in the old one's place
            service = str(body.get("service") or "")
            if not re.fullmatch(r"(plex|truenas|syncthing|mqtt|plex2:[A-Za-z0-9_-]{1,64}|server:s[1-9][0-9]{0,3})", service):
                raise SettingsError(M("unknown service"))
            fp = str(body.get("fingerprint") or "").lower()
            if not re.fullmatch(r"[0-9a-f]{64}", fp):
                raise SettingsError(M("the certificate’s fingerprint is missing"))
            got = self.app.trust_certificate(service, fp)
            if "error" not in got:
                self.app.test_connections_async(then_checks=False)
            return self._json(got)
        if path == "/api/checks":
            rescan = body.get("rescan", True)
            if not isinstance(rescan, bool):
                raise SettingsError(M("rescan must be true or false"))
            self.app.run_checks_async(rescan=rescan)
            return self._json({"started": True})
        if path == "/api/mqtt/reconnect":
            self.app.ha.retry()
            return self._json({"started": True})
        if path == "/api/benchmark":
            self.app.run_benchmark()
            return self._json({"started": True})
        if path == "/api/warmup/run":
            return self._json({"started": self.app.start_warmup(manual=True)})
        if path == "/api/cachelog/reset":
            self.app.cachelog.reset_stats()
            self.app.cachelog.save(force=True)
            self.app.activity.event("settings", M("“How Long Cached Data Lasts” started again"))
            return self._json({"reset": True})
        if path == "/api/optimize/adopt":
            # a library's optimizer choices made the same as another Dionysus's that shares its folders (its marker: peers.py)
            key, inst = body.get("library"), body.get("instance")
            if not isinstance(key, str) or not self.app.library_info(key) or not isinstance(inst, str) or not inst:
                raise SettingsError(M("library and instance are needed"))
            from . import peers
            got = peers.adopt_choices(self.app, key, inst)
            if got["changed"]:
                self.app.activity.event("settings", M("{library}: the optimizer’s choices are now {name}’s", library=(self.app.library_info(key) or {}).get("title") or key, name=got["name"]))
                threading.Thread(target=self.app.publish_peers, name="peers", daemon=True).start()  # (the other side hears of it; Health and the Optimizer page follow)
                self.app.run_checks_async()
            return self._json({"changed": got["changed"], "settings": self.app.settings.public()})
        if path == "/api/optimize/library":
            key = body.get("library")
            if not isinstance(key, str) or not self.app.library_info(key):
                raise SettingsError(M("unknown library: {key}", key=str(key)))
            mode = body.get("mode", "optimize")
            if mode not in ("optimize", "covers"):
                raise SettingsError(M("mode must be optimize or covers"))
            from . import peers, safety
            why = peers.optimizer_conflict(self.app, key) or self.app.mirror_health.hold(key)
            if why:
                raise SettingsError(why)  # (another Dionysus would undo it, or wouldn't see the claims: said on Health / Mirror Checks too)
            if mode == "optimize":  # files are rewritten: room for the largest (and what a snapshot keeps of the rewritten), and a backup that can be made
                sums = (self.app.optimizing.summary or {}).get(key) or {}
                ready = safety.readiness(self.app, key, "largest", retained=int(sums.get("todo_bytes") or 0), tool="optimizer")
                if not ready["ready"]:
                    raise SettingsError(M("Not yet: {why}", why=safety.why_not(ready)))
            files = body.get("files")  # (the files ticked on the page, their Plex paths; none: every file that needs it)
            if files is not None and (mode != "optimize" or not isinstance(files, list) or not all(isinstance(f, str) for f in files) or not files):
                raise SettingsError(M("files must be a list of the files to optimize"))
            got = self.app.optimizing.queue(key, mode, files)  # now, or after the jobs before it
            return self._json({"started": got == "started", "queued": got == "queued"})
        return _UNMATCHED

    def _post_tools(self, path: str, body: dict):
        """do_POST's cards and tools: Plex and Syncthing, a mirror's link, updates, snapshots, a tool's scan and apply, trash, conversions."""
        got = _integration_actions(self.app, path, body)  # (System → Plex and Syncthing: the cards' buttons)
        if got is not None:
            return self._json(got)
        if path.startswith("/api/peer/"):
            # System → Mirror Dionysus (peerlink.py): Pair Now and Unpair on a mirror's link ({"server": its id}), Test Again on every one
            link = self.app.peerlinks.for_server(str(body.get("server") or ""))
            if path == "/api/peer/test":
                self.app.peerlinks.tick_async(force=True, asked=True)
            elif link is None:
                raise SettingsError(M("Which mirror: name its server."))
            elif path == "/api/peer/pair":
                link.pair_now(str(body.get("code") or ""))  # (the code read off the other side's page, if one was typed)
            elif path == "/api/peer/unpair":
                link.unpair()
            else:
                raise SettingsError(M("unknown action"))
            return self._json(jsonable(self.app.peerlinks.snapshot()))
        if path == "/api/sync/discover":  # the Mirror page's Look for Mirrors: the account's servers that may be mirrors (sync.py)
            self.app.sync.discover_async()
            return self._json({"started": True})
        if path == "/api/updates/check":  # Check Now: GitHub asked for the newest version (and, on dev, commit)
            self.app.updates.check_async()
            return self._json(self.app.updates.status())
        if path == "/api/updates/apply":  # Update Now: the newer image pulled and the app redeployed by TrueNAS
            try:
                return self._json(self.app.update_now())
            except ValueError as e:
                raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
        if path == "/api/tools/snapshot":  # a snapshot of the library's datasets, "I've made a backup", or the last error dismissed: {"library", "action": "take" | "ack" | "dismiss"}
            from . import safety
            key = str(body.get("library") or "")
            if not self.app.library_info(key):
                raise SettingsError(M("unknown library: {key}", key=key))
            try:
                if body.get("action") == "dismiss":
                    safety.errors(self.app).pop(key, None)
                else:
                    safety.take_snapshot(self.app, key, str(body.get("tool") or ""))
            except ValueError as e:
                raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
            return self._json(jsonable(safety.readiness(self.app, key)))
        if path.startswith("/api/tools/"):
            # a tool (tools/): {"action": "scan", "library", "options"} or {"action": "apply", "ids": [...]}
            tool = self.app.tools.get(path[len("/api/tools/"):])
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
            # a file a tool set aside (trash.py): {"path", "action": "purge" | "restore"}
            try:
                self.app.trash.act(str(body.get("path") or ""), str(body.get("action") or ""))
            except ValueError as e:
                raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
            return self._json(jsonable(self.app.trash.snapshot()))
        if path == "/api/conversions":
            # A converted file's original (converting.py): {"original", "action": "delete" | "keep" | "check"}
            try:
                self.app.conversions.act(str(body.get("original") or ""), str(body.get("action") or ""))
            except ValueError as e:
                why = e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))
                raise SettingsError(why) from None
            return self._json(jsonable(self.app.conversions.snapshot()))
        return _UNMATCHED

    def _post_migration(self, path: str, body: dict):
        """do_POST's library folder made a dataset (migrating.py): one action at a time."""
        if path == "/api/migration":
            # Turning a library folder into a dataset (migrating.py): one action at a time
            mig, action = self.app.migration, body.get("action")
            try:
                if action == "plan":
                    return self._json(jsonable(mig.plan(str(body.get("library") or ""), str(body.get("folder") or ""))))
                if action == "check":
                    return self._json(jsonable(mig.refresh(force=True)))
                if action == "scope":  # both servers, or this one only
                    return self._json(jsonable(mig.set_scope(str(body.get("scope") or ""))))
                if action in ("sync_paused", "sync_resumed", "sync_checked", "sync_ignore", "sync_pause", "sync_resume", "files_checked", "mirror_files_checked", "plex_restarted",
                              "sync_restarted", "sync_seen", "apps_stopped", "apps_started"):  # what you've done where the app can't see; or done through Syncthing's API
                    return self._json(jsonable(mig.confirm(action)))
                if action in ("copy", "catchup"):
                    if action == "copy":  # the folder copied into the new dataset: a recent snapshot first (room is among its own checks)
                        from . import safety
                        ready = safety.readiness(self.app, str((mig.state or {}).get("library") or ""), 0, keeps=True, tool="dataset")
                        if not ready["ready"]:
                            raise SettingsError(M("Not yet: {why}", why=safety.why_not(ready)))
                    return self._json(jsonable(mig.start_copy(mirror=action == "catchup")))
                if action in ("pause", "resume"):
                    self.app.jobs.pause(action == "pause")
                    return self._json(jsonable(mig.refresh()))
                if action == "stop":
                    self.app.jobs.cancel()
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
                if action == "apps_stop":  # the apps that use the folder stopped through TrueNAS, for the switch
                    return self._json(jsonable(mig.stop_apps()))
                if action == "apps_start":  # and started again once the dataset is in place
                    return self._json(jsonable(mig.start_apps()))
                if action == "sync_restart":  # Syncthing's app restarted through TrueNAS, so it sees the dataset
                    return self._json(jsonable(mig.restart_sync()))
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
            if not self.app.library_info(key) or not body.get("item"):
                raise SettingsError(M("unknown library: {key}", key=key))
            from .libhealth import ignored, scanning
            busy = scanning(self.app, key, [str(i) for i in body.get("ids") or []] or ((ignored(self.app).get(key) or {}).get(str(body["item"])) or []))
            if busy:
                raise SettingsError(busy)
            if body.get("action") == "ignore":
                set_ignored(self.app, key, str(body["item"]), [str(i) for i in body.get("ids") or []])
            elif body.get("action") == "restore":  # (``ids``: those only; none: every one)
                ids = [str(i) for i in body.get("ids") or []]
                set_ignored(self.app, key, str(body["item"]), ids or None, restore=True)
            else:
                raise SettingsError(M("unknown action"))
            return self._json({"ok": True})
        if path in ("/api/library/health/scan", "/api/library/health/action"):
            # a check page whose findings are worked out in the background (Mirror Checks, libhealth.SOURCES): Scan
            # Again {"library", "category"}; a finding's action (Scan Folder, Fix) {"library", "item", "check"}, or a
            # check's Fix all {"library", "check", "all": true}
            from . import libhealth
            key = str(body.get("library") or "")
            if not self.app.library_info(key):
                raise SettingsError(M("unknown library: {key}", key=key))
            try:
                if path == "/api/library/health/scan":
                    return self._json({"started": libhealth.scan(self.app, key, str(body.get("category") or ""))})
                if body.get("all") is True and body.get("check"):
                    return self._json({"said": jsonable(libhealth.fix_all(self.app, key, str(body["check"])))})
                if not body.get("item") or not body.get("check"):
                    raise SettingsError(M("item and check must name the finding"))
                return self._json({"said": jsonable(libhealth.act(self.app, key, str(body["item"]), str(body["check"])))})
            except (ValueError, PlexError) as e:
                raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
        if path == "/api/library/survey":
            # read the layout of a library's files (Library Health): {"library", "force"?, "pause"?}.
            # One library at a time: starting one pauses the other, which carries on when started again.
            key = body.get("library")
            if not isinstance(key, str) or not self.app.library_info(key):
                raise SettingsError(M("unknown library: {key}", key=str(key)))
            if body.get("pause"):
                self.app.inspector.pause(key)
                return self._json(self.app.inspector.snapshot())
            # "force": every file again; otherwise only files new or changed since they were inspected
            return self._json(self.app.inspector.start(key, force=bool(body.get("force"))))
        if path == "/api/optimizer/survey":  # the Optimizer page's Scan Again: every library's files looked at again now
            self.app.optimizing.survey_soon()
            return self._json({"started": True})
        if path == "/api/optimizer/check":
            # The optimizer's setup steps, checked again now (the Optimizer page's "Check again")
            return self._json(jsonable(self.app.optimizing.diagnose()))
        return _UNMATCHED

    def _post_job(self, path: str, body: dict):
        """do_POST's file job running now (pause, resume, cancel, retry, revert…)."""
        if path == "/api/job":
            # The file job running now, whatever kind: {"action": "pause" | "resume" | "cancel"}
            a = body.get("action")
            if a == "dismiss":
                self.app.jobs.dismiss()
                return self._json({"ok": True})
            if a == "retry":  # a failed file (from the job log), tried again after the file in hand
                got = self.app.optimizing.retry(str(body.get("job") or ""), str(body.get("file") or ""))
                return self._json({"ok": got is not None})
            if a == "remove":  # queued work, taken off the queue
                return self._json({"ok": self.app.jobs.remove(str(body.get("id") or ""))})
            if a == "plex_revert":  # Plex's records put back from a backup of them (plexbackup.py): {"id"}
                try:
                    return self._json(plexbackup.revert(self.app, str(body.get("id") or "")))
                except ValueError as e:
                    raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
            if a in ("revert", "rollback"):  # a tool's or a fix's run undone: its changes put back from the backup, or the whole snapshot rolled back
                from . import checkfix
                from .tools import revert_job, rollback_job
                jid = str(body.get("job") or "")
                fix = a == "revert" and any(e.get("job") == jid and e.get("kind") == "fix" for e in self.app.jobs.log.entries())
                try:
                    return self._json((checkfix.revert_job if fix else revert_job if a == "revert" else rollback_job)(self.app, jid))
                except ValueError as e:
                    raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
            ok = self.app.jobs.pause(a == "pause") if a in ("pause", "resume") else self.app.jobs.cancel() if a == "cancel" else None
            if ok is None:
                raise SettingsError(M("unknown action"))
            return self._json({"ok": ok})
        return _UNMATCHED

    def _post_plex(self, path: str, body: dict):
        """do_POST's warm-up stop and the Plex sign-ins (a PIN, the second server's calls)."""
        if path == "/api/warmup/stop":
            self.app.stop_warmup()
            return self._json({"stopping": True})
        # Has the Plex sign-in been approved yet? (A POST: it saves the token when it has.)
        # /api/plex2/pin/<id>: the second Plex server's sign-in (its account's token, to list its servers)
        m = re.fullmatch(r"/api/plex(2?)/pin/(\d{1,12})", path)
        if m:
            try:
                token = check_pin(self.app.settings.section("general")["client_id"], int(m.group(2)))
            except PlexError as e:
                return self._error(msg(e), 502)
            if token and m.group(1):
                self.app.settings.update({"plex2": {"account_token": token}})
                self.app.activity.event("settings", M("signed in with Plex for the second server"))
            elif token and body.get("server"):  # (a Plex added beside the first: the token its own card signs in with)
                self.app.server_signed_in(str(body.get("server")), token)
            elif token:
                self.app.settings.update({"plex": {"token": token}})
                self.app.activity.event("settings", M("signed in with Plex"))
                self.app.test_connections_async(then_checks=True, rescan=True)
            return self._json({"done": bool(token)})
        if path in ("/api/plex2/servers", "/api/plex2/address", "/api/plex2/forget", "/api/plex2/refresh", "/api/plex2/choose"):
            if path in SIGNED_ONLY and not self.auth.enabled:
                raise SettingsError(M("Entering an address by hand needs a sign-in: set DIONYSUS_TEMPORARY_PASSWORD in the app’s YAML and choose a password."))
            try:
                return self._json(jsonable(_plex2_call(self.app, path, body)))
            except ValueError as e:
                raise SettingsError(e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))) from None
        if path in ("/api/plex/pin", "/api/plex2/pin"):
            try:
                return self._json(create_pin(self.app.settings.section("general")["client_id"], self._back()))
            except PlexError as e:
                return self._error(msg(e), 502)
        return _UNMATCHED


def make_handler(app):
    """The HTTP handler for ``app``, its login checked."""
    handler = type("Handler", (_Handler,), {"app": app, "auth": getattr(app, "auth", None) or Auth(),
                                            "refused": {}, "refused_lock": threading.Lock(), "probes": TrustProbes()})
    # (each request said, so a read that writes is caught: safewrites; and before that, held to the table: routes)
    return routes.handler(TABLE)(safewrites.handler(handler))


def serve(app, host: str, port: int):
    """The web server run for ``app`` at ``host``:``port``."""
    safewrites.install()   # (every write made while a GET is answered is seen from here on)
    # (bounded: a sender that sends nothing, or a byte at a time, is dropped, and no more connections than its most are held at once)
    # (DIONYSUS_HTTPS: over TLS with the app's own certificate, where it could be made — ownhttps; else plain HTTP, said)
    tls = None
    if ownhttps.asked():
        def own_addresses():   # (the NAS's own, its LAN's and tailnet's, IPv4 and IPv6: put in the certificate, ownhttps.refresh_own)
            got = app.host_addresses()
            return [*got["lan"], *got["tailnet"], *got.get("lan6", []), *got.get("tailnet6", [])]
        app.https = ownhttps.Own(app.config_dir, note=lambda said, level="info": app.activity.event("settings", said, level), addresses=own_addresses)
        app.https.renew(app.https_hosts())
        tls = app.https.current   # (asked each connection: a certificate made later is served without a restart)
        threading.Thread(target=app.https.keep_fresh, args=(app.stopping,), daemon=True).start()
    # (plain: a plain HTTP request on the port is answered by the handler, which gives it the trust page or sends it on)
    httpd = secureheaders.bounded(ThreadingHTTPServer, tls=tls, plain=tls is not None)((host, port), make_handler(app))
    httpd.daemon_threads = True
    log.info("Dionysus %s listening on %s://%s:%d", app.version, "https" if app.https and app.https.current() else "http", host, port)
    return httpd

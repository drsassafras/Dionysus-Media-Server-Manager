"""Login for the web UI and API.

On when PLEXCACHE_USERNAME and PLEXCACHE_PASSWORD are both set in the app's YAML (as
compose.yaml does); with either missing, the web UI is open to anyone on the network.
The example password from compose.yaml (DEFAULT_PASSWORD) is never accepted.

After signing in, the browser keeps a session cookie (HttpOnly, SameSite=Strict)
signed with a key kept in the config folder, so it survives restarts. Signing out
revokes that session on the server too (a copied cookie stops working). Changing the
username or password signs everyone out. Scripts can use HTTP Basic auth instead.

Wrong passwords are answered after a delay, one at a time: guessing in parallel
doesn't go any faster. An address that keeps getting it wrong (LOCKOUT_FAILS in a row) is
refused for a while (LOCKOUT_SECONDS) — signing in from elsewhere still works. Behind a
reverse proxy (its address in PLEXCACHE_TRUSTED_PROXY) the address is the one the proxy names
(``client``), so one bad client doesn't lock everyone behind the proxy out.
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import threading
import time

from . import secureheaders

COOKIE = "pc_session"


def _ip(value: str):
    try:
        ip = ipaddress.ip_address(value.strip().strip("[]"))
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def trusted_proxy(address: str) -> bool:
    """Whether a connection comes from a reverse proxy the YAML names (PLEXCACHE_TRUSTED_PROXY: its addresses,
    comma-separated): only its X-Forwarded-For is believed."""
    me = _ip(address or "")
    return me is not None and any(_ip(a) == me for a in (os.environ.get("PLEXCACHE_TRUSTED_PROXY") or "").split(",") if a.strip())
# The example password in compose.yaml. It's public, so it's never accepted: the app can't be
# used until it's changed (otherwise anyone who read the README could sign in).
DEFAULT_PASSWORD = "change-me"  # noqa: S105 — (the public example, refused: never a password that signs in)
SESSION_DAYS = 30
FAIL_DELAY = 1.0  # seconds added to each failed attempt, so passwords can't be guessed quickly
LOCKOUT_FAILS, LOCKOUT_SECONDS = 10, 15 * 60  # wrong in a row from one address, then refused this long


class Auth:
    """The web UI's login: one username and password, and signed session cookies."""
    def __init__(self, username: str = "", password: str = "", config_dir: str | None = None):
        """The login for ``username`` and ``password`` (off where either is empty)."""
        self.username = username or ""
        self._password = password or ""
        self.enabled = bool(self.username and self._password)
        self.default_password = self.enabled and self._password == DEFAULT_PASSWORD
        self._key = self._load_key(config_dir) if self.enabled else b""
        self._lock = threading.Lock()  # one failed attempt at a time
        self._revoked_path = os.path.join(config_dir, "signed-out.json") if config_dir else None
        self._revoked: dict[str, int] = self._load_revoked()
        self._fails: dict[str, tuple[int, float]] = {}  # address -> (wrong in a row, when last)

    @classmethod
    def from_env(cls, config_dir: str | None = None) -> Auth:
        """The login the environment sets (PLEXCACHE_USERNAME and PLEXCACHE_PASSWORD)."""
        return cls(os.environ.get("PLEXCACHE_USERNAME", ""), os.environ.get("PLEXCACHE_PASSWORD", ""), config_dir)

    @staticmethod
    def _load_key(config_dir: str | None) -> bytes:
        path = os.path.join(config_dir, "session.key") if config_dir else None
        if path:
            try:
                with open(path, "rb") as fh:
                    key = fh.read()
                if len(key) >= 32:
                    return key
            except OSError:
                pass
        key = secrets.token_bytes(32)
        if path:
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(key)
            except OSError:
                pass  # sessions then last until the app restarts
        return key

    # ------------------------------------------------------------ checking
    def check_password(self, username: str, password: str) -> bool:
        """Whether the username and password are right (compared in constant time)."""
        ok = (hmac.compare_digest(str(username).encode(), self.username.encode())
              & hmac.compare_digest(str(password).encode(), self._password.encode()))
        if not ok:
            # Held while waiting, so parallel guesses queue up: at most one per FAIL_DELAY.
            with self._lock:
                time.sleep(FAIL_DELAY)
        return bool(ok)

    def locked_out(self, address: str) -> bool:
        """Has this address got the password wrong too often lately?"""
        n, at = self._fails.get(address, (0, 0.0))
        if n >= LOCKOUT_FAILS and time.time() - at < LOCKOUT_SECONDS:
            return True
        if n and time.time() - at >= LOCKOUT_SECONDS:
            self._fails.pop(address, None)  # long enough ago: a fresh start
        return False

    def note_attempt(self, address: str, ok: bool) -> None:
        """Count a sign-in attempt from ``address``: a right one clears the count."""
        if ok:
            self._fails.pop(address, None)
            return
        n, _ = self._fails.get(address, (0, 0.0))
        self._fails[address] = (n + 1, time.time())
        if len(self._fails) > 10000:  # (many addresses: forget the oldest)
            for k in sorted(self._fails, key=lambda k: self._fails[k][1])[:5000]:
                del self._fails[k]

    def _sign(self, expires: int, sid: str, address: str = "") -> str:
        # The password is part of what's signed, so changing it ends every session; and the address the session was
        # issued to (``client``), so a cookie read off the network works from nowhere else (F-1-2026-042).
        msg = f"{expires}:{sid}:{self.username}:{hashlib.sha256(self._password.encode()).hexdigest()}:{address}".encode()
        return hmac.new(self._key, msg, hashlib.sha256).hexdigest()

    def new_session(self, address: str = "") -> str:
        """A new session token for ``address``: when it expires, its id and its signature."""
        expires = int(time.time()) + SESSION_DAYS * 86400
        sid = secrets.token_hex(8)
        return f"{expires}.{sid}.{self._sign(expires, sid, address)}"

    def _parse(self, token: str | None, address: str = "") -> tuple[int, str] | None:
        """(expires, session id) of a genuine, unexpired session token, issued to ``address``."""
        parts = (token or "").split(".")
        if len(parts) != 3 or not parts[0].isdigit():
            return None
        expires, sid, sig = int(parts[0]), parts[1], parts[2]
        if expires <= time.time() or not hmac.compare_digest(sig, self._sign(expires, sid, address)):
            return None
        return expires, sid

    def session_ok(self, token: str | None, address: str = "") -> bool:
        """Whether a session token is valid for ``address`` and not expired."""
        if self.default_password:
            return False
        p = self._parse(token, address)
        return p is not None and p[1] not in self._revoked

    def revoke(self, token: str | None, address: str = "") -> None:
        """Sign this session out for good (not just in this browser)."""
        p = self._parse(token, address)
        if not p:
            return
        now = time.time()
        with self._lock:
            self._revoked = {k: v for k, v in self._revoked.items() if v > now}  # expired ones can go
            self._revoked[p[1]] = p[0]
            self._save_revoked()

    def _load_revoked(self) -> dict:
        try:
            with open(self._revoked_path or "", encoding="utf-8") as fh:
                data = json.load(fh)
            return {str(k): int(v) for k, v in data.items() if int(v) > time.time()}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def _save_revoked(self) -> None:
        if not self._revoked_path:
            return
        try:
            fd = os.open(self._revoked_path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._revoked, fh)
            os.replace(self._revoked_path + ".tmp", self._revoked_path)
        except OSError:
            pass  # still revoked until the app restarts

    def cookie_value(self, headers, secure: bool = False) -> str | None:
        """The session cookie's value from the request's headers, or None. ``secure``: the request came over HTTPS, where
        the cookie is the one named __Host-… (which only an HTTPS page of this host can have set); one under the plain
        name isn't taken there, nor the other way round."""
        wanted = secureheaders.cookie_name(COOKIE, secure)
        for part in (headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == wanted:
                return value
        return None

    def request_ok(self, headers, address: str | None = None, secure: bool = False) -> bool:
        """Is this request signed in (session cookie, or Basic auth for scripts)? Basic auth's password checks count
        against the same per-address lockout as the sign-in form (``address``), so guessing is capped either way."""
        if not self.enabled:
            return True
        if self.session_ok(self.cookie_value(headers, secure), address or ""):
            return True
        authz = headers.get("Authorization") or ""
        if authz.startswith("Basic "):
            if address is not None and self.locked_out(address):
                return False
            try:
                user, _, pw = base64.b64decode(authz[6:]).decode().partition(":")
            except (ValueError, UnicodeDecodeError):
                return False
            ok = self.check_password(user, pw)
            if address is not None:
                self.note_attempt(address, ok)
            return ok and not self.default_password
        return False

    @staticmethod
    def client(headers, address: str) -> str:
        """What a sign-in attempt is counted against (locked_out, note_attempt), and the address a session is bound to:
        for a connection from a reverse proxy named in PLEXCACHE_TRUSTED_PROXY, the client the proxy names in
        X-Forwarded-For (its last hop: what the proxy itself appended), else the connection's own address. A client
        reaching the app directly can't name an address of its own choosing (F-1-2026-051), and check_password's
        one-at-a-time delay caps guessing overall either way (F-1-2026-049)."""
        if trusted_proxy(address):
            forwarded = (headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
            if forwarded:
                return forwarded[:64]
        return address

    @staticmethod
    def cookie(value: str, max_age: int, secure: bool = False) -> str:
        """The session cookie (the shared library's: HttpOnly, SameSite=Strict); ``secure`` when the browser reached the
        app over HTTPS (its own, or a reverse proxy's): Secure then, and named __Host-…."""
        return secureheaders.cookie(COOKIE, value, max_age, secure)

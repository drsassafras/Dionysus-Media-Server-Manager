"""Login for the web UI and API: one owner's account, kept by the app itself.

The password is chosen in the browser and kept in the config folder (``account.json``, the owner's to read only) as a
scrypt hash, never as text: ``$scrypt$ln=17,r=8,p=1$<salt>$<hash>``, the settings OWASP's Password Storage Cheat Sheet
gives for scrypt (SCRYPT_LN, SCRYPT_R, SCRYPT_P; howto.toml's ``owasp_passwords`` holds them to that page). The hash
says the settings it was made with, so when the app's move on, a right password is hashed again at its next sign-in
(needs_rehash), and nobody chooses a new one for it.

The app's YAML never holds the password. What it may hold is a temporary one (DIONYSUS_TEMPORARY_PASSWORD): typed on the
sign-in page, it lets whoever can edit the YAML choose the password — on a fresh install, or again when it's forgotten.
Each value works once, and where there's a password already only for TEMPORARY_SECONDS after the start that first saw
it, so a line left in the YAML is no way in. The example in compose.yaml (DEFAULT_PASSWORD) is never accepted. With no
way in kept and no temporary password waiting, the web UI is open to anyone on the network, as it was with the YAML's
lines left out. Each way in — the password, the authenticator, a passkey, the recovery key — signs in on its own
(signs_in), none presuming a password; every change to them is proved with any one of them, and the last one deleted
turns the sign-in off.

Before this the YAML held the login itself (PLEXCACHE_USERNAME and PLEXCACHE_PASSWORD). Where both are still set and no
password has been chosen yet, that password is taken once, hashed, as the account's; from then on the lines are ignored.

A password crosses the network only where it can't be read on the way: over HTTPS, or from this computer to itself
(the server says which: ``private``). Over plain HTTP the temporary password still signs in, for that visit, so the app
can be reached to put its HTTPS right, but only from the local network (from outside it, nothing signs in over plain
HTTP); choosing a password waits for HTTPS.

After signing in, the browser keeps a session cookie (HttpOnly, SameSite=Strict) signed with a key kept in the config
folder, so it survives restarts. Signing out revokes that session on the server too (a copied cookie stops working).
Choosing a new password signs everyone out; hashing the same one again doesn't. Scripts can use HTTP Basic auth (any
username, the password) instead.

Wrong passwords are answered after a delay, one at a time: guessing in parallel doesn't go any faster. An address that
keeps getting it wrong (LOCKOUT_FAILS in a row) is refused for a while (LOCKOUT_SECONDS) — signing in from elsewhere
still works. Behind a reverse proxy (its address in DIONYSUS_TRUSTED_PROXY) the address is the one the proxy names
(``client``), so one bad client doesn't lock everyone behind the proxy out.

An authenticator app may sign in too (System → Access, over HTTPS): a code (TOTP, RFC 6238: HMAC-SHA1, 6 digits, 30
seconds, one step either side) in place of the password (CODE_ALONE; with it False, the code is asked for after the
password instead). Its secret is kept in account.json beside the password, and the
step of the last code taken, so no code works twice; one set up waits (``totp_pending``) for a code of it, which turns
it on.

The recovery key is the account's own, whatever else signs in (the password alone, the authenticator, passkeys): one
key (RECOVERY_LENGTH letters of RECOVERY_ALPHABET, about 158 bits), made on System → Access with any one proof, shown
once and kept only once its first group (RECOVERY_GROUP letters) is typed back — a check that it was saved, nothing more:
RECOVERY_TRIES wrong ones and the key is shown again; only its SHA-256 is kept. Typed in the password's field over HTTPS
it opens a step of its own (at least one way in set anew, and a new key kept), then signs in, once (used up); it proves
it's you in a step as the password does. Turning the authenticator off or setting it up again leaves it, and so does
deleting the password. Over plain HTTP from the local network a code alone signs in for the visit, as the temporary
password does; the recovery key isn't taken there. Six figures are
few to guess, so wrong codes are counted together (and kept over a restart): one count for the local network's
addresses and another for everywhere else (``outside``), so a stranger on the internet can stop only the codes typed
from outside it. CODE_FAILS of them pause that side's codes for CODE_PAUSE_SECONDS; CODE_FAILS more after that stop them for good — until
a sign-in with the password or a passkey over HTTPS, or with the temporary password, which alone clears the count (a
right code doesn't). The per-address lockout counts them as well. Basic auth takes the password, as the sign-in form does (with CODE_ALONE False and the
authenticator on, it isn't taken: it would sign in with the password alone).

Passkeys (WebAuthn, Level 3): the browser's own box asks for a fingerprint or a face (Touch ID, Face ID) and the device
signs the server's challenge with a key that never leaves it. Only over HTTPS, at a name the app's certificate is for or
the YAML gives (passkey_site: never an address, never plain HTTP), which is the passkey's relying party. Added on System
→ Access with any one proof (a passkey's given first, as its own press opens a box: prove); each kept in account.json as its public key (a
PEM, built from the COSE key the device gave: ES256 or RS256), its signature counter, a name, when added and last used.
A passkey signs in in place of the password and the code: the device's own check of the fingerprint or face is the
second factor (the UV flag). The challenges are the server's (PASSKEY_CHALLENGE_SECONDS, each once, for the address and
the origin it was given to); the signature is checked by the ``openssl`` command; every refusal reads the same, so none
says whether a passkey is known. What the browser sends is read by a CBOR decoder of the app's own (cbor_decode): only
what WebAuthn uses, every length bounded.
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from typing import ClassVar

from . import envvar, secureheaders

COOKIE = "pc_session"


def _ip(value: str):
    try:
        ip = ipaddress.ip_address(value.strip().strip("[]"))
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def trusted_proxy(address: str) -> bool:
    """Whether a connection comes from a reverse proxy the YAML names (DIONYSUS_TRUSTED_PROXY: its addresses,
    comma-separated): only its X-Forwarded-For is believed."""
    me = _ip(address or "")
    return me is not None and any(_ip(a) == me for a in (envvar("TRUSTED_PROXY") or "").split(",") if a.strip())
# The example temporary password in compose.yaml. It's public, so it's never accepted: the app can't be
# used until it's changed (otherwise anyone who read the README could sign in).
DEFAULT_PASSWORD = "change-me"  # noqa: S105 — (the public example, refused: never a password that signs in)
SESSION_DAYS = 30
PLAIN_SESSION_HOURS = 12  # a session begun over plain HTTP (the temporary password's visit) ends this soon
FAIL_DELAY = 1.0  # seconds added to each failed attempt, so passwords can't be guessed quickly
LOCKOUT_FAILS, LOCKOUT_SECONDS = 10, 15 * 60  # wrong in a row from one address, then refused this long
# scrypt's cost, as OWASP's Password Storage Cheat Sheet gives it: N=2^17 (128 MiB), r=8, p=1
SCRYPT_LN, SCRYPT_R, SCRYPT_P = 17, 8, 1
SALT_BYTES, HASH_BYTES = 16, 32
MAX_LN, MAX_R, MAX_P = 20, 32, 16  # a stored hash asking for more isn't worked out (a damaged file, never hours of work)
MIN_PASSWORD, MAX_PASSWORD = 8, 1024  # a password's length, in characters and in bytes
TEMPORARY_SECONDS = 3600  # where a password is set already, a temporary one works this long after it's first seen
ACCOUNT_FILE = "account.json"
# The authenticator (RFC 6238's TOTP, as every authenticator app makes it): HMAC-SHA1, 6 digits, a new code each 30
# seconds, the one before and after taken too (a clock a little off); a secret of 160 random bits, in base32
TOTP_DIGITS, TOTP_STEP, TOTP_WINDOW, TOTP_SECRET_BYTES = 6, 30, 1, 20
TOTP_PENDING_SECONDS = 15 * 60  # an authenticator set up waits this long for its first code
RECOVER_SECONDS = 15 * 60  # a sign-in with the recovery key waits this long from each step for the next
RECOVERY_PENDING_SECONDS = 30 * 60  # a new recovery key, shown, waits this long for its first group typed back
RECOVERY_TRIES = 3  # wrong first groups typed back before the key is shown again (each new key's, or each showing's)
TOTP_ISSUER = "Dionysus"
RECOVERY_LENGTH, RECOVERY_GROUP = 32, 4   # the recovery key: 32 letters (31 to choose from: about 158 bits), shown in fours
RECOVERY_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # (no 0/O, 1/I/L: read off paper without a doubt)
CODE_FAILS = 5  # wrong authenticator codes, every address together, before codes pause (then as many more: stopped)
CODE_PAUSE_SECONDS = 3600  # how long codes are paused after the first CODE_FAILS wrong ones
# The authenticator's code signs in in place of the password (any one of the password, a code, a passkey). False: it's a
# second step, asked for after the password, and Basic auth isn't taken while it's on. (The one switch between the two.)
CODE_ALONE = True
# The 1000 most used passwords long enough to be one here (SecLists' list, MIT: MIT-SecLists.txt says which), refused as
# a new password in any letter case; read once, when first needed
COMMON_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "common_passwords.txt")
_common: frozenset[str] | None = None
# Passkeys: a challenge lasts this long and is taken once; so many wait at most (every address together, and for one);
# so many passkeys are kept; a name this long; the signature algorithms taken (COSE: ES256, RS256)
PASSKEY_CHALLENGE_SECONDS, PASSKEY_CHALLENGES, PASSKEY_PER_ADDRESS = 300, 256, 4
PROVED_SECONDS = 300  # a passkey's proof on System → Access holds this long, for that session's next step (Auth.prove)
PASSKEY_MOST, PASSKEY_NAME = 20, 64
ES256, RS256 = -7, -257
PASSKEY_RP_NAME, PASSKEY_USER = "Dionysus", "Dionysus"
# What the browser sends, bounded: CBOR's bytes, how deep it nests, how many items a list or map has, a string's bytes;
# the client data's bytes, a credential id's, a signature's; openssl's time to check one
CBOR_MOST, CBOR_DEPTH, CBOR_ITEMS, CBOR_STRING = 16384, 4, 32, 2048
CLIENT_DATA_MOST, CREDENTIAL_ID_MOST, SIGNATURE_MOST = 4096, 1023, 1024
OPENSSL_SECONDS = 10
# authenticatorData's flags (WebAuthn §6.1): user present, user verified, attested credential data, extensions
FLAG_UP, FLAG_UV, FLAG_AT, FLAG_ED = 0x01, 0x04, 0x40, 0x80
# P-256's prime and b (SEC 2), to tell a point is on the curve; the start of a P-256 key's SubjectPublicKeyInfo
_P256_P = 2**256 - 2**224 + 2**192 + 2**96 - 1
_P256_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_P256_SPKI = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")
_RSA_OID = bytes.fromhex("300d06092a864886f70d0101010500")   # (rsaEncryption, NULL)
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_HOST = re.compile(r"([a-z0-9.-]{1,253})(?::(\d{1,5}))?")


def common_passwords() -> frozenset[str]:
    """The most used passwords (COMMON_FILE), in lowercase."""
    global _common
    if _common is None:
        with open(COMMON_FILE, encoding="utf-8") as fh:
            _common = frozenset(line.strip() for line in fh if line.strip())
    return _common


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4), validate=True)


def _scrypt(password: bytes, salt: bytes, ln: int, r: int, p: int, length: int) -> bytes:
    # (maxmem: OpenSSL's own limit is 32 MiB, under what these settings take: 128 * r * N bytes, and a little)
    return hashlib.scrypt(password, salt=salt, n=1 << ln, r=r, p=p, maxmem=min(128 * r * ((1 << ln) + p + 2) + 1024 * 1024, 2**31 - 1), dklen=length)


def hash_password(password: str | bytes) -> str:
    """The password as it's kept: scrypt's hash of it with a salt of its own, and the settings it was made with."""
    pw = password.encode() if isinstance(password, str) else bytes(password)
    salt = secrets.token_bytes(SALT_BYTES)
    return f"$scrypt$ln={SCRYPT_LN},r={SCRYPT_R},p={SCRYPT_P}${_b64(salt)}${_b64(_scrypt(pw, salt, SCRYPT_LN, SCRYPT_R, SCRYPT_P, HASH_BYTES))}"


def _parse(stored: str | None) -> tuple[int, int, int, bytes, bytes] | None:
    """(ln, r, p, salt, hash) of a kept password, or None where it isn't one this app made."""
    parts = (stored or "").split("$") if isinstance(stored, str) else []
    if len(parts) != 5 or parts[0] or parts[1] != "scrypt":
        return None
    try:
        settings = dict(kv.split("=", 1) for kv in parts[2].split(","))
        ln, r, p = int(settings["ln"]), int(settings["r"]), int(settings["p"])
        salt, digest = _unb64(parts[3]), _unb64(parts[4])
    except (KeyError, ValueError):
        return None
    if len(settings) != 3 or not (1 <= ln <= MAX_LN and 1 <= r <= MAX_R and 1 <= p <= MAX_P) or len(salt) < 8 or len(digest) < 16:
        return None
    return ln, r, p, salt, digest


def verify_password(stored: str | None, password: str | bytes) -> bool:
    """Whether ``password`` is the one kept as ``stored``: hashed with the settings the kept one says, compared in
    constant time."""
    got = _parse(stored)
    if got is None:
        return False
    ln, r, p, salt, digest = got
    pw = password.encode() if isinstance(password, str) else bytes(password)
    try:
        return hmac.compare_digest(_scrypt(pw, salt, ln, r, p, len(digest)), digest)
    except (ValueError, MemoryError, OSError):
        return False


def needs_rehash(stored: str | None) -> bool:
    """Whether a kept password was made with other settings than the app's now (as PHP's password_needs_rehash): the
    right password is then hashed again with today's, at its next sign-in."""
    got = _parse(stored)
    return got is None or got[:3] != (SCRYPT_LN, SCRYPT_R, SCRYPT_P) or len(got[3]) != SALT_BYTES or len(got[4]) != HASH_BYTES


def hotp(key: bytes, counter: int, digits: int = TOTP_DIGITS) -> str:
    """RFC 4226's one-time code for ``counter`` (HMAC-SHA1, dynamic truncation): the code TOTP gives for a time step."""
    digest = hmac.new(key, counter.to_bytes(8, "big"), hashlib.sha1).digest()
    at = digest[-1] & 0x0F
    return str((int.from_bytes(digest[at:at + 4], "big") & 0x7FFFFFFF) % 10 ** digits).zfill(digits)


def totp_key(secret: str | None) -> bytes | None:
    """An authenticator's secret (base32, as an app is given it) as its bytes, or None where it isn't one."""
    if not isinstance(secret, str) or not secret:
        return None
    try:
        key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    except ValueError:
        return None
    return key if len(key) >= 10 else None


def new_totp_secret() -> str:
    """A new authenticator secret: TOTP_SECRET_BYTES random bytes, in base32 (no padding: 160 bits are 32 letters)."""
    return base64.b32encode(secrets.token_bytes(TOTP_SECRET_BYTES)).decode().rstrip("=")


def totp_uri(secret: str) -> str:
    """The setup link an authenticator app takes (otpauth://, Google's Key Uri Format: Apple's Passwords opens it)."""
    return f"otpauth://totp/{TOTP_ISSUER}?secret={secret}&issuer={TOTP_ISSUER}"


def new_recovery_key() -> str:
    """A new recovery key: RECOVERY_LENGTH letters of RECOVERY_ALPHABET, shown in groups of RECOVERY_GROUP."""
    key = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_LENGTH))
    return "-".join(key[i:i + RECOVERY_GROUP] for i in range(0, RECOVERY_LENGTH, RECOVERY_GROUP))


def recovery_digest(code) -> str | None:
    """What's kept of the recovery key (SHA-256 of it, without its dashes and spaces, in capitals), or None where what's
    typed can't be one."""
    if not isinstance(code, str):
        return None
    plain = code.replace("-", "").replace(" ", "").upper()
    if len(plain) != RECOVERY_LENGTH or any(ch not in RECOVERY_ALPHABET for ch in plain):
        return None
    return hashlib.sha256(plain.encode()).hexdigest()


def recovery_head(code) -> str | None:
    """The first group (RECOVERY_GROUP letters) of a recovery key, without dashes and spaces, in capitals — what's typed
    back to show a new key was saved (the whole key pasted is taken too, by its first group) — or None where what's
    typed can't begin one."""
    if not isinstance(code, str):
        return None
    plain = code.replace("-", "").replace(" ", "").upper()[:RECOVERY_GROUP]
    if len(plain) != RECOVERY_GROUP or any(ch not in RECOVERY_ALPHABET for ch in plain):
        return None
    return plain


class _NewKey:
    """A new recovery key shown and waiting for its first group typed back (in memory only: never written down), with
    the wrong ones typed back for this showing."""

    def __init__(self, key: str, seconds: float):
        self.digest, self.head = recovery_digest(key) or "", recovery_head(key) or ""
        self.until, self.tries = time.time() + seconds, 0

    def typed_back(self, typed) -> str:
        """"" (its first group), "wrong", or "again" (RECOVERY_TRIES wrong in a row: shown again, the count anew)."""
        head = recovery_head(typed)
        if head and hmac.compare_digest(head, self.head):
            self.tries = 0
            return ""
        self.tries += 1
        if self.tries >= RECOVERY_TRIES:
            self.tries = 0
            return "again"
        return "wrong"


# ------------------------------------------------------------ passkeys: WebAuthn
class PasskeyError(ValueError):
    """What the browser sent for a passkey isn't what WebAuthn makes (or more than the app takes)."""


def b64url(raw: bytes) -> str:
    """Bytes as WebAuthn's JSON says them: base64url, without padding."""
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def unb64url(text, most: int) -> bytes:
    """base64url (padded or not) as its bytes, at most ``most`` of them; a PasskeyError where it isn't."""
    if not isinstance(text, str) or len(text) > (most * 4) // 3 + 4 or not re.fullmatch(r"[A-Za-z0-9_-]*={0,2}", text):
        raise PasskeyError("not base64url")
    try:
        raw = base64.urlsafe_b64decode(text.rstrip("=") + "=" * (-len(text.rstrip("=")) % 4))
    except ValueError:
        raise PasskeyError("not base64url") from None
    if len(raw) > most:
        raise PasskeyError("too long")
    return raw


def cbor_decode(data: bytes, at: int = 0, depth: int = 0) -> tuple[object, int]:
    """One CBOR item (RFC 8949) of ``data`` from ``at``: (it, where the next begins). Only what WebAuthn uses: whole
    numbers, byte and text strings, lists, maps (keys numbers or text, none twice), false, true and null — never an
    indefinite length, a tag or a float. Each string at most CBOR_STRING bytes, each list or map CBOR_ITEMS, CBOR_DEPTH
    deep; a PasskeyError for anything else, or for what ends too soon."""
    if depth > CBOR_DEPTH:
        raise PasskeyError("CBOR nested too deep")
    if at >= len(data):
        raise PasskeyError("CBOR truncated")
    head = data[at]
    major, info, at = head >> 5, head & 0x1F, at + 1
    if info < 24:
        arg = info
    elif info <= 27:
        size = 1 << (info - 24)
        if at + size > len(data):
            raise PasskeyError("CBOR truncated")
        arg, at = int.from_bytes(data[at:at + size], "big"), at + size
    else:
        raise PasskeyError("CBOR indefinite length or reserved")
    if major == 0:
        return arg, at
    if major == 1:
        return -1 - arg, at
    if major in (2, 3):
        if arg > CBOR_STRING:
            raise PasskeyError("CBOR string too long")
        if at + arg > len(data):
            raise PasskeyError("CBOR truncated")
        raw, at = bytes(data[at:at + arg]), at + arg
        if major == 2:
            return raw, at
        try:
            return raw.decode("utf-8"), at
        except UnicodeDecodeError:
            raise PasskeyError("CBOR text isn't UTF-8") from None
    if major in (4, 5):
        if arg > CBOR_ITEMS:
            raise PasskeyError("CBOR has too many items")
        if major == 4:
            items = []
            for _ in range(arg):
                item, at = cbor_decode(data, at, depth + 1)
                items.append(item)
            return items, at
        found: dict = {}
        for _ in range(arg):
            key, at = cbor_decode(data, at, depth + 1)
            if isinstance(key, bool) or not isinstance(key, (int, str)) or key in found:
                raise PasskeyError("CBOR map key isn't a number or text, or comes twice")
            found[key], at = cbor_decode(data, at, depth + 1)
        return found, at
    if major == 7 and info in (20, 21, 22):
        return (False, True, None)[info - 20], at
    raise PasskeyError("CBOR tag, float or simple value")


def cbor_whole(data: object) -> object:
    """``data`` as one CBOR item and nothing after it (at most CBOR_MOST bytes)."""
    if not isinstance(data, (bytes, bytearray)) or len(data) > CBOR_MOST:
        raise PasskeyError("CBOR too long")
    item, end = cbor_decode(bytes(data))
    if end != len(data):
        raise PasskeyError("CBOR has bytes after it")
    return item


def auth_data(raw: object, attested: bool) -> dict:
    """An authenticatorData (WebAuthn §6.1) read: {"rp": its RP ID's SHA-256, "flags", "count", and with ``attested``
    (a passkey made) "id" and "key" (its COSE key)}. Strict: attested credential data only where it's asked for and
    always there, extensions read past, nothing after them."""
    if not isinstance(raw, (bytes, bytearray)) or not 37 <= len(raw) <= CBOR_MOST:
        raise PasskeyError("authenticator data has the wrong length")
    raw = bytes(raw)
    got: dict = {"rp": raw[:32], "flags": raw[32], "count": int.from_bytes(raw[33:37], "big")}
    at = 37
    if bool(got["flags"] & FLAG_AT) != attested:
        raise PasskeyError("attested credential data where it isn't asked for, or missing")
    if attested:
        if at + 18 > len(raw):
            raise PasskeyError("authenticator data truncated")
        n = int.from_bytes(raw[at + 16:at + 18], "big")
        if not 16 <= n <= CREDENTIAL_ID_MOST or at + 18 + n > len(raw):
            raise PasskeyError("credential id has the wrong length")
        got["id"], at = raw[at + 18:at + 18 + n], at + 18 + n
        got["key"], at = cbor_decode(raw, at)
    if got["flags"] & FLAG_ED:
        ext, at = cbor_decode(raw, at)
        if not isinstance(ext, dict):
            raise PasskeyError("extensions aren't a map")
    if at != len(raw):
        raise PasskeyError("authenticator data has bytes after it")
    return got


def _der(tag: int, body: bytes) -> bytes:
    n = len(body)
    size = bytes([n]) if n < 0x80 else bytes([0x80 | ((n.bit_length() + 7) // 8)]) + n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tag]) + size + body


def _der_int(raw: bytes) -> bytes:
    raw = raw.lstrip(b"\0") or b"\0"
    return _der(0x02, (b"\0" if raw[0] & 0x80 else b"") + raw)


def cose_key(key) -> tuple[int, str]:
    """A passkey's COSE public key (RFC 9053) as (its algorithm, the key as PEM, for openssl): ES256 (EC2 on P-256, the
    point checked on the curve) or RS256 (RSA, 2048 to 4096 bits, an odd exponent of 3 or more). A PasskeyError for
    any other."""
    if not isinstance(key, dict):
        raise PasskeyError("the public key isn't a COSE key")
    alg, kty = key.get(3), key.get(1)
    if alg == ES256 and kty == 2:
        crv, x, y = key.get(-1), key.get(-2), key.get(-3)
        if crv != 1 or not (isinstance(x, bytes) and isinstance(y, bytes) and len(x) == len(y) == 32):
            raise PasskeyError("not a P-256 key")
        xi, yi = int.from_bytes(x, "big"), int.from_bytes(y, "big")
        if xi >= _P256_P or yi >= _P256_P or (yi * yi - (xi ** 3 - 3 * xi + _P256_B)) % _P256_P:
            raise PasskeyError("not a point on P-256")
        der = _P256_SPKI + b"\x04" + x + y
    elif alg == RS256 and kty == 3:
        n, e = key.get(-1), key.get(-2)
        if not (isinstance(n, bytes) and isinstance(e, bytes)) or not 256 <= len(n) <= 512 or not n[0] or not 1 <= len(e) <= 8:
            raise PasskeyError("not an RSA key of 2048 to 4096 bits")
        ei = int.from_bytes(e, "big")
        if ei < 3 or not ei & 1:
            raise PasskeyError("not an RSA exponent")
        der = _der(0x30, _RSA_OID + _der(0x03, b"\0" + _der(0x30, _der_int(n) + _der_int(e))))
    else:
        raise PasskeyError("an algorithm the app doesn't take (ES256 and RS256 only)")
    text = base64.b64encode(der).decode()
    return alg, "-----BEGIN PUBLIC KEY-----\n" + "\n".join(text[i:i + 64] for i in range(0, len(text), 64)) + "\n-----END PUBLIC KEY-----\n"


def verify_signature(pem: str, alg: int, data: bytes, signature: object, openssl: str = "openssl") -> bool:
    """Whether ``signature`` is the key's over ``data`` (SHA-256; ES256's DER, or RS256's PKCS #1 v1.5), as the
    ``openssl`` command tells: the key and the signature in a folder of this run's own (the owner's alone, taken away
    after), the data on its standard input, never a shell; OPENSSL_SECONDS at most. False for anything else."""
    if alg not in (ES256, RS256) or not isinstance(signature, (bytes, bytearray)) or not 8 <= len(signature) <= SIGNATURE_MOST:
        return False
    folder = tempfile.mkdtemp(prefix="dionysus-passkey-")
    try:
        key, sig = os.path.join(folder, "key.pem"), os.path.join(folder, "signature")
        with open(key, "w", encoding="ascii") as fh:
            fh.write(pem)
        with open(sig, "wb") as fh:
            fh.write(bytes(signature))
        args = [openssl, "dgst", "-sha256", "-verify", key, "-signature", sig]
        if alg == RS256:
            args[3:3] = ["-sigopt", "rsa_padding_mode:pkcs1"]
        got = subprocess.run(args, input=bytes(data), capture_output=True, timeout=OPENSSL_SECONDS, check=False)   # (a fixed command, no shell: S603 is off in ruff.toml)
        return got.returncode == 0 and got.stdout.strip() == b"Verified OK"
    except (OSError, subprocess.SubprocessError, UnicodeEncodeError):
        return False
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def client_data(raw: object, kind: str) -> dict:
    """The browser's clientDataJSON (WebAuthn §5.8.1): JSON of ``kind`` (webauthn.create or webauthn.get), with a
    challenge and an origin, never from a frame of another site (crossOrigin, topOrigin)."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > CLIENT_DATA_MOST:
        raise PasskeyError("client data too long")
    try:
        said = json.loads(bytes(raw).decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise PasskeyError("client data isn't JSON") from None
    if not isinstance(said, dict) or said.get("type") != kind or not isinstance(said.get("challenge"), str) or not isinstance(said.get("origin"), str):
        raise PasskeyError("client data isn't the browser's for this")
    if said.get("crossOrigin") not in (None, False) or "topOrigin" in said:
        raise PasskeyError("asked from a frame of another site")
    return said


def passkey_site(host, names) -> tuple[str, str] | None:
    """Where a passkey may be made and used, for a request over HTTPS with this Host: (the RP ID, the origin the browser
    is at) — a name (never an address, never localhost) among ``names`` (what the certificate is for, and the YAML's
    names) — else None."""
    m = _HOST.fullmatch((host or "").strip().lower()) if isinstance(host, str) else None
    if not m:
        return None
    name, port = m.group(1).rstrip("."), int(m.group(2) or 443)
    labels = name.split(".")
    if not 1 <= port <= 65535 or not all(_DNS_LABEL.fullmatch(lab) for lab in labels) or labels[-1].isdigit() \
            or name == "localhost" or name.endswith(".localhost"):
        return None
    if name not in {str(n).strip().lower().rstrip(".") for n in names or () if isinstance(n, str)}:
        return None
    return name, "https://" + name + ("" if port == 443 else f":{port}")


# (a key nobody has the private half of — P-256's generator point — for passkey_sign_in to check an unknown passkey's
# signature against: it never verifies)
_NOBODY = cose_key({1: 2, 3: ES256, -1: 1, -2: bytes.fromhex("6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296"),
                    -3: bytes.fromhex("4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5")})[1]


class Auth:
    """The web UI's login: one password, kept hashed, and signed session cookies."""
    def __init__(self, config_dir: str | None = None, legacy_password: str = "", temporary: str = "", legacy_lines: bool = False):
        """The login kept in ``config_dir`` (in memory only where there's none). ``legacy_password``: the password the
        YAML's old lines give, taken once where no password is chosen yet. ``temporary``: the YAML's temporary password.
        ``legacy_lines``: whether the YAML still has an old line, to say so."""
        self._temporary = temporary or ""
        self.legacy_lines = bool(legacy_lines or legacy_password)
        self._config_dir = config_dir
        self._path = os.path.join(config_dir, ACCOUNT_FILE) if config_dir else None
        self._lock = threading.Lock()  # one failed attempt at a time
        self._hashing = threading.Lock()  # one password hashed at a time: each takes 128 MiB while it's worked out
        self._state = threading.RLock()  # the account, read and changed whole
        self._quick: tuple[bytes, bytes] | None = None  # the right password, as this run alone can tell it again
        self._key_bytes = b""
        self.damaged = False  # account.json is there and can't be read: no way in but a temporary password
        self._account = self._load()
        self._revoked_path = os.path.join(config_dir, "signed-out.json") if config_dir else None
        self._revoked: dict[str, int] = self._load_revoked()
        self._fails: dict[str, tuple[int, float]] = {}  # address -> (wrong in a row, when last)
        self._challenges: dict[str, tuple[str, str, str, float]] = {}  # passkeys': challenge -> (kind, address, origin, until)
        self._challenge_lock = threading.Lock()
        self._recovering: dict[str, dict] = {}  # the recovery key's digest -> its sign-in under way (_recovery)
        self._new_key: _NewKey | None = None  # a new recovery key made on System → Access, waiting to be typed back
        self._proved: dict[str, float] = {}  # a session's SHA-256 -> until when it's proved it's them (prove)
        self._start(legacy_password or "")

    @classmethod
    def from_env(cls, config_dir: str | None = None) -> Auth:
        """The login as the environment has it: the temporary password (DIONYSUS_TEMPORARY_PASSWORD), and the lines
        from before the app kept its own (PLEXCACHE_USERNAME and PLEXCACHE_PASSWORD: a login where both were set)."""
        user, pw = os.environ.get("PLEXCACHE_USERNAME", ""), os.environ.get("PLEXCACHE_PASSWORD", "")
        return cls(config_dir, legacy_password=pw if user and pw else "", temporary=os.environ.get("DIONYSUS_TEMPORARY_PASSWORD", ""),
                   legacy_lines=bool(user or pw))

    # ------------------------------------------------------------ the account
    def _load(self) -> dict:
        try:
            with open(self._path or "", encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            self.damaged = bool(self._path)
            return {}
        if not isinstance(data, dict) or (data.get("password") is not None and _parse(data.get("password")) is None):
            self.damaged = True
            return {}
        if isinstance(data.get("totp"), dict):
            data["totp"].pop("recovery", None)   # (the ten recovery codes of before: no key now, until one is made; gone at the next save)
            old = data["totp"].pop("key", None)   # (a key made with the authenticator, before it was the account's own: kept as it)
            if isinstance(old, dict) and isinstance(old.get("digest"), str) and not isinstance(data.get("recovery"), dict):
                data["recovery"] = {"digest": old["digest"], "confirmed": bool(old.get("confirmed"))}
        return data

    def _save(self) -> bool:
        """The account written to its file (the owner's to read only); False where it couldn't be."""
        if not self._path:
            return True
        try:
            fd = os.open(self._path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._account, fh)
            os.replace(self._path + ".tmp", self._path)
        except OSError:
            return False
        self.damaged = False
        return True

    def _start(self, legacy_password: str) -> None:
        """As the app starts: the old lines' password taken once, and a temporary password not seen before noted."""
        changed = False
        if not self._account.get("epoch"):
            self._account["epoch"] = secrets.token_hex(16)
        if legacy_password and not self.damaged and not self._account.get("password") and not self._account.get("legacy_done") \
                and legacy_password != DEFAULT_PASSWORD and len(legacy_password.encode()) <= MAX_PASSWORD:
            self._account.update(password=hash_password(legacy_password), legacy_done=True)
            self.migrated = changed = True
        else:
            self.migrated = False
        # (the example password in the old lines, with nothing chosen yet: as before, a login nothing signs in to)
        self._legacy_default = legacy_password == DEFAULT_PASSWORD and not self._account.get("password") and not self._account.get("legacy_done")
        seen = self._account.get("temporary") if isinstance(self._account.get("temporary"), dict) else None
        if self._temporary and self._temporary != DEFAULT_PASSWORD and len(self._temporary.encode()) <= MAX_PASSWORD \
                and not (seen and verify_password(seen.get("seen"), self._temporary)):
            self._account["temporary"] = {"seen": hash_password(self._temporary), "at": int(time.time()), "used": False}
            changed = True
        if changed:
            self._save()

    @property
    def has_password(self) -> bool:
        """Whether a password has been chosen."""
        return bool(self._account.get("password"))

    def temporary_state(self) -> str:
        """The YAML's temporary password: "" none, "example" compose.yaml's own (never taken), "waiting" to be used,
        "used", or "expired" (a password is set, and it wasn't used within TEMPORARY_SECONDS of the start that saw it)."""
        if not self._temporary:
            return ""
        if self._temporary == DEFAULT_PASSWORD:
            return "example"
        seen = self._account.get("temporary")
        if not isinstance(seen, dict) or len(self._temporary.encode()) > MAX_PASSWORD:
            return "expired"
        if seen.get("used"):
            return "used"
        now = time.time()
        if self.signs_in and now - float(seen.get("at") or 0) >= TEMPORARY_SECONDS:
            return "expired"
        # (used over plain HTTP, where anyone on the network could have read it: an hour from then, whatever's set)
        if seen.get("plain_at") and now - float(seen["plain_at"]) >= TEMPORARY_SECONDS:
            return "expired"
        return "waiting"

    @property
    def default_password(self) -> bool:
        """The example password is all there is (compose.yaml's temporary one, or the old lines'): nothing signs in
        until the YAML has one of the owner's own."""
        return not self.signs_in and (self._legacy_default or self.temporary_state() == "example")

    @property
    def signs_in(self) -> bool:
        """Whether any way in is kept: the password, the authenticator, a passkey or the recovery key — each signs in on
        its own, none needs another (and none presumes a password)."""
        return self.has_password or self.totp_on or bool(self.passkeys) or self._recovery_kept()

    def _recovery_kept(self) -> bool:
        key = self._account.get("recovery")
        return isinstance(key, dict) and isinstance(key.get("digest"), str)

    @property
    def enabled(self) -> bool:
        """Whether the web UI asks for a sign-in: a way in is kept (signs_in), a temporary password waits to choose one
        with, or what's kept can't be read (then nothing is open until a temporary password puts it right)."""
        return self.signs_in or self.damaged or self._legacy_default or self.temporary_state() in ("waiting", "example")

    def state(self) -> dict:
        """For the page: whether a sign-in is asked for, whether a password is chosen, how the YAML's temporary password
        stands, whether the old lines are still there to take out, the recovery key (``recovery``: recovery_state), the
        authenticator: on, and
        whether codes sign in (``codes``: "ok", "paused" for an hour, or "stopped": codes_state), whether any way in is
        kept (``signs``: signs_in, each on its own), what's kept of each (``stored``: stored), and the passkeys (each its id, name, when added and last used)."""
        return {"enabled": self.enabled, "signs": self.signs_in, "password": self.has_password, "temporary": self.temporary_state(), "legacy": self.legacy_lines,
                "totp": self.totp_on, "recovery": self.recovery_state, "codes": self.codes_state, "stored": self.stored(),
                "passkeys": [{"id": k["id"], "name": k["name"], "added": k["added"], "used": k["used"]} for k in self.passkeys]}

    def password_problem(self, password) -> str:
        """Why ``password`` can't be the account's: "" where it can, else "text", "short", "long", "example",
        "temporary" (the YAML's temporary one, which anyone who reads the YAML knows) or "common" (one of the most used:
        common_passwords). Only a new password is held to it: signing in never is."""
        if not isinstance(password, str):
            return "text"
        if len(password) < MIN_PASSWORD:
            return "short"
        if len(password.encode()) > MAX_PASSWORD:
            return "long"
        if password == DEFAULT_PASSWORD:
            return "example"
        if self._temporary and hmac.compare_digest(password.encode(), self._temporary.encode()):
            return "temporary"
        if password.lower() in common_passwords():
            return "common"
        return ""

    def set_password(self, password: str, spend_temporary: bool = False) -> str:
        """Choose the account's password: "" once it's kept, else why not (password_problem's word, or "unsaved" where
        the config folder couldn't be written). Every session ends; ``spend_temporary``: the temporary password it
        was chosen with is used up."""
        problem = self.password_problem(password)
        if problem:
            return problem
        with self._hashing:
            hashed = hash_password(password)
        with self._state:
            before = json.loads(json.dumps(self._account))
            self._account.update(password=hashed, epoch=secrets.token_hex(16), legacy_done=True)
            if spend_temporary and isinstance(self._account.get("temporary"), dict):
                self._account["temporary"]["used"] = True
            if not self._save():
                self._account = before
                return "unsaved"
            self._quick, self._legacy_default = None, False
        return ""

    def remove_password(self) -> bool:
        """The password deleted and every session ended (False: the file couldn't be written). Only the password: the
        authenticator, the passkeys and the recovery key stay, and each still signs in on its own; with none of them
        kept, the sign-in is off."""
        with self._state:
            before = json.loads(json.dumps(self._account))
            self._account.update(password=None, epoch=secrets.token_hex(16), legacy_done=True)
            if not self._save():
                self._account = before
                return False
            self._quick = None
        return True

    # (each of the Access card's ways in, by its name for forget and stored, and what of account.json is its own)
    FORGET: ClassVar[dict[str, tuple[str, ...]]] = {"totp": ("totp", "totp_pending"), "recovery": ("recovery",), "passkeys": ("passkeys",)}

    def forget(self, what: str) -> bool:
        """One way in deleted, and nothing else (System → Access, its Disable and Delete): "totp" the authenticator,
        "recovery" the recovery key, "passkeys" every passkey — kept with a password or without one, where it does
        nothing (False: unknown, or the file couldn't be written)."""
        keys = self.FORGET.get(what)
        if keys is None:
            return False
        with self._state:
            if not any(k in self._account for k in keys) and not (what == "recovery" and self._new_key is not None):
                return True
            before = json.loads(json.dumps(self._account))
            for k in keys:
                self._account.pop(k, None)
            if not self._save():
                self._account = before
                return False
            if what == "recovery":
                self._new_key = None   # (one shown and not typed back yet goes too)
        return True

    def prove(self, token: str | None) -> None:
        """A session that proved it's them with a passkey on System → Access, ahead of a step whose own press opens the
        browser's box (adding a passkey): proved for PROVED_SECONDS, that session only, used once (proved)."""
        if not token:
            return
        now = time.time()
        with self._state:
            self._proved = {k: v for k, v in self._proved.items() if v > now}
            self._proved[hashlib.sha256(token.encode()).hexdigest()] = now + PROVED_SECONDS

    def proved(self, token: str | None) -> bool:
        """Whether this session proved it's them (prove) and it still holds: taken, so it proves one step only."""
        if not token:
            return False
        with self._state:
            until = self._proved.pop(hashlib.sha256(token.encode()).hexdigest(), 0.0)
        return until > time.time()

    def stored(self) -> dict:
        """What's kept of each way in besides the password, whether or not a password lets it sign in: the authenticator
        (turned on: one set up and not finished has its Cancel), the recovery key, and how many passkeys — for each Disable and Delete, which is offered
        wherever something is kept."""
        keys = self._account.get("passkeys")
        return {"totp": isinstance(self._account.get("totp"), dict),
                "recovery": isinstance(self._account.get("recovery"), dict),
                "passkeys": len(keys) if isinstance(keys, list) else 0}

    # ------------------------------------------------------------ the authenticator
    @property
    def totp_on(self) -> bool:
        """Whether a code from an authenticator app signs in (or, CODE_ALONE False, is asked for after the password)."""
        kept = self._account.get("totp")
        return isinstance(kept, dict) and totp_key(kept.get("secret")) is not None

    @property
    def recovery_state(self) -> str:
        """The recovery key: "ok" (made, and typed back), "unconfirmed" (one made with the authenticator before it was the
        account's own, never typed back: it works, and may not have been kept), "none" (used, or never made)."""
        key = self._account.get("recovery")
        return "none" if not isinstance(key, dict) or not isinstance(key.get("digest"), str) else "ok" if key.get("confirmed") else "unconfirmed"

    @property
    def codes_ok(self) -> bool:
        """Whether a code signs in now: the authenticator is on, and codes are neither paused nor stopped."""
        return self.codes_state == "ok"

    @property
    def codes_state(self) -> str:
        """How codes typed on the local network stand (codes_where)."""
        return self.codes_where(False)

    # (where each side's count is kept in account.json's totp: the local network's, and outside it)
    _CODE_COUNTS: ClassVar[dict[bool, tuple[str, str]]] = {False: ("plain_fails", "paused_until"), True: ("outside_fails", "outside_paused_until")}

    def codes_where(self, outside: bool) -> str:
        """How codes typed on the local network (``outside`` False) or from outside it stand, by the wrong ones typed on
        that side since the last sign-in with the password or a passkey over HTTPS, or the temporary password: "ok";
        "paused", CODE_FAILS of them, for CODE_PAUSE_SECONDS from the last; "stopped", CODE_FAILS more after that, until
        such a sign-in ("" with the authenticator off)."""
        if not self.totp_on:
            return ""
        kept, (count, until) = self._account["totp"], self._CODE_COUNTS[bool(outside)]
        fails = int(kept.get(count) or 0)
        if fails >= 2 * CODE_FAILS:
            return "stopped"
        return "paused" if time.time() < float(kept.get(until) or 0) else "ok"

    def totp_begin(self) -> str:
        """A new authenticator secret, waiting (TOTP_PENDING_SECONDS) for a code of it (totp_finish) to turn it on; ""
        where it couldn't be kept. One set up before and not finished is forgotten."""
        secret = new_totp_secret()
        with self._state:
            before = json.loads(json.dumps(self._account))
            self._account["totp_pending"] = {"secret": secret, "at": int(time.time())}
            if not self._save():
                self._account = before
                return ""
        return secret

    def totp_cancel(self) -> bool:
        """The authenticator set up and not finished forgotten (False: the file couldn't be written)."""
        with self._state:
            if "totp_pending" not in self._account:
                return True
            before = json.loads(json.dumps(self._account))
            self._account.pop("totp_pending", None)
            if not self._save():
                self._account = before
                return False
        return True

    def _pending(self) -> dict | None:
        """The authenticator set up and waiting (totp_begin), or None where there's none or it ran out."""
        pending = self._account.get("totp_pending")
        if not isinstance(pending, dict) or time.time() - float(pending.get("at") or 0) >= TOTP_PENDING_SECONDS:
            return None
        return pending

    @staticmethod
    def _step_of(secret: str | None, code, after: int = -1) -> int | None:
        """The time step whose code ``code`` is (now, or TOTP_WINDOW either side), later than ``after``; None where it's
        none of them. Every step's code is compared, in constant time."""
        key = totp_key(secret)
        typed = code.replace(" ", "") if isinstance(code, str) else ""
        if key is None or len(typed) != TOTP_DIGITS or not typed.isdigit():
            return None
        now, found = int(time.time()) // TOTP_STEP, None
        for step in range(now - TOTP_WINDOW, now + TOTP_WINDOW + 1):
            if hmac.compare_digest(hotp(key, step).encode(), typed.encode()) and step > after and found is None:
                found = step
        return found

    def totp_finish(self, code) -> str:
        """The authenticator set up (totp_begin) turned on by a code of it: "" (on), or why not — "none" (nothing set up,
        or set up too long ago), "wrong" (not its code), "unsaved". Every other session ends: they signed in without it.
        The recovery key, the account's own, is left as it is."""
        with self._state:
            pending = self._pending()
            if pending is None:
                return "none"
            step = self._step_of(pending.get("secret"), code)
            if step is not None:
                before = json.loads(json.dumps(self._account))
                self._account["totp"] = {"secret": pending["secret"], "last_step": step, "plain_fails": 0}
                self._account.pop("totp_pending", None)
                self._account["epoch"] = secrets.token_hex(16)
                if not self._save():
                    self._account = before
                    return "unsaved"
                return ""
        self._wrong()   # (outside the account's lock: nothing else waits on a wrong code)
        return "wrong"

    def check_code(self, code, wait: bool = True) -> str:
        """Whether ``code`` is the authenticator's: "totp" (its code now, not taken before: the step is kept, so it
        isn't taken again), or "" (not, answered after the delay unless ``wait=False``)."""
        got = ""
        with self._state:
            kept = self._account.get("totp")
            if self.totp_on and isinstance(kept, dict):
                step = self._step_of(kept.get("secret"), code, int(kept.get("last_step") or -1))
                if step is not None:
                    kept["last_step"], got = step, "totp"
                if got:
                    self._save()   # (and if it can't be written, this run still won't take it again)
        if not got and wait:
            self._wrong()
        return got

    def recovery_new(self) -> str | None:
        """A new recovery key (System → Access, proved), shown and waiting (RECOVERY_PENDING_SECONDS) for its first group
        typed back (recovery_confirm), which puts it in the old one's place — till then the old one, if any, still works.
        Asked again, another (the one before forgotten)."""
        key = new_recovery_key()
        with self._state:
            self._new_key = _NewKey(key, RECOVERY_PENDING_SECONDS)
        return key

    def _recovery(self, typed) -> dict | None:
        """The sign-in with the recovery key under way for ``typed`` (made where there's none; RECOVER_SECONDS from its
        last step), or None where ``typed`` isn't the key. In memory only: nothing of it is kept until recover_finish."""
        if not self._key_is(typed):
            return None
        now, digest = time.time(), recovery_digest(typed) or ""
        self._recovering = {d: v for d, v in self._recovering.items() if v["until"] > now}
        got = self._recovering.setdefault(digest, {"key": None, "secret": "", "step": None, "passkey": None})
        got["until"] = now + RECOVER_SECONDS
        return got

    def recover_begin(self, typed) -> str | None:
        """A sign-in with the recovery key (over HTTPS), before anything is spent: a new key to follow it, shown and
        waiting to be typed back (recover_finish), or None where ``typed`` isn't the key. Asked again, another."""
        with self._state:
            got = self._recovery(typed)
            if got is None:
                return None
            key = new_recovery_key()
            got["key"] = _NewKey(key, RECOVER_SECONDS)
            return key

    def recover_totp(self, typed) -> str | None:
        """The authenticator set up again in a sign-in with the recovery key: a new secret, waiting for a code of it at
        recover_finish (the old one signs in till then), or None where ``typed`` isn't the key."""
        with self._state:
            got = self._recovery(typed)
            if got is None:
                return None
            got["secret"], got["step"] = new_totp_secret(), None
            return got["secret"]

    def recover_code(self, typed, code) -> str:
        """A code of the authenticator set up again in a sign-in with the recovery key (recover_totp), taken ahead of
        recover_finish (so it isn't asked again while the new recovery key is typed back): "" (its code), "none"
        (``typed`` isn't the key, or nothing's set up), "code" (not its code)."""
        with self._state:
            got = self._recovery(typed)
            if got is None or not got["secret"]:
                return "none"
            step = self._step_of(got["secret"], code)
            if step is None:
                return "code"
            got["step"] = step
            return ""

    def recover_passkey(self, typed, entry: dict) -> bool:
        """A passkey made in a sign-in with the recovery key (passkey_made), kept at recover_finish."""
        with self._state:
            got = self._recovery(typed)
            if got is None:
                return False
            got["passkey"] = entry
            return True

    def recover_finish(self, typed, typed_new, password: str = "", code: str = "", others_out: bool = False, coded: bool = False) -> str:
        """The sign-in with the recovery key done, in one save (a step left half done changes nothing): at least one way
        in set anew — a new ``password``, the authenticator set up again (recover_totp) and turned on by ``code`` (or the
        one taken ahead, recover_code, with ``coded``), or a
        passkey made (recover_passkey; ``others_out``: the others removed) — and the new recovery key (recover_begin)
        kept, its first group typed back, the old one spent. "" where done; else "none" (``typed`` isn't the key, or
        nothing's under way), "wrong" (not the new key's first group), "again" (RECOVERY_TRIES of them: the key to be
        shown again), "nothing" (no way set anew), "code" (not the new authenticator's code), "exists" or
        "full" (the passkey), a password's problem (password_problem), "unsaved"."""
        problem = self.password_problem(password) if password else ""
        if problem:
            return problem
        hashed = ""
        if password:
            with self._hashing:
                hashed = hash_password(password)
        with self._state:
            got = self._recovering.get(recovery_digest(typed) or "") if self._key_is(typed) else None
            if not got or got["until"] <= time.time() or not got["key"]:
                return "none"
            back = got["key"].typed_back(typed_new)
            if back:
                return back
            new = got["key"].digest
            step = self._step_of(got["secret"], code) if got["secret"] and code else got.get("step") if got["secret"] and coded else None
            if got["secret"] and code and step is None:
                return "code"
            if not hashed and step is None and not got["passkey"]:
                return "nothing"
            before = json.loads(json.dumps(self._account))
            if hashed:
                self._account.update(password=hashed, epoch=secrets.token_hex(16), legacy_done=True)
            if step is not None:
                self._account["totp"] = {"secret": got["secret"], "last_step": step}
            if got["passkey"]:
                keys = [] if others_out else self.passkeys
                if any(hmac.compare_digest(k["id"], got["passkey"]["id"]) for k in keys):
                    self._account = before
                    return "exists"
                if len(keys) >= PASSKEY_MOST:
                    self._account = before
                    return "full"
                self._account["passkeys"] = [*keys, got["passkey"]]
            self._account["recovery"] = {"digest": new, "confirmed": True}
            totp = self._account.get("totp")
            if isinstance(totp, dict):
                for count, until in self._CODE_COUNTS.values():
                    totp[count] = 0
                    totp.pop(until, None)
            if not self._save():
                self._account = before
                return "unsaved"
            if hashed:
                self._quick, self._legacy_default = None, False
            self._recovering.pop(recovery_digest(typed) or "", None)
        return ""

    def recovery_ok(self, typed) -> bool:
        """Whether ``typed`` is the recovery key (nothing spent: recover_finish spends it), after the delay where not."""
        with self._state:
            ok = self._key_is(typed)
        if not ok:
            self._wrong()
        return ok

    def _key_is(self, typed) -> bool:
        """Whether ``typed`` is the recovery key kept (confirmed or not: it was shown), compared in constant time."""
        digest = recovery_digest(typed)
        key = self._account.get("recovery")
        return bool(digest) and isinstance(key, dict) and isinstance(key.get("digest"), str) and hmac.compare_digest(digest, key["digest"])

    def recovery_confirm(self, typed) -> str:
        """The new recovery key's first group typed back (recovery_new), showing it was saved: "" (it's the account's key
        now, the old one spent), "wrong", "again" (RECOVERY_TRIES wrong: to be shown again), "none" (no key waiting, or it
        ran out), "unsaved"."""
        with self._state:
            new = self._new_key
            if new is None or new.until <= time.time():
                self._new_key = None
                return "none"
            back = new.typed_back(typed)
            if back:
                return back
            before = json.loads(json.dumps(self._account))
            self._account["recovery"] = {"digest": new.digest, "confirmed": True}
            if not self._save():
                self._account = before
                return "unsaved"
            self._new_key = None
        return ""

    def use_recovery(self, typed, wait: bool = True) -> bool:
        """Whether ``typed`` is the recovery key: used up if so (one sign-in, or one step proved; a new one is made after),
        and codes sign in again (a sign-in another way). Answered after the delay where it isn't, unless ``wait=False``."""
        ok = False
        with self._state:
            if self._key_is(typed):
                self._account.pop("recovery", None)
                totp = self._account.get("totp")
                if isinstance(totp, dict):
                    for count, until in self._CODE_COUNTS.values():
                        totp[count] = 0
                        totp.pop(until, None)
                self._save()   # (and if it can't be written, this run still won't take it again)
                ok = True
        if not ok and wait:
            self._wrong()
        return ok

    def totp_off(self) -> bool:
        """The authenticator turned off: the password alone signs in again (False: the file couldn't be written)."""
        with self._state:
            before = json.loads(json.dumps(self._account))
            self._account.pop("totp", None)
            self._account.pop("totp_pending", None)
            if not self._save():
                self._account = before
                return False
        return True

    def lost_device(self) -> bool:
        """A lost phone or device (the box on choosing a password with the temporary one): the authenticator turned off
        and every passkey removed — the recovery key, on paper, kept (False: the file couldn't be written)."""
        with self._state:
            before = json.loads(json.dumps(self._account))
            for kept in ("totp", "totp_pending", "passkeys"):
                self._account.pop(kept, None)
            if not self._save():
                self._account = before
                return False
        return True

    # ------------------------------------------------------------ passkeys
    @property
    def passkeys(self) -> list[dict]:
        """The passkeys kept (only those whole): each {id, key, alg, count, name, added, used, rp}."""
        kept = self._account.get("passkeys")
        return [k for k in kept if isinstance(k, dict) and isinstance(k.get("id"), str) and isinstance(k.get("key"), str)
                and k.get("alg") in (ES256, RS256) and isinstance(k.get("count"), int) and isinstance(k.get("name"), str)
                and isinstance(k.get("rp"), str) and isinstance(k.get("added"), int) and isinstance(k.get("used"), int)] \
            if isinstance(kept, list) else []

    def passkey_user(self) -> str:
        """The account's user handle for passkeys (16 random bytes, base64url), made when first needed and kept."""
        with self._state:
            handle = self._account.get("passkey_user")
            if not isinstance(handle, str) or not re.fullmatch(r"[A-Za-z0-9_-]{22}", handle):
                handle = self._account["passkey_user"] = b64url(secrets.token_bytes(16))
                self._save()
        return handle

    def passkey_challenge(self, kind: str, address: str, origin: str) -> str:
        """A new challenge for a passkey to be made (``kind`` "create") or to sign in ("get"), for ``address`` at
        ``origin``: 32 random bytes, base64url. Kept in memory PASSKEY_CHALLENGE_SECONDS, each taken once; an address
        has PASSKEY_PER_ADDRESS of a kind waiting at most, every address PASSKEY_CHALLENGES (the oldest go)."""
        word, now = b64url(secrets.token_bytes(32)), time.monotonic()
        with self._challenge_lock:
            waiting = {c: v for c, v in self._challenges.items() if v[3] > now}
            mine = [c for c, v in waiting.items() if v[0] == kind and v[1] == address]
            for c in mine[:max(0, len(mine) - PASSKEY_PER_ADDRESS + 1)]:
                del waiting[c]
            while len(waiting) >= PASSKEY_CHALLENGES:
                del waiting[next(iter(waiting))]
            waiting[word] = (kind, address, origin, now + PASSKEY_CHALLENGE_SECONDS)
            self._challenges = waiting
        return word

    def _take_challenge(self, word, kind: str, address: str, origin: str) -> bool:
        """Whether ``word`` is a challenge given for ``kind`` to ``address`` at ``origin``, not run out: taken away
        whatever the answer (a challenge is tried once)."""
        if not isinstance(word, str):
            return False
        with self._challenge_lock:
            got = self._challenges.pop(word, None)
        return got is not None and got[0] == kind and got[1] == address and got[2] == origin and got[3] > time.monotonic()

    def passkey_add(self, client: bytes, attestation: bytes, address: str, site: tuple[str, str], name: str = "") -> dict | str:
        """A passkey made in the browser kept, the password already given (passkey_made, then kept): the passkey, or why
        not (passkey_made's words, "exists", "full", "unsaved")."""
        entry = self.passkey_made(client, attestation, address, site, name)
        if isinstance(entry, str):
            return entry
        with self._state:
            keys = self.passkeys
            if any(hmac.compare_digest(k["id"], entry["id"]) for k in keys):
                return "exists"
            if len(keys) >= PASSKEY_MOST:
                return "full"
            before = json.loads(json.dumps(self._account))
            self._account["passkeys"] = [*keys, entry]
            if not self._save():
                self._account = before
                return "unsaved"
        return entry

    def passkey_made(self, client: bytes, attestation: bytes, address: str, site: tuple[str, str], name: object = "") -> dict | str:
        """A passkey made in the browser (navigator.credentials.create), checked, not kept yet: its client
        data (for ``site``'s origin, the challenge given to ``address``) and attestation object (its authenticator data
        for the site's RP ID, the user verified, the credential's id and COSE key; the attestation statement itself
        isn't asked for, so it's not looked at). The passkey as it would be kept, or why not: "data" (not what WebAuthn
        makes), "challenge", "origin", "rp", "verified" (no fingerprint or face), "key" (an algorithm or key not taken)."""
        rp_id, origin = site
        try:
            said = client_data(client, "webauthn.create")
        except PasskeyError:
            return "data"
        if not self._take_challenge(said["challenge"], "create", address, origin):
            return "challenge"
        if not hmac.compare_digest(said["origin"].encode(), origin.encode()):
            return "origin"
        try:
            att = cbor_whole(attestation)
            made = att.get("authData") if isinstance(att, dict) else None
            if not isinstance(att, dict) or not isinstance(att.get("fmt"), str) or not isinstance(att.get("attStmt"), dict) or not isinstance(made, bytes):
                raise PasskeyError("not an attestation object")
            got = auth_data(made, attested=True)
        except PasskeyError:
            return "data"
        if not hmac.compare_digest(got["rp"], hashlib.sha256(rp_id.encode()).digest()):
            return "rp"
        if not (got["flags"] & FLAG_UP and got["flags"] & FLAG_UV):
            return "verified"
        try:
            alg, pem = cose_key(got["key"])
        except PasskeyError:
            return "key"
        cid = b64url(got["id"])
        label = " ".join(name.split())[:PASSKEY_NAME] if isinstance(name, str) else ""
        label = "".join(ch for ch in label if ch.isprintable()) or "Passkey"
        return {"id": cid, "key": pem, "alg": alg, "count": got["count"], "name": label, "added": int(time.time()), "used": 0, "rp": rp_id}

    def passkey_sign_in(self, cred_id: bytes, client: bytes, data: bytes, signature: bytes, user: bytes, address: str,
                        site: tuple[str, str]) -> dict | None:
        """A passkey's sign-in (navigator.credentials.get), checked: the client data (webauthn.get, the challenge given to
        ``address``, ``site``'s origin), the authenticator data (the site's RP ID, the user present and verified), a
        passkey kept for that RP ID with this id (and the account's user handle, where one is said), its signature over
        the authenticator data and the client data's SHA-256, and its counter (one that doesn't go up, where either is
        counting, is a copied passkey's). The passkey (its counter and last use kept), or None — every refusal alike,
        after the same delay as a wrong password."""
        rp_id, origin = site
        got = None
        try:
            said = client_data(client, "webauthn.get")
            fresh = self._take_challenge(said["challenge"], "get", address, origin)
            seen = auth_data(data, attested=False)
            known = [k for k in self.passkeys if hmac.compare_digest(k["id"].encode(), b64url(cred_id).encode()) and k["rp"] == rp_id]
            handle = self._account.get("passkey_user")
            # (the signature is checked whatever else is wrong, with a key that verifies nothing where the passkey isn't
            # known, so the time an answer takes doesn't say whether it is)
            key: dict = known[0] if known else {"key": _NOBODY, "alg": ES256}
            signed = verify_signature(key["key"], key["alg"], bytes(data) + hashlib.sha256(bytes(client)).digest(), signature)
            if fresh and known and signed and hmac.compare_digest(said["origin"].encode(), origin.encode()) \
                    and hmac.compare_digest(seen["rp"], hashlib.sha256(rp_id.encode()).digest()) \
                    and seen["flags"] & FLAG_UP and seen["flags"] & FLAG_UV \
                    and (not user or (isinstance(handle, str) and hmac.compare_digest(b64url(user).encode(), handle.encode()))):
                with self._state:
                    for k in self._account.get("passkeys") or []:
                        if isinstance(k, dict) and k.get("id") == known[0]["id"]:
                            if (seen["count"] or k["count"]) and seen["count"] <= k["count"]:
                                break
                            k["count"], k["used"] = seen["count"], int(time.time())
                            self._save()   # (and if it can't be written, this run still has the counter)
                            got = dict(k)
                            break
        except PasskeyError:
            got = None
        if got is None:
            self._wrong()
        return got

    def passkey_remove(self, cred_id) -> dict | None:
        """The passkey with this id taken away: it, or None where there's none (or the file couldn't be written)."""
        with self._state:
            keys = self.passkeys
            gone = [k for k in keys if isinstance(cred_id, str) and hmac.compare_digest(k["id"].encode(), cred_id.encode())]
            if not gone:
                return None
            before = json.loads(json.dumps(self._account))
            self._account["passkeys"] = [k for k in keys if k is not gone[0]]
            if not self._save():
                self._account = before
                return None
        return gone[0]

    def code_failed(self, outside: bool = False) -> str:
        """A wrong code: counted for every address on its side together (the local network's, or ``outside`` it); the
        CODE_FAILS'th pauses that side's codes (codes_where), and as many more stop them. Its answer: what the count
        came to ("paused", "stopped", or "")."""
        with self._state:
            if not self.totp_on:
                return ""
            kept, (count, until) = self._account["totp"], self._CODE_COUNTS[bool(outside)]
            fails = kept[count] = int(kept.get(count) or 0) + 1
            if fails == CODE_FAILS:
                kept[until] = time.time() + CODE_PAUSE_SECONDS
            self._save()
            return "paused" if fails == CODE_FAILS else "stopped" if fails == 2 * CODE_FAILS else ""

    def codes_reset(self) -> None:
        """Signed in with the password or a passkey over HTTPS, or the temporary password: codes sign in again, on both
        sides."""
        with self._state:
            kept = self._account.get("totp") if self.totp_on else None
            if kept and any(kept.get(k) for pair in self._CODE_COUNTS.values() for k in pair):
                for count, until in self._CODE_COUNTS.values():
                    kept[count] = 0
                    kept.pop(until, None)
                self._save()

    @property
    def _key(self) -> bytes:
        """The key sessions are signed with: kept in the config folder, made when first needed."""
        if not self._key_bytes:
            self._key_bytes = self._load_key(self._config_dir)
        return self._key_bytes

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
    def _wrong(self) -> None:
        # Held while waiting, so parallel guesses queue up: at most one per FAIL_DELAY.
        with self._lock:
            time.sleep(FAIL_DELAY)

    def check_password(self, password, rehash: bool = False, wait: bool = True) -> bool:
        """Whether the password is right. ``rehash``: a right one kept with older settings is hashed again with the
        app's own now (only where the request may change things: the sign-in form's POST). ``wait=False``: a wrong one
        is answered at once, for a caller that checks the temporary password next (check_temporary waits for both)."""
        stored = self._account.get("password")
        pw = password.encode() if isinstance(password, str) else b""
        ok = False
        if stored and pw and len(pw) <= MAX_PASSWORD:
            quick = self._quick
            # (a right password is told again without the work, by a digest only this run can make: a script's Basic
            # auth sends it with every request)
            if quick and hmac.compare_digest(hmac.new(quick[0], pw, hashlib.sha256).digest(), quick[1]):
                ok = True
            else:
                with self._hashing:
                    ok = verify_password(stored, pw)
                if ok:
                    key = secrets.token_bytes(32)
                    self._quick = (key, hmac.new(key, pw, hashlib.sha256).digest())
            if ok and rehash and needs_rehash(stored):
                with self._hashing:
                    hashed = hash_password(pw)
                with self._state:
                    if self._account.get("password") == stored:   # (not chosen anew meanwhile)
                        self._account["password"] = hashed
                        self._save()   # (the same password: every session carries on)
        if not ok and wait:
            self._wrong()
        return bool(ok)

    def check_temporary(self, password, taken: bool = True) -> bool:
        """Whether ``password`` is the YAML's temporary one, still waiting to be used (compared in constant time).
        ``taken`` False (outside the local network, where it isn't): never, answered as a wrong one is — the same wait,
        so neither the answer nor its time says it was the right one."""
        pw = password.encode() if isinstance(password, str) else b""
        ok = bool(pw) and self.temporary_state() == "waiting" and hmac.compare_digest(pw, self._temporary.encode()) and taken
        if not ok:
            self._wrong()
        return bool(ok)

    def temporary_used_plain(self) -> None:
        """The temporary password signed in over plain HTTP: from now it has TEMPORARY_SECONDS left."""
        with self._state:
            seen = self._account.get("temporary")
            if isinstance(seen, dict) and not seen.get("plain_at"):
                seen["plain_at"] = int(time.time())
                self._save()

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
        # The account's epoch is part of what's signed, and a new password or a sign-in turned off makes a new one, so
        # either ends every session (the same password hashed again doesn't); and the address the session was issued to
        # (``client``), so a cookie read off the network works from nowhere else (F-1-2026-042).
        msg = f"{expires}:{sid}:{self._account.get('epoch', '')}:{address}".encode()
        return hmac.new(self._key, msg, hashlib.sha256).hexdigest()

    def new_session(self, address: str = "", plain: bool = False) -> str:
        """A new session token for ``address``: when it expires, its id and its signature. ``plain``: begun over plain
        HTTP, so a short one (PLAIN_SESSION_HOURS)."""
        expires = int(time.time()) + self.session_seconds(plain)
        sid = secrets.token_hex(8)
        return f"{expires}.{sid}.{self._sign(expires, sid, address)}"

    @staticmethod
    def session_seconds(plain: bool = False) -> int:
        """How long a session lasts: SESSION_DAYS, or PLAIN_SESSION_HOURS for one begun over plain HTTP."""
        return PLAIN_SESSION_HOURS * 3600 if plain else SESSION_DAYS * 86400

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

    def request_ok(self, headers, address: str | None = None, secure: bool = False, private: bool = True) -> bool:
        """Is this request signed in (session cookie, or Basic auth for scripts)? Basic auth's password checks count
        against the same per-address lockout as the sign-in form (``address``), so guessing is capped either way.
        ``private``: the request came where a password can't be read on the way (HTTPS, or this computer to itself);
        where it didn't, Basic auth's password isn't taken at all."""
        if not self.enabled:
            return True
        if self.session_ok(self.cookie_value(headers, secure), address or ""):
            return True
        authz = headers.get("Authorization") or ""
        # (with the code a second step, CODE_ALONE False, the password alone signs in nowhere: Basic auth has no place for it)
        if authz.startswith("Basic ") and private and (CODE_ALONE or not self.totp_on):
            if address is not None and self.locked_out(address):
                return False
            try:
                _user, _, pw = base64.b64decode(authz[6:]).decode().partition(":")   # (any username: there's one account)
            except (ValueError, UnicodeDecodeError):
                return False
            ok = self.check_password(pw)
            if address is not None:
                self.note_attempt(address, ok)
            return ok and not self.default_password
        return False

    @staticmethod
    def client(headers, address: str) -> str:
        """What a sign-in attempt is counted against (locked_out, note_attempt), and the address a session is bound to:
        for a connection from a reverse proxy named in DIONYSUS_TRUSTED_PROXY, the client the proxy names in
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

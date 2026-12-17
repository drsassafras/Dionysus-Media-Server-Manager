"""A small MQTT client (standard library only): MQTT 5.0, falling back to 3.1.1.

Just what the MQTT bridge (homeassistant.py) needs: connect with a username and password
(optionally over TLS), a "last will" so Home Assistant marks everything unavailable
if the app disappears, QoS 0 publish (retained or not), subscribe, and keep-alive.

It speaks MQTT 5.0 first. A broker that refuses 5.0 (its answer says so, or it hangs up instead of answering)
is asked again over a new connection in 3.1.1, and from then on only 3.1.1 goes to it; the version that worked
is remembered per broker for the next connection. 5.0 brings the broker's reasons (why a login or a subscription
was refused, why it ended the connection), a delay on the last will so a quick reconnect doesn't blink everything
unavailable, and No Local on the subscriptions.

It follows the client rules of the OASIS standards: MQTT 3.1.1's [MQTT-x.x.x-x] numbers
(https://docs.oasis-open.org/mqtt/mqtt/v3.1.1/os/mqtt-v3.1.1-os.html) and MQTT 5.0's, written [MQTT5-x.x.x-x] here
since the two reuse numbers for different rules (https://docs.oasis-open.org/mqtt/mqtt/v5.0/os/mqtt-v5.0-os.html).
tests/test_dionysus.py (MQTTStandardsTests, MQTT5StandardsTests, MQTTFallbackTests) checks them.
"""

import socket
import ssl
import struct
import threading
import time

from . import howto, tlspin
from .i18n import M

MAX_PACKET = 1024 * 1024
MAX_LENGTH = 268_435_455  # the most a Remaining Length can say (four bytes)

V311, V5 = 4, 5  # the Protocol Level / Protocol Version byte of each [MQTT-3.1.2-2] [MQTT5-3.1.2-2]
VERSION_NAMES = {V311: "3.1.1", V5: "5.0"}


class MQTTError(Exception):
    """``step`` says where it failed: "broker" (reaching it), "tls", "login" or "session" (after connecting)."""

    def __init__(self, message: str, step: str = "session"):
        """The error ``message``, failed at ``step``."""
        super().__init__(message)
        self.step = step


class _NoV5(Exception):
    """The broker refused MQTT 5.0 (said so, answered in 3.1.1, or hung up instead of answering): ask again in 3.1.1."""


CONNACK_ERRORS = {
    1: ("broker", M("the broker doesn’t support MQTT 3.1.1")),
    2: ("login", M("the broker rejected the client ID")),
    3: ("broker", M("the broker is running but not accepting connections right now")),
    4: ("login", M("wrong username or password")),
    5: ("login", M("not authorized — check the username and password, and that this login may connect")),
}

# MQTT 5.0's CONNACK Reason Codes [MQTT5-3.2.2-8]: 0x80 and above refuse the connection [MQTT5-3.2.2-7]
CONNACK5_ERRORS = {
    0x80: ("login", M("the broker refused the connection without saying why")),
    0x81: ("login", M("the broker couldn’t read the login (a malformed packet)")),
    0x82: ("login", M("the broker couldn’t read the login (a protocol error)")),
    0x83: ("login", M("the broker refused the connection for a reason of its own")),
    0x84: ("broker", M("the broker doesn’t support MQTT 5.0")),
    0x85: ("login", M("the broker rejected the client ID")),
    0x86: ("login", M("wrong username or password")),
    0x87: ("login", M("not authorized — check the username and password, and that this login may connect")),
    0x88: ("broker", M("the broker is running but not accepting connections right now")),
    0x89: ("broker", M("the broker is too busy to take the connection right now")),
    0x8A: ("login", M("the broker has banned this login")),
    0x8C: ("login", M("the broker wants another way of logging in than a username and password")),
    0x90: ("login", M("the broker refused the last-will topic")),
    0x95: ("login", M("the login was too big for the broker")),
    0x97: ("login", M("this login has used up its quota on the broker")),
    0x99: ("login", M("the broker refused the last-will message’s format")),
    0x9A: ("login", M("the broker doesn’t keep retained messages, which Home Assistant needs")),
    0x9B: ("login", M("the broker doesn’t take the last-will message’s QoS")),
    0x9C: ("broker", M("the broker says to use another broker")),
    0x9D: ("broker", M("the broker has moved")),
    0x9F: ("broker", M("the broker refuses connections this often — it will be tried again a little later")),
}

# MQTT 5.0's DISCONNECT Reason Codes, for a broker that ends the connection [MQTT5-3.14.2-1]
DISCONNECT5_REASONS = {
    0x80: M("without saying why"),
    0x81: M("it couldn’t read a packet from here (malformed)"),
    0x82: M("a protocol error"),
    0x83: M("a reason of its own"),
    0x87: M("not authorized"),
    0x89: M("it’s busy"),
    0x8B: M("it’s shutting down"),
    0x8D: M("the keep-alive ran out"),
    0x8E: M("another connection took over this client ID"),
    0x8F: M("a topic filter it doesn’t accept"),
    0x90: M("a topic name it doesn’t accept"),
    0x93: M("too many messages at once"),
    0x94: M("a topic alias it doesn’t accept"),
    0x95: M("a message too big for it"),
    0x96: M("messages coming too fast"),
    0x97: M("this login’s quota is used up"),
    0x98: M("its administrator ended it"),
    0x99: M("a message format it doesn’t accept"),
    0x9A: M("it doesn’t keep retained messages"),
    0x9B: M("a QoS it doesn’t take"),
    0x9C: M("use another broker"),
    0x9D: M("it has moved"),
    0x9E: M("it doesn’t support shared subscriptions"),
    0x9F: M("connections coming too often"),
    0xA0: M("the longest a connection may last has passed"),
    0xA1: M("it doesn’t support subscription identifiers"),
    0xA2: M("it doesn’t support wildcard subscriptions"),
}

# SUBACK's failure codes: 0x80 in 3.1.1 [MQTT-3.9.3-2]; in 5.0 one Reason Code per filter, in order [MQTT5-3.9.3-1, -2]
SUBACK_ERRORS = {
    0x80: M("refused"),
    0x83: M("refused for a reason of the broker’s own"),
    0x87: M("not authorized for this login"),
    0x8F: M("the broker doesn’t accept this topic filter"),
    0x91: M("the packet identifier was in use"),
    0x97: M("this login’s quota is used up"),
    0x9E: M("shared subscriptions aren’t supported"),
    0xA1: M("subscription identifiers aren’t supported"),
    0xA2: M("the broker doesn’t allow wildcard subscriptions"),
}

# MQTT 5.0 properties [MQTT5-2.2.2]: identifier -> how its value is written
PROP_TYPES = {
    0x01: "byte", 0x02: "int4", 0x03: "str", 0x08: "str", 0x09: "bin", 0x0B: "vbi", 0x11: "int4", 0x12: "str", 0x13: "int2",
    0x15: "str", 0x16: "bin", 0x17: "byte", 0x18: "int4", 0x19: "byte", 0x1A: "str", 0x1C: "str", 0x1F: "str", 0x21: "int2",
    0x22: "int2", 0x23: "int2", 0x24: "byte", 0x25: "byte", 0x26: "pair", 0x27: "int4", 0x28: "byte", 0x29: "byte", 0x2A: "byte",
}
P_SESSION_EXPIRY, P_ASSIGNED_ID, P_SERVER_KEEP_ALIVE, P_SERVER_REFERENCE, P_REASON = 0x11, 0x12, 0x13, 0x1C, 0x1F
P_WILL_DELAY, P_TOPIC_ALIAS, P_RETAIN_AVAILABLE, P_MAX_PACKET = 0x18, 0x23, 0x25, 0x27

# The first byte each packet from a broker must have once the connection is going: its type, and the flags the standard
# gives it [MQTT-2.2.2-1] [MQTT5-2.1.3-1] (PUBLISH's are its own: DUP, QoS, RETAIN). Other flags are a malformed packet,
# and another type (one only a client sends, a second CONNACK, an AUTH none was asked for) a protocol violation: either
# way the connection is closed [MQTT-2.2.2-2] [MQTT-4.8.0-1]. 5.0's broker may also end the connection with DISCONNECT.
FROM_BROKER = {0x40: 0x40, 0x50: 0x50, 0x60: 0x62, 0x70: 0x70, 0x90: 0x90, 0xB0: 0xB0, 0xD0: 0xD0}
FROM_BROKER5 = {**FROM_BROKER, 0xE0: 0xE0}
FLAGGED = {0x20: 0x20, 0xE0: 0xE0, 0xF0: 0xF0, **FROM_BROKER}   # (every type but PUBLISH: its one first byte)
MALFORMED, PROTOCOL_ERROR, TOO_LARGE = 0x81, 0x82, 0x95   # (5.0's DISCONNECT Reason Codes for what the broker sent)

# The version each broker took, and when a 5.0 session with it was last alive: per (host, port, TLS) for this run
_known: dict[tuple, int] = {}
_sessions: dict[tuple, float] = {}
_lock = threading.Lock()


def known_version(host: str, port: int, tls: bool) -> int | None:
    """The MQTT version the broker at ``host``:``port`` took last time (V5 or V311), None when it's not been asked."""
    with _lock:
        return _known.get((host.lower(), int(port), bool(tls)))


def _remember(host: str, port: int, tls: bool, version: int) -> None:
    with _lock:
        _known[(host.lower(), int(port), bool(tls))] = version


def forget_versions() -> None:
    """Forget every broker's version and session (as on a restart)."""
    with _lock:
        _known.clear()
        _sessions.clear()


def _str(s: str) -> bytes:
    """A UTF-8 string field: no U+0000 [MQTT-1.5.3-2] [MQTT5-1.5.4-2], at most 65535 bytes [MQTT-1.5.3]."""
    if "\x00" in s:
        raise ValueError("MQTT strings can't contain U+0000")
    b = s.encode("utf-8")
    if len(b) > 65535:
        raise ValueError("MQTT strings are at most 65535 bytes")
    return struct.pack("!H", len(b)) + b


def vbi(n: int) -> bytes:
    """A Variable Byte Integer, in as few bytes as it takes [MQTT5-1.5.5-1]: the Remaining Length, and 5.0's property lengths."""
    if not 0 <= n <= MAX_LENGTH:
        raise ValueError("an MQTT packet is at most 268435455 bytes")
    out = b""
    while True:
        byte, n = n % 128, n // 128
        out += bytes([byte | (0x80 if n else 0)])
        if not n:
            return out


def read_vbi(data: bytes, i: int) -> tuple[int, int]:
    """A Variable Byte Integer at ``data[i]``: (its value, where it ends). At most four bytes; ValueError for a bad one."""
    value, mult = 0, 1
    for k in range(4):
        if i + k >= len(data):
            raise ValueError("a Variable Byte Integer runs past the packet")
        byte = data[i + k]
        value += (byte & 0x7F) * mult
        mult *= 128
        if not byte & 0x80:
            return value, i + k + 1
    raise ValueError("a Variable Byte Integer longer than four bytes")


def props(pairs: list[tuple[int, int]]) -> bytes:
    """5.0 properties, their length first; none is a Property Length of zero [MQTT5-2.2.2-1]. Only the number ones this
    client sends: Session Expiry Interval, Will Delay Interval, Maximum Packet Size (Four Byte Integers)."""
    body = b"".join(bytes([pid]) + struct.pack("!I", value) for pid, value in pairs)
    return vbi(len(body)) + body


def _read_str(raw: bytes) -> str:
    """A UTF-8 Encoded String from the broker: well-formed UTF-8 [MQTT5-1.5.4-1], no U+0000 [MQTT5-1.5.4-2]; a byte
    order mark is a character like any other, never stripped [MQTT5-1.5.4-3]. ValueError for a bad one."""
    text = raw.decode("utf-8")  # (ill-formed UTF-8: UnicodeDecodeError, a ValueError)
    if "\x00" in text:
        raise ValueError("an MQTT string can't contain U+0000")
    return text


def read_props(data: bytes, i: int) -> tuple[dict, int]:
    """5.0 properties at ``data[i]``: ({identifier: value}, where they end). ValueError for malformed ones."""
    length, i = read_vbi(data, i)
    end, out = i + length, {}
    if end > len(data):
        raise ValueError("properties run past the packet")
    while i < end:
        pid, i = read_vbi(data, i)
        kind = PROP_TYPES.get(pid)
        if kind is None:
            raise ValueError(f"unknown property {pid:#x}")
        if kind == "byte":
            value, i = data[i], i + 1
        elif kind == "int2":
            value, i = struct.unpack("!H", data[i:i + 2])[0], i + 2
        elif kind == "int4":
            value, i = struct.unpack("!I", data[i:i + 4])[0], i + 4
        elif kind == "vbi":
            value, i = read_vbi(data, i)
        elif kind == "pair":  # (a user property: not used here, but both its strings must be good ones [MQTT5-1.5.7-1])
            n = struct.unpack("!H", data[i:i + 2])[0]
            m = struct.unpack("!H", data[i + 2 + n:i + 4 + n])[0]
            _read_str(data[i + 2:i + 2 + n])
            _read_str(data[i + 4 + n:i + 4 + n + m])
            value, i = None, i + 4 + n + m
        else:  # a UTF-8 string or binary data: two bytes of length, then that many
            n = struct.unpack("!H", data[i:i + 2])[0]
            raw, i = data[i + 2:i + 2 + n], i + 2 + n
            value = _read_str(raw) if kind == "str" else raw
        if i > end:
            raise ValueError("a property runs past the properties")
        if value is not None:
            out[pid] = value
    return out, end


def broker_said(text) -> str:
    """A Reason String or Server Reference from the broker, fit to show: one line, no link marks, at most 200 characters."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(text or "")).replace("[", "(").replace("]", ")").strip()
    return text[:200]


def check_topic(topic: str) -> str:
    """A topic name to publish to: at least one character [MQTT-4.7.3-1], no wildcards
    [MQTT-3.3.2-2, MQTT-4.7.1-1] (and _str's rules: no U+0000, at most 65535 bytes)."""
    if not topic:
        raise ValueError("an MQTT topic name can't be empty")
    if "#" in topic or "+" in topic:
        raise ValueError(f"an MQTT topic name can't contain wildcards: {topic!r}")
    _str(topic)
    return topic


def check_filter(pattern: str) -> str:
    """A topic filter to subscribe to: at least one character, "#" only as the whole last level
    [MQTT-4.7.1-2], "+" only as a whole level [MQTT-4.7.1-3]."""
    if not pattern:
        raise ValueError("an MQTT topic filter can't be empty")
    levels = pattern.split("/")
    for i, level in enumerate(levels):
        if "#" in level and (level != "#" or i != len(levels) - 1):
            raise ValueError(f"'#' must be a whole level, at the end: {pattern!r}")
        if "+" in level and level != "+":
            raise ValueError(f"'+' must be a whole level: {pattern!r}")
    _str(pattern)
    return pattern


def _packet(kind: int, body: bytes) -> bytes:
    if len(body) > MAX_LENGTH:
        raise ValueError("an MQTT packet is at most 268435455 bytes")
    return bytes([kind]) + vbi(len(body)) + body


def topic_matches(pattern: str, topic: str) -> bool:
    """Whether an MQTT topic matches a pattern (+ and # wildcards)."""
    p, t = pattern.split("/"), topic.split("/")
    for i, part in enumerate(p):
        if part == "#":
            return True
        if i >= len(t) or (part != "+" and part != t[i]):
            return False
    return len(p) == len(t)


class MQTTClient:
    """A small MQTT client: connect, publish, subscribe, over TLS where it's asked for. ``protocol``: V5 or V311 to speak
    only that one; None (the default) for 5.0 first, falling back to 3.1.1 for a broker that refuses it. ``will_delay``
    and ``session_expiry`` (seconds, 5.0 only): how long the broker waits before sending the last will, and keeps the
    session after the connection goes — a reconnect within them resumes the session, and the will isn't sent."""
    def __init__(self, host: str, port: int = 1883, client_id: str = "plexcache", username: str = "", password: str = "",
                 tls: bool = False, verify_tls: bool = True, keepalive: int = 60, will: tuple | None = None,
                 timeout: float = 10, tls_context: ssl.SSLContext | None = None, allow_plain: bool = False,
                 protocol: int | None = None, will_delay: int = 0, session_expiry: int = 0):
        """A client for the broker at ``host``:``port``, not connected yet."""
        self.host, self.port, self.client_id = host, port, client_id
        self.username, self.password = username, password
        self.tls, self.verify_tls = tls, verify_tls
        self.tls_context = tls_context  # what start_tls verifies with (App.tls_context: the pin, or full verification)
        self.allow_plain = allow_plain  # the login may go without TLS: the user's own choice
        self.this_machine = False  # the broker's host is this machine's though not loopback (App.on_this_machine): the login never leaves it
        self.keepalive, self.will, self.timeout = keepalive, will, timeout
        self.protocol = protocol
        self.will_delay, self.session_expiry = will_delay, max(session_expiry, will_delay)  # (the will waits at most as long as the session [MQTT5-3.1.2-8])
        self.version: int | None = None  # the version in use, once logged in
        self.fell_back = False  # the broker refused 5.0, so this connection is 3.1.1
        self.retain_ok = True  # 5.0's Retain Available: False, and nothing goes out retained [MQTT5-3.2.2-14]
        self.max_send = MAX_LENGTH + 5  # 5.0's Maximum Packet Size: nothing bigger goes out [MQTT5-3.2.2-15]
        self.session_resumed = False  # 5.0: the broker still had this client's session (Session Present)
        self.refused: list[tuple[str, str]] = []  # (topic filter, why) for each subscription the broker refused
        self.sock: socket.socket | None = None
        self._buf = b""
        self._last_send = 0.0
        self._pid = 0
        self._subs: dict[int, list[str]] = {}  # SUBSCRIBE's packet identifier -> its filters, for the SUBACK

    # ----------------------------------------------------------- connection
    def connect(self) -> None:
        """Connected to the broker, over TLS where it's asked for, and logged in."""
        self.open()
        if self.tls:
            self.start_tls()
        self.login()

    def open(self) -> None:
        """Step 1: reach the broker (a TCP connection). Refused first when the login would then go unencrypted across the
        network, unless the user chose that (allow_plain)."""
        if (self.username or self.password) and not self.tls and not self.allow_plain and not (tlspin.host_on_this_machine(self.host) or self.this_machine):
            raise MQTTError(M("The broker login isn’t sent unencrypted across the network: turn on Use TLS (the broker’s TLS port, usually 8883), or tick “Send the login unencrypted”."), "tls")
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except socket.gaierror:
            raise MQTTError(M("can’t find {host} — check the address", host=self.host), "broker") from None
        except TimeoutError:
            raise MQTTError(M("no answer from {host}:{port} — check the address, port and firewall{hint}",
                              host=self.host, port=str(self.port), hint=self._other_ports()), "broker") from None
        except ConnectionRefusedError:
            raise MQTTError(M("{host} is up, but nothing is listening on port {port}{hint}", host=self.host, port=str(self.port),
                              hint=self._other_ports()), "broker") from None
        except OSError as e:
            raise MQTTError(M("can’t reach {host}:{port}: {why}", host=self.host, port=str(self.port), why=str(e.strerror or e)),
                            "broker") from None

    def _other_ports(self):
        """A hint from the usual MQTT ports that do answer on that host."""
        open_ports = []
        for port in (1883, 8883):
            if port == self.port:
                continue
            try:
                socket.create_connection((self.host, port), timeout=1.5).close()
                open_ports.append(port)
            except OSError:
                pass
        if 1883 in open_ports and self.port == 8883:
            return howto.say("homeassistant.mosquitto_tls")
        if open_ports:
            return M(". Port {port} answers on that host — is that the broker’s port?", port=str(open_ports[0]))
        return ""

    def start_tls(self) -> None:
        """Step 2 (only with TLS): the encrypted connection."""
        ctx = self.tls_context
        if ctx is None:  # (no context given: fully verified, or a pinning one with no pin, which refuses before the password goes: F-1-2026-053)
            ctx = tlspin.context(bool(self.verify_tls))
            self.tls_context = ctx  # (the same one again for a 3.1.1 retry)
        sock = self.sock
        if sock is None:
            raise MQTTError(M("not connected"))
        try:
            self.sock = ctx.wrap_socket(sock, server_hostname=self.host)
        except tlspin.CertChanged as e:
            self._drop()
            raise MQTTError(str(e), "tls") from None
        except ssl.SSLCertVerificationError as e:
            self._drop()
            raise MQTTError(M("the broker’s certificate wasn’t accepted ({why}) — untick “Verify”, "
                              "or give the broker a trusted certificate", why=str(e.verify_message)), "tls") from None
        except (ssl.SSLError, OSError) as e:
            self._drop()
            reason = getattr(e, "reason", None) or str(e)
            text = f"{reason} {e}".lower()
            if ("wrong_version_number" in text or "wrong version" in text or isinstance(e, (ssl.SSLEOFError, ConnectionResetError))
                    or "eof" in text or "reset" in text):
                # A plain-MQTT port either answers a TLS greeting with non-TLS bytes or just hangs up.
                reason = M("port {port} doesn’t use TLS — untick TLS, or use the broker’s TLS port (usually 8883)", port=str(self.port))
            elif isinstance(e, socket.timeout):
                reason = M("no TLS answer on port {port} — is TLS turned on in the broker?", port=str(self.port))
            raise MQTTError(M("TLS failed: {why}", why=reason), "tls") from None

    def _key(self) -> tuple:
        return (self.host.lower(), int(self.port), bool(self.tls))

    def login(self) -> None:
        """Step 3: the MQTT handshake, with the username and password: in 5.0, unless the broker is known to take only
        3.1.1 (or ``protocol`` says which). A broker that refuses 5.0 is asked again in 3.1.1 over a new connection."""
        want = self.protocol or known_version(self.host, self.port, self.tls) or V5
        self._subs.clear()  # (a new connection: no SUBACK is owed from an earlier one)
        if want == V311:
            self._login311()
            self.version = V311
            if self.protocol is None:
                _remember(self.host, self.port, self.tls, V311)
            return
        try:
            self._login5()
        except _NoV5:
            if self.protocol == V5:
                self._drop()
                step, text = CONNACK5_ERRORS[0x84]
                raise MQTTError(text, step) from None
            # A new connection for the retry: the broker closed this one, or must have [MQTT5-3.1.2-2]
            self._drop()
            self.open()
            if self.tls:
                self.start_tls()
            self.fell_back = True
            self._login311()
            self.version = V311
            _remember(self.host, self.port, self.tls, V311)
            return
        self.version = V5
        if self.protocol is None:
            _remember(self.host, self.port, self.tls, V5)

    def _will_and_login(self, flags: int, will_props: bytes | None) -> tuple[int, bytes]:
        """The payload after the client ID, and its flags: will (5.0: its properties first), username, password
        [MQTT-3.1.3-1] [MQTT5-3.1.3-1]."""
        payload = b""
        if self.will:  # (will QoS 0; without a will, its QoS and retain bits stay 0 [MQTT-3.1.2-13, -15] [MQTT5-3.1.2-11, -13])
            topic, message, retain = self.will
            flags |= 0x04 | (0x20 if retain else 0)
            payload += (will_props or b"") + _str(check_topic(topic)) + _str(message)
        if self.username:
            flags |= 0x80
            payload += _str(self.username)
            if self.password:  # (a password only with a username [MQTT-3.1.2-22]; in 5.0 it may go alone, but isn't sent so)
                flags |= 0x40
                payload += _str(self.password)
        return flags, payload

    def _login311(self) -> None:
        """MQTT 3.1.1's CONNECT and CONNACK, as they've always been."""
        flags = 0x02  # clean session (so even an empty client ID would be allowed [MQTT-3.1.3-7])
        flags, rest = self._will_and_login(flags, None)
        payload = _str(self.client_id) + rest  # the client ID first in the payload [MQTT-3.1.3-3]
        body = _str("MQTT") + bytes([V311, flags]) + struct.pack("!H", self.keepalive) + payload
        kind, data = self._handshake(body)
        if kind != 0x20 or len(data) < 2:
            self.close()
            hint = (M(" — this port may expect TLS (tick “Use TLS”)") if not self.tls and kind == 0x15
                    else M(" — check the port"))
            raise MQTTError(M("the answer wasn’t from an MQTT broker{hint}", hint=hint), "login")
        if data[1]:
            self.close()
            if data[1] == 1 and self.fell_back:
                raise MQTTError(M("the broker supports neither MQTT 5.0 nor MQTT 3.1.1"), "broker")
            step, msg = CONNACK_ERRORS.get(data[1], ("login", M("the broker refused the connection ({code})", code=str(data[1]))))
            raise MQTTError(msg, step)
        # CleanSession 1: any earlier session is gone, and nothing of it is used again — a later 5.0 connection
        # starts afresh too [MQTT-3.1.2-6]
        with _lock:
            _sessions.pop(self._key() + (self.client_id,), None)

    def _login5(self) -> None:
        """MQTT 5.0's CONNECT and CONNACK. Clean Start only when this client holds no session with the broker; a session
        kept past the connection (Session Expiry Interval) lets the will wait out its delay [MQTT5-3.1.2-23, MQTT5-3.1.3-9]."""
        key = self._key() + (self.client_id,)
        with _lock:
            alive = _sessions.get(key)
        held = bool(self.session_expiry and alive and time.monotonic() - alive < self.session_expiry)
        flags = 0x00 if held else 0x02  # Clean Start: discard any session the broker has [MQTT5-3.1.2-4]; the reserved bit 0 [MQTT5-3.1.2-3]
        connect_props = [(P_MAX_PACKET, MAX_PACKET)]  # nothing bigger comes from the broker [MQTT5-3.1.2-24]; no Topic Alias Maximum: no aliases [MQTT5-3.1.2-27]
        if self.session_expiry:
            connect_props.insert(0, (P_SESSION_EXPIRY, self.session_expiry))
        flags, rest = self._will_and_login(flags, props([(P_WILL_DELAY, self.will_delay)] if self.will_delay else []))
        payload = _str(self.client_id) + rest  # the client ID first [MQTT5-3.1.3-3]
        body = _str("MQTT") + bytes([V5, flags]) + struct.pack("!H", self.keepalive) + props(connect_props) + payload
        kind, data = self._handshake(body, v5=True)
        if kind == 0x20 and len(data) == 2:  # a 3.1.1 CONNACK (5.0's always has its properties): the broker speaks 3.1.1 [MQTT5-3.1.2-2]
            raise _NoV5
        if kind != 0x20 or len(data) < 3:
            self.close()
            hint = (M(" — this port may expect TLS (tick “Use TLS”)") if not self.tls and kind == 0x15
                    else M(" — check the port"))
            raise MQTTError(M("the answer wasn’t from an MQTT broker{hint}", hint=hint), "login")
        flags_in, code = data[0], data[1]
        if code == 0x84:  # Unsupported Protocol Version [MQTT5-3.1.2-2]
            raise _NoV5
        try:
            got, _ = read_props(data, 2)
        except (ValueError, struct.error, IndexError):
            self.close()
            raise MQTTError(M("bad packet from the broker"), "login") from None
        if code >= 0x80:  # refused: the broker closes the connection [MQTT5-3.2.2-7]
            self._drop()
            step, text = CONNACK5_ERRORS.get(code, ("login", M("the broker refused the connection ({code})", code=f"0x{code:02X}")))
            said = broker_said(got.get(P_REASON))
            ref = broker_said(got.get(P_SERVER_REFERENCE)) if code in (0x9C, 0x9D) else ""
            if ref:
                text = M("{why}: {where}", why=text, where=ref)
            if said:
                text = M("{why} (the broker says: {said})", why=text, said=said)
            raise MQTTError(text, step)
        if flags_in & 0xFE:  # reserved bits not 0 [MQTT5-3.2.2-1]
            self.close()
            raise MQTTError(M("bad packet from the broker"), "login")
        present = bool(flags_in & 0x01)
        if present and not held:  # a session this client doesn't hold: close [MQTT5-3.2.2-4]
            self.close()
            raise MQTTError(M("bad packet from the broker"), "login")
        self.session_resumed = present  # (not present while it was held: nothing to discard, QoS 0 keeps none [MQTT5-3.2.2-5])
        if P_SERVER_KEEP_ALIVE in got:  # the broker's keep alive replaces this client's [MQTT5-3.2.2-21]
            self.keepalive = got[P_SERVER_KEEP_ALIVE]
        self.retain_ok = got.get(P_RETAIN_AVAILABLE, 1) != 0
        if got.get(P_MAX_PACKET):
            self.max_send = got[P_MAX_PACKET]
        if self.session_expiry:
            self._alive()

    def _handshake(self, body: bytes, v5: bool = False) -> tuple[int, bytes]:
        """Send CONNECT, read the answer. In a 5.0 attempt, a broker that hangs up instead of answering refuses 5.0."""
        try:
            self._send(_packet(0x10, body))
            return self._read_packet(self.timeout)
        except TimeoutError:
            self.close()
            hint = M(" — does the broker expect TLS on this port?") if not self.tls else ""
            raise MQTTError(M("connected, but the broker didn’t answer the MQTT login{hint}", hint=hint), "login") from None
        except MQTTError:
            if v5:
                raise _NoV5 from None
            self.close()
            hint = M(" — does the broker expect TLS on this port?") if not self.tls else ""
            raise MQTTError(M("the broker hung up instead of answering the login{hint}", hint=hint), "login") from None

    def _alive(self) -> None:
        """Note that the 5.0 session with the broker is alive now (for a reconnect's Clean Start)."""
        if self.version == V5 or self.version is None:
            with _lock:
                _sessions[self._key() + (self.client_id,)] = time.monotonic()

    def _drop(self) -> None:
        """Close without saying goodbye (for a connection that never got going)."""
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None
        self._buf = b""

    def close(self, reason: int = 0) -> None:
        """Disconnected from the broker. ``reason`` (5.0): the DISCONNECT's Reason Code, for a packet from the broker
        that was malformed (0x81) or broke the protocol (0x82); never with properties, so never bigger than the broker
        takes [MQTT5-3.14.2-3, -4]."""
        if self.sock:
            try:
                # DISCONNECT: in 5.0, no Reason Code is 0x00 Normal disconnection, and the will is dropped [MQTT5-3.14.4-3]
                self._send(_packet(0xE0, bytes([reason]) if reason and self.version == V5 else b""))
            except (OSError, MQTTError):
                pass
        sock = self.sock  # (None where the DISCONNECT couldn't go: the connection is already gone)
        if sock:
            # Close gently: say we're done sending, then read whatever the broker still sends until it
            # hangs up. Closing a socket with unread data makes the system reset the connection, and a
            # broker may then drop what we sent last — like the "offline" message.
            try:
                sock.shutdown(socket.SHUT_WR)
            except (OSError, ValueError):
                pass
            try:
                sock.settimeout(1.0)
                end = time.monotonic() + 2
                while time.monotonic() < end and sock.recv(4096):
                    pass
            except (OSError, ValueError):
                pass
            try:
                sock.close()
            except OSError:
                pass
        self.sock = None
        self._buf = b""

    # ------------------------------------------------------------ messages
    def publish(self, topic: str, payload, retain: bool = False) -> None:
        """QoS 0: no packet identifier [MQTT-2.3.1-5] [MQTT5-2.2.1-2], DUP 0 [MQTT-3.3.1-2] [MQTT5-3.3.1-2]. In 5.0,
        no properties (a zero Property Length [MQTT5-2.2.2-1]), and not retained when the broker doesn't keep them."""
        if isinstance(payload, str):
            payload = payload.encode()
        if self.version == V5:
            retain = retain and self.retain_ok  # [MQTT5-3.2.2-14]
            body = _str(check_topic(topic)) + b"\x00" + payload
        else:
            body = _str(check_topic(topic)) + payload
        self._send(_packet(0x30 | (1 if retain else 0), body))

    def subscribe(self, topics: list[str]) -> None:
        """At least one filter [MQTT-3.8.3-3] [MQTT5-3.8.3-2], a non-zero packet identifier [MQTT-2.3.1-1] [MQTT5-2.2.1-3],
        flags 0010 [MQTT-3.8.1-1] [MQTT5-3.8.1-1], requested QoS 0. In 5.0, no properties and No Local on: this client's
        own messages aren't sent back to it [MQTT5-3.8.3-3]; the reserved option bits 0 [MQTT5-3.8.3-5]."""
        if not topics:
            raise ValueError("SUBSCRIBE needs at least one topic filter")
        if len(self._subs) >= 65535:
            raise MQTTError(M("too many subscriptions waiting for the broker’s answer"))
        self._pid = self._pid % 65535 + 1
        while self._pid in self._subs:  # an identifier not in use [MQTT-2.3.1-2]
            self._pid = self._pid % 65535 + 1
        if self.version == V5:
            body = struct.pack("!H", self._pid) + b"\x00" + b"".join(_str(check_filter(t)) + b"\x04" for t in topics)
        else:
            body = struct.pack("!H", self._pid) + b"".join(_str(check_filter(t)) + b"\x00" for t in topics)
        self._subs[self._pid] = list(topics)
        self._send(_packet(0x82, body))

    def ping_if_due(self) -> None:
        """A ping sent when half the keepalive has passed without one."""
        if time.monotonic() - self._last_send > self.keepalive / 2:
            self._send(_packet(0xC0, b""))

    def _bad(self, reason: int = MALFORMED, message: str = "") -> MQTTError:
        """A packet from the broker that breaks the standard: the connection closed [MQTT-4.8.0-1] (in 5.0 its DISCONNECT
        says why: 0x81 malformed [MQTT5-3.14.1-1], 0x82 a protocol error; a Reason Code of 0x80 or more, so the connection
        is closed [MQTT5-4.13.2-1]); before the login, just dropped. The error to raise."""
        if self.version is None:
            self._drop()
        else:
            self.close(reason)
        return MQTTError(message or M("bad packet from the broker"))

    def poll(self, timeout: float) -> list[tuple[str, bytes]]:
        """Messages that arrive within ``timeout`` seconds: [(topic, payload), ...]."""
        out = []
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return out
            try:
                kind, data = self._read_packet(left)
            except TimeoutError:
                return out
            if self.session_expiry:
                self._alive()
            if kind & 0xF0 != 0x30:
                allowed = FROM_BROKER5 if self.version == V5 else FROM_BROKER
                if allowed.get(kind & 0xF0) != kind:  # flags not the standard's [MQTT-2.2.2-2], or a packet a broker can't send now
                    raise self._bad(MALFORMED if FLAGGED.get(kind & 0xF0, kind) != kind else PROTOCOL_ERROR)
            if kind & 0xF0 == 0x30:  # PUBLISH
                qos = (kind >> 1) & 3
                if qos == 3 or len(data) < 2:  # both QoS bits set: a protocol violation [MQTT-3.3.1-4] [MQTT5-3.3.1-4]
                    raise self._bad()
                n = struct.unpack("!H", data[:2])[0]
                try:
                    # ill-formed UTF-8 or U+0000: close the connection [MQTT-1.5.3-1, -2] [MQTT5-1.5.4-1, -2]; a byte order
                    # mark is kept as the character it is [MQTT-1.5.3-3]
                    topic = _read_str(data[2:2 + n])
                except ValueError:
                    topic = None
                if topic is None or len(data) < 2 + n + (2 if qos else 0):
                    raise self._bad()
                rest = data[2 + n:]
                pid = b""
                if qos:
                    pid, rest = rest[:2], rest[2:]
                if self.version == V5:
                    try:
                        got, end = read_props(rest, 0)
                    except (ValueError, struct.error, IndexError):
                        raise self._bad() from None
                    # No Topic Alias Maximum was sent, so the broker may send no alias [MQTT5-3.1.2-27], and every topic is named
                    if P_TOPIC_ALIAS in got or not topic:
                        raise self._bad()
                    rest = rest[end:]
                if qos:
                    # Answer as the QoS says [MQTT-3.3.4-1] [MQTT5-3.3.4-1]: PUBACK for 1, PUBREC for 2 (then PUBCOMP); in 5.0
                    # the identifier alone (a Remaining Length of 2) is 0x00 Success
                    self._send(_packet(0x40 if qos == 1 else 0x50, pid))
                out.append((topic, rest))
            elif kind == 0x62:  # PUBREL (QoS 2): complete it, with the same identifier [MQTT-2.3.1-6]
                if len(data) < 2:
                    raise self._bad()
                self._send(_packet(0x70, data[:2]))
            elif kind == 0x90 and len(data) >= 2:  # SUBACK: a code for each filter, in order [MQTT-3.9.3-1] [MQTT5-3.9.3-1]
                pid = struct.unpack("!H", data[:2])[0]
                codes, said = data[2:], ""
                if self.version == V5:
                    try:
                        got, end = read_props(data, 2)
                    except (ValueError, struct.error, IndexError):
                        raise self._bad() from None
                    codes, said = data[end:], broker_said(got.get(P_REASON))
                for topic, code in zip(self._subs.pop(pid, []), codes, strict=False):
                    if code >= 0x80:
                        why = SUBACK_ERRORS.get(code, M("refused ({code})", code=f"0x{code:02X}"))
                        self.refused.append((topic, M("{why} (the broker says: {said})", why=why, said=said) if said else why))
            elif kind == 0xE0:  # DISCONNECT from the broker (5.0): why, and it's over
                code = data[0] if data else 0
                said = ref = ""
                if len(data) > 1:
                    try:
                        got, _ = read_props(data, 1)
                        said, ref = broker_said(got.get(P_REASON)), broker_said(got.get(P_SERVER_REFERENCE))
                    except (ValueError, struct.error, IndexError):
                        pass
                self._drop()  # (no DISCONNECT back [MQTT5-3.14.4-1, -2])
                why = DISCONNECT5_REASONS.get(code, M("reason {code}", code=f"0x{code:02X}"))
                if ref:
                    why = M("{why}: {where}", why=why, where=ref)
                if said:
                    why = M("{why} (the broker says: {said})", why=why, said=said)
                raise MQTTError(M("the broker ended the connection: {why}", why=why))
            # PINGRESP and anything else need no reply

    # ------------------------------------------------------------- wire
    def _send(self, data: bytes) -> None:
        if not self.sock:
            raise MQTTError(M("not connected"))
        if len(data) > self.max_send:  # bigger than the broker takes [MQTT5-3.2.2-15]
            raise MQTTError(M("a {n}-byte message is more than the broker takes (at most {max})", n=len(data), max=self.max_send))
        try:
            self.sock.sendall(data)
        except OSError as e:  # (an answer that can't go, too: the connection is closed [MQTT-4.8.0-2])
            self._drop()
            raise MQTTError(M("connection lost: {why}", why=str(e))) from None
        self._last_send = time.monotonic()

    def _fill(self, n: int, timeout: float) -> None:
        """Make sure at least ``n`` bytes are buffered (without using them up)."""
        deadline = time.monotonic() + timeout
        sock = self.sock
        if sock is None:
            raise MQTTError(M("not connected"))
        while len(self._buf) < n:
            sock.settimeout(max(0.01, deadline - time.monotonic()))
            try:
                chunk = sock.recv(65536)
            except TimeoutError:
                raise
            except OSError as e:
                self._drop()
                raise MQTTError(M("connection lost: {why}", why=str(e))) from None
            if not chunk:
                self._drop()
                raise MQTTError(M("the broker closed the connection"))
            self._buf += chunk

    def _read_packet(self, timeout: float) -> tuple[int, bytes]:
        if not self.sock:
            raise MQTTError(M("not connected"))
        # Only take a packet out of the buffer once all of it has arrived, so a
        # timeout part-way through never splits one.
        self._fill(2, timeout)
        mult, length, i = 1, 0, 1
        while True:
            self._fill(i + 1, timeout)
            byte = self._buf[i]
            length += (byte & 0x7F) * mult
            mult *= 128
            i += 1
            if not byte & 0x80:
                break
            if i > 4:
                raise self._bad()
        if length > MAX_PACKET:  # only small commands come this way; refuse anything huge (5.0: more than its Maximum Packet Size)
            raise self._bad(TOO_LARGE, M("the broker sent a {n}-byte message; at most {max} is accepted", n=length, max=MAX_PACKET))
        self._fill(i + length, timeout)
        whole, self._buf = self._buf[:i + length], self._buf[i + length:]
        return whole[0], whole[i:]

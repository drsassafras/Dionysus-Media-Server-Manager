"""The app's own HTTPS (on unless the app's YAML says DIONYSUS_HTTPS: off): the web UI answered over TLS with a
certificate of the app's own making, for when there's no reverse proxy to do it.

The certificate and the authority that signs it are the shared library's (secureheaders.certificate: made with the
``openssl`` command, kept in the config folder's ``https``, the keys the owner's to read only). The authority signs for
the local network's names and addresses and nothing else, and its certificate (never its key) is what a browser's
computer is given to trust, once: ``/authority.crt``. The certificate is for every name the app knows it's reached by:
DIONYSUS_HTTPS_NAMES (comma-separated), DIONYSUS_URL's, and each address a signed-in browser has used (the app runs
in a container, so the NAS's own address is only known once a browser has come by it). It's made again when a new one
is learnt and a month before it ends, and served from then on without a restart.

The network's own domain (the router's: ``lan``, ``home``, ``starlit``…, from the container's /etc/resolv.conf, or from
the router's own answers where the NAS wasn't told it) is one the authority may sign under from its making, so the NAS's
name there (``truenas.starlit``, found by asking the network's DNS what the address a browser used is called: the router
asked straight where Docker's own resolver, which a container is given, has no answer) needs no new authority: opened by that name, the app is HTTPS a browser
trusts on a domain, which passkeys and notifications need. A device that isn't signed in yet may show the app the name
or address it opened it by (the trust page, before it's sent on to HTTPS): the certificate is made for the last few such
(MOST_SEEN), and only where the authority already signs for them, so no one on the network can make it start again.
Where the domain is learnt only after the authority was made, it's made again for it at once if it hasn't been handed
out yet (a fresh install); else System → Access offers it (Use truenas.starlit), as each device then trusts it again.

The NAS's own addresses (its LAN's and its tailnet's, IPv4 and IPv6: TrueNAS's interface.query, asked at most hourly) are
looked at every ASK_AGAIN, and one the certificate lacks is put in it (any local address is one the authority signs for: no
new authority). Tailscale's MagicDNS name for the NAS (``truenas-starlit.lyrebird-turtle.ts.net``: asked of Tailscale's
own resolver, TAILNET_DNS, for a tailnet address; or the name a signed-in browser used) is never signed unasked: System →
Access offers it (Use {name}), and the new authority then signs that one name and no other under ts.net. A bare name
(``truenas``, no domain) a browser used is offered the same way, never made unasked. System → Access's Ways in lists every
way in it knows of (ways): covered, one this authority signs for (Add), or one that needs a new authority (Use {name}).

The names found or told to use and the domains learnt are kept beside the certificate (LEARNT), so the first
certificate after a restart is for them already.

Only a domain the container was told (resolv.conf's search and domain lines: the network's own config) is signed whole
by the authority. A domain learnt from an answer (the router's name for an address) or a name a browser used is signed
name by name, exactly: an answer that said ``nas.com`` gets the authority ``nas.com`` and never all of ``.com``. No list
of public domains is needed for that, and none would stay right (a home network may use a real ending, such as .box).

Where it can't be made (no ``openssl``, a config folder that can't be written), the app answers plain HTTP as it did, and
says so: in the log, under Recent Events, and on System → Access."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import plistlib
import re
import secrets
import socket
import ssl
import struct
import threading
import time
import urllib.parse
import uuid

from . import envvar, secureheaders
from .i18n import M

log = logging.getLogger("dionysus")
RENEW_EVERY = 12 * 3600   # seconds between looks at whether the certificate nears its end
MOST_NAMES = 12           # the addresses kept that browsers have used (the newest): a certificate isn't a list without end
MOST_SEEN = 4             # the names and addresses devices not yet signed in showed (the trust page): the newest few
MOST_FOUND = 4            # the names the network's DNS gave for the addresses browsers used
SEEN_EVERY = 5            # seconds between names taken from devices not yet signed in (each makes the certificate again)
LEARNT = "learnt.json"     # beside the certificate: the names found or told to use, and the domains learnt (kept across restarts)
ASK_AGAIN = 600           # seconds before an address the network's DNS gave no name for is asked about again
DNS_WAIT = 2.0            # seconds the network's DNS server is given to answer
TAILNET = ipaddress.ip_network("100.64.0.0/10")         # Tailscale's addresses (as syncthing.TAILNET)
TAILNET6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")  # and its IPv6 ones
TAILNET_DNS = "100.100.100.100"   # Tailscale's own resolver (MagicDNS): what it calls a tailnet address
TAILNET_WAIT = 1.0        # seconds it's given to answer (none where the NAS runs no Tailscale, or the container can't reach it)
_EXT = re.compile(r"ExtServers:\s*\[([^\]]*)\]")
_NAME = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))*")
_NETS = [ipaddress.ip_network(n) for n in secureheaders.LOCAL_NETS]


def _host(raw: str) -> tuple[str, bool] | None:
    """``raw`` as a certificate takes it, and whether it's an address: (name, False), (address, True), or None for
    neither."""
    name = str(raw).strip().lower().strip("[]").rstrip(".")
    try:
        return str(ipaddress.ip_address(name.split("%")[0])), True
    except ValueError:
        return (name, False) if _NAME.fullmatch(name) and len(name) <= 253 else None


def tailnet(host: str) -> bool:
    """Whether ``host`` is a tailnet's: an address in Tailscale's ranges, or a MagicDNS name (machine.tailnet.ts.net)."""
    got = _host(host)
    if got is None:
        return False
    if not got[1]:
        return magicdns(got[0])
    ip = ipaddress.ip_address(got[0])
    return ip in (TAILNET if ip.version == 4 else TAILNET6)


def magicdns(name: str) -> bool:
    """Whether ``name`` is one machine's MagicDNS name (``truenas-starlit.lyrebird-turtle.ts.net``): never ts.net, nor
    a tailnet's own name under it, which would cover every machine on it."""
    return name.endswith(".ts.net") and name.count(".") == 3


def _offerable(name: str) -> bool:
    """Whether a name a signed-in browser used may be offered for the certificate (System → Access's Use {name}): a bare
    name (``truenas``), one on a one-word domain (the router's: ``truenas.starlit``), or a MagicDNS name. Not localhost,
    and no public name: anyone may point one at the NAS."""
    if name == "ts.net" or name.endswith(".ts.net"):   # (under ts.net, one machine's MagicDNS name only)
        return magicdns(name)
    return name != "localhost" and ("." not in name or "." not in name.split(".", 1)[1])


def asked() -> bool:
    """Whether the app answers HTTPS of its own: on unless the YAML turns it off (DIONYSUS_HTTPS: off, false, no or 0)."""
    return (envvar("HTTPS") or "").strip().lower() not in ("0", "off", "false", "no")


def network_domains(path: str = "/etc/resolv.conf") -> list[str]:
    """The local network's own domains, as the container was given them (resolv.conf's search and domain lines; one
    word each, as a router names its network: ``lan``, ``home``, ``starlit``). A domain of more words could be a public
    one, so it's left out."""
    out: list[str] = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                words = line.split()
                if words and words[0] in ("search", "domain"):
                    out += [w.lower().rstrip(".") for w in words[1:]]
    except OSError:
        return []
    return [d for d in dict.fromkeys(out) if d and "." not in d and _NAME.fullmatch(d)]


def name_servers(path: str = "/etc/resolv.conf") -> list[str]:
    """The local network's own DNS servers (the router's, as a rule): resolv.conf's, and the ones Docker's own resolver
    passes questions on to (its ExtServers note, where the container is given Docker's resolver in their place, which
    doesn't say what a network address is called). Local addresses only, this computer's own left out."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return []
    said = [w[1] for w in (line.split() for line in text.splitlines()) if len(w) > 1 and w[0] == "nameserver"]
    for m in _EXT.finditer(text):
        said += re.findall(r"[0-9A-Fa-f:.]{3,}", m.group(1))
    out = []
    for raw in said:
        got = _host(raw)
        if got and got[1] and not ipaddress.ip_address(got[0]).is_loopback and any(
                ipaddress.ip_address(got[0]) in net for net in _NETS if net.version == ipaddress.ip_address(got[0]).version):
            out.append(got[0])
    return list(dict.fromkeys(out))


def _dns_name(data: bytes, at: int) -> tuple[str, int]:
    """The name a DNS message has at ``at`` (its labels, or a pointer to them), and where what follows it starts."""
    labels: list[str] = []
    end, jumps = -1, 0
    while True:
        size = data[at]
        if size & 0xC0 == 0xC0:
            if jumps > 16:
                raise ValueError("a name that points round in a circle")
            if end < 0:
                end = at + 2
            at, jumps = ((size & 0x3F) << 8) | data[at + 1], jumps + 1
            continue
        if size == 0:
            return ".".join(labels), (end if end >= 0 else at + 1)
        labels.append(data[at + 1:at + 1 + size].decode("ascii"))
        if len(labels) > 127 or at + 1 + size > len(data):
            raise ValueError("a name past the message's end")
        at += 1 + size


def ptr(address: str, server: str, wait: float = DNS_WAIT, port: int = 53) -> str | None:
    """What the DNS server ``server`` calls ``address`` (its PTR record: the name a router gave the device it handed the
    address to), asked straight; None where it has no name or doesn't answer."""
    ask = secrets.randbits(16)
    question = b"".join(bytes([len(p)]) + p.encode("ascii") for p in ipaddress.ip_address(address).reverse_pointer.split(".")) + b"\0"
    message = struct.pack("!HHHHHH", ask, 0x0100, 1, 0, 0, 0) + question + struct.pack("!HH", 12, 1)
    try:
        with socket.socket(socket.AF_INET6 if ":" in server else socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(wait)
            sock.connect((server, port))
            sock.send(message)
            until = time.monotonic() + wait
            while True:
                data = sock.recv(4096)
                if len(data) >= 12 and struct.unpack("!H", data[:2])[0] == ask:
                    break
                if time.monotonic() > until:
                    return None
                sock.settimeout(max(0.05, until - time.monotonic()))
        _, flags, questions, answers = struct.unpack("!HHHH", data[:8])
        if not flags & 0x8000 or flags & 0x000F:
            return None
        at = 12
        for _ in range(questions):
            at = _dns_name(data, at)[1] + 4
        for _ in range(answers):
            at = _dns_name(data, at)[1]
            kind, _, _, size = struct.unpack("!HHIH", data[at:at + 10])
            if kind == 12:
                return _dns_name(data, at + 10)[0].lower().rstrip(".") or None
            at += 10 + size
    except (OSError, ValueError, IndexError, struct.error, UnicodeDecodeError):
        return None
    return None


def folder(config_dir: str) -> str:
    """Where the certificate, the authority and their keys are kept."""
    return os.path.join(config_dir, "https")


def said_names() -> list[str]:
    """The names the YAML gives: DIONYSUS_HTTPS_NAMES', and DIONYSUS_URL's host."""
    out = [n.strip() for n in (envvar("HTTPS_NAMES") or "").split(",") if n.strip()]
    proxied = urllib.parse.urlsplit(envvar("URL", "")).hostname
    return out + ([proxied] if proxied else [])


class Own:
    """The app's own HTTPS, for one config folder: what the server answers with now (current), made and kept fresh."""

    def __init__(self, config_dir: str, note=None, addresses=None):
        """For ``config_dir``; ``note(message, level)``: where what happens is said besides the log (Recent Events);
        ``addresses()``: the NAS's own addresses (app.host_addresses: its LAN's and tailnet's), asked every ASK_AGAIN."""
        self.folder = folder(config_dir)
        self._addresses = addresses or list
        self._own: list[str] = []      # (refresh_own: the NAS's own addresses, in the certificate)
        self.problem = ""          # why it's off, where it was asked for and couldn't be made
        self.names: list[str] = []  # what the certificate is for
        self._note = note or (lambda said, level="info": None)
        self._lock = threading.Lock()
        self._context = None
        self._hosts: list[str] = []
        self._seen: list[str] = []    # (see: what devices not yet signed in opened it by)
        self._found: list[str] = []   # (look_up: the names the network's DNS gives the addresses browsers used)
        self._asked: dict[str, float] = {}  # (the addresses asked about: when, or 0 for one a name was found for)
        self._seen_at = 0.0             # (when see last took a name: no one makes the certificate again and again)
        self.domains = network_domains()
        self._configured = list(self.domains)   # (the domains the container was told: the only ones signed whole, see renew)
        self.servers = name_servers()
        self.unsignable: list[str] = []   # (names the DNS gave that the authority doesn't sign for: System → Access offers a new one)
        self._given = True   # (see given)
        self.looked: dict[str, str] = {}   # (each address asked about: the name the network's DNS gave, or "" for none)
        self._kept: dict = {}   # (what's in LEARNT as last read or written: written again only when it changes)
        self._load()

    def _load(self) -> None:
        """The names the app was told to use or the network's DNS gave (found) and the domains learnt, as kept beside the
        certificate (LEARNT): the first certificate after a restart is for them already."""
        try:
            with open(os.path.join(self.folder, LEARNT), encoding="utf-8") as fh:
                said = json.load(fh)
        except (OSError, ValueError):
            return
        if not isinstance(said, dict):
            return
        found = [g[0] for g in (_host(n) for n in said.get("found") or [] if isinstance(n, str)) if g and not g[1]]
        domains = [d for d in said.get("domains") or [] if isinstance(d, str) and "." not in d and _NAME.fullmatch(d)]
        self._found = list(dict.fromkeys(found))[-MOST_FOUND:]
        self.domains = list(dict.fromkeys([*self.domains, *domains]))
        self._kept = {"found": self._found, "domains": domains}

    def _keep(self) -> None:
        """What _load reads, written where it changed (under the lock; from renew only, which a read never reaches:
        safewrites). The domains kept are the learnt ones, not those the container is told each start."""
        said = {"found": list(self._found), "domains": [d for d in self.domains if d not in network_domains()]}
        if said == self._kept:
            return
        try:
            os.makedirs(self.folder, mode=0o700, exist_ok=True)
            with open(os.path.join(self.folder, LEARNT + ".new"), "w", encoding="utf-8") as fh:
                json.dump(said, fh)
            os.replace(os.path.join(self.folder, LEARNT + ".new"), os.path.join(self.folder, LEARNT))
            self._kept = said
        except OSError as e:
            log.warning("HTTPS: the names learnt couldn't be kept (%s): after a restart they're learnt again", e)

    def current(self):
        """What the server answers a new connection with: the TLS context, or None (plain HTTP) where there's none."""
        return self._context

    def renew(self, hosts: list[str] | None = None) -> bool:
        """The certificate made, where it must be (``hosts``: the addresses browsers have used, when they've changed),
        and served from now on. Whether HTTPS is on after it."""
        with self._lock:
            if hosts is not None:
                self._hosts = list(hosts)[-MOST_NAMES:]
            # (a name a browser used that this authority doesn't sign for — a bare one, truenas — is offered, never made
            # unasked: System → Access's Use {name})
            hosts = []
            for host in self._hosts:
                got = _host(host)
                if got and (got[1] or self.signs(got[0])):
                    hosts.append(host)
                elif got and _offerable(got[0]) and got[0] not in self.unsignable:
                    self.unsignable = [*self.unsignable, got[0]][-MOST_FOUND:]
            try:
                made = secureheaders.certificate(self.folder, [*said_names(), *self._own, *hosts, *self._seen, *self._found], app="Dionysus",
                                                 suffixes=self._configured)   # (a domain learnt from an answer is never signed whole: its names one by one)
                if made["made"] or self._context is None:
                    self._context = secureheaders.context(made["cert"], made["key"])
            except (secureheaders.HttpsError, OSError, ValueError) as e:
                if str(e) != self.problem:
                    self.problem = str(e)
                    log.error("HTTPS (DIONYSUS_HTTPS) couldn't be set up: %s. The app answers plain HTTP.", e)
                    self._note(M("HTTPS (DIONYSUS_HTTPS) couldn’t be set up: {why}. The app answers plain HTTP.", why=str(e)), "warn")
                return self._context is not None
            self.problem, self.names = "", made["names"]
            self._keep()
            if "authority" in made["made"]:
                self._given = False   # (made just now: handed out to no one yet)
                log.info("HTTPS: a new authority was made (%s): each device trusts it once, from /authority.crt", made["authority"])
                self._note(M("HTTPS: a new certificate authority was made. Each device needs to trust it once: download it from [System → Access](/system#access)."), "info")
            if made["made"]:
                log.info("HTTPS: the certificate was made for %s", ", ".join(made["names"]))
            for left in made["left"]:
                log.warning("HTTPS: %s isn't a local address, so the certificate isn't for it (use a reverse proxy for a public one)", left)
        self.look_up([*self._own, *self._hosts, *self._seen])
        return True

    def refresh_own(self) -> None:
        """The NAS's own addresses asked again (addresses: TrueNAS's, kept an hour), its local ones kept (no loopback, no
        link-local), and the certificate made for any it lacks: the same authority signs for every local address."""
        try:
            said = list(self._addresses() or [])
        except Exception as e:  # noqa: BLE001 — (TrueNAS out of reach, say: the ones known are kept)
            log.info("HTTPS: the NAS's own addresses couldn't be read (%s)", e)
            return
        own = []
        for raw in said:
            got = _host(raw)
            if got and got[1] and got[0] not in own:
                ip = ipaddress.ip_address(got[0])
                if not ip.is_loopback and not ip.is_link_local and any(ip in net for net in _NETS if net.version == ip.version):
                    own.append(got[0])
        with self._lock:
            self._own = own
            missing = [a for a in own if a not in self.names]
        if missing:
            log.info("HTTPS: the NAS's own %s put in the certificate", ", ".join(missing))
            self.renew()

    def ways(self) -> list[dict]:
        """Every way into the app it knows of, for System → Access's Ways in: [{"host", "kind", "signs"}] — the NAS's
        own addresses and those browsers used (kind "lan" or "tailnet"), then names: the YAML's ("yaml"), the network's
        DNS's ("router"), Tailscale's MagicDNS ("magicdns"), and the others browsers used ("browser"). signs: whether this
        authority signs for it (Add puts it in the certificate); else Use {name} makes a new authority. Local addresses
        only, and no loopback. Reads only (System → Access's GET)."""
        said = [g[0] for g in (_host(n) for n in said_names()) if g]
        with self._lock:
            router = set(self.looked.values())
            hosts = [*self._own, *self._hosts, *self._seen, *said, *self.looked.values(), *self._found, *self.unsignable]
        addresses, names, done = [], [], set()
        for raw in hosts:
            got = _host(raw) if raw else None
            if not got or got[0] in done or got[0] == "localhost":
                continue
            if got[1]:
                ip = ipaddress.ip_address(got[0])
                if ip.is_loopback or ip.is_link_local or not self.signs(got[0]):
                    continue
                kind = "tailnet" if tailnet(got[0]) else "lan"
            else:
                kind = "magicdns" if magicdns(got[0]) else "yaml" if got[0] in said else "router" if got[0] in router else "browser"
            done.add(got[0])
            (addresses if got[1] else names).append({"host": got[0], "kind": kind, "signs": self.signs(got[0])})
        return addresses + names

    def permitted(self) -> list[str]:
        """What the authority signs under (its name constraints, as kept beside it): [] where there's none yet."""
        try:
            with open(os.path.join(self.folder, "https.json"), encoding="utf-8") as fh:
                said = json.load(fh)
        except (OSError, ValueError):
            return []
        return [str(p) for p in (said.get("permitted") or [])] if isinstance(said, dict) else []

    def signs(self, host: str) -> bool:
        """Whether the authority there now signs for ``host``: a local address, or a name it may sign under."""
        got = _host(host)
        if got is None:
            return False
        if got[1]:
            ip = ipaddress.ip_address(got[0])
            return any(ip in net for net in _NETS if net.version == ip.version)
        return any(got[0] == p or got[0].endswith("." + p) for p in self.permitted())

    def see(self, host: str) -> bool:
        """``host`` (a name or address, no port), what a device not yet signed in opened the app by (the trust page asks):
        the certificate made for it too, among the newest MOST_SEEN such, where the authority already signs for it, and
        one every SEEN_EVERY seconds at most (each makes the certificate again). Whether the certificate is for it now."""
        got = _host(host)
        if got is None or not self.signs(got[0]):
            return False
        if got[0] in self.names:
            return True
        with self._lock:
            if time.monotonic() - self._seen_at < SEEN_EVERY:
                return False
            self._seen_at = time.monotonic()
            self._seen = [h for h in self._seen if h != got[0]][-(MOST_SEEN - 1):] + [got[0]]
        self.renew()
        return got[0] in self.names

    def look_up(self, hosts: list[str]) -> None:
        """The network's DNS asked what each address of ``hosts`` is called (in the background; one it gave no name for
        asked again after ASK_AGAIN): a name the authority signs for is put in the certificate (the NAS's name on the
        router's domain: HTTPS on a domain). The domain such a name is on is the network's own (``truenas.starlit``:
        ``starlit``), where the container wasn't told it. A name the authority doesn't sign for makes a new authority
        that does where no device has been given this one yet (given); else it's kept to say (unsignable), for
        System → Access to offer a new one (remake)."""
        ask = []
        now = time.monotonic()
        with self._lock:
            for host in hosts:
                got = _host(host)
                if got and got[1] and not ipaddress.ip_address(got[0]).is_loopback:
                    when = self._asked.get(got[0])
                    if when is None or (when and now - when > ASK_AGAIN):
                        self._asked[got[0]] = now
                        ask.append(got[0])
        if ask:
            threading.Thread(target=self._look_up, args=(ask,), daemon=True).start()

    def _name_of(self, address: str) -> str | None:
        """What the network's DNS calls ``address``: a tailnet address asked of Tailscale's resolver first (TAILNET_DNS:
        its MagicDNS name), then asked the usual way, then of its DNS servers straight (Docker's own resolver, which a
        container is given, doesn't say what a network address is called)."""
        if tailnet(address):
            name = ptr(address, TAILNET_DNS, TAILNET_WAIT)
            if name:
                return name
        try:
            name = socket.gethostbyaddr(address)[0].lower().rstrip(".")
            got = _host(name)
            if got and not got[1] and "." in name:   # (a name with a domain: not the address said back, nor a bare word)
                return name
        except (OSError, UnicodeError):
            pass
        for server in self.servers:
            name = ptr(address, server)
            if name:
                return name
        return None

    def _look_up(self, addresses: list[str]) -> None:
        found = []
        for address in addresses:
            name = self._name_of(address)
            got = _host(name) if name else None
            if not name or not got or got[1] or "." not in name:   # (a name with a domain, not an address said back)
                self.looked[address] = ""
                log.info("HTTPS: the network's DNS (%s) has no name for %s; asked again in %d minutes",
                         ", ".join(["the container's resolver", *self.servers]), address, ASK_AGAIN // 60)
                continue
            self.looked[address] = name
            log.info("HTTPS: the network's DNS calls %s %s", address, name)
            found.append(name)
            with self._lock:
                self._asked[address] = 0
        learnt = [n.split(".", 1)[1] for n in found if "." not in n.split(".", 1)[1]]
        with self._lock:
            learnt = [d for d in dict.fromkeys(learnt) if d not in self.domains]   # (new ones only)
            self.domains = [*self.domains, *learnt]
        good = [n for n in found if self.signs(n)]
        bad = [n for n in found if n not in good]
        with self._lock:
            self.unsignable = list(dict.fromkeys([*self.unsignable, *bad]))[-MOST_FOUND:]
            fresh = [n for n in good if n not in self._found]
            self._found = (self._found + fresh)[-MOST_FOUND:]
            missing = [n for n in good if n not in self.names]
        # (one on the network's own domain is made at once where no device has this authority yet; a MagicDNS name, or
        # another, only ever by System → Access's Use {name})
        if [n for n in bad if "." in n and "." not in n.split(".", 1)[1]] and not self.given():
            self.remake()
        elif fresh or missing or learnt:   # (a name to add, or a domain to keep: the certificate made, at once)
            self.renew()

    def offer(self, host: str) -> None:
        """``host``, a name the browser of someone signed in reached the app by (``truenas.starlit``; a bare ``truenas``;
        Tailscale's ``truenas-starlit.lyrebird-turtle.ts.net``: _offerable): one the authority doesn't sign for is kept
        to say (unsignable), so System → Access offers a new authority for it (remake) — where the network's DNS gave no
        name, this is how it's learnt. Only offered, never made unasked: anyone may point a name at the NAS. One the
        authority already signs for (after a restart, or a Use truenas.starlit before it) is put in the certificate, as
        the trust page's see does, and kept (LEARNT)."""
        got = _host(host)
        if not got or got[1] or not _offerable(got[0]):
            return
        if self.signs(got[0]):   # (one the authority signs for, after a restart say: the certificate made for it too)
            if got[0] not in self.names:
                with self._lock:
                    self._found = [*[n for n in self._found if n != got[0]], got[0]][-MOST_FOUND:]
                self.renew()
            return
        with self._lock:
            if got[0] not in self.unsignable:
                self.unsignable = [*self.unsignable, got[0]][-MOST_FOUND:]

    def remake(self, name: str = "") -> bool:
        """A new authority, for the names the network's DNS gave that this one doesn't sign for (unsignable) and under
        the network's domain: each device trusts it once again. Whether the certificate is for them now. ``name``
        (System → Access's Use {name} and Add): one this authority signs for already (a name, or an address) is put in
        the certificate, no new authority made; one it doesn't, that was offered (unsignable: a MagicDNS name, a bare
        one), gets a new authority whose name constraints add that one name exactly (never ts.net, nor the tailnet's
        own name), with all the rest kept."""
        got = _host(name) if name else None
        if got and self.signs(got[0]):
            if got[0] not in self.names:
                with self._lock:
                    if got[1]:
                        self._own = [*[a for a in self._own if a != got[0]], got[0]]
                    else:
                        self._found = [*[n for n in self._found if n != got[0]], got[0]][-MOST_FOUND:]
                self.renew()
            return got[0] in self.names
        with self._lock:
            if got:
                if got[1] or got[0] not in self.unsignable:
                    return False
                names = [got[0]]
            else:
                names = [n for n in self.unsignable if "." in n and "." not in n.split(".", 1)[1]]   # (on a one-word domain only)
            if not names:
                return False
            self._found = [*[n for n in self._found if n not in names], *names][-MOST_FOUND:]
        self.renew()
        with self._lock:
            self.unsignable = [n for n in self.unsignable if n not in self.names]
        return all(n in self.names for n in names)

    def given(self) -> bool:
        """Whether this authority may be trusted somewhere already: it wasn't made by this run of the app, or since it was
        its certificate was handed out (/authority.crt) or a device seen trusting it (the trust page's probe). Kept in
        memory only (a read that hands it out writes nothing: safewrites), so after a restart every authority counts as
        given."""
        return self._given

    def give(self) -> None:
        """This authority marked as handed out: from now on a new one is made only when asked (System → Access)."""
        self._given = True

    def fingerprint(self) -> str:
        """The authority's SHA-256 fingerprint (AB:CD:…), what a careful person compares before trusting it: "" where there's none."""
        body = self.authority()
        if body is None:
            return ""
        try:
            der = ssl.PEM_cert_to_DER_cert(body.decode("ascii"))
        except (ValueError, UnicodeDecodeError):
            return ""
        return ":".join(f"{b:02X}" for b in hashlib.sha256(der).digest())

    def profile(self) -> bytes | None:
        """The authority as an Apple configuration profile (iPhone, iPad, Mac: installed from Settings), or None."""
        body = self.authority()
        if body is None:
            return None
        der = ssl.PEM_cert_to_DER_cert(body.decode("ascii"))
        tag = hashlib.sha256(der).hexdigest()
        inner = {"PayloadType": "com.apple.security.root", "PayloadVersion": 1, "PayloadContent": der,
                 "PayloadIdentifier": f"dionysus.authority.{tag[:16]}.cert", "PayloadUUID": str(uuid.uuid5(uuid.NAMESPACE_URL, "dionysus-cert:" + tag)).upper(),
                 "PayloadDisplayName": "Dionysus local authority"}
        return plistlib.dumps({"PayloadType": "Configuration", "PayloadVersion": 1, "PayloadContent": [inner],
                               "PayloadIdentifier": f"dionysus.authority.{tag[:16]}", "PayloadUUID": str(uuid.uuid5(uuid.NAMESPACE_URL, "dionysus-profile:" + tag)).upper(),
                               "PayloadDisplayName": "Dionysus local authority",
                               "PayloadDescription": "Lets this device trust Dionysus’s HTTPS on your local network. It can’t sign for any other site."})

    def authority(self) -> bytes | None:
        """The authority's certificate, as a browser's computer is given it (never a key); None where there's none."""
        try:
            with open(os.path.join(self.folder, "authority.crt"), "rb") as fh:
                body = fh.read()
        except OSError:
            return None
        return body if b"PRIVATE KEY" not in body and b"BEGIN CERTIFICATE" in body else None

    def keep_fresh(self, stop: threading.Event) -> None:
        """Until ``stop``: the certificate looked at twice a day, and made again a month before it ends; and at once and
        every ASK_AGAIN, the NAS's own addresses read again (refresh_own: one the certificate lacks put in it), and the
        network's DNS asked again about the addresses it had no name for (look_up)."""
        last = time.monotonic()
        self.refresh_own()
        while not stop.wait(ASK_AGAIN):
            self.refresh_own()
            if time.monotonic() - last >= RENEW_EVERY:
                last = time.monotonic()
                self.renew()
            else:
                self.look_up([*self._own, *self._hosts, *self._seen])

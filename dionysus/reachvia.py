"""Which service an address of a media server is reached through (Cloudflare's proxy, a Tailscale tailnet, the home
network, or straight over the internet) and what to look at when the server isn't reached there.

A light that tries addresses (App._urls_light, App._lan_light) gives each one it tried as an item of its "each":
{"url", "via", "why", "advice", "status"}, which the page draws under the light with a light of its own and the service's
logo (app.js BRANDS)."""

import ipaddress
import re
import socket
import urllib.parse
from collections.abc import Mapping
from email.message import Message

from . import howto
from .i18n import M

# Cloudflare's own addresses (cloudflare.com/ips): a name that resolves to one of them is proxied by Cloudflare, whatever
# the answer's headers say (a timeout has none)
CLOUDFLARE_NETS = tuple(ipaddress.ip_network(n) for n in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18",
    "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32"))
# the ports Cloudflare's proxy passes on (any other port on a proxied name never reaches the server behind it)
CLOUDFLARE_PORTS = frozenset((80, 8080, 8880, 2052, 2082, 2086, 2095, 443, 2053, 2083, 2087, 2096, 8443))
TAILNET = ipaddress.ip_network("100.64.0.0/10")  # Tailscale's range (as syncthing.TAILNET)

# how a web browser asks (as a current Chrome does), to learn whether Cloudflare lets a browser through where it turned
# this app away (PlexClient.identity(browser=True))
BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
# Cloudflare's own error numbers, on the page it answers with instead of the server, by what turned the request away
# (developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-1xxx-errors/)
CLOUDFLARE_BLOCKS = {1005: "address", 1006: "address", 1007: "address", 1008: "address", 1009: "country", 1010: "signature",
                     1012: "address", 1015: "rate", 1020: "rule"}
_ERROR_NUMBER = re.compile(rb"(?:error code:?\s*|cf-error-code\">\s*)(1\d{3})\b", re.IGNORECASE)

# each service's name as the page says it (its logo is app.js BRANDS[via], where there's one)
SERVICES = {"cloudflare": M("Cloudflare"), "tailscale": M("Tailscale"), "lan": M("Home network"), "internet": M("Internet (direct)")}


def edge(headers: Mapping[str, str] | Message | None) -> str:
    """What answered in front of the server, told by an answer's ``headers``: "cloudflare" (its Server header or a CF-RAY),
    else "" — also when the server's own answer only passed through it (Plex's X-Plex-Protocol header)."""
    if not headers or headers.get("X-Plex-Protocol") or headers.get("x-plex-protocol"):
        return ""
    server = str(headers.get("Server") or headers.get("server") or "").lower()
    if server.startswith("cloudflare") or headers.get("CF-RAY") or headers.get("cf-ray"):
        return "cloudflare"
    return ""


def block(headers: Mapping[str, str] | Message | None, body: bytes = b"") -> str:
    """Why Cloudflare turned a request away, told by its answer (``headers`` and the first of its ``body``): its error number
    ("1010", read from its error page), "challenge" (a page only a browser passes: its cf-mitigated header), "access" (its
    Access sign-in), else ""."""
    if headers and str(headers.get("cf-mitigated") or headers.get("CF-Mitigated") or "").lower() == "challenge":
        return "challenge"
    found = _ERROR_NUMBER.search(body or b"")
    if found:
        return found.group(1).decode()
    if b"cloudflareaccess.com" in (body or b""):
        return "access"
    return ""


def _addresses(host: str) -> list:
    """``host``'s addresses: itself when it is one, else what it resolves to (none when it doesn't)."""
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        pass
    try:
        found = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return []
    out = []
    for info in found:
        try:
            ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        except ValueError:
            continue
        if ip not in out:
            out.append(ip)
    return out


def service(url: str, seen: str = "") -> str:
    """The service ``url`` goes through: "cloudflare" (``seen`` in its answer, or its name resolving to Cloudflare),
    "tailscale" (a tailnet address or MagicDNS name), "lan" (a private address), else "internet"."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if seen == "cloudflare":
        return "cloudflare"
    if host.endswith(".ts.net"):
        return "tailscale"
    ips = _addresses(host)
    if any(any(ip in net for net in CLOUDFLARE_NETS if net.version == ip.version) for ip in ips):
        return "cloudflare"
    if any(ip.version == 4 and ip in TAILNET for ip in ips):
        return "tailscale"
    if host == "localhost" or (ips and all(ip.is_private or ip.is_loopback or ip.is_link_local for ip in ips)):
        return "lan"
    return "internet"


def _turned_away(host: str, code_text: str, why: str, browser: bool | None) -> list[M]:
    """What to look at when Cloudflare turned a request for ``host`` away (HTTP ``code_text``): told by ``why`` (block: its
    error number, "challenge", "access" or ""), and by whether a web browser gets through there (``browser``; None: not asked)."""
    kind = CLOUDFLARE_BLOCKS.get(int(why), "") if why.isdigit() else why
    out = [M("A web browser gets through to {host}, but Cloudflare turned this check away before it reached the server (HTTP {code}): it tells them apart, so look at what it checks.", host=host, code=code_text)] if browser else []
    if kind == "signature":
        return out + [M("Cloudflare’s Browser Integrity Check turned it away by its User-Agent (error {n}): browsers and Plex’s apps get through, but scripts and some players don’t.", n=why),
                      howto.say("cloudflare.browser_check", host=host),
                      howto.say("cloudflare.events")]
    if kind == "rule":
        return out + [M("One of your security rules blocked it (error {n}).", n=why),
                      howto.say("cloudflare.events"),
                      howto.say("cloudflare.waf_skip", host=host)]
    if kind in ("address", "country"):
        return out + [M("Cloudflare blocks the address, network or country this check comes from (error {n}).", n=why),
                      howto.say("cloudflare.ip_rules", host=host),
                      howto.say("cloudflare.events")]
    if kind == "rate":
        return out + [M("A rate limiting rule held it back (error {n}).", n=why),
                      howto.say("cloudflare.events"),
                      howto.say("cloudflare.waf_skip", host=host)]
    if kind == "challenge":
        return out + [M("Cloudflare asked for a challenge only a browser can pass: Bot Fight Mode, or a rule set to challenge, stops media players too."),
                      howto.say("cloudflare.bot_fight"),
                      howto.say("cloudflare.waf_skip", host=host),
                      howto.say("cloudflare.events")]
    if kind == "access":
        return out + [howto.say("cloudflare.access_bypass", host=host)]
    lead = [] if browser else [M("Cloudflare turned the request away before it reached the server (HTTP {code}): a browser passes its checks, but media players and this check don’t.", code=code_text)]
    return out + lead + [howto.say("cloudflare.events"),
                         howto.say("cloudflare.bot_fight"),
                         howto.say("cloudflare.browser_check", host=host),
                         howto.say("cloudflare.waf_skip", host=host),
                         howto.say("cloudflare.access_bypass", host=host),
                         howto.say("cloudflare.dns_only", host=host)]


def advice(via: str, url: str, code: int = 0, block: str = "", browser: bool | None = None) -> list[M]:
    """What to look at when ``url``, through ``via``, didn't answer as the server: ``code`` the HTTP status something
    answered with (0: nothing answered); ``block`` why Cloudflare turned it away, as its answer said (block()), and
    ``browser`` whether a web browser gets through there (None: not asked)."""
    u = urllib.parse.urlsplit(url)
    host, number = u.hostname or "", u.port or (443 if u.scheme == "https" else 80)
    port, code_text = str(number), str(code)  # (as written: never "32,400")
    if via == "cloudflare":
        out = []
        if number not in CLOUDFLARE_PORTS:
            out.append(howto.say("cloudflare.ports", port=port, host=host))
        if code in (401, 403, 429):
            out += _turned_away(host, code_text, block, browser)
        elif code >= 500:
            out += [M("Cloudflare answered, but the server behind it didn’t (HTTP {code}).", code=code_text),
                    howto.say("cloudflare.origin"),
                    howto.say("cloudflare.ssl_mode")]
        elif code:
            out.append(M("Cloudflare passed the request on, but got HTTP {code}: check the origin rule or tunnel sends {host} to the server’s port.", code=code_text, host=host))
        else:
            out += [howto.say("cloudflare.dns_record", host=host),
                    howto.say("cloudflare.tunnel")]
        return out
    if via == "tailscale":
        if code:
            return [M("Something answered on the tailnet address with HTTP {code}, not the server: check nothing else is on port {port}.", code=code_text, port=port)]
        return [howto.say("tailscale.status"),
                howto.say("tailscale.acls", port=port),
                M("If the server runs in a container, publish port {port} on every address of the host, or use host networking, so it answers on the tailnet address too.", port=port),
                M("Check the NAS’s firewall lets port {port} in on the tailscale0 interface.", port=port)]
    if via == "lan":
        if code:
            return [M("Something answered at {host} with HTTP {code}, not the server: check nothing else is on port {port}.", host=host, code=code_text, port=port)]
        return [M("If the server runs in a container, publish port {port} on every address of the host, so it answers on {host}.", port=port, host=host),
                howto.say("plex.check_interface"),
                M("Check no firewall on the NAS or the router blocks port {port}.", port=port)]
    if code in (401, 403):
        return [M("Something in front of the server refused (HTTP {code}): a reverse proxy’s access rules or an address allowlist. Let /identity and the server’s paths through.", code=code_text)]
    if code:
        return [M("Something answered at {host} with HTTP {code}, not the server: check the reverse proxy in front of it sends {host} to the server’s port.", host=host, code=code_text)]
    return [M("Check {host}’s DNS points at your home’s public address.", host=host),
            howto.say("plex.remote_access", port=port),
            M("If your provider shares one public address among its customers (CGNAT), port forwarding can’t work: use Tailscale or a Cloudflare Tunnel instead.")]


def item(url: str, why, code: int = 0, seen: str = "", status: str = "warn", block: str = "", browser: bool | None = None) -> dict:
    """One address a light tried, as its "each" gives it: {"url", "via", "service", "why", "advice", "status"} — ``status``
    its own light ("ok" reached, "warn" not reached, "fail" not this server); one reached has nothing to check. ``block``
    and ``browser``: why Cloudflare turned it away and whether a browser gets through (advice)."""
    via = service(url, seen)
    return {"url": url, "via": via, "service": SERVICES[via], "why": why, "advice": [] if status == "ok" else advice(via, url, code, block, browser), "status": status}

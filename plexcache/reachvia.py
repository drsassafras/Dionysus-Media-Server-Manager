"""Which service an address of a media server is reached through (Cloudflare's proxy, a Tailscale tailnet, the home
network, or straight over the internet) and what to look at when the server isn't reached there.

A light that tries addresses (App._urls_light, App._lan_light) gives each one it tried as an item of its "each":
{"url", "via", "why", "advice", "status"}, which the page draws under the light with a light of its own and the service's
logo (app.js BRANDS)."""

import ipaddress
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

# each service's name as the page says it (its logo is app.js BRANDS[via], where there's one)
SERVICES = {"cloudflare": M("Cloudflare"), "tailscale": M("Tailscale"), "lan": M("Home network"), "internet": M("Internet (direct)")}


def edge(headers: Mapping[str, str] | Message | None) -> str:
    """What answered in front of the server, told by an answer's ``headers``: "cloudflare" (its Server header or a CF-RAY),
    else ""."""
    if not headers:
        return ""
    server = str(headers.get("Server") or headers.get("server") or "").lower()
    if server.startswith("cloudflare") or headers.get("CF-RAY") or headers.get("cf-ray"):
        return "cloudflare"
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


def advice(via: str, url: str, code: int = 0) -> list[M]:
    """What to look at when ``url``, through ``via``, didn't answer as the server: ``code`` the HTTP status something
    answered with (0: nothing answered)."""
    u = urllib.parse.urlsplit(url)
    host, number = u.hostname or "", u.port or (443 if u.scheme == "https" else 80)
    port, code_text = str(number), str(code)  # (as written: never "32,400")
    if via == "cloudflare":
        out = []
        if number not in CLOUDFLARE_PORTS:
            out.append(howto.say("cloudflare.ports", port=port, host=host))
        if code in (401, 403, 429):
            out += [M("Cloudflare turned the request away before it reached the server (HTTP {code}): a browser passes its checks, but media players and this check don’t.", code=code_text),
                    howto.say("cloudflare.events"),
                    howto.say("cloudflare.bot_fight"),
                    howto.say("cloudflare.waf_skip", host=host),
                    howto.say("cloudflare.access_bypass", host=host),
                    howto.say("cloudflare.dns_only", host=host)]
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


def item(url: str, why, code: int = 0, seen: str = "", status: str = "warn") -> dict:
    """One address a light tried, as its "each" gives it: {"url", "via", "service", "why", "advice", "status"} — ``status``
    its own light ("ok" reached, "warn" not reached, "fail" not this server); one reached has nothing to check."""
    via = service(url, seen)
    return {"url": url, "via": via, "service": SERVICES[via], "why": why, "advice": [] if status == "ok" else advice(via, url, code), "status": status}

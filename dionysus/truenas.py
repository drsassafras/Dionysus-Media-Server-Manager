"""Read-only TrueNAS API access over its JSON-RPC 2.0 WebSocket API.

Only ``query``-style methods are called. The app never changes anything on
the NAS.
"""

import itertools
import json
import urllib.parse

from .i18n import M
from .wsclient import WebSocket, WebSocketError


class TrueNASError(Exception):
    """A TrueNAS API call that failed."""


# Every call the app makes, by what it's for: the names TrueNAS has given it over the versions, the first
# that this TrueNAS knows used. Checked against core.get_methods when TrueNAS is connected (known_methods,
# missing_methods: Health says what a TrueNAS release hasn't got), and against the middleware's source on
# GitHub every week (dev/truenas_api.py), so a rename shows before it reaches a release.
METHODS = {
    "signing in": ("auth.login_with_api_key",),
    "the TrueNAS version": ("system.version",),
    "the host's id": ("system.host_id",),
    "the host's interfaces": ("interface.query",),
    "the pool's layout and cache devices": ("pool.query",),
    "the cache devices' sizes": ("disk.query",),
    "a dataset's settings": ("zfs.dataset.query", "pool.dataset.query"),  # (zfs.dataset.* went in 25.10; pool.dataset.query has them too)
    "the apps and their containers": ("app.query",),
    "an update: pulling the image": ("app.pull_images",),
    "an update: restarting the app": ("app.redeploy",),
    "a Child Dataset: stopping the apps that use the folder": ("app.stop",),
    "a Child Dataset: starting them again": ("app.start",),
    "an update: the image pulled": ("app.image.query",),
    "the periodic snapshot tasks": ("pool.snapshottask.query",),
    "the snapshots of a dataset": ("pool.snapshot.query", "zfs.snapshot.query"),  # (pool.snapshot.* from 25.04, zfs.snapshot.* before)
    "taking a snapshot": ("pool.snapshot.create", "zfs.snapshot.create"),
    "deleting a snapshot the app took": ("pool.snapshot.delete", "zfs.snapshot.delete"),
    "rolling a dataset back to a snapshot": ("pool.snapshot.rollback", "zfs.snapshot.rollback"),
    "the list of calls itself": ("core.get_methods",),
}


def missing_methods(known) -> dict:
    """What the app can't do on a TrueNAS that knows the methods ``known``: {what: the names tried}, for
    every call none of whose names is there."""
    have: set[str] = set(known or ())
    return {what: names for what, names in METHODS.items() if not any(n in have for n in names)}


def bracket(host: str) -> str:
    """A host as it goes in a URL (an IPv6 address in brackets)."""
    return f"[{host}]" if ":" in host and not host.startswith("[") else host


def runs(app: dict, word: str) -> bool:
    """Whether a TrueNAS app (app.query) runs the software ``word`` names ("syncthing", "audiobookshelf"): named for it,
    or one of its images is."""
    wl = app.get("active_workloads") or {}
    names = [app.get("name"), app.get("id"), (app.get("metadata") or {}).get("name"), (app.get("metadata") or {}).get("title")]
    names += list(wl.get("images") or []) + [c.get("image") for c in wl.get("container_details") or [] if isinstance(c, dict)]
    return any(word in str(n or "").lower() for n in names)


def app_urls(app: dict, tn_host: str, skip: tuple[int, ...] = (), first: int = 0) -> list[str]:
    """A TrueNAS app's web addresses on the TrueNAS host: its portals (TrueNAS's Web UI link, the port and scheme its own
    settings give), then each TCP port it publishes, but those whose port inside its container is in ``skip`` — the one
    inside at ``first`` before the others. "This host" in either is ``tn_host``."""
    out: list[str] = []
    for link in (app.get("portals") or {}).values():
        try:
            u = urllib.parse.urlsplit(str(link))
            port = u.port
        except ValueError:
            continue
        if u.scheme not in ("http", "https") or not port:
            continue
        host = u.hostname or ""
        if host in ("", "0.0.0.0", "::", "localhost", "127.0.0.1", "::1"):  # (TrueNAS's "this host")
            host = tn_host
        out.append(f"{u.scheme}://{bracket(host)}:{port}")
    ports: list[tuple[int, str]] = []
    for up in (app.get("active_workloads") or {}).get("used_ports") or []:
        try:
            inside = int(up.get("container_port") or 0)
        except (TypeError, ValueError):
            continue
        if str(up.get("protocol") or "tcp").lower() != "tcp" or inside in skip:
            continue
        for h in up.get("host_ports") or []:
            if h.get("host_port"):
                ip = str(h.get("host_ip") or "")
                host = tn_host if ip in ("", "0.0.0.0", "::") else ip
                ports.append((0 if first and inside == first else 1, f"http://{bracket(host)}:{int(h['host_port'])}"))
    return out + [u for _, u in sorted(ports, key=lambda p: p[0])]


def app_volumes(app: dict) -> list[dict]:
    """A TrueNAS app's host folders mounted into its containers: [{"source" (on the host), "target" (in its container),
    "propagation"}] — from its YAML (app.query's config: every service's volumes, the long form or the short
    source:target[:options]), else from what its running containers have (active_workloads.volumes: none while it's
    stopped). Volumes with no host folder (a named volume, a tmpfs) are left out."""
    out: list[dict] = []
    for svc in ((app.get("config") or {}).get("services") or {}).values():
        for v in (svc or {}).get("volumes") or []:
            if isinstance(v, dict) and v.get("target"):
                if str(v.get("type") or "bind") == "bind" and str(v.get("source") or "").startswith("/"):
                    out.append({"source": str(v["source"]), "target": str(v["target"]),
                                "propagation": str((v.get("bind") or {}).get("propagation") or "")})
            elif isinstance(v, str) and ":" in v:
                parts = v.split(":")
                opts = parts[2].split(",") if len(parts) > 2 else []
                if parts[0].startswith("/"):
                    out.append({"source": parts[0], "target": parts[1],
                                "propagation": next((o for o in opts if o.endswith(("slave", "shared", "private"))), "")})
    if out or app.get("config"):
        return out
    for v in (app.get("active_workloads") or {}).get("volumes") or []:
        if isinstance(v, dict) and str(v.get("source") or "").startswith("/"):
            out.append({"source": str(v["source"]), "target": str(v.get("destination") or v.get("target") or ""), "propagation": ""})
    return out


def mounts_folder(app: dict, folder: str) -> bool:
    """Whether a TrueNAS app has the host folder ``folder`` in its containers: one of its volumes is the folder, a folder
    above it, or one inside it (app_volumes)."""
    folder = folder.rstrip("/")
    if not folder:
        return False

    def under(path: str, top: str) -> bool:
        return path == top or path.startswith(top + "/")
    return any(under(folder, src) or under(src, folder) for src in (v["source"].rstrip("/") or "/" for v in app_volumes(app)))


def ws_url(url: str) -> str:
    """The API's WebSocket address for a TrueNAS address, refusing anything but HTTPS."""
    u = urllib.parse.urlparse(url if "://" in url else "https://" + url)
    if u.scheme != "https":
        # TrueNAS revokes API keys that are sent over unencrypted connections.
        raise TrueNASError(M("Use an https:// address for TrueNAS. API keys sent over plain http get revoked by TrueNAS."))
    return urllib.parse.urlunparse(("wss", u.netloc, "/api/current", "", "", ""))


def cert_fingerprint(url: str, timeout: float = 5) -> str:
    """The SHA-256 of the certificate TrueNAS's web UI presents at ``url`` (hex), read with no key; "" when nothing answers.
    The host's id (host_id) is the identity to prefer: the certificate is regenerated more often."""
    from .tlspin import fingerprint
    return fingerprint(url, timeout)


def probe(url: str, timeout: float = 5) -> bool:
    """True if a TrueNAS API answers at ``url`` (no API key needed)."""
    try:
        ws = WebSocket(ws_url(url), verify_tls=False, timeout=timeout)
    except (WebSocketError, TrueNASError):
        return False
    try:
        ws.send_text(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "system.version", "params": []}))
        reply = json.loads(ws.recv_text())
        return reply.get("jsonrpc") == "2.0"
    except (WebSocketError, ValueError, OSError):
        return False
    finally:
        ws.close()


class TrueNASClient:
    """A client for TrueNAS's JSON-RPC API, over a WebSocket."""
    def __init__(self, url: str, api_key: str, verify_tls: bool = False, timeout: float = 20, tls=None):
        """``tls``: the context the connection is verified with (tlspin, through App.truenas: the pin, or full
        verification); without one, ``verify_tls`` as before (False: unverified — tests and probes only)."""
        if not url or not api_key:
            raise TrueNASError(M("TrueNAS address and API key are not set"))
        self._ids = itertools.count(1)
        try:
            self.ws = WebSocket(ws_url(url), verify_tls=verify_tls, timeout=timeout, context=tls)
        except WebSocketError as e:
            raise TrueNASError(M("Can’t connect to TrueNAS: {why}", why=str(e))) from None
        try:
            ok = self.call("auth.login_with_api_key", [api_key])
        except TrueNASError:
            self.close()
            raise
        if ok is not True:
            self.close()
            raise TrueNASError(M("TrueNAS rejected the API key"))

    def call(self, method: str, params: list | None = None):
        """An API method called: its result, raising TrueNASError on an error."""
        msg_id = next(self._ids)
        try:
            self.ws.send_text(json.dumps({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or []}))
            while True:
                reply = json.loads(self.ws.recv_text())
                if reply.get("id") != msg_id:
                    continue  # notifications/events
                if reply.get("error"):
                    err = reply["error"]
                    detail = (err.get("data") or {}).get("reason") or err.get("message") or str(err)
                    raise TrueNASError(M("{method} failed: {why}", method=method, why=str(detail)))
                return reply.get("result")
        except WebSocketError as e:
            raise TrueNASError(M("TrueNAS connection problem: {why}", why=str(e))) from None
        except ValueError:
            raise TrueNASError(M("TrueNAS sent a reply that isn’t JSON")) from None

    def close(self) -> None:
        """The connection closed."""
        self.ws.close()

    def __enter__(self):
        """The client, as a context."""
        return self

    def __exit__(self, *exc):
        """The connection closed on leaving the context."""
        self.close()

    # ------------------------------------------------------------- queries
    def version(self) -> str:
        """TrueNAS's version, or "" where it can't be had."""
        try:
            return str(self.call("system.version"))
        except TrueNASError:
            return ""

    def addresses(self) -> list[str]:
        """Every address on the host's interfaces (interface.query: what's configured, and what's up), IPv4 and IPv6,
        Tailscale's among them (where TrueNAS lists tailscale0)."""
        try:
            rows = self.call("interface.query") or []
        except TrueNASError:
            return []
        out: list[str] = []
        for r in rows:
            for alias in list(r.get("aliases") or []) + list(((r.get("state") or {}).get("aliases")) or []):
                if str(alias.get("type") or "").upper() in ("INET", "INET6") and alias.get("address") and alias["address"] not in out:
                    out.append(str(alias["address"]))
        return out

    def networks(self) -> list[str]:
        """The networks the host's interfaces are on (interface.query: each address with its netmask, a prefix length),
        as "address/prefix", IPv4 and IPv6; an address with no prefix said is left out."""
        try:
            rows = self.call("interface.query") or []
        except TrueNASError:
            return []
        out: list[str] = []
        for r in rows:
            for alias in list(r.get("aliases") or []) + list(((r.get("state") or {}).get("aliases")) or []):
                mask = alias.get("netmask")
                if str(alias.get("type") or "").upper() in ("INET", "INET6") and alias.get("address") and isinstance(mask, int) \
                        and not isinstance(mask, bool) and f"{alias['address']}/{mask}" not in out:
                    out.append(f"{alias['address']}/{mask}")
        return out

    def host_id(self) -> str:
        """TrueNAS's own id for this host (system.host_id): the same across reinstalls of the apps, so this server's identity."""
        try:
            return str(self.call("system.host_id") or "")
        except TrueNASError:
            return ""

    def known_methods(self) -> set[str] | None:
        """The names of every method this TrueNAS offers (core.get_methods), or None when it won't say."""
        try:
            got = self.call("core.get_methods")
        except TrueNASError:
            return None
        if isinstance(got, dict):
            return set(got)
        if isinstance(got, list):
            return {str(m.get("name") if isinstance(m, dict) else m) for m in got}
        return None

    def pool(self, name: str) -> dict | None:
        """A pool by name, or None."""
        pools = self.call("pool.query", [[["name", "=", name]]])
        return pools[0] if pools else None

    CACHE_PROPS = ("primarycache", "secondarycache", "recordsize", "compression", "atime")

    def dataset_cache_props(self, dataset: str) -> dict | None:
        """primarycache / secondarycache / recordsize / compression / atime for one dataset.

        pool.dataset.query doesn't always include these, so first ask ZFS for
        them by name (zfs.dataset.query with extra.properties), then fall back.
        Values TrueNAS doesn't return come back as None ("couldn't read"),
        never as a wrong value.
        """
        attempts = [
            ("zfs.dataset.query", [[["id", "=", dataset]], {"extra": {"properties": list(self.CACHE_PROPS)}}]),
            ("pool.dataset.query", [[["id", "=", dataset]], {"extra": {"properties": list(self.CACHE_PROPS),
                                                                        "retrieve_children": False}}]),
            ("pool.dataset.query", [[["id", "=", dataset]]]),
        ]
        found: dict = {}
        self.last_props_raw = []
        for method, params in attempts:
            try:
                rows = self.call(method, params)
            except TrueNASError as e:
                self.last_props_raw.append(f"{method}: {e}")
                continue
            if not rows:
                self.last_props_raw.append(f"{method}: no dataset {dataset}")
                continue
            got = extract_props(rows[0], self.CACHE_PROPS)
            self.last_props_raw.append(f"{method}: " + ", ".join(f"{k}={got.get(k)!r}" for k in self.CACHE_PROPS))
            for k, v in got.items():
                found.setdefault(k, v)
            if all(k in found for k in self.CACHE_PROPS):
                break
        if not found:
            return None
        rs = found.get("recordsize")
        return {"primarycache": _norm(found.get("primarycache")), "secondarycache": _norm(found.get("secondarycache")),
                "recordsize": parse_size(rs) if rs is not None else None, "compression": _norm(found.get("compression")),
                "atime": _norm(found.get("atime"))}

    def apps(self, config: bool = False) -> list[dict]:
        """Every app, with its containers and their states (active_workloads.container_details);
        with ``config``, its YAML too (as "config": it holds the app's secrets — never show it)."""
        if config:
            try:
                return self.call("app.query", [[], {"extra": {"retrieve_config": True}}]) or []
            except TrueNASError:
                pass  # not allowed: without it
        return self.call("app.query") or []

    def disk_sizes(self, names: list[str]) -> dict:
        """Each disk's size, by name."""
        if not names:
            return {}
        rows = self.call("disk.query", [[["name", "in", names]]])
        return {r.get("name"): int(r.get("size") or 0) for r in rows}


def _prop_value(v):
    """A property as TrueNAS returns it: a plain value, or a dict like
    {"value": "ALL", "rawvalue": "all", "parsed": "all", "source": "LOCAL"}."""
    if isinstance(v, dict):
        for k in ("rawvalue", "parsed", "value"):
            x = v.get(k)
            if x not in (None, ""):
                return x
        return None
    return None if v in (None, "") else v


def extract_props(row: dict, names) -> dict:
    """Find properties at the top level or under "properties" (zfs.dataset.query)."""
    out = {}
    nested = p if isinstance(p := row.get("properties"), dict) else {}
    for n in names:
        v = _prop_value(row.get(n)) if n in row else None
        if v is None and n in nested:
            v = _prop_value(nested[n])
        if v is not None:
            out[n] = v
    return out


def _norm(v) -> str | None:
    return str(v).strip().lower() if v is not None else None


def parse_size(v) -> int | None:
    """'128K' -> 131072, '1M' -> 1048576, '4096' -> 4096."""
    if v is None:
        return None
    t = str(v).strip().upper().rstrip("B")
    mult = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}
    try:
        if t and t[-1] in mult:
            return int(float(t[:-1]) * mult[t[-1]])
        return int(float(t))
    except ValueError:
        return None


def describe_pool(pool: dict, disk_sizes: dict | None = None) -> dict:
    """Summarise data layout and cache (L2ARC) devices from pool.query output."""
    topo = pool.get("topology") or {}
    data = topo.get("data") or []
    layouts = sorted({v.get("type", "?") for v in data})
    disks = sum(max(1, len(v.get("children") or [])) for v in data)
    cache = []
    for v in topo.get("cache") or []:
        name = v.get("disk") or v.get("name") or ""
        size = int(((v.get("stats") or {}).get("size")) or 0)
        if not size and disk_sizes:
            size = disk_sizes.get(name, 0)
        cache.append({"name": name, "status": v.get("status", ""), "size": size})
    online = [c for c in cache if c["status"] == "ONLINE"]
    disk_names = []
    for v in data:
        for c in (v.get("children") or [v]):
            if c.get("disk"):
                disk_names.append(c["disk"])
    return {
        "disks": disk_names,  # data disks, e.g. ["sda", "sdb"]
        "name": pool.get("name", ""),
        "status": pool.get("status", ""),
        "layout": ", ".join(layouts),
        "data_disks": disks,
        "vdevs": len(data),
        "cache_devices": cache,
        "l2_total": sum(c["size"] for c in online),
        "l2_online": len(online),
    }

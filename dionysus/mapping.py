"""Where each Plex library folder can be found inside this app.

Plex reports library folders as it sees them inside its own container
(e.g. ``/data/Movies``). This app may see the same files somewhere else, or
not at all. For each library folder we work out:

* where we look for it here (after any mapping the user chose),
* whether real files from that library can be read there, and
* if not, which folders mounted in this app *do* contain those files, so the
  user can just pick the right one from a list.
"""

import os
import urllib.parse

from . import servers, truenas, zfs
from .i18n import M

# Mounts that are part of the container itself, never media.
SYSTEM_MOUNTS = ("/", "/config", "/app", "/proc", "/sys", "/dev", "/etc", "/run", "/tmp", "/var", "/usr", "/lib",  # noqa: S108 — (refused as media)
                 "/bin", "/sbin", "/root", "/home")
SKIP_FSTYPES = {"proc", "sysfs", "tmpfs", "devpts", "mqueue", "cgroup", "cgroup2", "devtmpfs", "overlay", "shm",
                "securityfs", "debugfs", "tracefs", "pstore", "bpf", "fusectl", "configfs", "nsfs"}
MAX_CANDIDATES = 400
CANDIDATE_DEPTH = 2


def media_mounts(mount_list: list[dict] | None = None) -> list[str]:
    """Folders mounted into this app that could hold media."""
    out = []
    for m in mount_list if mount_list is not None else zfs.mounts():
        mp = m["mountpoint"]
        if m["fstype"] in SKIP_FSTYPES:
            continue
        if any(mp == s or mp.startswith(s + "/") for s in SYSTEM_MOUNTS if s != "/") or mp == "/":
            # /etc/hosts, /etc/resolv.conf etc. are bind mounts too; skip them.
            continue
        if os.path.isdir(mp):
            out.append(mp)
    return sorted(set(out))


def candidate_folders(mounts: list[str], depth: int = CANDIDATE_DEPTH) -> list[str]:
    """Each media mount plus the folders up to ``depth`` levels inside it."""
    out: list[str] = []
    for root in mounts:
        level = [root]
        out.append(root)
        for _ in range(depth):
            nxt = []
            for d in level:
                try:
                    with os.scandir(d) as it:
                        for e in it:
                            if e.is_dir(follow_symlinks=False) and not e.name.startswith((".", "@")):
                                nxt.append(e.path)
                except OSError:
                    continue
            nxt.sort()
            out.extend(nxt)
            level = nxt
            if len(out) >= MAX_CANDIDATES:
                return out[:MAX_CANDIDATES]
    return out


def _readable(path: str) -> bool:
    try:
        with open(path, "rb") as fh:
            fh.read(1)
        return True
    except OSError:
        return False


def _is_empty_dir(path: str) -> bool:
    try:
        with os.scandir(path) as it:
            return next(it, None) is None
    except OSError:
        return False


def _under(path: str, top: str) -> bool:
    top = top.rstrip("/") or "/"
    return path == top or path.startswith(top.rstrip("/") + "/")


def _through(path: str, pairs: list[tuple[str, str]]) -> str | None:
    """``path`` carried across the longest of ``pairs`` (from, to) whose ``from`` holds it; None when none does."""
    best = max((p for p in pairs if _under(path, p[0])), key=lambda p: len(p[0]), default=None)
    if best is None:
        return None
    rest = path[len(best[0].rstrip("/")):] if best[0] != "/" else path
    return (best[1].rstrip("/") or "") + rest if rest else best[1]


def server_apps(apps: list[dict], media_servers: list[dict], me: str = "") -> dict[str, dict]:
    """The TrueNAS app each media server set up here runs as, from TrueNAS's apps (app.query with the config): {server
    id: {"app" (its name), "volumes": [(host folder, folder in its container)]}}. ``media_servers``: [{"id", "kind", "url"}];
    ``me``: this app's container id (left out). A server is its app when the port of its address is one the app
    publishes, else when it's the one app that runs its kind of server; none is guessed between two."""
    others = [a for a in apps or [] if not (me and any(
        str(c.get("id") or "").startswith(me[:12]) for c in (a.get("active_workloads") or {}).get("container_details") or [] if isinstance(c, dict)))]
    out: dict[str, dict] = {}
    for sv in media_servers:
        try:
            port = urllib.parse.urlsplit(sv.get("url") or "").port
        except ValueError:
            port = None
        published = [a for a in others if port and any(int(h.get("host_port") or 0) == port
                     for up in (a.get("active_workloads") or {}).get("used_ports") or [] for h in up.get("host_ports") or [])]
        kind = [a for a in others if truenas.runs(a, str(sv.get("kind") or ""))]
        got = published[0] if len(published) == 1 else kind[0] if len(kind) == 1 else None
        if got is not None:
            out[sv["id"]] = {"app": str(got.get("name") or got.get("id") or ""),
                             "volumes": [(v["source"], v["target"]) for v in truenas.app_volumes(got) if v.get("target")]}
    return out


def through_apps(path: str, theirs: list[tuple[str, str]], mine: list[tuple[str, str]]) -> dict | None:
    """Where a media server's folder ``path`` is here, by TrueNAS's mounts: the host folder its app has mounted there
    (``theirs``: (host, in its container)), and where this app has that host folder mounted (``mine``). {"host",
    "local"}, or None when either app hasn't it."""
    host = _through(path, [(t, h) for h, t in theirs])
    local = _through(host, list(mine)) if host else None
    return {"host": host, "local": local} if host and local else None


def location_report(app, mount_list: list[dict] | None = None) -> list[dict]:
    """One entry per library folder of each media server (its "server": the id of the server it's on)."""
    candidates: list[str] | None = None
    rows = []
    # (each server's folders as TrueNAS mounts its app, and this app's: the folder here they are, offered with a Use)
    mounts = app.app_mounts() if hasattr(app, "app_mounts") else {}
    for lib in app.libraries:
        if not lib["kind"]:
            continue
        samples_by_loc = lib.get("samples", {})
        for location in lib["locations"]:
            loc = location.rstrip("/") or "/"
            local = app.map_path(loc, str(lib["key"]))
            samples = samples_by_loc.get(loc, [])
            rels = [p[len(loc):].lstrip("/") for p in samples]
            sid = servers.split(str(lib["key"]))[0]
            row = {"library": lib["title"], "key": lib["key"], "server": sid, "plex_path": loc, "local_path": local,
                   "mapped": local != loc, "samples": len(samples), "excluded": lib["excluded"]}
            theirs = mounts.get(sid)
            app_at: dict[str, str] | None = None
            if theirs is not None:
                via = through_apps(loc, theirs["volumes"], mounts.get("mine") or [])
                if via and via["local"] != local and os.path.isdir(via["local"]):
                    app_at = dict(via, app=theirs["app"])  # (only another folder than the one used: the page's Use)
                    row["app_at"] = app_at
            if lib["excluded"]:
                # Not scanned, so only say whether the folder is there.
                there = os.path.isdir(local)
                row.update(status="ok" if there else "missing",
                           detail=M("Not cached (unticked)") if there else M("{path} isn’t mounted in this app", path=local))
                rows.append(row)
                continue
            if not os.path.isdir(local):
                row.update(status="missing", detail=M("{path} isn’t mounted in this app", path=local))
            elif rels and any(_readable(os.path.join(local, r)) for r in rels):
                row.update(status="ok", detail=M("Files readable"))
            elif rels and _is_empty_dir(local):
                row.update(status="empty", detail=M("{path} is mounted but empty", path=local))
            elif rels:
                row.update(status="unreadable",
                           detail=M("{path} exists but this library’s files aren’t in it, or can’t be read", path=local))
            else:
                row.update(status="ok", detail=M("Mounted (no files in this folder yet)"))
            if row["status"] != "ok":
                if candidates is None:
                    candidates = candidate_folders(media_mounts(mount_list))
                found = [c for c in candidates if c != local and rels
                         and any(os.path.isfile(os.path.join(c, r)) for r in rels)]
                if app_at is not None:  # (TrueNAS's mounts say where: first, whatever the file names find)
                    found = [app_at["local"], *(c for c in found if c != app_at["local"])]
                row["found_at"] = found[:5]
            rows.append(row)
    return rows


def choices(rows: list[dict], mount_list: list[dict] | None = None) -> list[str]:
    """Folders to offer in the mapping dropdowns."""
    if not rows:
        return []
    return candidate_folders(media_mounts(mount_list))

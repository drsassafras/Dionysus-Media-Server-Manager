"""Two Dionysus instances on servers that share library folders (synced both ways): what each must know
about the other so their settings don't fight.

Each system marks itself in every library folder it shares — .plexcache/systems/<instance>.json,
written by the optimizer service (the one part that may write there) and carried to the other
site over the link between the two Dionysus instances (peerlink.carry: the same file, written there at
once) or, without it, by the folder sync. The marker holds the settings that matter to the other side: whose edits
win in Sync Libraries (tools/sync.py), per library, the optimizer choices that change a file's content
(cover art, tags, MKV layout, converting), and the tools lately run there.

From the other systems' markers this module tells:
* **Sync direction** — both sides running Sync Libraries on a library with themselves as the source (or
  both with the other) would send edits back and forth: its Apply is refused here until one side is the
  source.
* **Optimizer choices** — different cover-art, tag or layout choices on the two sides would
  rewrite each other's files for ever: optimizing that library is refused here while they differ.
* **File tools** — a tool the other side ran on a folder lately (Duplicate Versions, Organize
  Folders): this side's run of one waits, since both would move the same files.
Health lists all of it. Without the optimizer service nothing is published, and that's said too.
"""

import os
import time

from .i18n import M, join
from .optimize.claims import PEER_DAYS, read_synced

PUBLISH_EVERY = 30 * 60
TOOL_GAP = 3600  # a file tool run on the other side within this: ours waits
FILE_TOOLS = ("versions", "folders", "unlink", "convert")
TOLD_TOOLS = FILE_TOOLS + ("sync",)  # the tools whose runs the marker tells (Sync Libraries': which way it went, for sync_conflict)
SYNC_DAYS = 7  # Sync Libraries run on the other side within this: running it here the other way round fights it
CONTENT = ("mkv", "images", "tags")  # the optimizer choices that change a file's bytes


def _folders(app) -> list[tuple[str, str, str]]:
    """(library key, Plex path, local path) for every library folder."""
    out = []
    for lib in getattr(app, "libraries", []) or []:
        for location in lib.get("locations") or []:
            loc = location.rstrip("/")
            out.append((str(lib["key"]), loc, app.map_path(loc, str(lib["key"]))))
    return out


def info(app, key: str) -> dict:
    """What this system tells the other systems sharing a library folder (its marker's body)."""
    opts = app.optimizing.options(key)
    tools = (getattr(app, "tool_runs", None) or {}).get(str(key)) or {}
    link = getattr(app, "peerlinks", None)
    return {"name": getattr(app, "plex_name", "") or "", "version": app.version, "at": time.time(),
            "sync": {"source": _source(app, key), "mirror": app.mirrors.server_of(str(key)), "mirrors": app.mirrors.state_of(str(key))},  # (the library's mirror (its server) and state here: unset, none or mirror)
            "optimizer": {k: opts.get(k) for k in CONTENT},
            "tools": {name: at for name, at in tools.items() if time.time() - at < 7 * 86400},
            **({"peer": link.advert(), "plex": link.own_plex_id()} if link is not None else {}),  # (how the other Dionysus finds and pairs with this one: peerlink.py)
            # what it runs on, and a folder being converted to a child dataset (migrating.py): for the other side even unpaired
            **_conversion_facts(app, key)}


def _conversion_facts(app, key: str) -> dict:
    from .peerlink import own_facts, own_library
    try:
        return dict(own_facts(app), **own_library(app, str(key)))
    except Exception:  # noqa: BLE001 — not worked out: not said
        return {}


def publish(app) -> int:
    """Our marker written into every library folder, through the optimizer service. How many."""
    client = getattr(getattr(app, "optimizing", None), "client", None)
    if client is None or not getattr(client, "configured", False):
        return 0
    n = 0
    published = getattr(app, "published_markers", None)
    first = getattr(app, "first_published", None)
    bodies = getattr(app, "published_bodies", None)
    for key, _plex, local in _folders(app):
        try:
            body = info(app, key)
            client.mark(local, app.optimizing.instance(), body, at=body["at"])
            n += 1
        except Exception:  # noqa: BLE001 — a folder not writable, the service away: said by Health elsewhere
            continue
        if isinstance(published, dict):  # (when, so the other side can say whether it arrived: peerlink.folder_sync)
            published[key] = body["at"]
        if isinstance(bodies, dict):
            bodies[key] = body
        if isinstance(first, dict) and key not in first:
            first[key] = body["at"]
            app._save_json("published.json", first)
    carry(app)
    return n


def carry(app) -> int:
    """Our marker, as written here, carried to the Dionysus at each mirror's site over the link (peerlink.carry), which
    writes it into the paired library's folders there: the file the folder sync would bring, there at once. How many."""
    links, bodies = getattr(app, "peerlinks", None), getattr(app, "published_bodies", None) or {}
    if links is None:
        return 0
    n = 0
    for key, body in list(bodies.items()):
        try:
            link = links.for_library(key)
            if link is not None and link.talking() and link.carry(key, marker=body):
                n += 1
        except Exception:  # noqa: BLE001 — the link down: the folder sync still carries it
            continue
    return n


def read(app) -> dict:
    """The other systems' markers: {instance: {"marker": {...}, "libraries": [library keys sharing a folder with it]}}."""
    mine = app.optimizing.instance() if getattr(app, "optimizing", None) else ""
    out: dict = {}
    now = time.time()
    for key, _plex, local in _folders(app):
        sdir = os.path.join(local, ".plexcache", "systems")
        try:
            names = os.listdir(sdir)
        except OSError:
            continue
        for n in names:
            if not n.endswith(".json") or n[:-5] == mine or ".sync-conflict-" in n:  # (a sync's conflict copy: not a system)
                continue
            p = os.path.join(sdir, n)
            try:
                if now - os.stat(p).st_mtime > PEER_DAYS * 86400:
                    continue
            except OSError:
                continue
            marker = read_synced(p)
            if marker is None:
                continue
            e = out.setdefault(n[:-5], {"marker": {}, "libraries": [], "by_library": {}})
            e["marker"] = marker if marker.get("at", 0) >= e["marker"].get("at", 0) else e["marker"]
            e["by_library"][key] = marker
            if key not in e["libraries"]:
                e["libraries"].append(key)
    return out


def _source(app, key: str) -> str | None:
    """Whose edits win in Sync Libraries on a library here: "this" or "mirror" (None: no such tool)."""
    tool = (getattr(app, "tools", None) or {}).get("sync")
    return tool.enabled(str(key)).get("source") if tool is not None else None


def sync_conflict(app, key: str, found: dict | None = None) -> M | None:
    """Why running Sync Libraries on library ``key`` here would fight the other side, or None: the other side ran it on the
    library lately (SYNC_DAYS) with the same side as its source — both "this", or both "mirror" — so each run would undo the
    other's edits."""
    mine = _source(app, key)
    if mine is None:
        return None
    for inst, e in (found if found is not None else read(app)).items():
        marker = e.get("by_library", {}).get(str(key))
        if not marker:
            continue
        other = marker.get("sync") or {}
        ran = (marker.get("tools") or {}).get("sync")
        if not (ran and time.time() - float(ran) < SYNC_DAYS * 86400) and other.get("mode") != "apply":  # (an older Dionysus: applying on a timer)
            continue
        if other.get("source") == mine:
            return M("{name} syncs this library too, with the same side’s edits winning: the two would send edits back and forth. One side’s edits must win on both — set Whose edits win to {fix} here, or stop syncing it there.",
                     name=marker.get("name") or inst, fix=M("The mirror") if mine == "this" else M("This server"))
    return None


SETTING_NAMES = {"mkv": M("Optimize MKV files"), "images": M("Cover art"), "tags": M("Tags")}  # (the Optimizer page's names for them)
VALUE_NAMES = {"images": {"unmatched": M("{server} poster, unmatched items only"), "remove": M("Strip it"), "compress": M("Keep it, compressed"),
                          "plex": M("{server} poster, every item")},
               "tags": {"keep": M("Keep tags"), "excessive": M("Strip excessive tags"), "strip": M("Strip tags")}}


def _shown(setting: str, value) -> M:
    """A choice's value as the Optimizer page names it."""
    names = VALUE_NAMES.get(setting)
    if names is not None:
        return names[value] if value in names else M("{value}", value=str(value))
    return M("on") if value else M("off")


def optimizer_differences(app, key: str, found: dict | None = None) -> list[dict]:
    """Each other system whose optimizer choices for library ``key`` aren't ours: [{"instance", "name", "differ":
    [{"setting", "title", "mine", "theirs", "mine_text", "theirs_text"}], "fights"}]. Cover art and tags matter only
    where both sides optimize MKV files: with it off on one side, that side never remuxes a file, so only the other's
    choices reach the files (the folder sync brings its results) — nothing fights ("fights": False)."""
    mine = app.optimizing.options(key)
    out = []
    for inst, e in sorted((found if found is not None else read(app)).items()):
        marker = e.get("by_library", {}).get(str(key))
        if not marker:
            continue
        theirs = marker.get("optimizer") or {}
        both = bool(mine.get("mkv")) and bool(theirs.get("mkv"))
        differ = [k for k in CONTENT if k in theirs and theirs[k] != mine.get(k) and (k == "mkv" or both)]
        if differ:
            out.append({"instance": inst, "name": marker.get("name") or inst, "fights": both,
                        "differ": [{"setting": k, "title": SETTING_NAMES[k], "mine": mine.get(k), "theirs": theirs[k],
                                    "mine_text": _shown(k, mine.get(k)), "theirs_text": _shown(k, theirs[k])} for k in differ]})
    return out


def difference_text(app, d: dict) -> M:
    """One system's differing choices, each with whose it is: "Tags: Strip tags on Mars, Keep tags on Starlit"."""
    here = getattr(app, "plex_name", "") or M("this server")
    return semicolons([M("{setting}: {mine} on {here}, {theirs} on {there}", setting=x["title"], mine=x["mine_text"], here=here,
                         theirs=x["theirs_text"], there=d["name"]) for x in d["differ"]])


def semicolons(parts: list) -> M:
    """"a; b; c" (each part may hold commas of its own)."""
    out = parts[0] if parts else M("")
    for x in parts[1:]:
        out = M("{a}; {b}", a=out, b=x)
    return out


def fight_why(differ: list[dict]) -> M:
    """What two sides that both optimize MKV files with these different choices would do to each other's files."""
    keys = {x["setting"] for x in differ}
    why = []
    if "tags" in keys:
        why.append(M("the side whose tag choice strips more remuxes each file the other optimized a second time, and it’s sent across the sites twice"))
    if "images" in keys:
        why.append(M("which cover art a file ends up with depends on which side optimizes it first"))
    out = join(why)
    return out if isinstance(out, M) else M("")


def optimizer_conflict(app, key: str, found: dict | None = None) -> M | None:
    """Why optimizing library ``key`` here would fight the other side, or None: both sides optimize its MKV files, with
    other cover art or tag choices. Optimize MKV files on one side only doesn't: the other never remuxes a file."""
    for d in optimizer_differences(app, key, found):
        if d["fights"]:
            return M("{name} optimizes MKV files in this library too, with other choices — {settings}. With both sides remuxing them, {why}. "
                     "Use the same choices on both sides (Use {name}’s Choices on [the Optimizer page](/optimizer) copies them here), or turn Optimize MKV files off on one side.",
                     name=d["name"], settings=difference_text(app, d), why=fight_why(d["differ"]))
    return None


def adopt_choices(app, key: str, instance: str) -> dict:
    """Library ``key``'s optimizer choices here made the same as another system's (its marker): Optimize MKV files, cover
    art and tags (TrueNAS compression & record size is each side's own: its dataset). What was copied: {"changed": [...]}."""
    from .config import SettingsError
    marker = (read(app).get(str(instance)) or {}).get("by_library", {}).get(str(key))
    if not marker:
        raise SettingsError(M("That server doesn’t share this library’s folders, or hasn’t said its choices lately"))
    theirs = marker.get("optimizer") or {}
    libs = dict(app.settings.section("optimizer")["libraries"] or {})
    row = dict(libs.get(str(key)) or {})
    mine = app.optimizing.options(key)
    changed = [k for k in CONTENT if k in theirs and theirs[k] != mine.get(k)]
    for k in CONTENT:
        if k in theirs:
            row[k] = theirs[k]
    libs[str(key)] = row
    if changed:
        app.settings.update({"optimizer": {"libraries": libs}})  # (checked as any change is: a marker is the other side's word)
    return {"changed": changed, "name": marker.get("name") or instance}


def tool_conflict(app, key: str, tool: str, found: dict | None = None) -> M | None:
    """Why a tool shouldn't run on library ``key`` here now, or None: a file tool the other side ran there lately, or Sync
    Libraries the other way round (sync_conflict)."""
    if tool == "sync":
        return sync_conflict(app, key, found)
    if tool not in FILE_TOOLS:
        return None
    for inst, e in (found if found is not None else read(app)).items():
        marker = e.get("by_library", {}).get(str(key))
        if not marker:
            continue
        for name, at in (marker.get("tools") or {}).items():
            if name in FILE_TOOLS and time.time() - float(at or 0) < TOOL_GAP:
                return M("{name} ran {tool} on this library {when} minutes ago: wait until its changes have synced here (an hour), so the two don’t move the same files.",
                         name=marker.get("name") or inst, tool=name, when=int((time.time() - float(at)) / 60))
    return None


def summary(app) -> dict:
    """For Health and the state: the other systems, and what fights."""
    found = read(app)
    out: dict = {"name": getattr(app, "plex_name", "") or "",  # (this side, as the Optimizer page names it beside the other)
           "systems": [{"instance": i, "name": e["marker"].get("name") or i, "version": e["marker"].get("version"), "libraries": e["libraries"],
                        "sync": e["marker"].get("sync"), "tools": e["marker"].get("tools") or {}, "at": e["marker"].get("at")} for i, e in found.items()],
           "publishing": bool(getattr(getattr(app, "optimizing", None), "client", None) and app.optimizing.client.configured),
           "sync_conflicts": {}, "optimizer_conflicts": {}, "optimizer_differences": {}}
    for lib in getattr(app, "libraries", []) or []:
        diffs = optimizer_differences(app, str(lib["key"]), found)
        if diffs:  # (every difference, for the Optimizer page's Use … Choices: a fight or not)
            out["optimizer_differences"][str(lib["key"])] = diffs
        why = optimizer_conflict(app, str(lib["key"]), found)
        if why:
            out["optimizer_conflicts"][str(lib["key"])] = why
        why = sync_conflict(app, str(lib["key"]), found)
        if why:
            out["sync_conflicts"][str(lib["key"])] = why
    return out

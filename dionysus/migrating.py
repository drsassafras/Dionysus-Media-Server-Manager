"""Turning a library folder into a child dataset, step by step (Optimizer page → "Move a folder
to its own dataset"). Health's "Split Dataset" advice leads here.

A dataset is its own filesystem, so a folder can't become one in place: its files are copied into
a new dataset, which then takes the folder's place — the same path, so Plex and every app see the
same files where they were, with their metadata. The copy is also what gives the files the new
dataset's record size and compression. The apps run on through the copy; every app that has the folder
among its storage (Plex, Audiobookshelf, Jellyfin, a downloader…) is stopped for the switch and started
again once the dataset is in place.

1. **Create** — you make the dataset (``<name>-new``, next to the folder) in TrueNAS, with the
   record size and compression shown. Before anything is copied, it's checked: there, with that
   record size and a ZSTD 3–19 compression (through the TrueNAS API), mounted and writable in the
   optimizer, with room for the copy.
2. **Copy** — the optimizer copies the folder into it, each file checked; pause, resume and stop
   from the page (it also pauses while something plays). Stopped or interrupted, it picks up
   where it was.
3. **Switch** — the apps that use the folder are stopped (``apps_over``: every TrueNAS app with the
   folder, a folder above it or one inside it among its volumes, but this one and Syncthing's, which the
   folder sync's own steps pause and restart); a last pass picks up what changed meanwhile and compares
   both, file by file; the folder is renamed out of the way (``.<name>.plexcache-old``); you rename the
   dataset to the folder's name in TrueNAS. An app left running would keep the old folder open where
   the dataset now is, and could take the folder's files for gone while it's set aside.
4. **Verify** — the apps stopped are started again, and see the dataset; the folder is now the
   dataset, with its settings and every file; its media server shows as many items as before. Then the
   old copy is deleted, on your say.

The state is kept in migration.json, so the page picks up at the same step after a restart — and is
checked against the disk (reconcile): a conversion left partway (the new dataset there, the old folder
set aside) is found by what's on disk, even with migration.json gone or out of date, and picked up
where it is. Only the optimizer writes media; the TrueNAS API is only read.

**A mirrored folder.** A folder kept in step with another site (a folder sync, a mirror chosen on the
Mirror page) is converted so that nothing of it reaches the other site:

* **The folder sync** — Syncthing's root (its .stfolder) is the library folder itself (setting the
  folder aside stops Syncthing there, the copy carries .stfolder along), or one above it, whose
  .stignore must then leave out ``<name>-new`` and ``.<name>.plexcache-old``; it's paused here from
  the last pass until the dataset is in place, and resumed after. With a mirror chosen and no
  Syncthing found, you say nothing else syncs the folder.
* **The other Dionysus** (peerlink.py, or its marker: peers.py) — it must run TrueNAS; it's
  converted too (both servers, one after the other: this one first) or not (this server only), as
  its room for its own copy allows; a conversion of the library left partway there is a warning
  until the switch here, and stops it from then on — completed or reverted there first; it holds
  its own file jobs on the library while this side switches (mirrorhealth.converting); and once
  switched, the dataset here holds the same files as the other site.

Each side only tells the other where it is (public(), folders()); neither asks the other to do
anything.
"""

import json
import os
import threading
import time
import urllib.error

from . import howto, safety, truenas, zfs, zfslog
from .i18n import M
from .jobs import Job
from .syncthing import SyncthingError, ignored_by

FRESH_COMPARE = 120  # seconds a comparison counts as just made, for setting the old folder aside
RESTART_WAIT = 300  # seconds a restart asked for here normally takes: the optimizer back and seeing the dataset
# How long each step that completes by itself normally takes (a "waiting" check): past it, the check turns red and says the
# way out (Migration._checker)
SEES_WAIT = 90      # a dataset showing up in the optimizer's media volume, with propagation
HOLD_WAIT = 180     # the other side holding its file jobs once this one switches (its link tick is 30 seconds meanwhile)
COMPARE_WAIT = 120  # the last pass's compare, run by itself when the copy is done
PLEX_RESTART_WAIT = 300  # Plex's app restarted through TrueNAS (app.redeploy): new containers, running
APPS_WAIT = 300     # the apps that use the folder stopped, or started again, through TrueNAS (app.stop, app.start)
APPS_FOR = 10       # seconds what TrueNAS said of its apps is kept (the page asks every few seconds)
FILES_WAIT = 600    # the other side reading its files for Verify
SCAN_WAIT = 3600    # Syncthing scanning the folder once it's resumed (a large library takes a while)
SYNC_SAMPLE = 24    # files of the dataset looked up in Syncthing's records once it has scanned: none may be recorded deleted
SYNC_SAMPLE_FROM = 20000  # files listed at most to pick them from
SEES_PROPAGATION = ("rslave", "rshared")  # a bind's propagation that passes datasets mounted later on into the container

STEPS = ("create", "copy", "switch", "verify", "done")
STATE = "migration.json"
MARGIN = 1.05  # free space needed: the folder's size plus 5%
KEEP_CLEAR = 1 << 30  # and 1 GB kept clear beyond it (safety.MARGIN): what the other side's room is told against
UNDER_WAY = ("create", "copy", "switch", "verify")  # a conversion started and not finished
HOLD_STEPS = ("switch", "verify")  # past the copy: the other side holds its file jobs on the library (mirrorhealth.converting)
SYNC_MARK, SYNC_IGNORE = ".stfolder", ".stignore"  # Syncthing's folder marker, and its ignore patterns, at its folder's root
RECENT = 3600  # a file changed this recently may still be syncing: not compared with the other site's
FILES_EVERY = 600  # seconds between comparisons with the other site's files (Verify), but on Check Again
TRASH_PREF = "autoEmptyTrash"  # Plex's "Empty trash automatically after every scan" (Settings → Library), in its preferences


class Migration:
    """Turning a library's folder into a dataset of its own: the steps Create, Copy, Switch and Verify, and their state.
    """
    def __init__(self, app):
        """The migration for ``app``: its saved state read."""
        self.app = app
        self.lock = threading.Lock()
        self.state: dict | None = app._load_json(STATE) or None
        self.checks: list[dict] = []
        self.checked_at: float | None = None  # when the current step's conditions were last looked at
        self.waits: dict[str, float] = {}  # a check that completes by itself: when it was first seen waiting (its id)
        self._cand: tuple[float, list] | None = None
        self._apps: tuple[float, str, dict] | None = None  # (what TrueNAS last said of its apps: apps_over, kept a few seconds)
        self.cancelled: dict | None = None  # the conversion last cancelled, said on the page until dismissed (cancel)
        app.jobs.holds.append(self.hold)
        # a folder copy cut short by a restart is started again by the shared jobs, where it was
        app.jobs.register("copy", lambda args, saved: CopyJob(self, resumed=saved)
                          if self.state and self.state.get("folder") == args.get("folder") and (self.state.get("copying") or self.state.get("queued")) else None,
                          removed=self._unqueued)

    def hold(self, kind: str) -> str | None:
        """While the old folder is set aside and the dataset not yet renamed to its name, the folder's
        path is empty: other file jobs wait (the copies themselves don't)."""
        st = self.state or {}
        if kind != "copy" and st.get("step") == "switch" and st.get("old_path"):
            return M("Waiting while {title} is switched to its new dataset: until the dataset is renamed.", title=st.get("title") or st.get("folder"))
        return None

    def _released(self) -> None:
        threading.Thread(target=self.app.jobs.start_next, daemon=True).start()

    def _unqueued(self, item: dict) -> None:
        """The copy was taken off the queue before its turn."""
        st = self.state
        if st and st.get("folder") == item["args"].get("folder") and st.get("queued"):
            st.update(copying=False, queued=False, copy={"result": "cancelled", "reason": M("taken off the queue")})
            self._save()

    def _moving(self) -> dict:
        """The folder being moved (a ValueError when there's none: the page was out of date)."""
        if not self.state:
            raise ValueError("no folder is being moved")
        return self.state

    def _not_while_optimizing(self) -> None:
        if self.app.jobs.busy():
            raise ValueError("another file job is running: wait for it, or cancel it")

    # ------------------------------------------------------------ helpers
    @property
    def client(self):
        """The optimizer's client, which does the copying."""
        return self.app.optimizing.client

    def _save(self) -> None:
        # (a copy written, taken under the lock: the copy job's thread changes the state as it goes — its turn, its end —
        # and json.dump over a dict that grows as it's read fails, "dictionary changed size during iteration"; a change
        # made without the lock, as the copy is taken, has it taken again)
        self.app._save_json(STATE, self._copy())

    def _copy(self, tries: int = 10) -> dict:
        """The state as it is now, a copy of its own (_save's)."""
        for _ in range(tries - 1):
            try:
                with self.lock:
                    return json.loads(json.dumps(self.state or {}))
            except RuntimeError:
                time.sleep(0.01)
        with self.lock:   # (the last try: what's wrong said)
            return json.loads(json.dumps(self.state or {}))

    def _folder(self, action: str, **kw) -> dict:
        try:
            return self.client._call("/api/folder", dict(kw, action=action), timeout=600)
        except urllib.error.HTTPError as e:
            from .optimizing import error_body
            try:
                import json
                return {"error": json.loads(error_body(e) or b"{}").get("error") or str(e)}
            except ValueError:
                return {"error": str(e)}
        except (OSError, ValueError, urllib.error.URLError) as e:
            return {"error": str(getattr(e, "reason", e))}

    def _props(self, dataset: str) -> dict | str | None:
        """The dataset's settings from TrueNAS (None: no such dataset; "no-api": can't ask)."""
        try:
            with self.app.truenas() as tn:
                return tn.dataset_cache_props(dataset)
        except Exception:  # noqa: BLE001 — not connected
            return "no-api"

    def _plex_count(self, key: str) -> int | None:
        """How many items the library's media server shows in it; None when it can't be asked, or keeps no records to
        count (Audiobookshelf, Jellyfin: library_count is RECORDS')."""
        from .mediaserver import RECORDS
        if self.app.server_lacks((RECORDS,), library=str(key)) is not None:
            return None
        try:
            return self.app.media_server(timeout=30).library_count(key)
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------ Plex's "Empty trash automatically after every scan"
    # Read from Plex's preferences, turned off as the old folder is set aside (files briefly out of sight would lose their
    # metadata to it) and set back at the end to what it was when the conversion started. st["trash"]: "was" as it was
    # at the start, "now" as last read (None: Plex can't be asked — then the page asks you to do it), "failed" when it
    # couldn't be set back.
    def _trash_now(self, st: dict) -> bool | None:
        """Whether the library's server empties its trash by itself after every scan, as its preferences say now. None: it
        can't be asked (not reached, or a server without that preference)."""
        from .servers import MAIN, split
        if split(str(st.get("library") or ""))[0] != MAIN:  # (preferences are the first Plex's: not an added server's library)
            return None
        try:
            value = self.app.media_server(timeout=10).prefs().get(TRASH_PREF)
        except Exception:  # noqa: BLE001 — not connected, or a server without preferences
            return None
        return None if value is None else str(value).strip().lower() in ("1", "true")

    def _trash_set(self, st: dict, on: bool) -> bool:
        """The preference set, and read again: whether it's now as asked."""
        try:
            self.app.media_server(timeout=10).set_pref(TRASH_PREF, "1" if on else "0")
        except Exception:  # noqa: BLE001
            return False
        return self._trash_now(st) is on

    def _trash_look(self, st: dict) -> None:
        """The preference read for the page; as it's first read, before the old folder is set aside, is how it started."""
        now, t = self._trash_now(st), st.get("trash")
        if now is None and t is None:
            return
        t = st.setdefault("trash", {})
        t["now"] = now
        if now is not None and "was" not in t and not st.get("old_path"):
            t["was"] = now

    def _trash_off(self, st: dict) -> None:
        """Before the old folder is set aside: turned off if it's on (a ValueError when Plex won't have it)."""
        self._trash_look(st)
        t = st.get("trash") or {}
        if t.get("now"):
            if not self._trash_set(st, False):
                raise ValueError(howto.say("plex.empty_trash_off_failed"))
            t["now"] = False

    def _trash_back(self, st: dict) -> None:
        """At the end, or the set-aside undone: set back to what it was when the conversion started."""
        t = st.get("trash") or {}
        if "was" not in t:
            return
        now = self._trash_now(st)
        t.pop("failed", None)
        if now is not t["was"]:
            if self._trash_set(st, t["was"]):
                now = t["was"]
            else:
                t["failed"] = True
        t["now"] = now

    # ------------------------------------------------------------ what can be moved
    def candidates(self) -> list[dict]:
        """Every library folder, with whether it can become a dataset of its own and what it would
        be: {"library", "title", "folder", "dataset", "child", "rs", "size", "suggested", "why", "advice": "ideal",
        "sufficient", "split" (a folder to convert), "resize" (a dataset of its own, its record size to change) or "apple"
        (the media folder of an Apple Music or iTunes library: left as it is), "apple_music": True for such a folder}. A
        folder inside a dataset that is mounted by itself is no dataset of its own, and can't be converted from here: only
        the folder is seen, not the dataset around it, where the new one would be made."""
        if self._cand and time.time() - self._cand[0] < 60:
            return self._cand[1]
        from . import checks
        ml = zfs.mounts()
        out = []
        files = list(self.app.files)
        for lib in getattr(self.app, "libraries", []) or []:
            if lib.get("excluded") or not lib.get("kind"):
                continue
            rec = checks.library_record(self.app, lib["key"])
            for loc in lib.get("locations") or []:
                folder = self.app.map_path(loc.rstrip("/"), str(lib["key"]))
                m = zfs.mount_for(folder, ml)
                host = zfs.host_path(folder, ml)
                c = {"library": str(lib["key"]), "title": lib.get("title"), "folder": folder, "plex_folder": loc,
                     "rs": rec.get("best"), "alt": rec.get("alt"), "size": sum(f.size for f in files if f.path.startswith(loc.rstrip("/") + "/"))}
                if not m or m["fstype"] != "zfs" or not host:
                    c["why"] = M("not on a ZFS dataset here")
                elif m["mountpoint"] == folder and not zfs.whole(m):
                    c.update(dataset=m["source"], host_folder=host)
                    c["why"] = M("A folder inside {dataset}, mounted by itself", dataset=m["source"])
                elif m["mountpoint"] == folder:
                    c["why"] = M("Dedicated dataset already")
                    c["is_dataset"] = True
                    if os.path.isdir(folder + "-new"):  # (a conversion's new dataset left beside the finished one)
                        c["leftover"] = folder + "-new"
                    old = _old_path(folder)
                    if os.path.isdir(old):  # the switch done, the old copy still there: Verify is next
                        c.update(partial={"step": "verify", "old_path": old}, dataset=m["source"].rsplit("/", 1)[0], child=m["source"],
                                 temp=m["source"] + "-new", host_folder=host, temp_folder=folder + "-new", temp_host=host + "-new")
                else:
                    ds_root = "/mnt/" + m["source"]
                    rel = host[len(ds_root) + 1:] if host.startswith(ds_root + "/") else ""
                    if not rel or "/" in rel:
                        c["why"] = M("only a folder directly inside its dataset can become one")
                    else:
                        c.update(dataset=m["source"], child=f"{m['source']}/{rel}", temp=f"{m['source']}/{rel}-new",
                                 host_folder=host, temp_folder=folder + "-new", temp_host=host + "-new")
                        # left partway (found on disk, whatever migration.json says): the old folder set aside, the dataset
                        # not yet renamed — Switch; or the new dataset made, the folder still there — Create (the copy skips
                        # what's copied already)
                        old = _old_path(folder)
                        if os.path.isdir(old):
                            c["partial"] = {"step": "switch", "old_path": old}
                        elif os.path.isdir(folder + "-new"):
                            c["partial"] = {"step": "create"}
                c["suggested"] = bool(rec.get("status") == "warn")
                # what to do: its dataset's record size is the one recommended for it, the second best, or neither — and
                # neither, on a dataset of its own already, isn't a folder to split off: the dataset's record size to change
                c["advice"] = {"ideal": "ideal", "pass": "sufficient", "warn": "resize" if c.get("is_dataset") else "split"}.get(rec.get("status") or "")
                # the media folder of an Apple Music or iTunes library: its dataset also holds Music's own library database
                # beside the media, so a record size chosen for the media isn't advised for the whole dataset
                if m and host and in_apple_music(host):
                    c["apple_music"] = True
                    # the record size suggested for each part: the media folder's as the library's, the rest (the database) ZFS's own
                    lib_dir, media_dir = apple_library(host)
                    c["apple"] = {"library": lib_dir, "media": media_dir, "media_rs": rec.get("best"), "rest_rs": APPLE_REST_RS}
                    c["apple"].update(self._apple_plan(m, lib_dir, media_dir, rec))
                    c["suggested"] = False
                    # (the media folder a dataset of its own by now: its record size is its own, and said as any dataset's)
                    if c["advice"] in ("split", "resize") and c["apple"].get("step") != "done":
                        c["advice"] = "apple"
                c["now_rs"] = rec.get("rs")
                out.append(c)
        self._cand = (time.time(), out)
        return out

    def _apple_plan(self, m: dict, lib_dir: str, media_dir: str, rec: dict) -> dict:
        """Converting an Apple Music library's media folder by hand, with only that folder (or one in it) mounted here: the
        optimizer can't copy what it can't see, so the page gives the commands for the TrueNAS shell, and this says where
        it is from what can be seen — TrueNAS's datasets (its API) and the dataset this folder is mounted from. Nothing is
        kept: {"step": "api" (TrueNAS can't be asked) | "create" | "copy" | "restart" | "done", "src" and "dst" (the folder
        copied and the new dataset's, on the host), "create": [{"name", "rs", "alt", "there", "now", "ok"}], "rename":
        [from, to], "child": the media folder's dataset, "old": [[the old copy, what took its place]]}; or {"why"} where
        it can't be. The library's own folder becomes a dataset too where it's a folder directly inside one (a dataset
        can only be made directly inside another), with the record size for the rest of the library; where it's a
        dataset already, only the media folder is converted."""
        ds_root = "/mnt/" + m["source"]
        child = media_dir[len("/mnt/"):]
        olds = [[_old_path(lib_dir), lib_dir], [_old_path(media_dir), media_dir]]
        if ds_root == media_dir or ds_root.startswith(media_dir + "/"):  # mounted from the media folder's own dataset
            return {"step": "done", "child": child, "old": olds}
        best, alt = rec.get("best"), rec.get("alt")
        if not best:
            return {"why": M("Its files aren’t read yet, so no record size is recommended for it.")}
        name = os.path.basename(media_dir)
        create: list[dict]
        if lib_dir == ds_root:  # the library's folder a dataset already: only its media folder to convert
            src, create = media_dir, [{"name": child + "-new", "rs": best, "alt": alt}]
        elif os.path.dirname(lib_dir) == ds_root:
            src, new = lib_dir, lib_dir[len("/mnt/"):] + "-new"
            create = [{"name": new, "rs": APPLE_REST_RS, "alt": APPLE_REST_ALT}, {"name": f"{new}/{name}", "rs": best, "alt": alt}]
        else:
            return {"why": M("The library’s folder {folder} isn’t directly inside its dataset {dataset}, and a dataset can only be made directly inside another.",
                             folder=lib_dir, dataset=m["source"])}
        plan = {"src": src, "dst": src + "-new", "create": create, "rename": [src[len("/mnt/"):] + "-new", src[len("/mnt/"):]], "child": child,
                "old": [o for o in olds if o[1] == src]}
        got = self._props(child)
        if got == "no-api":
            return dict(plan, step="api")
        if isinstance(got, dict):  # renamed into place, this app still mounted from the old folder: restarted, it's done
            return dict(plan, step="restart")
        for d in create:
            p = self._props(d["name"])
            d["there"] = isinstance(p, dict)
            d["now"] = p.get("recordsize") if isinstance(p, dict) else None
            d["ok"] = d["there"] and d["now"] in (d["rs"], d["alt"])
        return dict(plan, step="copy" if all(d["ok"] for d in create) else "create")

    # ------------------------------------------------------------ the steps
    def plan(self, library: str, folder: str) -> dict:
        """The plan for turning ``folder`` of ``library`` into a dataset, raising ValueError where it can't be."""
        c = next((x for x in self.candidates() if x["library"] == str(library) and x["folder"] == folder), None)
        if not c or (c.get("why") and not c.get("partial")) or not c.get("child"):
            raise ValueError(str((c or {}).get("why") or "not a folder that can become a dataset"))
        if self.state and self.state.get("step") not in (None, "done"):
            raise ValueError("another folder is being moved")
        part = c.get("partial") or {}
        st: dict = dict(c, step=part.get("step") or "create", started=time.time(), log=[], scope=self._default_scope())
        st.pop("partial", None)
        if part.get("old_path"):  # picked up past the set-aside: the old folder is where it was put
            st["old_path"] = part["old_path"]
            st["picked_up"] = part["step"]
            if part["step"] == "switch":  # (compared again, the new dataset against the old folder: what Switch shows)
                st["compare"] = self._folder("compare", path=part["old_path"], to=st["temp_folder"])
                st["compare_at"] = time.time()
        elif part:
            st["picked_up"] = part["step"]
        with self.lock:
            self.state = st
            self.cancelled = None
        self._save()
        return self.refresh()

    def _default_scope(self) -> str:
        """Both servers where a mirror is watched (the files are the same, so the record size that suits them is too),
        else this one."""
        return "both" if self._mirror_watched((self.state or {}).get("library")) else "this"

    def set_scope(self, scope: str) -> dict:
        """Both servers, or this server only: chosen before the copy."""
        st = self._moving()
        if scope not in ("both", "this"):
            raise ValueError("scope must be both or this")
        if st.get("step") not in ("create", "copy"):
            raise ValueError("chosen before the switch")
        st["scope"] = scope
        self._save()
        return self.refresh()

    def confirm(self, what: str) -> dict:
        """What you say you've done where the app can't see it: the folder sync paused here before the set-aside
        (sync_paused), resumed after the switch (sync_resumed), or, with no Syncthing found, nothing else syncing the folder
        in a way that would carry the new dataset or the old folder away (sync_checked). With Syncthing connected (System →
        Syncthing), done through its API instead: its ignore patterns added (sync_ignore), the folder paused (sync_pause)
        or resumed (sync_resume)."""
        st = self._moving()
        if what in ("sync_ignore", "sync_pause", "sync_resume"):
            f, rel = self.app.syncthing.folder_over(st.get("folder") or "")
            if f is None:
                raise ValueError(M("Syncthing doesn’t show a folder over this one: check again."))
            if what == "sync_resume" and st.get("step") != "verify":
                raise ValueError("resumed once the dataset is in place")
            if what == "sync_resume" and not self._sync_sees_now(st):
                raise ValueError(M("Not yet: Syncthing has to see the dataset first (restarted since it took the folder’s place), or it sends every file as deleted."))
            try:
                if what == "sync_ignore":
                    self.app.syncthing.add_ignores(f["id"], self._ignore_lines(st, root_over(st.get("folder") or "", rel)))
                elif what == "sync_pause":
                    self.app.syncthing.pause(f["id"], True)
                    st["sync_paused"] = time.time()
                else:
                    self.app.syncthing.pause(f["id"], False)
                    self.app.syncthing.rescan(f["id"], rel)  # (the dataset in the folder's place, read now rather than at the next interval)
                    st["sync_resumed"] = time.time()
            except SyncthingError as e:
                if e.code == "reach" and what in ("sync_pause", "sync_resume"):  # (busy, or away: it may have done it all the same)
                    raise ValueError(M("Syncthing didn’t answer in time ({why}): it may be busy, or not reachable from here. It may have "
                                       "done it all the same: this step looks again by itself, and Check Again looks now. Syncthing’s own page shows "
                                       "whether “{label}” is {state}.", why=e.cause or e.why, label=f.get("label") or f["id"],
                                       state=M("paused") if what == "sync_pause" else M("resumed"))) from None
                raise ValueError(e.why) from None
            self._save()
            return self.refresh()
        if what == "files_checked":  # (the files of the old copy not in the dataset now, said to be gone on purpose)
            if st.get("step") != "verify" or not st.get("old_path"):
                raise ValueError("nothing to confirm")
            st[what] = _not_ours(self._folder("compare", path=st["old_path"], to=st["folder"]).get("missing"))
            self._save()
            return self.refresh()
        if what == "mirror_files_checked":  # (the folder not compared with the other site's from here: compared by hand, you say)
            if st.get("step") != "verify":
                raise ValueError("nothing to confirm")
            st[what] = True
            self._save()
            return self.refresh()
        if what in ("apps_stopped", "apps_started"):  # (the apps that use the folder, stopped or started again by you)
            a = st.setdefault("apps", {})
            if what == "apps_stopped":
                if st.get("step") != "switch" or st.get("copying"):
                    raise ValueError(M("Not yet: the apps are stopped once the copy is done, just before the old folder is set aside."))
                a.update(by_hand=True, stopped=time.time())
                a.pop("started", None)
            else:
                if st.get("step") != "verify":
                    raise ValueError(M("Not yet: the apps are started again once the dataset is in the folder’s place."))
                a["started"] = time.time()
                self._trash_back(st)
            self._save()
            return self.refresh()
        if what not in ("sync_paused", "sync_resumed", "sync_checked", "plex_restarted", "sync_restarted", "sync_seen"):
            raise ValueError("nothing to confirm")
        if what in ("sync_resumed", "plex_restarted", "sync_restarted", "sync_seen") and st.get("step") != "verify":
            raise ValueError("resumed once the dataset is in place")
        if what == "sync_resumed" and not self._sync_sees_now(st):
            raise ValueError(M("Not yet: Syncthing has to see the dataset first (restarted since it took the folder’s place), or it sends every file as deleted."))
        if what == "sync_seen" and not st.get("sync_resumed"):
            raise ValueError("resume the folder sync first")
        st[what] = time.time()
        self._save()
        return self.refresh()

    def cancel(self) -> dict | None:
        """Stop and forget (before the switch: nothing has changed but the new dataset, which you delete). The copy is
        stopped too, if it's running or queued. What was cancelled is kept to say so (snapshot's "cancelled": the folder as
        it was, and whether the new dataset is still there to delete) until it's dismissed or another conversion starts;
        a finished conversion closed (step done) is just forgotten. Returns what was cancelled (None: nothing was)."""
        st = self.state
        if st and st.get("step") in ("switch", "verify") and st.get("old_path"):
            raise ValueError(M("Not now: the old folder is set aside. Put it back first (Undo, in step 2 on [the Child Dataset page](/dataset#guide-now)), then cancel."))
        if st and st.get("queued"):
            self.app.jobs.remove(kind="copy", args={"folder": st["folder"], "mirror": bool(st.get("mirror"))})
        job = self.app.jobs.job
        copying = bool(job and job.kind == "copy" and job.state.get("running") and st and job.state.get("folder") == st.get("folder"))
        if copying:
            self.app.jobs.cancel()  # (the job, not only the optimizer: logged as cancelled, the next in the queue started)
        self._folder("stop")
        if st and self._apps_down(st) and not (st.get("apps") or {}).get("by_hand") and (st.get("apps") or {}).get("names"):
            try:  # (the apps stopped for the switch started again: the folder is as it was)
                self.start_apps(st)
                st["apps"]["started"] = time.time()
            except ValueError as e:
                self.app.activity.event("optimizer", M("{why}", why=str(e)))
        if st and st.get("step") in HOLD_STEPS:  # (cancelled past the copy: Plex's automatic empty trash as it started)
            self._trash_back(st)
        told = None
        if st and st.get("step") in UNDER_WAY:
            temp = st.get("temp_folder") or (st.get("folder") or "") + "-new"
            told = {"folder": st.get("folder"), "host_folder": st.get("host_folder") or st.get("folder"), "title": st.get("title"),
                    "library": st.get("library"), "step": st.get("step"), "temp": st.get("temp"), "temp_folder": temp,
                    "left": os.path.isdir(temp), "copy_stopped": copying, "at": time.time()}
        with self.lock:
            self.state = None
            self.cancelled = told
            self._cand = None  # (the folder's row as it is now on disk: the new dataset still there, or not)
        self._save()
        if told:
            self.app.activity.event("optimizer", M("Converting {folder} to a dataset was cancelled: the folder is as it was",
                                                   folder=told["host_folder"]))
        return told

    def dismiss(self) -> dict:
        """The note that a conversion was cancelled, closed."""
        with self.lock:
            self.cancelled = None
        return self.snapshot()

    def refresh(self, force: bool = False) -> dict:
        """Check the current step's conditions again (``force``: Check Again — the other site's files compared afresh too).
        {"state", "checks"}."""
        st = self.state
        if not st:
            self.checks = []
            return self.snapshot()
        step = st.get("step")
        checks: list[dict] = []
        check = self._checker(checks)
        self._reconcile(st)
        step = st.get("step")
        if step == "create":
            self._check_create(st, check)
        elif step == "copy":
            self._check_copy(st)
        elif step == "switch":
            self._check_switch(st, check)
        elif step == "verify":
            self._check_verify(st, check)
        if step in HOLD_STEPS or (step in UNDER_WAY and "was" not in (st.get("trash") or {})):
            self._trash_look(st)  # (Plex's automatic empty trash: how it started, and as it is now for the page)
        if step in UNDER_WAY:
            self._check_mirror(st, check, force)  # (the mirror first: chosen, or not, decides what the folder sync is asked)
            self._check_sync(st, check)
        if step == "verify":  # (the folder sync resumed, and seen to find the files, before they're compared with the mirror's: it's what brings them in step)
            ids = [c["id"] for c in checks]
            if "mirror_files" in ids:
                sync = [c for c in checks if c["id"] in SYNC_VERIFY]
                rest = [c for c in checks if c["id"] not in SYNC_VERIFY]
                at = next(i for i, c in enumerate(rest) if c["id"] == "mirror_files")
                checks[:] = rest[:at] + sync + rest[at:]
        if step == "switch" and not st.get("copying") and not st.get("old_path"):
            # last, after the checks that gate step 3's button: Next points at what's in the way, not at a button that won't press
            check("renamed", False, M("The old folder set aside"),
                  M("Waiting for you: Compare, Then Set the Old Folder Aside, step 2 on [the Child Dataset page](/dataset#guide-now). Its button turns on once everything before it is done."))
        with self.lock:
            self.checks = checks
            self.checked_at = time.time()
            self.waits = {k: v for k, v in self.waits.items() if any(c["id"] == k and not c["ok"] and c["since"] for c in checks)}
        self._save()
        told = (step, bool(st.get("old_path")))
        if told != getattr(self, "_told", None):  # where it is, told to the other side (its marker) as it changes
            self._told = told
            pub = getattr(self.app, "publish_peers", None)
            if pub:
                threading.Thread(target=pub, name="peers", daemon=True).start()
        # Health says when a step waits on you: checked again whenever what's next changes
        waiting = (step, st.get("copying"), next((c["id"] for c in checks if not c["ok"]), None))
        if waiting != getattr(self, "_waiting", None):
            self._waiting = waiting
            run = getattr(self.app, "run_checks_async", None)
            if run:
                run()
        return self.snapshot()

    def _check_create(self, st: dict, check) -> None:
        ready = self.client.ready()
        if not check("optimizer", ready, M("The optimizer is running"),
                     "" if ready else M("Set it up first: see the top of this page.")):
            return
        status = self.client.status(fresh=True)
        f = self._folder("probe", path=st["folder"])
        check("folder", bool(f.get("exists") and f.get("parent_writable")), M("The optimizer can rename the folder"),
              "" if f.get("parent_writable") else M("It needs the media mounted writable (its volumes, in the app’s YAML)."))
        need = int(st.get("size") or 0) * MARGIN
        free = f.get("free")
        check("space", free is None or free >= need, M("Room for a second copy"),
              M("{free} free, {need} needed.", free=_gb(free), need=_gb(need)) if free is not None else "")
        props = self._props(st["temp"])
        if props == "no-api":
            check("api", False, M("The TrueNAS API is connected"),
                  M("It’s how the new dataset’s record size and compression are checked: [System → TrueNAS](/system#truenas)."))
            return
        if not check("dataset", props is not None, M("The new dataset {name} is there", name=st["temp"]),
                     "" if props else M("Create it in TrueNAS: the commands are on [the Child Dataset page](/dataset#guide-now).")) or not isinstance(props, dict):
            return
        rs = props.get("recordsize")
        good = rs in (st.get("rs"), st.get("alt"))
        check("recordsize", good, M("Record size {size}", size=_rs(rs)),
              "" if good else M("It should be {best} (or {alt}): set it in TrueNAS before copying, or the files are written "
                                "with the wrong one.", best=_rs(st.get("rs")), alt=_rs(st.get("alt"))))
        g = zfslog.grade(props.get("compression"))
        check("compression", g == zfslog.GOOD, M("Compression {value}", value=props.get("compression")),
              "" if g == zfslog.GOOD else M("It should be ZSTD (levels 3 to 19): set it in TrueNAS before copying."))
        self._check_snapshots(st, check)
        check("snapshot", True, M("A snapshot of {dataset} first", dataset=st.get("dataset") or "?"),
              M("Taken through TrueNAS as the copy starts, so the folder as it is now can always be got back; the copy doesn’t start "
                "without it. Kept {days} days.", days=safety.life(self.app) // 86400))
        st["owner"] = {"uid": f.get("uid"), "gid": f.get("gid"), "mode": f.get("mode")}
        st.setdefault("seen", time.time())  # (when it was first there: an optimizer started before can't see it)
        t = self._folder("probe", path=st["temp_folder"])
        if not self._sees(st, check, status, bool(t.get("exists") and t.get("is_mount")), st["temp_folder"], st["seen"]):
            return
        check("writable", bool(t.get("writable")), M("The optimizer can write to it"),
              "" if t.get("writable") else M("Give it the folder’s owner: {uid}:{gid}.", uid=f.get("uid"), gid=f.get("gid")))

    def _sees(self, st: dict, check, status: dict, sees: bool, path: str, seen: float) -> bool:
        """Whether the optimizer sees a dataset TrueNAS has (at ``path``, there since ``seen``). Its
        media volume shows it new datasets only with propagation (rslave); otherwise it sees them once
        restarted — which it can be here (restart()). Said as it is: restarting now, needed (started
        before the dataset), or restarted since and still not seen (something else is wrong)."""
        if sees:
            check("sees", True, M("The optimizer sees the new dataset"))
            return True
        props = status.get("propagation") or {}
        root = next((r for r in props if path.startswith(r.rstrip("/") + "/")), None)
        since, asked = status.get("since"), st.get("restart_asked")
        snippet, action = "", ""
        if asked and not (since and since > asked):
            check("sees", False, M("The optimizer sees the new dataset"), M("Restarting Dionysus… this is checked again once it’s back (a minute or so)."),
                  level="waiting", doing=M("Restarting"), within=RESTART_WAIT,
                  late=lambda waited: howto.say("truenas.optimizer_not_back", waited=waited, app=self._app_name() or "dionysus"))
            return False
        if root and props.get(root):
            check("sees", False, M("The optimizer sees the new dataset"), M("Its media volume passes new datasets on: it should show up by itself in a few seconds."),
                  action="restart", level="waiting", doing=M("Waiting"), within=SEES_WAIT,
                  late=lambda waited: M("Its media volume passes new datasets on, yet the optimizer hasn’t seen {path} after {waited}. Restart Now restarts "
                                        "Dionysus (both its containers, a minute or so); if it still isn’t seen, the dataset has to be inside the folder "
                                        "mounted there.", path=path, waited=waited))
            return False
        swap = None
        if since and since > seen:
            detail = M("The optimizer was started after the dataset appeared, yet doesn’t see it at {path}: the dataset has to be inside the folder mounted there.",
                       path=path)
        else:
            action = "restart"
            detail = M("The optimizer was started before the dataset appeared, so it needs a restart to see it. Restart Now restarts Dionysus "
                       "(both its containers, a minute or so); anything running picks up where it was. That’s all this step needs.")
            if root:  # (optional: the media volume's entry in the YAML, as it is and as it would read, so a new dataset is seen without a restart)
                info = self._optimizer_info()
                opt = info.get("optimizer") or {}
                swap = {"app": info.get("app") or "dionysus", "service": opt.get("service_name") or "", "target": root,
                        "before": (opt.get("entries") or {}).get(root) or "",
                        "after": (f"      - type: bind\n        source: {zfs.host_path(root, zfs.mounts()) or root}\n        target: {root}\n"
                                  "        bind:\n          propagation: rslave")}
        check("sees", False, M("The optimizer sees the new dataset"), detail, snippet, action, swap=swap)
        return False

    def _optimizer_info(self) -> dict:
        """This app's containers as TrueNAS sees them (optimizing._containers): {} when it can't be asked."""
        try:
            return self.app.optimizing._containers() or {}
        except Exception:  # noqa: BLE001 — not connected: nothing known
            return {}

    def _app_name(self) -> str | None:
        return self._optimizer_info().get("app")

    def restart(self) -> dict:
        """Restart Dionysus (both containers) through TrueNAS, so the optimizer sees a dataset made
        since it started. TrueNAS carries it out: this app goes down with it, and picks up after."""
        st = self.state
        if not st or st.get("step") not in ("create", "switch"):
            raise ValueError("nothing here needs a restart")
        name = self._app_name()
        if not name:
            raise ValueError(howto.say("truenas.restart_dionysus"))
        with self.lock:
            st["restart_asked"] = time.time()
        self._save()
        try:
            with self.app.truenas() as tn:
                tn.call("app.redeploy", [name])
        except Exception as e:  # noqa: BLE001 — not allowed, or an older TrueNAS
            with self.lock:
                st.pop("restart_asked", None)
            self._save()
            raise ValueError(howto.say("truenas.restart_failed", app=name, why=str(e))) from None
        return self.snapshot()

    def _check_copy(self, st: dict) -> None:
        """The copy runs as a file job (CopyJob, below), which updates this state when it ends; a
        copy marked running with no job behind it (stopped some other way) isn't running."""
        if st.get("copying") and not st.get("queued") and not self.app.jobs.busy():
            st["copying"] = False

    def copy_finished(self, result: dict) -> None:
        """The copy (CopyJob) ended: on to the switch, or, after the last pass, compare both copies."""
        st = self.state
        if not st:
            return
        first = result.get("result") == "copied" and not st.get("mirror")
        move = False
        with self.lock:
            st["copy"] = result
            if first:
                st["step"] = "switch"
            elif result.get("result") == "copied":
                # the last pass is done: compare both, file by file, straight away — and when it was asked for
                # before moving the old folder, move it now (if both are the same)
                st["compare"] = self._folder("compare", path=st["folder"], to=st["temp_folder"])
                st["compare_at"] = time.time()
                st["last_pass"] = {k: result.get(k) for k in ("files_total", "copied", "skipped", "removed")}
                move = bool(st.pop("move_after", False)) and bool(st["compare"].get("same"))
            else:
                st.pop("move_after", None)
            st["copying"] = False
        self._save()
        if first:
            # the copy is done: the last pass straight after (what changed meanwhile, then both compared),
            # so the result is there to see — it's run again just before the old folder is moved
            try:
                self.start_copy(mirror=True)
            except ValueError:
                pass
        if move:
            try:
                self.rename_old(from_pass=True)
            except ValueError as e:
                st["move_error"] = str(e)
                self._save()

    def _check_switch(self, st: dict, check) -> None:
        self._check_copy(st)
        if st.get("copying"):
            return
        cmp = st.get("compare")
        if not cmp:  # the last pass runs by itself when the copy is done, and compares; not there: it didn't start, or didn't finish
            check("compare", False, M("Both copies the same, file by file"), M("Not compared yet: the last pass runs by itself once the copy is done."),
                  level="waiting", doing=M("Comparing"), within=COMPARE_WAIT,
                  late=lambda waited: M("The last pass hasn’t compared the two after {waited} (the copy ended: {result}). Press Copy Changes & Compare "
                                        "to run it again.", waited=waited, result=(st.get("copy") or {}).get("result") or "?"))
        else:
            check("compare", bool(cmp.get("same")), M("Both copies the same, file by file"),
                  M("{files} files, {size}.", files=cmp.get("files"), size=_gb(cmp.get("bytes"))) if cmp.get("same") else
                  M("Different: {list}", list=", ".join((cmp.get("missing") or []) + (cmp.get("different") or []) + (cmp.get("extra") or []))[:300]))
        self._check_apps_stopped(st, check)  # (before the set-aside: it gates it)
        if not st.get("old_path"):
            return  # (the "set aside" check comes after the ones that gate step 3's button: _run_checks)
        check("renamed", True, M("The old folder set aside"), M("Now {path}.", path=os.path.basename(st["old_path"])))
        props = self._props(st["child"])
        f = self._folder("probe", path=st["folder"])
        named = isinstance(props, dict) and bool(f.get("is_mount"))
        check("dataset", isinstance(props, dict), M("The dataset is now {name}, at the folder’s path", name=st["child"]),
              "" if isinstance(props, dict) else M("Rename it in TrueNAS: the command is in step 3 on [the Child Dataset page](/dataset#guide-now)."))
        if isinstance(props, dict) and not named:
            st.setdefault("renamed", time.time())
            self._sees(st, check, self.client.status(fresh=True), False, st["folder"], st["renamed"])
        if named:
            st["step"] = "verify"
            st["named"] = time.time()  # (the dataset in the folder's place from now: an app started before can't see it)
            self._released()  # the folder's path holds its files again: other file jobs carry on
            libdata = getattr(self.app, "libdata", None)
            if libdata is not None:  # (its files read again, as they are on the dataset: what's compared with the other site's)
                libdata.refresh(str(st.get("library") or ""), ("files",))

    def _check_files(self, st: dict, check) -> None:
        """Every file of the old copy in the dataset. They were the same at the switch (the last pass compared them), so a
        difference now is a change made since — by you, Plex, a tagger or a download: a file changed or new is said and
        stops nothing; one gone stops the old copy's deletion (it's the only copy left of it) until you say it went on
        purpose (files_checked: those files, as they were when you said so)."""
        old = st["old_path"]
        cmp = self._folder("compare", path=old, to=st["folder"])
        if cmp.get("error") or "files" not in cmp:
            check("files", False, M("Every file there"), M("The old copy and the dataset couldn’t be compared: {why}. Check again in a minute.",
                                                            why=str(cmp.get("error") or "?")))
            return

        def listed(names):
            return ", ".join(names[:5]) + (" …" if len(names) > 5 else "")

        missing, changed, added = (_not_ours(cmp.get(k)) for k in ("missing", "different", "extra"))
        name = os.path.basename(old)
        if missing and st.get("files_checked") != missing:
            check("files", False, M("Every file there"),
                  M("Not in the dataset, from the old copy: {list}. Deleted or moved since the switch? Then press They Were Removed on "
                    "Purpose. If not, copy them back from {old} first: once the old copy is deleted, they’re gone.",
                    list=listed(missing), old=name), action="files_checked")
            return
        said = [M("{files} files, {size}.", files=cmp.get("files"), size=_gb(cmp.get("bytes")))]
        if changed:
            said.append(M("Changed since the switch: {list}. {old} has them as they were.", list=listed(changed), old=name))
        if added:
            said.append(M("New since the switch: {list}.", list=listed(added)))
        if missing:
            said.append(M("Removed since the switch, as you said: {list}.", list=listed(missing)))
        detail = said[0]
        for part in said[1:]:
            detail = M("{first} {then}", first=detail, then=part)
        check("files", True, M("Every file there"), detail)

    def _plex_app(self) -> dict:
        """Plex's app as TrueNAS sees it (app.query): {"name", "ids" (its containers, new ones each time it's restarted),
        "running"}; or {"why"}: why it can't be (not on TrueNAS, no API key, a key not allowed to see apps, no app or
        more than one that runs Plex). Never raises: the restart step falls back to you restarting it and saying so."""
        try:
            with self.app.truenas() as tn:
                apps = tn.apps()
        except Exception as e:  # noqa: BLE001 — not on TrueNAS, no key, not allowed: you restart it
            return {"why": M("TrueNAS didn’t answer: {why}", why=str(e) or type(e).__name__)}
        me = (zfs.own_container_id() or "")[:12]
        ranked: list[tuple[int, dict]] = []
        for a in apps or []:
            if not isinstance(a, dict):
                continue
            wl = a.get("active_workloads") or {}
            conts = [c for c in wl.get("container_details") or [] if isinstance(c, dict)]
            if me and any(str(c.get("id") or "").startswith(me) for c in conts):
                continue  # (this app)
            name = str(a.get("name") or a.get("id") or "")
            images = [str(i) for i in wl.get("images") or []] + [str(c.get("image") or "") for c in conts]
            words = [name, str((a.get("metadata") or {}).get("name") or "")] + images
            text = " ".join(words).lower()
            if "plex" not in text or any(x in text for x in ("plex-cache", "plexcache", "dionysus")):
                continue
            # the app named plex first, then one running Plex's own image, then one only named for it (Plex Auto Languages…)
            rank = 0 if name.lower() == "plex" else 1 if any("pms-docker" in i or i.split(":")[0].endswith("/plex") for i in images) else 2
            ranked.append((rank, {"name": name, "ids": sorted(str(c.get("id") or "") for c in conts),
                                  "running": str(a.get("state") or "").upper() == "RUNNING"}))
        if not ranked:
            return {"why": M("none of TrueNAS’s apps runs Plex")}
        best = min(r for r, _ in ranked)
        top = [a for r, a in ranked if r == best]
        if len(top) > 1:
            return {"why": M("more than one of TrueNAS’s apps runs Plex: {names}", names=", ".join(a["name"] for a in top))}
        return top[0]

    def _check_plex_restart(self, st: dict, check) -> None:
        """Plex restarted: until it is, it keeps the old folder open where the dataset now is, and can fail to play from it.
        Through TrueNAS when it can be (plex_restart: app.redeploy; seen done once its app runs new containers, which a
        restart in TrueNAS's own page makes too); otherwise, or if that doesn't work, you restart it and say so
        (plex_restarted)."""
        title = M("Plex restarted, so it plays from the dataset")
        library = st.get("title") or os.path.basename(st.get("folder") or "")
        if st.get("plex_restarted"):
            check("plex_restarted", True, title, M("Play something from {library} to be sure.", library=library))
            return
        why = M("Until it restarts, Plex keeps the old folder open where the dataset now is, and can fail to play from it.")
        plex = self._plex_app()
        if plex.get("why"):
            st.pop("plex_restart_asked", None)
            check("plex_restarted", False, title,
                  M("{first} {then}", first=why, then=howto.say("truenas.restart_plex_yourself", reason=plex["why"], library=library)),
                  action="plex_restarted")
            return
        base = st.setdefault("plex_ids", plex["ids"])  # (its containers when this step was first looked at)
        if plex["running"] and plex["ids"] and plex["ids"] != base:
            st["plex_restarted"] = time.time()
            st.pop("plex_restart_asked", None)
            check("plex_restarted", True, title, M("TrueNAS restarted {app}. Play something from {library} to be sure.", app=plex["name"], library=library))
            return
        if st.get("plex_restart_asked"):
            check("plex_restarted", False, title, M("TrueNAS is restarting {app}: this step sees it back by itself.", app=plex["name"]),
                  action="plex_restart", level="waiting", doing=M("Restarting"), within=PLEX_RESTART_WAIT,
                  late=lambda waited: howto.say("truenas.app_not_back", app=plex["name"], waited=waited))
            return
        check("plex_restarted", False, title,
              M("{first} {then}", first=why, then=howto.say("truenas.restart_plex_hint", app=plex["name"])),
              action="plex_restart")

    def restart_plex(self) -> dict:
        """Plex restarted through TrueNAS (app.redeploy), once the dataset is in place; the verify step sees it back."""
        st = self.state
        if not st or st.get("step") != "verify":
            raise ValueError("Plex is restarted once the dataset is in place")
        plex = self._plex_app()
        if plex.get("why"):
            raise ValueError(howto.say("truenas.restart_plex_noapi", reason=plex["why"]))
        with self.lock:
            st.setdefault("plex_ids", plex["ids"])
            st["plex_restart_asked"] = time.time()
            self.waits.pop("plex_restarted", None)
        self._save()
        try:
            with self.app.truenas() as tn:
                tn.call("app.redeploy", [plex["name"]])
        except Exception as e:  # noqa: BLE001 — a key not allowed to manage apps, or an older TrueNAS
            with self.lock:
                st.pop("plex_restart_asked", None)
            self._save()
            raise ValueError(howto.say("truenas.restart_plex_failed", app=plex["name"], why=str(e))) from None
        return self.refresh()

    # ------------------------------------------------------------ the apps that use the folder: stopped for the switch
    # st["apps"]: {"names": the apps seen running with the folder among their storage before they were stopped (the ones
    # started again), "stop_asked"/"start_asked": when TrueNAS was asked, "stopped"/"started": when they were seen so (or
    # said by you), "by_hand": stopped by you, TrueNAS's apps not known here}
    def apps_over(self, st: dict, fresh: bool = False) -> dict:
        """The TrueNAS apps that have the library folder among their storage (truenas.mounts_folder: the folder, a folder
        above it, or one inside it) — but this app (its optimizer does the copy) and Syncthing's (the folder sync's own
        steps pause it and restart it): {"apps": [{"name", "state", "running"}], "states": {name: state} of every app}; or
        {"why"}: why they can't be known (not on TrueNAS, no API key, a key not allowed to see apps). Kept a few seconds."""
        host = str(st.get("host_folder") or st.get("folder") or "")
        cached = self._apps
        if not fresh and cached and cached[1] == host and time.time() - cached[0] < APPS_FOR:
            return cached[2]
        try:
            with self.app.truenas() as tn:
                apps = tn.apps(config=True)
        except Exception as e:  # noqa: BLE001 — not on TrueNAS, no key, not allowed: you stop them yourself
            got: dict = {"why": M("TrueNAS didn’t answer: {why}", why=str(e) or type(e).__name__)}
        else:
            me = (zfs.own_container_id() or "")[:12]
            out, states = [], {}
            for a in apps or []:
                if not isinstance(a, dict):
                    continue
                name = str(a.get("name") or a.get("id") or "")
                state = str(a.get("state") or "").upper()
                states[name] = state
                conts = (a.get("active_workloads") or {}).get("container_details") or []
                if me and any(str((c or {}).get("id") or "").startswith(me) for c in conts):
                    continue  # (this app)
                if truenas.runs(a, "syncthing") or not truenas.mounts_folder(a, host):
                    continue
                out.append({"name": name, "state": state, "running": state not in ("STOPPED", "CRASHED")})
            got = {"apps": out, "states": states}
        self._apps = (time.time(), host, got)
        return got

    def _apps_down(self, st: dict) -> bool:
        """Whether the apps that use the folder were stopped for the switch and aren't started again yet."""
        a = st.get("apps") or {}
        return bool(a.get("stopped") or a.get("stop_asked")) and not a.get("started")

    def _check_apps_stopped(self, st: dict, check) -> None:
        """Switch: the apps that use the folder stopped before it's set aside (gate "aside"): through TrueNAS (Stop These
        Apps Now), seen stopped by itself; or, where TrueNAS's apps can't be seen, said by you."""
        title = M("The apps that use the folder stopped")
        a = st.setdefault("apps", {})
        if a.get("by_hand") and a.get("stopped"):
            check("apps_stopped", True, title, M("You stopped them. Start them again once the dataset is in place."))
            return
        got = self.apps_over(st)
        if got.get("why"):
            check("apps_stopped", False, title,
                  howto.say("truenas.stop_apps_yourself", reason=got["why"], folder=st.get("host_folder") or st.get("folder") or ""),
                  action="apps_stopped", gate="aside")
            return
        running = [x["name"] for x in got["apps"] if x["running"]]
        if running and not a.get("stop_asked"):  # (seen running before they're stopped: the ones started again after)
            a["names"] = sorted(set(a.get("names") or []) | set(running))
        names = a.get("names") or []
        if not running:
            if names:
                a.setdefault("stopped", time.time())
            check("apps_stopped", True, title,
                  M("Stopped: {apps}. They’re started again once the dataset is in place.", apps=", ".join(names)) if names else
                  M("No app but this one and Syncthing has the folder among its storage."))
            return
        why = M("{apps} have the folder among their storage. Running, they keep the old folder open where the dataset will be, and "
                "can take its files for gone while it’s set aside.", apps=", ".join(running))
        if a.get("stop_asked"):
            check("apps_stopped", False, title, M("TrueNAS is stopping {apps}: this step sees them stopped by itself.", apps=", ".join(running)),
                  action="apps_stop", gate="aside", level="waiting", doing=M("Stopping"), within=APPS_WAIT,
                  late=lambda waited: howto.say("truenas.apps_not_stopped", apps=", ".join(running), waited=waited))
            return
        check("apps_stopped", False, title, M("{first} {then}", first=why, then=howto.say("truenas.stop_apps_hint")),
              action="apps_stop", gate="aside")

    def stop_apps(self) -> dict:
        """The apps that use the folder stopped through TrueNAS (app.stop), once the copy is done and before the folder is
        set aside; the switch step sees them stopped."""
        st = self._moving()
        if st.get("step") != "switch" or st.get("copying"):
            raise ValueError(M("Not yet: the apps are stopped once the copy is done, just before the old folder is set aside."))
        got = self.apps_over(st, fresh=True)
        if got.get("why"):
            raise ValueError(howto.say("truenas.stop_apps_yourself", reason=got["why"], folder=st.get("host_folder") or st.get("folder") or ""))
        running = [x["name"] for x in got["apps"] if x["running"]]
        a = st.setdefault("apps", {})
        with self.lock:
            a["names"] = sorted(set(a.get("names") or []) | set(running))
            a["stop_asked"] = time.time()
            a.pop("started", None)
            a.pop("start_asked", None)
            self.waits.pop("apps_stopped", None)
        self._save()
        failed = []
        try:
            with self.app.truenas() as tn:
                for name in running:
                    try:
                        tn.call("app.stop", [name])
                    except Exception as e:  # noqa: BLE001 — a key not allowed to manage apps, or an older TrueNAS
                        failed.append((name, str(e)))
        except Exception as e:  # noqa: BLE001 — not reached
            failed = [(name, str(e)) for name in running]
        if failed:
            with self.lock:
                a.pop("stop_asked", None)
            self._save()
            raise ValueError(howto.say("truenas.stop_apps_failed", apps=", ".join(n for n, _ in failed), why=failed[0][1]))
        self.app.activity.event("optimizer", M("TrueNAS asked to stop {apps}, which use {folder}, for the switch",
                                               apps=", ".join(running), folder=st.get("host_folder") or st.get("folder")))
        return self.refresh()

    def _check_apps_started(self, st: dict, check) -> None:
        """Verify: the apps stopped for the switch started again, so they see the dataset in the folder's place: through
        TrueNAS (Start These Apps Now), seen running by itself; or, stopped by you, said by you. A conversion switched
        before the apps were stopped here (no st["apps"]): Plex restarted, as it was then."""
        a = st.get("apps")
        if a is None:
            self._check_plex_restart(st, check)
            return
        names, library = a.get("names") or [], st.get("title") or ""
        title = M("The apps started again, so they see the dataset")
        if a.get("started"):
            check("apps_started", True, title, M("{apps} running again. Play something from {library} to be sure.", apps=", ".join(names), library=library)
                  if names else M("Play something from {library} to be sure.", library=library))
            return
        if a.get("by_hand"):
            check("apps_started", False, title, howto.say("truenas.start_apps_yourself", library=library), action="apps_started")
            return
        if not names:
            return  # (no app had the folder: nothing to start)
        got = self.apps_over(st)
        if got.get("why"):
            check("apps_started", False, title, M("{first} {then}", first=got["why"], then=howto.say("truenas.start_apps_yourself", library=library)),
                  action="apps_started")
            return
        states = got.get("states") or {}
        down = [n for n in names if states.get(n) != "RUNNING"]
        if not down:
            a["started"] = time.time()
            self._trash_back(st)  # (Plex's automatic empty trash as it was, now that it runs again)
            check("apps_started", True, title, M("{apps} running again. Play something from {library} to be sure.", apps=", ".join(names), library=library))
            return
        if a.get("start_asked"):
            check("apps_started", False, title, M("TrueNAS is starting {apps}: this step sees them back by itself.", apps=", ".join(down)),
                  action="apps_start", level="waiting", doing=M("Starting"), within=APPS_WAIT,
                  late=lambda waited: howto.say("truenas.apps_not_back", apps=", ".join(down), waited=waited))
            return
        check("apps_started", False, title,
              M("{first} {then}", first=M("{apps} were stopped for the switch.", apps=", ".join(down)), then=howto.say("truenas.start_apps_hint")),
              action="apps_start")

    def start_apps(self, st: dict | None = None) -> dict:
        """The apps stopped for the switch started again through TrueNAS (app.start), once the dataset is in place (or the
        conversion cancelled: ``st``, the state being let go)."""
        cancelling = st is not None
        st = st if st is not None else self._moving()
        if not cancelling and st.get("step") != "verify":
            raise ValueError(M("Not yet: the apps are started again once the dataset is in the folder’s place."))
        a = st.get("apps") or {}
        names = a.get("names") or []
        if not names:
            raise ValueError(M("No app was stopped for the switch."))
        with self.lock:
            a["start_asked"] = time.time()
            self.waits.pop("apps_started", None)
        self._save()
        failed = []
        try:
            with self.app.truenas() as tn:
                for name in names:
                    try:
                        tn.call("app.start", [name])
                    except Exception as e:  # noqa: BLE001 — a key not allowed to manage apps, or an older TrueNAS
                        failed.append((name, str(e)))
        except Exception as e:  # noqa: BLE001 — not reached
            failed = [(name, str(e)) for name in names]
        if failed:
            with self.lock:
                a.pop("start_asked", None)
            self._save()
            raise ValueError(howto.say("truenas.start_apps_failed", apps=", ".join(n for n, _ in failed), why=failed[0][1]))
        self.app.activity.event("optimizer", M("TrueNAS asked to start {apps} again", apps=", ".join(names)))
        return self.snapshot() if cancelling else self.refresh()

    def _check_verify(self, st: dict, check) -> None:
        props = self._props(st["child"])
        f = self._folder("probe", path=st["folder"])
        ok = isinstance(props, dict) and f.get("is_mount")
        check("dataset", bool(ok), M("The folder is the dataset {name}", name=st["child"]))
        if isinstance(props, dict):
            check("settings", props.get("recordsize") in (st.get("rs"), st.get("alt")) and zfslog.grade(props.get("compression")) == zfslog.GOOD,
                  M("Record size {size}, compression {value}", size=_rs(props.get("recordsize")), value=props.get("compression")))
        self._check_apps_started(st, check)
        if st.get("old_path"):
            self._check_files(st, check)
        self._check_snapshots(st, check)
        before = st.get("plex_before")
        if before is None:
            return  # (its media server keeps no count of items, or couldn't be asked before the switch: nothing to compare)
        now_count = self._plex_count(st["library"])
        server = self.app.server_offers(library=str(st["library"])).product
        check("plex", now_count == before,
              M("{server} shows {now} items in {library}, as before", server=server, now=now_count, library=st.get("title")) if now_count == before else
              M("{server} shows {now} items in {library}; before: {before}. Restart {server}, wait for it to scan, then check again.",
                server=server, now=now_count, library=st.get("title"), before=before))

    # ------------------------------------------------------------ the disk, the folder sync and the other site
    def _reconcile(self, st: dict) -> None:
        """migration.json checked against the disk: what's there wins, and the page says what was put right
        (st["corrected"]). The old folder found set aside that the state doesn't know of: Switch, from there; the old folder
        the state says is set aside back at its name (put back by hand): set aside no more; gone, with the dataset in its
        place (deleted by hand): nothing left to compare it with."""
        folder = st.get("folder") or ""
        if not folder:
            return
        old, step, said = _old_path(folder), st.get("step"), None
        if step in ("create", "copy", "switch") and not st.get("old_path") and os.path.isdir(old) and not st.get("copying"):
            st.update(old_path=old, step="switch", copying=False, queued=False)
            st.setdefault("compare", self._folder("compare", path=old, to=st.get("temp_folder") or folder + "-new"))
            st.setdefault("compare_at", time.time())
            said = M("The old folder was found set aside as {name}: picked up from there.", name=os.path.basename(old))
        elif st.get("old_path") and not os.path.isdir(st["old_path"]):
            if step == "switch" and os.path.isdir(st.get("temp_folder") or ""):
                said = M("The old folder is back at its name: set it aside again when ready.")
                self._trash_back(st)  # (as undo_rename)
            else:
                said = M("The old folder isn’t there any more: nothing is left to compare the dataset with.")
            st.pop("old_path", None)
        if said is not None:
            st["corrected"] = said
            self._released()

    def _checker(self, into: list):
        """A function that adds a check to ``into`` and returns whether it's done.

        level: "" a step to do; "waiting" one that completes by itself, nothing asked of the user — ``doing`` is the word on
        its chip (Restarting, Reading…), ``within`` how many seconds it normally takes, and ``late(waited)`` what to say once
        it has taken longer: the check turns red with the way out; "warn" said but stopping nothing; "error" something wrong
        that stops the step (red). gate: what it stops besides the step's own button ("aside": setting the old folder aside).
        A waiting check's ``since`` is when it was first seen waiting (self.waits), kept while it's not done."""
        def check(cid, ok, title, detail="", cmd="", action="", level="", gate="", doing=None, within=0, late=None, swap=None):
            since = None
            if level == "waiting" and not ok:
                since = self.waits.setdefault(cid, time.time())
                if within and time.time() - since > within:
                    level = "error"
                    if late is not None:
                        detail = late(_waited(time.time() - since))
            into.append({"id": cid, "ok": ok, "title": title, "detail": detail, "cmd": cmd, "action": action, "level": level, "gate": gate,
                         "doing": doing or "", "since": since, "swap": swap})
            return ok
        return check

    def _check_gate(self) -> None:
        """What stops the set-aside looked at again by itself (the folder sync, the other site), the step's other checks as
        they were."""
        st, new = self.state or {}, []
        check = self._checker(new)
        if st.get("step") == "switch" and not st.get("copying"):
            self._check_apps_stopped(st, check)
        self._check_sync(st, check)
        self._check_mirror(st, check)
        ids = {c["id"] for c in new}
        with self.lock:
            self.checks = [c for c in self.checks if c["id"] not in ids] + new

    def blocking(self, gate: str | None = None) -> list[dict]:
        """The checks not done that stop the step (a warning stops nothing) — or, with ``gate``, only those that stop it."""
        with self.lock:
            checks = list(self.checks)
        return [c for c in checks if not c["ok"] and c.get("level") != "warn" and (gate is None or c.get("gate") == gate)]

    def _ignore_lines(self, st: dict, root: str) -> list[str]:
        """The ignore patterns the Syncthing folder at ``root`` (above the library folder) needs: the new dataset and the
        old folder, anchored at its root."""
        folder = st.get("folder") or ""
        temp, old = os.path.basename(st.get("temp_folder") or folder + "-new"), os.path.basename(_old_path(folder))
        rel = os.path.relpath(os.path.dirname(folder), root)
        return ["/" + (n if rel == "." else rel + "/" + n) for n in (temp, old)]

    def _check_sync(self, st: dict, check) -> None:
        """The folder sync over the folder: Syncthing's folder — through its API where it's connected (System → Syncthing),
        else by its marker on disk (.stfolder) — the folder itself, or one above whose ignore patterns leave out the new
        dataset and the old folder; paused here before the set-aside, resumed after. Through the API, each is a button
        here (sync_ignore, sync_pause, sync_resume); without it, you do it in Syncthing and say so. With no Syncthing
        found and a mirror chosen, said by you. Nothing with neither."""
        folder, step = st.get("folder") or "", st.get("step")
        if not folder:
            return
        api, rel = self.app.syncthing.folder_over(folder)  # (the folder in Syncthing over it, from its API)
        root = root_over(folder, rel) if api is not None else sync_root(folder)
        watched = self._mirror_watched(st.get("library")) or bool(self._mirror_seen(st.get("library")))
        if not root and not watched and not st.get("sync_paused"):  # (paused: said, even once the folder it was found in is set aside)
            return
        name = os.path.basename(folder)
        temp, old = os.path.basename(st.get("temp_folder") or folder + "-new"), os.path.basename(_old_path(folder))
        label = api["label"] if api is not None else ""
        if step in ("create", "copy"):
            if root == folder:
                check("sync_root", True, M("Syncthing’s folder “{label}” is the library folder itself", label=label) if api is not None else M("Syncthing’s folder is the library folder itself"),
                      M("Setting the folder aside stops Syncthing there instead of sending deletes, and the copy carries its .stfolder into the new dataset."))
            elif root:
                lines = self._ignore_lines(st, root)
                patterns = api.get("ignores") if api is not None else None
                missing = [ln for ln in lines if not (ignored_by(patterns, ln[1:]) if patterns is not None else ignored(root, ln[1:]))]
                if api is not None:
                    check("sync_ignore", not missing, M("Syncthing leaves out {temp} and {old}", temp=temp, old=old),
                          "" if not missing else M("Syncthing’s folder “{label}” is {root}, above the library folder: it would send the new dataset to the other site "
                                                   "as a second copy, and the set-aside as every file deleted. Add Them in Syncthing adds these lines to its ignore patterns:", label=label, root=root),
                          "\n".join(missing), action="" if not missing else "sync_ignore")
                else:
                    check("sync_ignore", not missing, M("Syncthing leaves out {temp} and {old}", temp=temp, old=old),
                          "" if not missing else howto.say("syncthing.ignore_add", root=root, file=os.path.join(root, SYNC_IGNORE)), "\n".join(missing))
            else:
                done = bool(st.get("sync_checked"))
                check("sync_checked", done, M("Nothing else syncs the folder in a way that would carry the new dataset or the old folder away"),
                      "" if done else M("No Syncthing folder was found over {folder}, yet there’s a mirror. If something else keeps it in step with the "
                                        "other site (another sync tool, a script), have it leave out {temp} and {old}, and pause it during the switch.",
                                        folder=folder, temp=temp, old=old), action="" if done else "sync_checked")
        elif step == "switch":
            if api is not None:
                paused = bool(api["paused"])
                check("sync_paused", paused or bool(st.get("old_path")), M("The folder sync paused here"),
                      "" if paused else M("Pause the Folder in Syncthing pauses “{label}” on this server before the old folder is set aside, and it stays paused until "
                                          "the dataset is in place. What the other site changes meanwhile waits there, and comes over once it’s resumed.", label=label),
                      action="" if paused or st.get("old_path") else "sync_pause", gate="aside")
            else:
                paused = bool(st.get("sync_paused"))
                check("sync_paused", paused or bool(st.get("old_path")), M("The folder sync paused here"),
                      "" if paused else howto.say("syncthing.pause_folder", name=name),
                      action="" if paused or st.get("old_path") else "sync_paused", gate="aside")
        elif step == "verify" and (st.get("sync_paused") or root):
            sees = self._check_sync_sees(st, check, api, rel, name)
            if api is not None:
                done = not api["paused"]
                if done:
                    st.setdefault("sync_resumed", time.time())  # (resumed in Syncthing itself: from when it was seen)
                check("sync_resumed", done, M("The folder sync resumed here"),
                      "" if done else M("Resume the Folder in Syncthing resumes “{label}” and asks it to scan the folder now: it finds the same files where they were, and sends nothing.", label=label),
                      action="" if done or not sees else "sync_resume")
                if done:
                    self._check_sync_scanned(st, check, api, rel, name)
            else:
                done = bool(st.get("sync_resumed"))
                check("sync_resumed", done, M("The folder sync resumed here"),
                      "" if done else M("Resume the folder in Syncthing on this server: it finds the same files where they were, and sends nothing."),
                      action="" if done or not sees else "sync_resumed")
                if done:
                    seen = bool(st.get("sync_seen"))
                    check("sync_seen", seen, M("Syncthing finds the files in the dataset"),
                          "" if seen else M("On Syncthing’s page on this server, wait until the folder over {name} shows Up to Date, then open Recent Changes: none "
                                            "of {name}’s files may show as deleted. If any do, pause the folder at once and keep the old copy: it’s what they’re "
                                            "put back from. Then press Syncthing Finds Them.", name=name),
                          action="" if seen else "sync_seen")

    def _sync_sees_now(self, st: dict) -> bool:
        """Whether Syncthing sees the dataset in the folder's place now (its check looked at afresh): what resuming the folder
        sync waits for."""
        got: list[dict] = []
        self._check_sync(st, self._checker(got))
        c = next((c for c in got if c["id"] == "sync_sees"), None)
        return c is None or bool(c["ok"])

    def _check_sync_sees(self, st: dict, check, api: dict | None, rel: str, name: str) -> bool:
        """Syncthing sees the dataset that took the folder's place: an app's container sees a dataset mounted after it started
        only when its volume passes new mounts on (propagation rslave); otherwise only once it's restarted. Until then it finds
        an empty folder where the files were, and, resumed, records each of them as deleted and sends that to the other site.
        Seen by when it started (its API's startTime), or by its volume's propagation (its app's YAML, through TrueNAS); with
        neither, said by you. Restarted from here through TrueNAS when its app is found (sync_restart)."""
        title = M("Syncthing sees the dataset in the folder’s place")
        sync = self.app.syncthing
        named = float(st.get("named") or st.setdefault("named", time.time()))
        started = sync.started() if api is not None else None
        if started and started > named:
            return check("sync_sees", True, title, M("Syncthing was started after the dataset took the folder’s place."))
        info = sync.app_info()
        if self._propagates(info, api, rel, st.get("folder") or ""):
            return check("sync_sees", True, title, M("Syncthing’s volume passes new datasets on (rslave): it sees the dataset without a restart."))
        if not started and float(st.get("sync_restarted") or 0) > named:
            return check("sync_sees", True, title, M("Syncthing was restarted after the dataset took the folder’s place."))
        resumed = api is not None and not api["paused"]
        why = M("Syncthing was started before the dataset took {name}’s place, and an app’s container doesn’t see a dataset mounted after it "
                "started. Resumed now, it would find {name} empty, record every file in it as deleted, and send that to the other site. Restart "
                "Syncthing first: the folder stays paused.", name=name)
        if resumed:
            why = M("Syncthing was resumed before it could see the dataset: it may be recording {name}’s files as deleted and sending that to the other site. "
                    "Pause the Folder in Syncthing now, then restart Syncthing. Keep the old copy until the folder sync has been seen to find every file.", name=name)
            return check("sync_sees", False, title, why, action="sync_pause", level="error")
        asked = st.get("sync_restart_asked")
        if api is not None and asked and not (started and started > asked):
            return check("sync_sees", False, title, M("TrueNAS is restarting Syncthing’s app: this step sees it back by itself."),
                         level="waiting", doing=M("Restarting"), within=RESTART_WAIT,
                         late=lambda waited: M("Syncthing hasn’t answered as restarted after {waited}. Restart its app in TrueNAS (Apps), then press Check Again.", waited=waited))
        if info and info.get("name"):
            return check("sync_sees", False, title, M("{first} {then}", first=why, then=M("Restart Syncthing Now restarts its app {app} through TrueNAS.", app=info["name"])),
                         action="sync_restart")
        if api is not None and started:  # (its start seen through its API: restarted anywhere, it's seen)
            return check("sync_sees", False, title, M("{first} {then}", first=why, then=M("Restart its app in TrueNAS (Apps), or its container, then press Check Again.")))
        return check("sync_sees", False, title, M("{first} {then}", first=why, then=M("Restart its app in TrueNAS (Apps), or its container, then press I’ve Restarted Syncthing.")),
                     action="sync_restarted")

    @staticmethod
    def _propagates(info: dict | None, api: dict | None, rel: str, folder: str) -> bool:
        """Whether the Syncthing app's volume that holds the library folder passes datasets mounted later on into its container
        (its bind's propagation, from its YAML): matched by the path in its container (its API's folder path), or by the host
        path."""
        vols = (info or {}).get("volumes") or []
        inside = ((api or {}).get("path") or "").rstrip("/")
        inside = inside + "/" + rel if inside and rel else inside
        try:
            host = (zfs.host_path(folder) or "") if folder else ""
        except Exception:  # noqa: BLE001 — not known: matched inside only
            host = ""

        def under(path: str, top: str) -> bool:
            top = top.rstrip("/")
            return bool(path and top) and (path == top or path.startswith(top + "/"))
        best = None
        for v in vols:
            for path, top in ((inside, v.get("target") or ""), (host, v.get("source") or "")):
                if under(path, top) and (best is None or len(top) > best[0]):
                    best = (len(top), v)
        return best is not None and best[1].get("propagation") in SEES_PROPAGATION

    def restart_sync(self) -> dict:
        """Syncthing's app restarted through TrueNAS (app.redeploy), so its container sees the dataset in the folder's place
        before the folder is resumed. With its API connected, seen done once it answers started since; without, done when
        TrueNAS takes the restart."""
        st = self._moving()
        if st.get("step") != "verify":
            raise ValueError("Syncthing is restarted once the dataset is in place")
        info = self.app.syncthing.app_info()
        if not info or not info.get("name"):
            raise ValueError(M("TrueNAS doesn’t show one app that runs Syncthing: restart it in TrueNAS yourself (Apps), then check again."))
        api, _rel = self.app.syncthing.folder_over(st.get("folder") or "")
        with self.lock:
            st["sync_restart_asked"] = time.time()
            self.waits.pop("sync_sees", None)
        self._save()
        try:
            self.app.syncthing.restart_app(info["name"])
        except Exception as e:  # noqa: BLE001 — a key not allowed to manage apps, or an older TrueNAS
            with self.lock:
                st.pop("sync_restart_asked", None)
            self._save()
            raise ValueError(M("TrueNAS couldn’t restart {app}: {why}. Restart it in TrueNAS yourself (Apps), then check again.", app=info["name"], why=str(e))) from None
        if api is None:
            st["sync_restarted"] = time.time()
        self._save()
        return self.refresh()

    def _check_sync_scanned(self, st: dict, check, api: dict, rel: str, name: str) -> None:
        """Once resumed, Syncthing has scanned the folder and finds the dataset's files: a sample of them looked up in its
        records (/rest/db/file), none recorded as deleted. Until it's seen, the old copy stays: a folder sync that can't see the
        dataset sends its files to the other site as deleted, and the old copy is what they're put back from."""
        title = M("Syncthing has scanned the dataset and finds its files")
        if st.get("sync_scanned"):
            check("sync_scanned", True, title, M("{n} of its files looked up in Syncthing’s records: none recorded as deleted.", n=st["sync_scanned"].get("files", 0)))
            return
        sync, resumed = self.app.syncthing, float(st.get("sync_resumed") or 0)
        last = sync.last_scan(api["id"])
        if not last or last < resumed:
            check("sync_scanned", False, title, M("Waiting for Syncthing to finish scanning “{label}” since it was resumed.", label=api.get("label") or api["id"]),
                  level="waiting", doing=M("Scanning"), within=SCAN_WAIT,
                  late=lambda waited: M("Syncthing hasn’t finished a scan of “{label}” in {waited}. Look at the folder on Syncthing’s page here, then press Check Again.",
                                        label=api.get("label") or api["id"], waited=waited))
            return
        patterns = api.get("ignores") or []
        prefix = rel.strip("/") + "/" if rel.strip("/") else ""
        sample = [r for r in _sample_files(st.get("folder") or "") if not ignored_by(patterns, prefix + r)][:SYNC_SAMPLE]
        states = {r: sync.file_state(api["id"], prefix + r) for r in sample}
        gone = sorted(r for r, v in states.items() if v == "deleted")
        if gone:
            check("sync_scanned", False, title,
                  M("Syncthing has {count} of {n} files looked up recorded as deleted ({list}): it doesn’t see the dataset, and sends that to the other site. "
                    "Pause the Folder in Syncthing now, restart Syncthing, and keep the old copy: it’s what the files are put back from.",
                    count=len(gone), n=len(sample), list=", ".join(gone[:5]) + (" …" if len(gone) > 5 else "")),
                  action="sync_pause" if not api["paused"] else "", level="error")
            return
        unknown = sorted(r for r, v in states.items() if v != "there")
        if unknown:
            check("sync_scanned", False, title, M("Syncthing has no record yet of {list}: waiting for it to scan them.", list=", ".join(unknown[:5]) + (" …" if len(unknown) > 5 else "")),
                  level="waiting", doing=M("Scanning"), within=SCAN_WAIT,
                  late=lambda waited: M("After {waited}, Syncthing still has no record of {list}. Look at the folder on Syncthing’s page here, then press Check Again.",
                                        waited=waited, list=", ".join(unknown[:5])))
            return
        st["sync_scanned"] = {"at": time.time(), "files": len(sample)}
        check("sync_scanned", True, title, M("{n} of its files looked up in Syncthing’s records: none recorded as deleted.", n=len(sample)))

    def _check_snapshots(self, st: dict, check) -> None:
        """Said (a warning) when no periodic snapshot task in TrueNAS will take snapshots of the dataset: a task on the parent
        that isn't recursive leaves a child dataset out. Nothing said when TrueNAS can't be asked."""
        child = str(st.get("child") or "")
        if not child:
            return
        try:
            with self.app.truenas() as tn:
                got = tn.call("pool.snapshottask.query")
        except Exception:  # noqa: BLE001 — no TrueNAS, no permission: not said
            return
        if not isinstance(got, list):  # (no answer to go by: not said)
            return
        tasks = [t for t in got if isinstance(t, dict) and t.get("enabled", True)]
        if any(snapshots_cover(t, child) for t in tasks):
            return
        title = M("Periodic snapshots of {name}", name=child)
        flat = [t for t in tasks if child.startswith(str(t.get("dataset") or "").rstrip("/") + "/") and not t.get("recursive")]
        if flat:
            check("snapshots", False, title,
                  howto.say("truenas.snapshots_not_recursive", parent=str(flat[0].get("dataset")), name=child), level="warn")
        else:
            check("snapshots", False, title,
                  howto.say("truenas.snapshots_none", name=child), level="warn")

    def _mirror_seen(self, library) -> dict | None:
        """A mirror of the library's files seen though not chosen on the Mirror page — a server of the account with the same
        files, or another Dionysus sharing the folders (tools.mirrored, as every tool goes by) — or None."""
        if not library:
            return None
        from .tools import mirrored
        try:
            seen = mirrored(self.app, str(library))
        except Exception:  # noqa: BLE001 — not known: none seen
            return None
        return seen if seen and seen.get("how") != "watched" else None

    def _seen_text(self, seen: dict):
        return M("{name} looks like a mirror of this library ({library} there), but the library isn’t marked as mirrored, so the conversion can’t "
                 "check it or work with it. Mark it as the mirror, or say the library has no mirror (here, or on the [Mirror page](/mirrors)).",
                 name=seen.get("name") or "?", library=seen.get("their_title") or "?") \
            if seen.get("how") == "suspected" else \
            M("Another Dionysus ({name}) shares these folders, but the library isn’t marked as mirrored, so the conversion can’t check it or work "
              "with it. On the [Mirror page](/mirrors), choose its Plex server and mark the library as mirrored, or say it has no mirror.", name=seen.get("name") or "?")

    def _mirror_watched(self, library=None) -> bool:
        """Whether the library (or, with none named, any library) is marked as mirrored, by a server reached."""
        other = getattr(self.app, "mirrors", None)
        try:
            if other is None or not other.any_mirror():
                return False
            return (other.state_of(str(library)) == "mirror" and other.configured(other.server_of(str(library)))) if library else True
        except Exception:  # noqa: BLE001 — not set up: no mirror
            return False

    def _mirror(self, fresh: bool = False, library: str = "") -> dict | None:
        """What the Dionysus at the site of the library's mirror says of itself (peerlink.facts): asked again first when
        ``fresh`` and the last answer is over a minute old. The library: the one named, else the conversion's."""
        links = getattr(self.app, "peerlinks", None)
        link = links.for_library(str(library or (self.state or {}).get("library") or "")) if links is not None else None
        if link is None:
            return None
        try:
            if fresh and link.talking() and time.time() - link.last_ok > 60:
                link.talk()
            return link.facts()
        except Exception:  # noqa: BLE001 — not reachable: not known
            return None

    def _mirror_name(self, f: dict | None, library: str = ""):
        other = getattr(self.app, "mirrors", None)
        sid = other.server_of(str(library or (self.state or {}).get("library") or "")) if other is not None else ""
        return (f or {}).get("name") or (other.name_of(sid) if other is not None and sid else "") or M("the other server")

    def _check_mirror(self, st: dict, check, force: bool = False) -> None:
        """With a mirror chosen: the other side runs TrueNAS; both servers converted (one after the other), with room there
        for its own copy, or this one only; no conversion of the library left partway there — a warning until the switch,
        an error from then on, until it's completed or reverted there; the other side holding its file jobs while this one
        switches; once switched, the same files here as there."""
        if not self._mirror_watched(st.get("library")):
            seen = self._mirror_seen(st.get("library"))
            if seen and st.get("step") == "create":
                check("mirror_chosen", False, M("The library’s mirror chosen"), self._seen_text(seen))
            return
        step, key = st.get("step"), str(st.get("library") or "")
        links = getattr(self.app, "peerlinks", None)
        link = links.for_library(key) if links is not None else None
        if link is not None and link.settling():  # just after a start: nothing concluded from what isn't known yet
            name = self._mirror_name(None, key)
            check("mirror_link", False, M("Connecting to the Dionysus at {name}’s site…", name=name),
                  M("Dionysus just started: what {name} says is asked for first, normally within a minute.", name=name),
                  level="waiting", doing=M("Connecting"), gate="aside")
            return
        f = self._mirror(fresh=True, library=key)
        name = self._mirror_name(f, key)
        lib = ((f or {}).get("libraries") or {}).get(key) or {}
        there = their_folder(lib.get("folders"), os.path.basename(st.get("folder") or ""))
        conv = lib.get("converting")
        partly = bool(conv and conv.get("step") in UNDER_WAY)
        title = st.get("title") or os.path.basename(st.get("folder") or "")
        when = time.strftime("%d %b", time.localtime(conv["since"])) if conv and partly and conv.get("since") else "?"
        partial_text = M("{name} has a partly finished conversion of {library} ({step}, since {when}): complete it or revert it there before this "
                         "one can finish. To revert it there before its set-aside: Cancel, then delete {temp} in TrueNAS; after it: Put the Old "
                         "Folder Back, Cancel, then delete {temp}.", name=name, library=title, step=step_name(conv.get("step")) if conv and partly else "",
                         when=when, temp=os.path.basename(st.get("temp_folder") or ""))
        if step == "create":
            self._check_truenas(f, name, check)
            scope = st.get("scope") or "this"
            if scope == "both":
                done_there = (there or {}).get("state") == "dataset"
                check("scope", True, M("Both servers: {name} converts its copy once this one is done", name=name),
                      M("{name} has it as a child dataset already.", name=name) if done_there else
                      M("The files are the same on both, so the record size that suits them is too. Or convert this server only."), action="scope")
                room = (there or {}).get("room")
                if done_there:
                    pass
                elif not room:
                    check("mirror_room", False, M("Room on {name} for its own copy", name=name),
                          M("Not known yet: {name} hasn’t said (an older Dionysus, or not reached). It checks again when its turn comes.", name=name), level="warn")
                else:
                    check("mirror_room", bool(room.get("ok")), M("Room on {name} for its own copy", name=name),
                          M("{free} free there; its copy needs {need}.", free=_gb(room.get("free")), need=_gb(room.get("needed"))) if room.get("ok") else
                          M("{free} free there, and its copy needs {need}: make room there, or convert this server only.", free=_gb(room.get("free")),
                            need=_gb(room.get("needed"))))
                other = (f or {}).get("migration")
                if other and other.get("step") in UNDER_WAY and not partly:
                    check("mirror_busy", False, M("{name} is converting {library} to a child dataset", name=name, library=other.get("title") or other.get("folder")),
                          M("One conversion at a time on each server: {name}’s turn here can’t start until that one is done.", name=name), level="warn")
            else:
                check("scope", True, M("This server only: {name} keeps its folder as it is", name=name),
                      M("Or convert both servers: the files are the same on both, so the record size that suits them is too."), action="scope")
            if there and there.get("state") == "dataset" and there.get("rs") and there["rs"] not in (st.get("rs"), st.get("alt")):
                check("mirror_rs", False, M("{name} has it as a child dataset with record size {size}", name=name, size=_rs(there["rs"])),
                      M("Use the same record size here, so both sides read alike."), level="warn")
        if step in ("create", "copy"):
            if partly:
                check("mirror_partial", False, M("A conversion of {library} left partway on {name}", library=title, name=name), partial_text, level="warn")
        elif step == "switch" and not st.get("old_path"):
            check("mirror_partial", not partly, M("No conversion of {library} left partway on {name}", library=title, name=name),
                  partial_text if partly else "", level="error" if partly else "", gate="aside")
            holding, theirs = lib.get("holding"), lib.get("mirror")
            if f and f.get("via") == "link" and holding is False and theirs in ("none", "unset", "other"):
                # it says why it doesn't hold them: it doesn't mirror this library with this server — no wait, the way out at once
                check("mirror_holding", False, M("{name} holds its file jobs on {library}", name=name, library=title),
                      (M("{name} has its {library} mirrored by another server, not this one, so it doesn’t hold its file jobs there. On its own "
                         "Mirror page, choose this server’s {library} as its mirror, then press Check Again.", name=name, library=title) if theirs == "other" else
                       M("{name} doesn’t have its {library} set up as mirrored by this server, so it doesn’t hold its file jobs there. On its own "
                         "Mirror page, choose this server’s {library} as its mirror, then press Check Again.", name=name, library=title)),
                      level="error", gate="aside")
            elif f and f.get("via") == "link" and holding is not None:
                check("mirror_holding", bool(holding), M("{name} holds its file jobs on {library}", name=name, library=title),
                      "" if holding else M("Normally completes automatically: {name} takes this up within a minute.", name=name),
                      level="waiting", doing=M("Waiting"), within=HOLD_WAIT, gate="aside",
                      late=lambda waited: M("{name} answers this one, but after {waited} it still doesn’t say it holds its file jobs on {library}. That’s decided "
                                            "on {name}’s side: on its own System page, under Mirror Dionysus, it has to show it’s talking to this one too, and {library} has to be "
                                            "mirrored with this server there. Then press Check Again.", name=name, waited=waited, library=title))
            else:
                check("mirror_holding", False, M("{name} holds its file jobs on {library}", name=name, library=title),
                      M("Can’t be confirmed: the two Dionysus instances aren’t talking ([System → Mirror Dionysus](/system#peer)). Don’t run its file tools or the optimizer "
                        "on {library} there until this one is done.", library=title), level="warn")
        elif step == "verify":
            self._check_mirror_files(st, check, f, name, lib, force)

    def _check_truenas(self, f: dict | None, name, check) -> None:
        """The other side runs TrueNAS — said for certain (its API, its kernel, its version file), not guessed from ZFS."""
        links = self.app.peerlinks
        title = M("{name} runs TrueNAS", name=name)
        if f is None:
            check("mirror_truenas", False, title,
                  M("Can’t tell what it runs on: [System → Mirror Dionysus](/system#peer) says there’s no Dionysus at the mirror’s site.") if not links.wanted() else
                  M("Can’t tell what it runs on: pair the two Dionysus instances ([System → Mirror Dionysus](/system#peer)), or let the folder sync carry .plexcache, then check again."))
            return
        p = f.get("platform")
        if not isinstance(p, dict):
            check("mirror_truenas", False, title, M("{name} runs an older Dionysus, which doesn’t say what it runs on: update it, then check again.", name=name))
        elif p.get("truenas") is True:
            check("mirror_truenas", True, M("{name} runs TrueNAS {version}", name=name, version=p.get("version") or ""), "")
        else:
            check("mirror_truenas", False, title,
                  M("It says: {what}. A child dataset needs TrueNAS on both servers.", what=p.get("label") or p.get("name") or "?") if p.get("truenas") is False else
                  M("TrueNAS isn’t detected there for certain ({what}): connect its TrueNAS API there (on its own System page, under TrueNAS), then check again.", what=p.get("label") or "?"))

    def _check_mirror_files(self, st: dict, check, f: dict | None, name, lib: dict, force: bool) -> None:
        """Once switched: the files here, the same as the other site's (through the link), a file changed in the last hour
        left out — it may still be syncing. Compared at most every FILES_EVERY, or on Check Again. Where it can't be compared
        from here (the two not talking, the comparison failing), it stops the old copy's deletion until you say you
        compared them by hand (mirror_files_checked) — forgotten once they're really compared: that result is what counts."""
        title = M("The same files as on {name}", name=name)

        def by_hand(why) -> None:
            if st.get("mirror_files_checked"):
                check("mirror_files", True, title, M("Not compared here: you said you compared the folder on both sides by hand."))
            else:
                check("mirror_files", False, title, why, action="mirror_files_checked")

        if not f or f.get("via") != "link" or not lib.get("key"):
            by_hand(M("Not compared: the two Dionysus instances aren’t talking ([System → Mirror Dionysus](/system#peer)). Compare the folder on both "
                      "sides by hand, then press I Compared Them by Hand; or pair them and check again."))
            return
        cached = getattr(self, "_mf", None)
        if force or not cached or cached[0] != st["folder"] or cached[2].get("pending") or time.time() - cached[1] > FILES_EVERY:
            try:
                got = self._compare_with_mirror(st, lib)
            except Exception as e:  # noqa: BLE001 — the link went quiet: said, compared next time
                got = {"error": str(e)}
            cached = self._mf = (st["folder"], time.time(), got)
        got = cached[2]
        if got.get("pending"):
            check("mirror_files", False, title, M("Reading the files on both sides…"), level="waiting", doing=M("Reading"), within=FILES_WAIT,
                  late=lambda waited: M("Still reading after {waited}. Check that the two Dionysus instances are talking ([System → Mirror Dionysus](/system#peer)), "
                                        "then press Check Again.", waited=waited))
        elif got.get("error"):
            by_hand(M("Not compared: {why}. Compare the folder on both sides by hand, then press I Compared Them by Hand; or check again.", why=got["error"]))
        else:
            if st.pop("mirror_files_checked", None) is not None:  # really compared now: what you said by hand counts no more
                self._save()
            bad = got["missing"] + got["different"] + got["extra"]
            check("mirror_files", not bad, title,
                  M("{files} files, the same as there.", files=got["files"]) if not bad else
                  M("{count} files aren’t the same as on {name}: {list}. That’s expected until the folder sync has caught up: once it’s resumed "
                    "(the step before this one) and Syncthing shows the folder up to date on both servers, this step compares them again by itself.",
                    count=len(bad), name=name, list=", ".join(bad[:5]) + (" …" if len(bad) > 5 else "")))

    def _compare_with_mirror(self, st: dict, lib: dict) -> dict:
        from .mirrorhealth import _norm
        key, folder = str(st["library"]), st["folder"].rstrip("/")
        d = self.app.libdata.data(key)
        if not d.ready:
            self.app.libdata.fast_track(key)
            return {"pending": True}
        link = self.app.peerlinks.for_library(key)
        if link is None:
            return {"error": str(M("the two Dionysus instances aren’t talking"))}
        got = link.files(lib["key"])
        if not got.get("ready"):
            return {"pending": True}
        now = time.time()
        theirs = {_norm(r[0]): (int(r[1] or 0), float(r[2] or 0)) for r in got.get("files") or [] if r}
        ours = {}
        for row in list(d.files) + list(d.unlisted):
            local = row.get("local") or ""
            if not row.get("missing") and local.startswith(folder + "/"):
                ours[_norm(local[len(folder) + 1:])] = (int(row.get("size") or 0), float(row.get("mtime") or 0))
        recent = lambda v: now - v[1] < RECENT  # noqa: E731
        single = len((self.app.library_info(key) or {}).get("locations") or []) == 1 and len(lib.get("folders") or []) == 1
        return {"files": len(ours),
                "missing": sorted(r for r, v in ours.items() if r not in theirs and not recent(v))[:20],
                "different": sorted(r for r, v in ours.items() if r in theirs and v[0] != theirs[r][0] and not (recent(v) or recent(theirs[r])))[:20],
                "extra": sorted(r for r, v in theirs.items() if single and r not in ours and not recent(v))[:20]}

    # ------------------------------------------------------------ what the other side is told
    def public(self) -> dict | None:
        """The conversion under way here, for the other side (the link's status, our marker): None when there's none."""
        st = self.state
        if not st or st.get("step") not in UNDER_WAY:
            return None
        return {"library": str(st.get("library") or ""), "title": st.get("title") or "", "folder": os.path.basename(st.get("folder") or ""),
                "step": st["step"], "aside": bool(st.get("old_path")), "since": st.get("started"), "scope": st.get("scope") or "this"}

    def folders(self, key: str) -> list[dict]:
        """Each of a library's folders as it is here, for the other side: {"name", "state": "dataset" | "folder" | "converting"
        | "partial" | "other", "step", "rs", "room": {"free", "needed", "ok"}} — room for a second copy (its size and 5%,
        1 GB kept clear), where it's a folder that could become one."""
        out, st = [], self.state or {}
        for c in self.candidates():
            if c["library"] != str(key):
                continue
            row = {"name": os.path.basename(c["folder"]), "state": "dataset" if c.get("is_dataset") else "folder" if c.get("child") else "other",
                   "rs": c.get("now_rs")}
            if st.get("step") in UNDER_WAY and st.get("folder") == c["folder"]:
                row.update(state="converting", step=st["step"], aside=bool(st.get("old_path")), since=st.get("started"))
            elif c.get("partial"):
                row.update(state="partial", step=c["partial"]["step"], aside=bool(c["partial"].get("old_path")))
            if row["state"] in ("folder", "partial", "converting"):
                need = int(int(c.get("size") or 0) * MARGIN) + KEEP_CLEAR
                try:
                    vfs = os.statvfs(c["folder"] if os.path.isdir(c["folder"]) else os.path.dirname(c["folder"]))
                    free = vfs.f_bavail * vfs.f_frsize
                    row["room"] = {"free": free, "needed": need, "ok": free >= need}
                except OSError:
                    pass
            out.append(row)
        return out

    def converting_info(self, key: str) -> dict | None:
        """A conversion of one of the library's folders under way here, or left partway on disk: {"step", "aside", "folder",
        "since", "title"} — what the other side warns of, and holds its file jobs for."""
        for row in self.folders(key):
            if row["state"] in ("converting", "partial"):
                return {"step": row.get("step"), "aside": bool(row.get("aside")), "folder": row["name"], "since": row.get("since"),
                        "title": (self.app.library_info(key) or {}).get("title") or row["name"]}
        return None

    def mirror_view(self) -> dict:
        """For the page: whether a mirror is watched, and how its Dionysus is heard from — its light ("off": no mirror,
        only this server; "testing": just started, not asked yet; "ok": talking directly, over the link; "warn": only its
        marker, carried by the folder sync, or not heard from at all), what that means for the conversion; with a mirror, its name and page, and each candidate
        folder as it is there."""
        libs = [(self.state or {}).get("library")] if (self.state or {}).get("step") in UNDER_WAY else \
            list(dict.fromkeys(c["library"] for c in self.candidates()))
        if not any(self._mirror_watched(k) for k in libs):
            seen = next(((k, m) for k, m in ((k, self._mirror_seen(k)) for k in libs) if m), None)
            if seen:
                key, m = seen
                return {"watched": False, "status": "warn", "title": M("Mirror: {name}, not chosen yet", name=m.get("name") or "?"),
                        "detail": self._seen_text(m), "name": m.get("name") or "", "how": m.get("how"), "id": m.get("id") or "",
                        "library": str(key), "their_key": m.get("their_key") or ""}
            undecided = [k for k in libs if k and self.app.mirrors.state_of(str(k)) == "unset"]
            return {"watched": False, "status": "off", "title": M("No mirror"),
                    "detail": M("No library here is marked as mirrored ([Mirror page](/mirrors)), so the conversion is this server’s alone. "
                                "Anything else that syncs the folder is still looked at: Syncthing has to leave the new dataset and the "
                                "set-aside folder out.") if not undecided else
                    M("Whether this library is mirrored isn’t chosen yet ([Mirror page](/mirrors)): until it is, the conversion is this server’s alone. "
                      "Anything else that syncs the folder is still looked at: Syncthing has to leave the new dataset and the set-aside folder out."),
                    "library": str(undecided[0]) if undecided else ""}
        key = next((str(k) for k in libs if k and self._mirror_watched(k)), "")
        f = self._mirror(library=key)
        link = self.app.peerlinks.for_library(key)
        url = ((link.paired or {}).get("url") or "") if link is not None and link.paired else ""
        name, via = self._mirror_name(f, key), (f or {}).get("via")
        how = M("This server goes first, then {name} (or this one only: chosen before the copy). Before the copy, {name} must run "
                "TrueNAS, with room for its own copy, and nothing left partway there. While this one switches, the folder sync is "
                "paused here and {name} holds its file jobs on the library; after, the files here are compared with {name}’s.", name=name)
        if link is not None and link.settling():
            status, title = "testing", M("Mirror: {name}, connecting…", name=name)
            detail = how
        elif via == "link":
            status, title = "ok", M("Mirror: {name}, talking directly", name=name)
            detail = how
        elif via == "marker":
            status, title = "warn", M("Mirror: {name}, through its marker only", name=name)
            detail = M("The two Dionysus instances aren’t talking directly ([System → Mirror Dionysus](/system#peer)), so what {name} says comes "
                       "through the folder sync, as old as it makes it: that it holds its file jobs can’t be confirmed, and the files "
                       "aren’t compared after the switch. {how}", name=name, how=how)
        else:
            status, title = "warn", M("Mirror: {name}, not heard from", name=name)
            detail = M("Neither the link ([System → Mirror Dionysus](/system#peer)) nor its marker in the shared folder says anything "
                       "of {name} yet, so it can’t be checked: pair the two, or let the folder sync carry .plexcache. {how}", name=name, how=how)
        out: dict = {"watched": True, "status": status, "title": title, "detail": detail, "name": name, "via": via,
               "url": url.rstrip("/") + "/dataset" if url else "", "folders": {}}
        libs = (f or {}).get("libraries") or {}
        for c in self.candidates():
            lib = libs.get(c["library"])
            if lib is not None:
                out["folders"][c["folder"]] = their_folder(lib.get("folders"), os.path.basename(c["folder"]))
        return out

    # ------------------------------------------------------------ actions
    def start_copy(self, mirror: bool = False) -> dict:
        """The copy started (or its last pass, ``mirror`` at the other site too), raising ValueError when it isn't
        ready."""
        st = self.state
        if not st or st.get("step") not in ("create", "switch"):
            raise ValueError("not ready to copy")
        if st["step"] == "create":
            self.refresh()
            if self.blocking():
                raise ValueError("the checks above aren't all done")
            self._snapshot_first(st, "before-copy")  # (the folder as it is now, before anything is done to it: or nothing starts)
        if st.get("old_path"):  # (pressed from a page drawn before: what's done, and what's next)
            raise ValueError(M("Already done: the old folder is set aside, so there’s nothing more to copy. What’s next is step 3, renaming the new dataset in TrueNAS, on [the Child Dataset page](/dataset#guide-now)."))
        with self.lock:
            st.update(step="copy" if st["step"] == "create" else st["step"], copying=True, mirror=mirror, copy_started=time.time())
            st.pop("compare", None)
            if mirror:
                st["plex_before"] = self._plex_count(st["library"])  # Plex's count before the switch
        # now, or queued after the file jobs before it
        st["queued"] = True
        self._save()
        if self.app.jobs.enqueue("copy", {"folder": st["folder"], "mirror": mirror}, library=st.get("library"),
                                 title=st.get("title"), folder=st["folder"], child=st.get("child")) is None:
            st.update(copying=False, queued=False)
            self._save()
            raise ValueError(M("Already under way: the copy is running or queued. Its progress is on [the Child Dataset page](/dataset#child-dataset)."))
        return self.snapshot()

    def pass_then_move(self) -> dict:
        """The last pass again, and the old folder moved out of the way straight after if both copies
        are then the same: what changed since the last check is copied first."""
        st = self._moving()
        if st.get("old_path"):
            raise ValueError(M("Already done: the old folder is set aside as {name}. What’s next is step 3, renaming the new dataset in TrueNAS, on [the Child Dataset page](/dataset#guide-now).", name=os.path.basename(st["old_path"])))
        self.refresh()
        stop = self.blocking("aside")
        if stop:
            raise ValueError(str(stop[0]["title"]))
        with self.lock:
            st["move_after"] = True  # before the pass is queued: a pass that ends at once still finds it (copy_finished)
            st.pop("move_error", None)
        try:
            out = self.start_copy(mirror=True)
        except ValueError:
            with self.lock:
                st.pop("move_after", None)
            raise
        self._save()
        return out

    def rename_old(self, from_pass: bool = False) -> dict:
        """Set the old folder aside (renamed, in the same place). ``from_pass``: by the last pass as it
        ends (its own job, still finishing, is the file job running then). Otherwise only straight after
        a comparison: the move always follows a last pass (pass_then_move)."""
        if not from_pass:
            self._not_while_optimizing()
        st = self._moving()
        if not (st.get("compare") or {}).get("same"):
            raise ValueError("compare both copies first (the last pass)")
        if not from_pass and time.time() - (st.get("compare_at") or 0) > FRESH_COMPARE:
            raise ValueError("compare both copies again first: the last pass runs just before the move")
        # the folder sync paused, the other side holding, no conversion of it left partway there: looked at again now
        # (it may have changed during the last pass)
        self._check_gate()
        stop = self.blocking("aside")
        if stop:
            raise ValueError(str(stop[0]["title"]))
        st.pop("move_error", None)
        self._trash_off(st)  # (Plex's automatic empty trash off first: the folder's files are out of its sight from here)
        name = "." + os.path.basename(st["folder"]) + ".plexcache-old"
        r = self._folder("rename", path=st["folder"], name=name)
        if r.get("error"):
            self._trash_back(st)
            self._save()
            raise ValueError(r["error"])
        st["old_path"] = r["path"]
        self._save()
        return self.refresh()

    def undo_rename(self) -> dict:
        """The switch undone: the old folder given its name back."""
        st = self._moving()
        if not st.get("old_path") or st.get("step") != "switch":
            raise ValueError(M("There’s nothing to put back: the old folder isn’t set aside. What’s next is on [the Child Dataset page](/dataset#guide-now)."))
        r = self._folder("rename", path=st["old_path"], name=os.path.basename(st["folder"]))
        if r.get("error"):
            raise ValueError(r["error"])
        st.pop("old_path", None)
        self._trash_back(st)  # (Plex's automatic empty trash as it was: turned off again when the folder is next set aside)
        self._save()
        self._released()  # (other file jobs no longer wait)
        return self.refresh()

    def delete_old(self) -> dict:
        """The old folder deleted once it's verified and nothing blocks it."""
        self._not_while_optimizing()
        st = self._moving()
        self.refresh()
        if st.get("step") != "verify" or self.blocking():
            raise ValueError("verify first: every check must pass")
        if st.get("old_path"):  # (gone already: deleted by hand)
            self._snapshot_first(st, "old-copy")  # (the dataset that holds the old copy, as it is: its files can still be got back after)
            r = self._folder("delete", path=st["old_path"])
            if r.get("error"):
                raise ValueError(r["error"])
        # the copied files were written with the new dataset's settings: Optimal in the ZFS record
        props = self._props(st["child"])
        if isinstance(props, dict):
            self.app.optimizing.zfs.observe_datasets({st["child"]: {"rs": props.get("recordsize"),
                                                                    "compression": props.get("compression")}})
        st.update(step="done", finished=time.time())
        st.pop("old_path", None)
        self._trash_back(st)  # (the end: Plex's automatic empty trash as it was when the conversion started)
        self._save()
        self.app.activity.event("optimizer", M("{folder} is now the dataset {name}", folder=st["folder"], name=st["child"]))
        return self.snapshot()

    def _snapshot_first(self, st: dict, what: str) -> str:
        """A snapshot of the dataset that holds the folder (and, once it's set aside, the old copy), through TrueNAS, before the
        copy starts and before the old copy is deleted: kept the backup days (safety), noted in the state. A ValueError, and
        nothing done, when TrueNAS doesn't take it."""
        dataset = str(st.get("dataset") or "")
        if not dataset:
            raise ValueError(M("Not done: the dataset that holds the folder isn’t known, so no snapshot of it can be taken first. Check again."))
        try:
            name = safety.take_dataset_snapshot(self.app, dataset, str(st.get("library") or ""), "dataset", what)
        except ValueError as e:
            raise ValueError(M("Not done: a snapshot of {dataset} is taken first, and {why}. The TrueNAS API key has to be allowed to make "
                               "snapshots ([System → TrueNAS](/system#truenas)).", dataset=dataset, why=e.args[0] if e.args else str(e))) from None
        with self.lock:
            st.setdefault("snapshots", []).append({"name": name, "at": time.time(), "what": what})
        self._save()
        return name

    def snapshot(self) -> dict:
        """The migration as the page shows it: its state, its checks and whether it was cancelled."""
        with self.lock:
            return {"state": dict(self.state) if self.state else None, "checks": list(self.checks), "checked_at": self.checked_at,
                    "cancelled": dict(self.cancelled) if self.cancelled else None}


class CopyJob(Job):
    """Copying the folder into its new dataset (or the last pass) as a file job: the same progress,
    pause, resilver pause, estimate and resuming after a restart as optimizing. The optimizer does
    the copying; this follows it, pauses it — by hand, for a resilver, or while something plays —
    and, after a restart, picks it up (still running: followed; not: started again, skipping
    what's copied)."""

    kind = "copy"

    def __init__(self, mig: Migration, resumed: dict | None = None):
        """The copy job for ``mig``'s folder, or the one resumed after a restart."""
        self.mig = mig
        st = mig.state or {}
        super().__init__(mig.app.jobs, resumed, library=st.get("library"), title=st.get("title"), folder=st.get("folder"),
                         to=st.get("temp_folder"), child=st.get("child"), mirror=bool(st.get("mirror")))
        self._held = False

    def args(self) -> dict:
        """What the job is started again with after a restart."""
        return {"folder": self.state["folder"], "mirror": self.state["mirror"]}

    def dataset(self) -> str | None:
        """The dataset the copy goes into."""
        return (self.mig.state or {}).get("dataset")

    def extra_pause(self) -> str | None:
        """Why it pauses besides the rest: something playing."""
        return M("something is playing") if self.app.monitor.playing_paths() else None

    def apply_pause(self, paused: bool) -> None:
        """The copy paused or resumed."""
        self.mig._folder("pause" if paused else "resume")  # the optimizer pauses within the file in hand
        self._held = paused

    def run(self) -> None:
        """The copy followed until the optimizer is done with it."""
        mig, s = self.mig, self.state
        client = mig.client
        if mig.state:
            with mig.lock:
                mig.state.update(copying=True, queued=False)  # its turn (it may have waited in the queue)
            mig._save()
        status = client.status(fresh=True)
        cur = status.get("current") or {}
        sent = time.time()
        if not (cur.get("action") == "copy" and cur.get("path") == s["folder"]):  # not still running from before a restart
            while True:
                r = mig._folder("copy", path=s["folder"], to=s["to"], mirror=s["mirror"])
                if r.get("started"):
                    break
                if r.get("error") != "busy" or self.stop_event.wait(5):
                    mig.copy_finished({"result": "failed", "reason": r.get("error") or "not started"})
                    return
        last_t, last_b = time.time(), None
        while True:
            # paused by hand, for a resilver, or while something plays: the optimizer waits within the file
            by, why = self.pause_reason()
            self.update(paused_by=by, paused_why=why)
            self.log_pause(by, why)
            if by and not self._held:
                self.apply_pause(True)
            elif not by and self._held:
                self.apply_pause(False)
            if self.stopped:
                mig._folder("stop")
            status = client.status(fresh=True)
            cur = status.get("current") or {}
            now = time.time()
            if cur.get("action") == "copy" and cur.get("path") == s["folder"]:
                b = int(cur.get("bytes_done") or 0)
                with self.jobs.lock:
                    s.update(phase="working", total=cur.get("files_total") or 0, done=cur.get("files_done") or 0,
                             todo_bytes=cur.get("bytes_total") or 0, done_bytes=b, current=cur.get("current"), step=None)
                    if last_b is not None and not by and b > last_b:  # the rate, from time spent copying
                        s["work_seconds"] += now - last_t
                        s["work_bytes"] += b - last_b
                    self._estimate()
                last_t, last_b = now, b
                self.save()
            else:
                result = next((r for r in reversed(status.get("results") or []) if r.get("action") == "copy"
                               and r.get("path") == s["folder"] and r.get("finished", 0) >= sent - 1), None)
                if result:
                    with self.jobs.lock:  # (a last pass with nothing to copy can end before it's followed: its counts from here)
                        s.update(total=result.get("files_total") or s.get("total") or 0, done=result.get("files_done") or s.get("done") or 0,
                                 todo_bytes=result.get("bytes_total") or s.get("todo_bytes") or 0,
                                 done_bytes=result.get("bytes_done") or s.get("done_bytes") or 0,
                                 copied=result.get("copied") or 0, skipped=result.get("skipped") or 0)
                    # the copy, in the job log: what was copied and skipped (picked up again), and its outcome
                    self.log(type="file", file=s["folder"], result=result.get("result"), reason=result.get("reason"),
                             seconds=round(now - sent, 1), size_before=result.get("bytes_total"), size_after=result.get("bytes_done"),
                             verified="passed" if result.get("result") == "copied" else "failed" if result.get("result") == "failed" else None,
                             copied=result.get("copied"), skipped=result.get("skipped"), removed=result.get("removed"),
                             owners_not_kept=result.get("owners_not_kept"))
                    if result.get("result") != "copied":
                        with self.jobs.lock:  # listed with the job, like a file the optimizer couldn't do
                            s["failed"] += result.get("result") == "failed"
                            s["errors"].append({"file": s["folder"], "reason": str(result.get("reason") or result.get("result")),
                                                "at": time.time()})
                    mig.copy_finished(result)
                    return
                if not status.get("error") and now - sent > 30:
                    mig.copy_finished({"result": "failed", "reason": "the optimizer restarted while copying"})
                    return
            self.stop_event.wait(2) if not self.stopped else time.sleep(1)

    def finished(self) -> None:
        """The copy resumed if it was held, and the migration's state moved on."""
        if self._held:
            self.apply_pause(False)
        st = self.mig.state
        if st and st.get("copying") and not st.get("queued"):  # (not the last pass, queued by the copy as it ended)
            with self.mig.lock:
                st["copying"] = False
            self.mig._save()


SYNC_VERIFY = ("sync_sees", "sync_resumed", "sync_scanned", "sync_seen")  # the folder sync's checks at Verify, in order


def snapshots_cover(task: dict, dataset: str) -> bool:
    """Whether a periodic snapshot task (pool.snapshottask.query) takes snapshots of ``dataset``: the task's own, or one below
    it when it's recursive and not excluded."""
    top = str(task.get("dataset") or "").rstrip("/")
    if not top:
        return False
    if dataset == top:
        return True
    if not dataset.startswith(top + "/") or not task.get("recursive"):
        return False
    return not any(dataset == str(x).rstrip("/") or dataset.startswith(str(x).rstrip("/") + "/") for x in task.get("exclude") or [])


def _sample_files(folder: str) -> list[str]:
    """Files of a folder spread through it (their paths within it), for looking up in Syncthing's records: up to SYNC_SAMPLE
    of the first SYNC_SAMPLE_FROM found, evenly picked; hidden files and folders (Syncthing's own, the app's) left out."""
    found: list[str] = []
    for base, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for fn in sorted(files):
            if not fn.startswith("."):
                found.append(os.path.relpath(os.path.join(base, fn), folder))
        if len(found) >= SYNC_SAMPLE_FROM:
            break
    if len(found) <= SYNC_SAMPLE:
        return found
    step = len(found) / SYNC_SAMPLE
    return [found[int(i * step)] for i in range(SYNC_SAMPLE)]


def step_name(step):
    """A step's name, as the page says it."""
    return {"create": M("Create"), "copy": M("Copy"), "switch": M("Switch"), "verify": M("Verify")}.get(step, step or "")


def _old_path(folder: str) -> str:
    """Where the old folder goes until it's deleted: .<name>.plexcache-old, beside it."""
    folder = folder.rstrip("/")
    return os.path.join(os.path.dirname(folder), "." + os.path.basename(folder) + ".plexcache-old")


def sync_root(folder: str) -> str | None:
    """The root of the Syncthing folder ``folder`` is in: the nearest of it and the folders above it that holds Syncthing's
    marker (.stfolder). None: no Syncthing folder over it."""
    p = folder.rstrip("/")
    while p and p != "/":
        if os.path.lexists(os.path.join(p, SYNC_MARK)):
            return p
        p = os.path.dirname(p)
    return None


def root_over(folder: str, rel: str) -> str:
    """The Syncthing folder's root here, from where the library folder is within it (syncthing.covering's rel): the folder
    itself when rel is empty."""
    if not rel:
        return folder
    return folder[:-len(rel)].rstrip("/") if folder.endswith("/" + rel) else os.path.dirname(folder)


def ignored(root: str, rel: str) -> bool:
    """Whether the ignore patterns of the Syncthing folder at ``root`` (its .stignore on disk) leave out ``rel`` (a path within
    it), as Syncthing reads them (syncthing.ignored_by)."""
    try:
        with open(os.path.join(root, SYNC_IGNORE), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    return ignored_by(lines, rel)


def their_folder(rows, name: str) -> dict | None:
    """The other side's folder that is this one: the one of the same name, else the library's only folder there."""
    rows = [r for r in rows or [] if isinstance(r, dict)]
    return next((r for r in rows if r.get("name") == name), None) or (rows[0] if len(rows) == 1 else None)


APPLE_MEDIA = ("media.localized", "itunes media", "itunes music")  # an Apple Music or iTunes library's media folder, as named on disk


# The record size suggested for the rest of an Apple Music library, its database (Music Library.musiclibrary) beside the media
# folder: ZFS's own default. Library.musicdb is one encrypted, compressed block, written whole, so no small size helps
# it; the few SQLite files beside it (Extras.itdb, Genius.itdb) are what OpenZFS's Workload Tuning says 64K for, the
# second best here.
APPLE_REST_RS, APPLE_REST_ALT = 128 * 1024, 64 * 1024


def in_apple_music(path: str) -> bool:
    """Whether a path is inside the media folder of an Apple Music or iTunes library, by its folders' names alone."""
    return any(part.lower() in APPLE_MEDIA for part in str(path or "").split("/"))


def apple_library(path: str) -> tuple[str, str]:
    """An Apple Music or iTunes library's own folder (the one its database is in) and the media folder in it, for a path
    inside that media folder: ("", "") for any other."""
    parts = str(path or "").split("/")
    at = next((i for i, part in enumerate(parts) if part.lower() in APPLE_MEDIA), None)
    return ("", "") if at is None else ("/".join(parts[:at]), "/".join(parts[:at + 1]))


def _not_ours(names) -> list:
    """A comparison's file names without the app's own bookkeeping (the library folder's .plexcache: each system's marker,
    the claims), which changes all the time and is no file of the library's."""
    return [n for n in names or [] if not str(n).startswith(".plexcache/")]


def _gb(n) -> str:
    return f"{(n or 0) / 1e9:,.1f} GB"


def _waited(seconds: float) -> M:
    """How long a check has been waiting, in round words: "40 seconds", "6 minutes"."""
    if seconds < 90:
        return M("{n} seconds", n=int(seconds), one="{n} second")
    return M("{n} minutes", n=round(seconds / 60), one="{n} minute")


def _rs(n) -> str:
    if not n:
        return "?"
    return f"{n // (1024 * 1024)}M" if n >= 1024 * 1024 else f"{n // 1024}K"

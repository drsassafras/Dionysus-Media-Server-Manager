"""Library Health's fixes: a finding put right from its check page — Fix under its chip, Fix all N on its check — by the one
route every check has (libhealth.act, libhealth.fix_all), never a page or a tool of its own.

A check that can be put right safely says so in libhealth.CHECKS ("fix": what Fix does; "fix_requires": what it needs of
the media server), and its fixer is here (FIXERS). The checks that can't be put right safely only explain. A fix is a
process (FixJob, on the Processes page), as a tool's Apply is: the items' records backed up first, as Sync Libraries' are
(plexbackup.session), then each item fixed and read back, and logged; Revert (revert_job) puts the records back from the
backup while it lasts.

* **Dissimilar file versions** (fix_split): the record split apart (Plex's Split Apart), each of its files a record of its
  own, then read back — every file on a record, none holding another film's. A film's record only, one at a time (no Fix
  all: a film named in two languages is flagged too). Revert joins them again (plexbackup: a split is undone by a merge).
* **Empty field locked** (fix_locked_empty): the empty fields unlocked and the item refreshed, so the server's agent fills
  them in; read back afterwards, and a field still empty said so — the agent had nothing for it — not called fixed.
"""

import contextlib
import time

from .i18n import M
from .jobs import Job
from .plex import EDIT_FIELDS, TAG_FIELDS

READBACK_WAIT, READBACK_POLL = 30, 2  # after a refresh: how long the server's agent gets to fill the fields in, read every few seconds
SPLIT_WAIT, SPLIT_POLL = 30, 3  # after a split: how long Plex gets to list each file on a record of its own


def empty_locked(rec: dict) -> list[str]:
    """The fields of a record's own page (item_summary) that are locked and hold nothing."""
    values, tags = rec.get("values") or {}, rec.get("tags") or {}
    return [f for f in rec.get("locked") or [] if (f in EDIT_FIELDS and not str(values.get(f, "")).strip()) or (f in TAG_FIELDS and not tags.get(f))]


def fix_locked_empty(app, client, library: str, rk: str, log) -> dict:
    """Empty field locked, put right: the empty fields unlocked, the item refreshed (its agent fills unlocked fields in),
    then read back. {"result": "done" | "failed", "reason", "fields": unlocked, "filled", "empty": still empty}."""
    from .plexbackup import TYPE_NO
    before = client.item_detail(rk)
    if before is None:
        return {"result": "failed", "reason": M("The server has no such item now: check again.")}
    fields = empty_locked(before)
    if not fields:
        return {"result": "done", "reason": M("Nothing to do: no locked field of it is empty now."), "fields": [], "filled": [], "empty": []}
    type_no = TYPE_NO.get(str(before.get("type") or ""))
    if not type_no:
        return {"result": "failed", "reason": M("A {type} can’t be edited here.", type=str(before.get("type") or "?"))}
    client.edit(library, type_no, rk, {f"{f}.locked": 0 for f in fields})
    log(M("Unlocked: {fields}", fields=", ".join(fields)))
    client.refresh(rk)
    log(M("Refresh asked for: its agent fills in the unlocked fields"))
    deadline = time.time() + READBACK_WAIT
    while True:  # (read back until every field is filled, or the wait is over)
        after = client.item_detail(rk) or {}
        values, tags = after.get("values") or {}, after.get("tags") or {}
        still = [f for f in fields if (f in EDIT_FIELDS and not str(values.get(f, "")).strip()) or (f in TAG_FIELDS and not tags.get(f))]
        if not still or time.time() >= deadline:
            break
        time.sleep(READBACK_POLL)
    filled = [f for f in fields if f not in still]
    if filled:
        log(M("Filled in by its agent: {fields}", fields=", ".join(filled)))
    if still:
        return {"result": "failed", "fields": fields, "filled": filled, "empty": still,
                "reason": M("Unlocked and refreshed, but still empty: {fields}. Its agent has nothing for them; they stay unlocked, so a later refresh can fill them in. Revert locks them again.",
                            fields=", ".join(still))}
    return {"result": "done", "fields": fields, "filled": filled, "empty": []}


def fix_split(app, client, library: str, rk: str, log) -> dict:
    """Dissimilar file versions, put right: the record split apart (Plex's Split Apart — each of its versions a record of
    its own, matched afresh), then read back: every file it held on a record again, and no record holding files named for
    different films (Plex may join those of one film again, never another's). {"result", "reason", "records": the records
    its files are on now, "files": n}."""
    import os

    from .libhealth import file_title_year
    files = [str(f) for f in client.item_files(rk) or []]
    if len(files) < 2:
        return {"result": "failed", "reason": M("It holds {n} file now: there’s nothing to split. Check again.", n=len(files))}
    client.split(rk)
    log(M("Split apart in Plex: {n} files, each a record of its own", n=len(files)))
    deadline = time.time() + SPLIT_WAIT
    while True:  # (read back until each file is on a record and none holds another film's, or the wait is over)
        held: dict[str, str] = {}
        for it in client.library_items(str(library), 1):
            for p, _size in it.get("files") or []:
                if p in files:
                    held[p] = str(it.get("key"))
        named: dict[str, set] = {}
        for p, k in held.items():
            named.setdefault(k, set()).add(file_title_year(p))
        missing = [os.path.basename(p) for p in files if p not in held]
        joined = [k for k, n in named.items() if len(n) > 1]
        if not missing and not joined:
            records = sorted(named, key=lambda k: (k != str(rk), k))
            log(M("Read back: its files are on {n} records now, none holding another film’s", n=len(records)))
            return {"result": "done", "records": records, "files": len(files)}
        if time.time() >= deadline:
            why = (M("Plex doesn’t list {files} on any record yet", files=", ".join(missing)) if missing else
                   M("Plex still has files named for different films on one record (it matched them alike and joined them again): give each the right match, or an edition, in Plex"))
            return {"result": "failed", "records": sorted(named), "files": len(files),
                    "reason": M("The split couldn’t be confirmed: {why}. Revert puts the record back.", why=why)}
        time.sleep(SPLIT_POLL)


FIXERS = {"locked_empty": fix_locked_empty, "versions_named_differently": fix_split}  # libhealth.CHECKS' "fix", each done by its fixer


def start(app, key: str, check: str, items: list[dict]) -> bool:
    """A check's findings on ``items`` ([{"key", "label"}]) fixed, as a process (FixJob, on the Processes page). False when
    the same fix is queued or running already."""
    title = (app.library_info(key) or {}).get("title") or key
    got = app.jobs.enqueue("fix", {"library": str(key), "check": check, "items": [{"key": str(i["key"]), "label": str(i.get("label") or i["key"])} for i in items]},
                           library=str(key), title=title, mode=check)
    return got is not None


class FixJob(Job):
    """A check's Fix as a process (the Processes page): the items' Plex records backed up first, per the Backup preference
    (plexbackup.session — a record that can't be read stops it before anything changes), then each item fixed by its
    check's fixer and logged. Revert (revert_job) puts the records back from the backup while it lasts."""

    kind = "fix"

    def __init__(self, app, args: dict, saved: dict | None = None):
        """The job for a check's Fix with ``args`` ({"library", "check", "items"}), or the one resumed after a restart."""
        key = str(args.get("library") or "")
        super().__init__(app.jobs, resumed=saved, library=key, mode=str(args.get("check") or ""),
                         title=(app.library_info(key) or {}).get("title") or key)
        self._args = dict(args)

    def args(self) -> dict:
        """What the job is started again with after a restart."""
        return self._args

    def run(self) -> None:
        """The backup made, then each item fixed and logged."""
        from . import libhealth, plexbackup, safety
        app, key, check = self.app, str(self._args.get("library") or ""), str(self._args.get("check") or "")
        items = [i for i in self._args.get("items") or [] if i.get("key")]
        fixer, name = FIXERS.get(check), libhealth.check_name(check)
        self.update(total=len(items), phase="backup")
        self.log(type="plan", files=[str(i["key"]) for i in items])  # (each item by its key: two records alike in name stay two rows)
        if fixer is None:
            self.log(type="job", event="backup_failed", why=M("{check} has no fix.", check=name))
            return
        bp = plexbackup.plan(app)
        backup: dict = {"kind": bp["kind"], "until": time.time() + safety.life(app)}
        what = M("Fix {check} on {library}", check=name, library=self.state.get("title") or key)
        records = contextlib.ExitStack()
        try:
            self.update(step=str(M("Backing up the Plex records")))
            pb = records.enter_context(plexbackup.session(app, what, "here", key, self.state.get("id") or "", keys=[i["key"] for i in items]))
        except ValueError as e:  # the records can't be read: nothing changes
            why = e.args[0] if e.args and isinstance(e.args[0], M) else M("{why}", why=str(e))
            self.update(errors=[{"file": "", "reason": str(why), "at": time.time()}], step=None)
            self.log(type="job", event="backup_failed", why=why)
            app.activity.event("tools", M("{what} not run: the backup couldn’t be made — {why}", what=what, why=why), level="warn")
            return
        with records:
            if pb is not None and pb["items"]:
                backup["plex"] = {"id": pb["id"], "records": len(pb["items"])}
            self.log(type="job", event="backup", backup=backup)
            self.update(phase="applying", backup=backup, step=None)
            client = app.media_server()
            done = 0
            for i, it in enumerate(items):
                if not self.wait_while_paused():
                    break
                label = str(it.get("label") or it["key"])
                steps: list = []

                def log(text, _steps=steps):
                    _steps.append(text)
                    self.update(step=str(text))
                self.update(current=label, current_file=str(it["key"]), current_id=str(it["key"]), done=i)  # (current_id: the item in hand, on its check page)
                try:
                    res = fixer(app, client, key, str(it["key"]), log)
                except Exception as e:  # noqa: BLE001 — one item's failure, listed; the rest go on
                    res = {"result": "failed", "reason": e.args[0] if e.args and isinstance(e.args[0], M) else str(e)}
                ok = res.get("result") == "done"
                done += ok
                self.log(type="file", file=str(it["key"]), title=label, result="done" if ok else "failed", reason=res.get("reason"),
                         row={"id": str(it["key"]), "rk": str(it["key"]), "library": key, "check": check, "title": label},
                         outcome={k: v for k, v in res.items() if k not in ("result", "reason")}, steps=[str(s) for s in steps])
                self.file_done(0, "optimized" if ok else "failed", error=(label, str(res.get("reason") or "")) if not ok else None)
            app.activity.event("tools", M("{what}: {ok} of {n} fixed", what=what, ok=done, n=len(items)), level="info" if done == len(items) else "warn")

    def ended(self) -> None:
        """The library's records read again, and its checks run over them: what's fixed drops off the page."""
        key = str(self._args.get("library") or "")
        self.app.libdata.refresh(key)
        self.app.run_checks_async()


def revert_job(app, job_id: str) -> dict:
    """A fix undone: the records it changed put back from the backup it made first (plexbackup.revert), while it lasts.
    Logged on the same job; {"reverted": n, "failed": n}."""
    from . import plexbackup
    entries = [e for e in app.jobs.log.entries() if e.get("job") == job_id]
    if not entries or entries[0].get("kind") != "fix":
        raise ValueError(M("Not a fix’s run."))
    if any(e.get("event") in ("reverted", "rolled_back") for e in entries):
        raise ValueError(M("Undone already."))
    backup = next((e.get("backup") for e in entries if e.get("event") == "backup"), None)
    if not backup or not (backup.get("plex") or {}).get("id"):
        raise ValueError(M("No backup of the records was made for this run: nothing to put back from."))
    if backup.get("until") and backup["until"] < time.time():
        raise ValueError(M("The backup has expired: nothing to put back from."))
    tried = [e for e in entries if e.get("type") == "file" and e.get("row") and e.get("result") in ("done", "failed")]
    got = plexbackup.revert(app, backup["plex"]["id"], keys=[str(e["row"]["rk"]) for e in tried] or None)
    left = "; ".join(str(x) for x in got["left"])
    for e in tried:
        app.jobs.log.add({"job": job_id, "kind": "fix", "type": "file", "file": e.get("file"), "title": e.get("title"),
                          "result": "reverted" if not got["failed"] else "revert_failed", **({"reason": left} if got["failed"] else {})})
    app.jobs.log.add({"job": job_id, "kind": "fix", "type": "job", "event": "reverted" if got["restored"] else "revert_failed",
                      "counts": {"reverted": got["restored"], "failed": got["failed"]}})
    key = str(entries[0].get("library") or "")
    app.libdata.refresh(key)
    app.run_checks_async()
    return {"reverted": got["restored"], "failed": got["failed"]}

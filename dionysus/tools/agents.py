"""Upgrade Agents: the titles still matched by one of Plex's older agents — Plex Movie (Legacy), The Movie Database
(Legacy), TheTVDB (Legacy) — matched again, one by one, with Plex's own agent (Plex Movie, Plex TV Series). Why: setting
a library's agent to Plex's own changes only what's added after; every title matched before keeps its old match
(com.plexapp.agents.imdb://tt0111161), which Plex no longer updates, which a plain Refresh Metadata keeps, and which no
other server's match equals — so the same film on a mirror, or a file replaced by a better one, is taken for another title.

A title's old match names it by an id at one of the sites (IMDb's, TMDB's, TheTVDB's). The entry it becomes is found by
that id, never by its name: Plex's own search for a match is asked for the id, then for the title and year, and of what
it finds only an entry that Plex itself lists under that very id counts (App.match_info: its ids at the sites). A row
goes ahead only with exactly one such entry, of the same year (a year either way: the sites disagree by one now and
then); anything else holds it, red, with why — nothing found, several found, entries found but none under its id, the
year apart — and it's yours to match by hand in Plex.

The scan is the library's records as the data layer has them (a title's old match is in its record): it asks nothing.
What each becomes is looked up in the background (tick: a search and an entry read per title, kept in
agents-found.json, a week) and put on the rows as they stand (mark_stops) — a row not looked up yet is held like any
other. Applying matches the record to the entry (Plex's Fix Match), waits for Plex to finish reading the entry's
metadata, then reads the record back: a field you edited (Plex locks it) that came back changed or unlocked, a tag field
likewise, a poster or background you chose that's no longer the one chosen — each is put back as it was. The records are
backed up first (plexbackup.py), and Revert puts each back from it, its old match with it. Only this server's records,
and only in a library whose agent is already Plex's own: the library's agent is yours to set in Plex.
"""

import re
import threading
import time
from typing import Any, ClassVar

from .. import howto
from ..i18n import M
from ..mediaserver import EDITS, RECORDS
from ..paging import sort_key
from ..plexbackup import IMAGES, TAG_FIELDS, TYPE_NO
from ..sync import side
from . import MAX_ROWS, Tool

# Plex's own agent for each kind of record, as its libraries name it
MODERN = {"movie": "tv.plex.agents.movie", "show": "tv.plex.agents.series"}
MODERN_NAME = {"movie": M("Plex Movie"), "show": M("Plex TV Series")}
# an older agent's match: the agent, then the title's id at its site ("com.plexapp.agents.imdb://tt0111161?lang=en")
OLD = re.compile(r"com\.plexapp\.agents\.(imdb|themoviedb|thetvdb)://([A-Za-z0-9]+)")
SITE = {"imdb": "imdb", "themoviedb": "tmdb", "thetvdb": "tvdb"}  # (how Plex's own agents name the three sites: imdb://…, tmdb://…, tvdb://…)
AGENT_NAME = {"imdb": M("Plex Movie (Legacy)"), "tmdb": M("The Movie Database (Legacy)"), "tvdb": M("TheTVDB (Legacy)")}
YEARS_APART = 1          # the entry's year may differ from the record's by this much and still be the same title
ASKED = 5                # of what a search finds, how many entries are read (the best first)
FOUND = "agents-found.json"  # {library: {rating key: {"guid": the old match looked up, "at", "hold", "why", "to"}}}
FOUND_DAYS = 7           # a lookup stands this long; one that failed (Plex not reached) is tried again after RETRY seconds
RETRY = 600
LOOK_PACE = 0.05         # between lookups: Plex left room to breathe
GIVE_UP = 5              # lookups failing in a row end the round (Plex or plex.tv away): tried again later
SETTLE_WAIT, SETTLE_POLL = 30, 2  # after a match: how long Plex gets to finish reading the entry's metadata, and how often it's asked


def old_match(guid: str) -> tuple[str, str] | None:
    """An older agent's match as (site, id) — ("imdb", "tt0111161"), ("tmdb", "603"), ("tvdb", "70522") — or None: a
    match by Plex's own agent, no match, or an agent that names no site's id (Personal Media)."""
    m = OLD.match(guid or "")
    return (SITE[m.group(1)], m.group(2)) if m else None


# an id a folder's or a file's name declares, as Plex reads it there: "The Thing (1982) {imdb-tt0084787}", "{tmdb-1091}"
DECLARED = re.compile(r"\{(imdb|tmdb|tvdb)-([A-Za-z0-9]+)\}", re.IGNORECASE)


def declared_ids(rec: dict) -> dict[str, set[str]]:
    """The ids a record's files declare in their names or their folders' ({imdb-tt…}, {tmdb-…}, {tvdb-…}), by site:
    {"imdb": {"tt0084787"}}. A site with more than one: its files don't agree."""
    out: dict[str, set[str]] = {}
    for f, _ in rec.get("files") or []:
        for site, ident in DECLARED.findall(str(f)):
            out.setdefault(site.lower(), set()).add(ident)
    return out


def known_ids(rec: dict) -> dict[str, str]:
    """The ids a record's match is known by, by site: those Plex's own agent lists for it, or the one an older agent's
    match names it by. Nothing for a record with no match."""
    if not rec.get("matched"):
        return {}
    out = {}
    for g in rec.get("guids") or []:
        site, _, ident = str(g).partition("://")
        if site in SITE.values() and ident:
            out[site] = ident
    old = old_match(rec.get("guid") or "")
    if old:
        out.setdefault(old[0], old[1])
    return out


def same_match(a: str, b: str) -> bool:
    """Whether two matches are one: the same guid, or an older agent's match of the same id (whatever its language)."""
    old = old_match(b or "")
    return old_match(a or "") == old if old else (a or "") == (b or "")


def judge(year, entries: list[dict], asked: int) -> dict:
    """What a lookup found, as a row holds it: ``entries`` the ones Plex lists under the title's own id (``asked``: how
    many it found in all). {"hold": "" (exactly one, of the same year: it goes ahead) | "year" | "many" | "ids" (entries
    found, none under its id) | "none" (nothing found), "to": the one entry (also when the year holds it), or None}."""
    if len(entries) > 1:
        return {"hold": "many", "to": None}
    if not entries:
        return {"hold": "ids" if asked else "none", "to": None}
    to = entries[0]
    a, b = str(year or ""), str(to.get("year") or "")
    apart = a.isdigit() and b.isdigit() and abs(int(a) - int(b)) > YEARS_APART
    return {"hold": "year" if apart else "", "to": to}


def keep_edits(client, section: str, rk: str, before: dict, after: dict, images: dict) -> list[str]:
    """What you edited on a record, put back where matching it again changed it: each field Plex had locked (``before``,
    the record's own page before the match) whose value differs now (``after``) or whose lock is gone, each locked tag
    field likewise, and a poster or background you chose (``images``: {"thumb" | "art": the one chosen before}) that's
    no longer the one chosen. The fields put back."""
    type_no, kept, values = TYPE_NO.get(before.get("type") or "", 1), [], {}
    locked_now = set(after.get("locked") or [])
    for f, v in (before.get("fields") or {}).items():
        if f == "year" and not v:
            continue
        if str((after.get("values") or {}).get(f, "")) != str(v) or f not in locked_now:
            values[f"{f}.value"], values[f"{f}.locked"] = v, 1
            kept.append(f)
    if values:
        client.edit(section, type_no, rk, values)
    for f in TAG_FIELDS:
        if f not in (before.get("locked") or []):
            continue
        was, now = list((before.get("tags") or {}).get(f) or []), list((after.get("tags") or {}).get(f) or [])
        if sorted(was) != sorted(now) or f not in locked_now:
            client.set_tags(section, type_no, rk, f, [t for t in was if t not in now], remove=[t for t in now if t not in was], locked=True)
            kept.append(f)
    for field, many, one in IMAGES:
        want = images.get(field)
        if want and next((im["id"] for im in client.images(rk, many) if im["selected"]), "") != want:
            client.set_image(rk, want, one)
            kept.append(field)
    return kept


class UpgradeAgents(Tool):
    """Upgrade Agents: titles matched by an older agent, matched again with Plex's own."""
    name = "agents"
    title = M("Upgrade Agents")
    page = "/agents"
    applies = ("movie", "tv")
    requires = (RECORDS, EDITS)
    options: ClassVar[list[Any]] = [
        {"id": "imdb", "name": M("Matched by Plex Movie (Legacy)"), "help": M("A film matched by the older Plex Movie agent, which named it by its IMDb id. Plex’s own agent takes it over under the same id."), "kinds": ("movie",), "default": True},
        {"id": "tmdb", "name": M("Matched by The Movie Database (Legacy)"), "help": M("A film or show matched by the older The Movie Database agent, which named it by its TMDB id. Plex’s own agent takes it over under the same id."), "kinds": ("movie", "tv"), "default": True},
        {"id": "tvdb", "name": M("Matched by TheTVDB (Legacy)"), "help": M("A show matched by the older TheTVDB agent, which named it by its TheTVDB id. Plex’s own agent takes it over under the same id; TheTVDB itself no longer updates Plex."), "kinds": ("tv",), "default": True}]
    flag_help = M("The title is still matched by one of Plex’s older agents (Plex Movie (Legacy), The Movie Database (Legacy), TheTVDB (Legacy)): Plex no longer updates such a match, and no other server’s match equals it. Upgrade Agents matches it again with Plex’s own agent, by the same id, keeping what you edited.")

    found_file = FOUND

    def __init__(self, app):
        """The tool for ``app``, with what it looked up before."""
        super().__init__(app)
        self.found: dict[str, dict] = app._load_json(self.found_file) or {}
        self._looking = False

    def flag_lines(self, rows):
        """Each row's line for Library Health."""
        return [M("Matched by {agent}: Plex’s own agent can take it over", agent=AGENT_NAME.get(r.get("site") or "", r.get("site") or "")) for r in rows]

    def not_applicable(self, library: str) -> M | None:
        """A library whose agent isn't Plex's own yet: its titles are matched one by one only once it is."""
        lib = self.app.library_info(library) or {}
        agent, want = str(lib.get("agent") or ""), MODERN.get(str(lib.get("type") or ""))
        if agent and want and agent != want:
            return howto.say("plex.library_agent", agent=MODERN_NAME[str(lib.get("type"))])
        return None

    def scan(self, data) -> dict:
        """A library's records still matched by an older agent, each with the id its match names it by."""
        library = data.key
        lib = self.app.library_info(library)
        if not lib or lib.get("type") not in MODERN:
            raise ValueError(M("Only movie and TV libraries have matches to upgrade."))
        rows = []
        for rec in data.records:
            old = old_match(rec.get("guid") or "") if rec.get("matched") else None
            if old is None:
                continue
            says = declared_ids(rec).get(old[0]) or set()
            rows.append({"id": "rec:" + rec["key"], "library": str(library), "title": rec.get("label") or rec.get("title"), "rk": rec["key"],
                         "site": old[0], "old_id": old[1], "issues": [old[0]], "now": side(rec),
                         "declared": min(says - {old[1]}) if says - {old[1]} else ""})
        rows.sort(key=lambda r: sort_key(r["title"]))
        return {"library": str(library), "rows": rows[:MAX_ROWS], "total": len(rows), "records": len(data.records), "mirror": self.mirrored(library)}

    # ------------------------------------------------------------ what each becomes, as it stands
    def looked_up(self, key: str, row: dict) -> dict | None:
        """What was found for a row's title — of the very match it has now — or None: not looked up yet."""
        with self.lock:
            got = (self.found.get(str(key)) or {}).get(str(row.get("rk")))
        return got if got and got.get("guid") == (row.get("now") or {}).get("guid") and got.get("want") == f"{row.get('site')}://{row.get('old_id')}" else None

    def held(self, key: str, row: dict) -> tuple[dict | None, str, str]:
        """A row's entry, what holds it and why, as it stands: "declared" where its name declares another id than its old
        match's (matching it again by that id would keep a match its name says is wrong: Match Declared Ids' to put
        right), else as looked up — "looking" while it isn't."""
        if row.get("declared"):
            return None, "declared", ""
        got = self.looked_up(key, row)
        return (got.get("to"), got.get("hold") or "", got.get("why") or "") if got else (None, "looking", "")

    def mark_stops(self, key: str, rows: list[dict], merging: set[str]) -> int:
        """Each row with the entry it becomes ("to") and what holds it ("hold": judge's, "looking" while it isn't looked up,
        "error" when Plex couldn't be asked — "why" says), as looked up — then stopped as any tool's row is: one held is
        blocked, red on its card and left by Apply."""
        for r in rows:
            r["to"], r["hold"], r["why"] = self.held(key, r)
            r["blocked"] = bool(r["hold"])
        return super().mark_stops(key, rows, merging)

    def _wanted(self, limit: int = 0) -> list[dict]:
        """The rows to look up now, over every library worked out: never looked up, matched otherwise since, looked up
        too long ago, or failed a while back."""
        out, now = [], time.time()
        for lib in getattr(self.app, "libraries", None) or []:
            key = str(lib["key"])
            if lib.get("excluded") or not self.works_on(key) or self.not_applicable(key):
                continue
            got = self.analysis_if_current(self.app.libdata.data(key))
            for r in (got or {}).get("rows") or []:
                if r.get("declared") or r.get("clash"):
                    continue
                was = self.looked_up(key, r)
                if was is None or was.get("at", 0) < now - (RETRY if was.get("hold") == "error" else FOUND_DAYS * 86400):
                    out.append(r)
                    if limit and len(out) >= limit:
                        return out
        return out

    def waiting(self) -> bool:
        """Whether a title is still to be looked up."""
        return not self._looking and bool(self._wanted(1))

    def _keep(self) -> None:
        """What was looked up, saved — less the titles that are no row any more (matched since, or gone)."""
        with self.lock:
            keys = list(self.found)
        known = {str(lib["key"]) for lib in getattr(self.app, "libraries", None) or []}
        rows = {key: self.analysis_if_current(self.app.libdata.data(key)) if key in known else {"rows": []} for key in keys}
        with self.lock:
            for key, got in rows.items():
                if got is not None and key in self.found:  # (a library not worked out now: its lookups stand)
                    rks = {str(r["rk"]) for r in got.get("rows") or []}
                    self.found[key] = {rk: v for rk, v in self.found[key].items() if rk in rks}
                    if not self.found[key]:
                        del self.found[key]
            data = {k: dict(v) for k, v in self.found.items()}
        self.app._save_json(self.found_file, data)

    def look(self, client, row: dict) -> dict:
        """One title looked up: Plex's search for a match asked for its id, then for its title and year, each entry found
        read (its ids at the sites), and only one listed under the title's own id taken (judge)."""
        lib = self.app.library_info(row["library"]) or {}
        now = row.get("now") or {}
        want, entries, seen = f"{row['site']}://{row['old_id']}", [], []
        for title, year in ((f"{row['site']}-{row['old_id']}", ""), (str((now.get("values") or {}).get("title") or row.get("title") or ""), str(now.get("year") or ""))):
            if not title:
                continue
            for c in client.matches(row["rk"], title, year, MODERN.get(str(now.get("type") or lib.get("type") or ""), ""), str(lib.get("language") or ""))[:ASKED]:
                guid = c["guid"]
                if guid in seen:
                    continue
                seen.append(guid)
                info = self.app.match_info(guid, ids=True)
                if info and not info.get("gone") and want in (info.get("ids") or []):
                    entries.append({"guid": guid, "title": info.get("title") or c.get("title") or "", "year": info.get("year") or c.get("year") or "",
                                    "type": info.get("type") or "", "summary": str(info.get("summary") or "")[:400], "url": info.get("url") or "", "ids": list(info.get("ids") or [])})
            if entries:
                break
        return judge(now.get("year"), entries, len(seen))

    def tick(self) -> None:
        """The titles not looked up yet, looked up: one at a time, the page's first rows first, kept as it goes."""
        with self.lock:
            if self._looking:
                return
            self._looking = True
        try:
            rows, failing = self._wanted(), 0
            if not rows:
                return
            client = self.app.media_server(timeout=30)
            for i, r in enumerate(rows):
                try:
                    got = self.look(client, r)
                    failing = 0
                except Exception as e:  # noqa: BLE001 — Plex or plex.tv away, or an answer that can't be read: said on the row, tried again later
                    got = {"hold": "error", "to": None, "why": str(e)}
                    failing += 1
                with self.lock:
                    self.found.setdefault(str(r["library"]), {})[str(r["rk"])] = dict(got, guid=(r.get("now") or {}).get("guid"), want=f"{r.get('site')}://{r.get('old_id')}", at=time.time())
                if failing >= GIVE_UP:
                    break
                if i % 25 == 24:
                    self._keep()
                time.sleep(LOOK_PACE)
            self._keep()
        finally:
            with self.lock:
                self._looking = False

    def snapshot(self) -> dict:
        """The tool as its page shows it — and, with the app's background work running, the titles its rows still wait
        for looked up now (tick), not at the scheduler's next turn."""
        if getattr(self.app.libdata, "started", False) and self.waiting():
            threading.Thread(target=self.tick, name=f"tool-{self.name}-look", daemon=True).start()
        return super().snapshot()

    # ------------------------------------------------------------ applying
    history: ClassVar[list[Any]] = [("old", M("Matched by")), ("to", M("Matched to")), ("kept", M("Edits put back"))]

    def history_row(self, row: dict, outcome: dict) -> dict:
        """A row as its history shows it."""
        return {"old": AGENT_NAME.get(row.get("site") or "", row.get("site") or ""), "to": outcome.get("to") or (row.get("to") or {}).get("title") or "", "kept": len(outcome.get("kept") or [])}

    def plex_keys(self, rows: list[dict]) -> list[str]:
        """The Plex records the rows change, to back up first."""
        return [str(r["rk"]) for r in rows if r.get("rk")]

    def said(self, row: dict, to: dict) -> tuple[M, M]:
        """A match made, as the run's log and the activity say it."""
        return (M("Matched to {title} with Plex’s own agent", title=to.get("title") or to["guid"]),
                M("matched {title} again with Plex’s own agent", title=row.get("title") or row["rk"]))

    def apply_row(self, row: dict, log) -> dict:
        """A row applied: the record matched to the entry looked up for it, then what you edited put back where the match
        changed it."""
        rk, key = str(row["rk"]), str(row["library"])
        got = self.looked_up(key, row)
        to = (got or {}).get("to") or {}
        if got is None or got.get("hold") or not to.get("guid") or self.held(key, row)[1]:
            return {"result": "failed", "reason": M("Nothing sure was found to match it to: scan again.")}
        client = self.app.media_server()
        before = client.item_detail(rk)
        if before is None:
            return {"result": "failed", "reason": M("Plex has no such record now: scan again.")}
        if before.get("guid") != (row.get("now") or {}).get("guid"):
            return {"result": "failed", "reason": M("Its match changed since the scan: scan again.")}
        images = {}
        for field, many, _one in IMAGES:
            if field in (before.get("art_locked") or []):
                images[field] = next((im["id"] for im in client.images(rk, many) if im["selected"]), "")
        client.match(rk, to["guid"], str(to.get("title") or ""))
        log(self.said(row, to)[0])
        # the record's own page once Plex has taken the match and finished reading the entry's metadata (the same on two
        # reads running), or as it is when the wait is over
        deadline, last = time.time() + SETTLE_WAIT, None
        while True:
            after = client.item_detail(rk)
            if after is not None and same_match(after.get("guid") or "", to["guid"]) and last is not None and last.get("updated_at") == after.get("updated_at"):
                break
            if time.time() >= deadline:
                break
            last = after
            time.sleep(SETTLE_POLL)
        if after is None or not same_match(after.get("guid") or "", to["guid"]):
            return {"result": "failed", "reason": M("Plex didn’t take the match: the record is as it was, or still being read. Scan again in a while.")}
        kept = keep_edits(client, key, rk, before, after, images)
        if kept:
            log(M("Put back as you had them: {fields}", fields=", ".join(kept)))
        self.app.activity.event("tools", self.said(row, to)[1])
        return {"result": "done", "to": to.get("title") or "", "guid": after.get("guid") or to["guid"], "kept": kept}

    def revert_row(self, row: dict, outcome: dict, backup: dict, log) -> None:
        """The record put back from the backup the run made first (plexbackup.py): its old match, and its metadata as it was."""
        from .. import plexbackup
        rk = str(row["rk"])
        if not (backup.get("plex") or {}).get("id"):
            raise ValueError(M("No backup of the records was made for this run: {title} can’t be put back.", title=row.get("title") or rk))
        got = plexbackup.revert(self.app, backup["plex"]["id"], keys=[rk])
        if got["failed"] and not got["restored"]:
            raise ValueError(M("{title} not put back: {why}", title=row.get("title") or rk, why="; ".join(str(x) for x in got["left"])))
        log(M("{title} matched as it was before, with its metadata back from the backup", title=row.get("title") or rk))
        for why in got["left"]:
            log(why)

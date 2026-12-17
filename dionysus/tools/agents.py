"""Upgrade Agents: the titles still matched by one of the older agents of Plex's plug-in days — Plex Movie (Legacy), The
Movie Database (Legacy), TheTVDB (Legacy), and any other, a third party's (HAMA, XBMCnfo…) included: every match
com.plexapp.agents.<agent>://<id> — matched again, one by one, with Plex's own agent (Plex Movie, Plex TV Series).
Why: setting a library's agent to Plex's own changes only what's added after; every title matched before keeps its old match
(com.plexapp.agents.imdb://tt0111161), which Plex no longer updates, which a plain Refresh Metadata keeps, and which no
other server's match equals — so the same film on a mirror, or a file replaced by a better one, is taken for another title.

A title's old match names it by an id: at one of the sites Plex's own agent knows (IMDb's, TMDB's, TheTVDB's — a third
party's agent may write it "tvdb-81797", HAMA's way), or one that names no such site (an AniDB id, an agent's own), which
is never guessed at: that title is held ("noid"), to match by hand. The entry it becomes is found by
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

Music is listed, never matched here: an artist matched by an older music agent (Last.fm, Plex Music (Legacy), or a third
party's) names it by its name or a Gracenote id, which Plex's own music agent doesn't list, so nothing can confirm which
entry it is. Each is a row ("music"), always held — never looked up, never applied — whatever the library's agent: Plex
matches them again itself once the library's agent is Plex Music and its metadata refreshed there.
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
MODERN = {"movie": "tv.plex.agents.movie", "show": "tv.plex.agents.series", "artist": "tv.plex.agents.music"}
MODERN_NAME = {"movie": M("Plex Movie"), "show": M("Plex TV Series"), "artist": M("Plex Music")}
MUSIC = "artist"   # a music library's type (its kind: "audio"): its records are artists, only listed (held "music")
# an older (plug-in era) agent's match, Plex's own or a third party's: the agent, then the title's id as that agent names
# it — com.plexapp.agents.imdb://tt0111161?lang=en, or HAMA's com.plexapp.agents.hama://tvdb-81797?lang=en
LEGACY = re.compile(r"com\.plexapp\.agents\.([A-Za-z0-9_.-]+)://([^?#]+)")
NO_AGENT = {"none", "localmedia"}  # (no match — Personal Media — or local files only: nothing to upgrade)
MUSIC_AGENTS = {"lastfm", "plexmusic"}  # (music's older agents: never a film's or a show's)
NOT_LEGACY = NO_AGENT | MUSIC_AGENTS
# the three older agents Plex had built in, by the site whose id each named a title by — each its own option (the others: "other")
SITE = {"imdb": "imdb", "themoviedb": "tmdb", "thetvdb": "tvdb"}  # (how Plex's own agents name the three sites: imdb://…, tmdb://…, tvdb://…)
BUILT_IN = {v: k for k, v in SITE.items()}  # (the site's built-in agent: "tmdb" → "themoviedb")
# an agent's name as the page and the history say it; any other shows its own id ("com.plexapp.agents.foo": "foo")
AGENT_NAME = {"imdb": M("Plex Movie (Legacy)"), "themoviedb": M("The Movie Database (Legacy)"), "thetvdb": M("TheTVDB (Legacy)"),
              "thetvdbdvdorder": M("TheTVDB DVD order (Legacy)"), "hama": M("HAMA"), "xbmcnfo": M("XBMCnfoMoviesImporter"), "xbmcnfotv": M("XBMCnfoTVImporter"),
              "lastfm": M("Last.fm (Legacy)"), "plexmusic": M("Plex Music (Legacy)")}
# an id that names its own site, as HAMA and other agents write one: "tvdb-81797", "tvdb3-5", "tmdb-6", "imdb-tt0111161"
PREFIXED = re.compile(r"(tvdb[2-6]?|tmdb|imdb)-(.+)")
YEARS_APART = 1          # the entry's year may differ from the record's by this much and still be the same title
ASKED = 5                # of what a search finds, how many entries are read (the best first)
FOUND = "agents-found.json"  # {library: {rating key: {"guid": the old match looked up, "at", "hold", "why", "to"}}}
FOUND_DAYS = 7           # a lookup stands this long; one that failed (Plex not reached) is tried again after RETRY seconds
RETRY = 600
LOOK_PACE = 0.05         # between lookups: Plex left room to breathe
GIVE_UP = 5              # lookups failing in a row end the round (Plex or plex.tv away): tried again later
SETTLE_WAIT, SETTLE_POLL = 30, 2  # after a match: how long Plex gets to finish reading the entry's metadata, and how often it's asked


def agent_name(agent: str):
    """An older agent's name, as the page says it: its own (M) where it's known, else its id."""
    return AGENT_NAME.get(agent or "", agent or "")


def old_agent(guid: str) -> dict | None:
    """An older agent's match: {"agent": the agent's id ("imdb", "hama"), "site": the site whose id it names the title by
    — "imdb" | "tmdb" | "tvdb", or "" where that can't be told (an AniDB id, an agent's own numbering: never guessed) —
    "id": the title's id at that site, or the agent's own id where there's no site}. None: no older agent's match (Plex's
    own, a local one, none — Personal Media — or a music agent's)."""
    m = LEGACY.match(guid or "")
    if not m or m.group(1) in NOT_LEGACY:
        return None
    agent, ident = m.group(1), m.group(2)
    site, out = "", ident
    if agent in SITE:
        site = SITE[agent]
    elif agent == "thetvdbdvdorder":
        site = "tvdb"
    elif agent == "xbmcnfotv" and ident.isdigit():
        site = "tvdb"
    elif p := PREFIXED.fullmatch(ident):
        kind, rest = p.group(1), p.group(2)
        if kind.startswith("tvdb") and rest.isdigit():
            site, out = "tvdb", rest
        elif kind == "tmdb" and rest.isdigit():
            site, out = "tmdb", rest
        elif kind == "imdb" and re.fullmatch(r"tt\d+", rest):
            site, out = "imdb", rest
    elif re.fullmatch(r"tt\d+", ident):  # (xbmcnfo's and any agent's IMDb id)
        site = "imdb"
    return {"agent": agent, "site": site, "id": out}


def music_agent(guid: str) -> dict | None:
    """An older agent's match of a music library's record (an artist): {"agent": the agent's id ("lastfm", "plexmusic", a
    third party's), "id": what it names the artist by — its name, or a Gracenote id: no site Plex's own agent lists}. None:
    Plex's own music agent's match, a local one, or none."""
    m = LEGACY.match(guid or "")
    return {"agent": m.group(1), "id": m.group(2)} if m and m.group(1) not in NO_AGENT else None


def old_match(guid: str) -> tuple[str, str] | None:
    """An older agent's match as (site, id) — ("imdb", "tt0111161"), ("tmdb", "603"), ("tvdb", "70522") — or None: a
    match by Plex's own agent, no match, or an older agent's whose id names no site Plex's own agent knows."""
    old = old_agent(guid)
    return (old["site"], old["id"]) if old and old["site"] else None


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
    """Whether two matches are one: the same guid, or one older agent's match of the same id (whatever its language)."""
    one, two = old_agent(a or ""), old_agent(b or "")
    if one and two:
        return (one["agent"], one["id"]) == (two["agent"], two["id"])
    return (a or "") == (b or "")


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


def keep_edits(client, section: str, rk: str, before: dict, after: dict, images: dict, saved: dict | None = None) -> list[str]:
    """What you edited on a record, put back where matching it again changed it: each field Plex had locked (``before``,
    the record's own page before the match) whose value differs now (``after``) or whose lock is gone, each locked tag
    field likewise, and a poster or background you chose (``images``: {"thumb" | "art": the one chosen before}) that's
    no longer the one chosen — chosen again where Plex still offers it, else added back from the copy taken before the
    match (``saved``: {"thumb" | "art": its bytes}) as a custom one, and locked. The fields put back."""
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
        if not want:
            continue
        offered = client.images(rk, many)
        if next((im["id"] for im in offered if im["selected"]), "") == want:
            continue
        if any(im["id"] == want for im in offered):
            client.set_image(rk, want, one)
        elif copy := (saved or {}).get(field):  # (gone with the old agent's images: your copy, added back)
            client.upload_image(rk, copy, many)
            client.edit(section, type_no, rk, {f"{field}.locked": 1})
        else:
            continue
        kept.append(field)
    return kept


class UpgradeAgents(Tool):
    """Upgrade Agents: titles matched by an older agent, matched again with Plex's own."""
    name = "agents"
    title = M("Upgrade Agents")
    page = "/agents"
    applies = ("movie", "tv", "audio")
    requires = (RECORDS, EDITS)
    options: ClassVar[list[Any]] = [
        {"id": "imdb", "name": M("Matched by Plex Movie (Legacy)"), "help": M("A film matched by the older Plex Movie agent, which named it by its IMDb id. Plex’s own agent takes it over under the same id."), "kinds": ("movie",), "default": True},
        {"id": "tmdb", "name": M("Matched by The Movie Database (Legacy)"), "help": M("A film or show matched by the older The Movie Database agent, which named it by its TMDB id. Plex’s own agent takes it over under the same id."), "kinds": ("movie", "tv"), "default": True},
        {"id": "tvdb", "name": M("Matched by TheTVDB (Legacy)"), "help": M("A show matched by the older TheTVDB agent, which named it by its TheTVDB id. Plex’s own agent takes it over under the same id; TheTVDB itself no longer updates Plex."), "kinds": ("tv",), "default": True},
        {"id": "other", "name": M("Matched by another older agent"), "help": M("A film or show matched by any other agent of Plex’s plug-in days: a third party’s (HAMA, the XBMCnfo importers and others) or another of Plex’s own. Where the id its match names it by is one Plex’s own agent knows (IMDb’s, TMDB’s or TheTVDB’s), Plex’s own agent takes it over under that id; where it isn’t (an AniDB id, an agent’s own), it’s held: match it by hand in Plex."), "kinds": ("movie", "tv"), "default": True},
        {"id": "music", "name": M("Matched by an older music agent"), "help": M("An artist matched by one of the older music agents (Last.fm, Plex Music (Legacy)), which named it by its name or a Gracenote id. Plex’s own music agent doesn’t list those ids, so nothing can confirm which entry it is: it’s listed and counted, and always held. Plex matches it again itself once the library’s agent is Plex Music."), "kinds": ("audio",), "default": True}]
    flag_help = M("The title is still matched by one of the older agents of Plex’s plug-in days (Plex Movie (Legacy), The Movie Database (Legacy), TheTVDB (Legacy), or a third party’s such as HAMA): Plex no longer updates such a match, and no other server’s match equals it. Upgrade Agents matches it again with Plex’s own agent, by the same id where it names one Plex’s own agent knows, keeping what you edited.")

    found_file = FOUND

    def __init__(self, app):
        """The tool for ``app``, with what it looked up before."""
        super().__init__(app)
        self.found: dict[str, dict] = app._load_json(self.found_file) or {}
        self._looking = False

    def flag_lines(self, rows):
        """Each row's line for Library Health."""
        return [M("Matched by {agent}, an older music agent: Plex matches it again once the library’s agent is Plex Music", agent=agent_name(r.get("agent") or "")) if "music" in (r.get("issues") or ())
                else M("Matched by {agent}: Plex’s own agent can take it over", agent=agent_name(r.get("agent") or BUILT_IN.get(r.get("site") or "", ""))) if r.get("site")
                else M("Matched by {agent}, by an id Plex’s own agent doesn’t know: to match by hand", agent=agent_name(r.get("agent") or "")) for r in rows]

    def not_applicable(self, library: str) -> M | None:
        """A library whose agent isn't Plex's own yet: its titles are matched one by one only once it is. A music library
        whichever its agent: its rows are only listed, held (scan)."""
        lib = self.app.library_info(library) or {}
        if lib.get("type") == MUSIC:
            return None
        agent, want = str(lib.get("agent") or ""), MODERN.get(str(lib.get("type") or ""))
        if agent and want and agent != want:
            return howto.say("plex.library_agent", agent=MODERN_NAME[str(lib.get("type"))])
        return None

    def scan(self, data) -> dict:
        """A library's records still matched by an older agent, each with the agent, and the site and id its match names it
        by ("site": "" where it names none Plex's own agent knows: held, never looked up)."""
        library = data.key
        lib = self.app.library_info(library)
        if not lib or lib.get("type") not in MODERN:
            raise ValueError(M("Only movie, TV and music libraries have matches to upgrade."))
        if lib.get("type") == MUSIC:
            return self._scan_music(data)
        rows = []
        for rec in data.records:
            old = old_agent(rec.get("guid") or "") if rec.get("matched") else None
            if old is None:
                continue
            says = (declared_ids(rec).get(old["site"]) or set()) if old["site"] else set()
            rows.append({"id": "rec:" + rec["key"], "library": str(library), "title": rec.get("label") or rec.get("title"), "rk": rec["key"],
                         "agent": old["agent"], "site": old["site"], "old_id": old["id"], "issues": [old["site"] if old["agent"] in SITE else "other"], "now": side(rec),
                         "declared": min(says - {old["id"]}) if says - {old["id"]} else ""})
        rows.sort(key=lambda r: sort_key(r["title"]))
        return {"library": str(library), "rows": rows[:MAX_ROWS], "total": len(rows), "records": len(data.records), "mirror": self.mirrored(library)}

    def _scan_music(self, data) -> dict:
        """A music library's artists still matched by an older agent: each a row ("music"), held — there's no id Plex's own
        music agent lists to confirm which entry it is."""
        library = data.key
        rows = []
        for rec in data.records:
            old = music_agent(rec.get("guid") or "") if rec.get("matched") and rec.get("type", MUSIC) == MUSIC else None
            if old is None:
                continue
            rows.append({"id": "rec:" + rec["key"], "library": str(library), "title": rec.get("label") or rec.get("title"), "rk": rec["key"],
                         "agent": old["agent"], "site": "", "old_id": old["id"], "issues": ["music"], "now": side(rec), "declared": ""})
        rows.sort(key=lambda r: sort_key(r["title"]))
        return {"library": str(library), "rows": rows[:MAX_ROWS], "total": len(rows), "records": len(data.records), "mirror": self.mirrored(library)}

    # ------------------------------------------------------------ what each becomes, as it stands
    def looked_up(self, key: str, row: dict) -> dict | None:
        """What was found for a row's title — of the very match it has now — or None: not looked up yet."""
        with self.lock:
            got = (self.found.get(str(key)) or {}).get(str(row.get("rk")))
        return got if got and got.get("guid") == (row.get("now") or {}).get("guid") and got.get("want") == f"{row.get('site')}://{row.get('old_id')}" else None

    def held(self, key: str, row: dict) -> tuple[dict | None, str, str]:
        """A row's entry, what holds it and why, as it stands: "noid" where its old match names it by no id Plex's own
        agent knows (nothing to match it again by), "declared" where its name declares another id than its old match's
        (matching it again by that id would keep a match its name says is wrong: Match Declared Ids' to put right), else
        as looked up — "looking" while it isn't. An artist on an older music agent: "music", always."""
        if "music" in (row.get("issues") or ()):
            return None, "music", ""
        if not row.get("site"):
            return None, "noid", ""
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
                if r.get("declared") or r.get("clash") or not r.get("site") or "music" in (r.get("issues") or ()):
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
        return {"old": agent_name(row.get("agent") or BUILT_IN.get(row.get("site") or "", "")), "to": outcome.get("to") or (row.get("to") or {}).get("title") or "", "kept": len(outcome.get("kept") or [])}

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
        # a poster or background you chose: which one, and a copy of it — the old agent's images may go with its match,
        # and then it's added back from the copy (a copy that can't be taken: the match waits, rather than lose it)
        images, saved = {}, {}
        for field, many, _one in IMAGES:
            if field in (before.get("art_locked") or []):
                chosen = next((im for im in client.images(rk, many) if im["selected"]), None)
                images[field] = chosen["id"] if chosen else ""
                if chosen and chosen.get("thumb"):
                    try:
                        saved[field] = client.image_data(chosen["thumb"])
                    except Exception as e:  # noqa: BLE001 — said on the row; nothing is changed
                        return {"result": "failed", "reason": M("Your chosen {what} couldn’t be copied first, so it isn’t matched (it could lose it): {why}",
                                                                what=M("poster") if field == "thumb" else M("background"), why=str(e))}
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
        kept = keep_edits(client, key, rk, before, after, images, saved)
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

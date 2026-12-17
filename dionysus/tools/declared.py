"""Match Declared Ids: the titles whose folder or file name declares an id — "The Thing (1982) {imdb-tt0084787}",
{tmdb-…}, {tvdb-…}, as Plex reads it there — that Plex didn't match by it: a title with no match at all, or one matched
to an entry of another id. Each is matched to the id its name declares, one by one.

To what: the entry Plex's own agent lists under that id, found as Upgrade Agents finds one (tools/agents.py: Plex's
search for a match asked for the id, each entry found read, and only one listed under the very id taken). Where Plex's
own agent has no entry for it — it knows less than the older agents could match: a title on IMDb that TMDB never took
up — the title is matched with the older agent of that site instead, by the id itself (Plex Movie (Legacy) for a film's
IMDb id, The Movie Database (Legacy) for a TMDB id, TheTVDB (Legacy) for a show's TheTVDB id), as long as the server
still has that agent: a match Plex doesn't take is said as failed, and the record left as it was. Such a title then shows
on Upgrade Agents as held — no Plex entry — which is right: ignore it there.

A title is a row only where the ids can be compared: no match, or a match known by an id of the same site as the one
declared. A title whose files declare two ids of one site is held: its names don't agree. Nothing is renamed, ever: the
name is what says which title it is. The scan is the library's records (it asks nothing); lookups, applying, your edits
kept, the backup and Revert are Upgrade Agents' own.
"""

from typing import Any, ClassVar

from ..i18n import M
from ..paging import sort_key
from ..sync import side
from . import MAX_ROWS
from .agents import BUILT_IN, MODERN, MUSIC, UpgradeAgents, agent_name, declared_ids, known_ids

# the older agent that matches a kind of record by a site's id, as its matches name it (com.plexapp.agents.imdb://tt…)
LEGACY = {("movie", "imdb"): "imdb", ("movie", "tmdb"): "themoviedb", ("show", "tvdb"): "thetvdb", ("show", "tmdb"): "themoviedb"}
ORDER = {"movie": ("imdb", "tmdb", "tvdb"), "show": ("tvdb", "tmdb", "imdb")}  # of the ids a name declares, the one gone by
SITE_NAME = {"imdb": "IMDb", "tmdb": "TMDB", "tvdb": "TheTVDB"}
SITE_URL = {("imdb", "movie"): "https://www.imdb.com/title/{id}/", ("imdb", "show"): "https://www.imdb.com/title/{id}/",
            ("tmdb", "movie"): "https://www.themoviedb.org/movie/{id}", ("tmdb", "show"): "https://www.themoviedb.org/tv/{id}",
            ("tvdb", "movie"): "https://www.thetvdb.com/dereferrer/movie/{id}", ("tvdb", "show"): "https://www.thetvdb.com/dereferrer/series/{id}"}


def legacy_guid(kind: str, site: str, ident: str, language: str = "") -> str:
    """An older agent's match of an id, as Plex writes one ("com.plexapp.agents.imdb://tt0084787?lang=en"), or "": no
    older agent matches that kind of record by that site's id."""
    agent = LEGACY.get((kind, site))
    lang = (language or "en").split("-")[0].lower() or "en"
    return f"com.plexapp.agents.{agent}://{ident}?lang={lang}" if agent and ident else ""


def differs(rec: dict) -> dict | None:
    """What a record's name declares against its match: {"site", "id" (the declared id gone by), "issue": "unmatched" |
    "differs", "has" (the match's own id at that site, or ""), "clash" (its files declare two ids of that site)} — or
    None: it declares nothing, its match is the one declared, or the two can't be compared (no id of a site in common)."""
    says = declared_ids(rec)
    if not says:
        return None
    order = [s for s in ORDER.get(str(rec.get("type") or ""), ORDER["movie"]) if s in says]
    if not rec.get("matched"):
        site = order[0]
        return {"site": site, "id": min(says[site]), "issue": "unmatched", "has": "", "clash": len(says[site]) > 1}
    has = known_ids(rec)
    for site in order:
        if site in has and has[site] not in says[site]:
            return {"site": site, "id": min(says[site]), "issue": "differs", "has": has[site], "clash": len(says[site]) > 1}
    return None


class MatchDeclared(UpgradeAgents):
    """Match Declared Ids: titles not matched by the id their name declares, matched by it."""
    name = "declared"
    title = M("Match Declared Ids")
    page = "/declared"
    applies = ("movie", "tv")   # (not Upgrade Agents' music: an artist's name declares no id)
    found_file = "declared-found.json"
    options: ClassVar[list[Any]] = [
        {"id": "unmatched", "name": M("No match, though its name declares an id"), "help": M("A title Plex matched to nothing, whose folder or file name declares an id ({imdb-tt…}, {tmdb-…}, {tvdb-…}). It’s matched to that id: to Plex’s own entry for it, or with the older agent of that site where Plex’s own has none."), "kinds": ("movie", "tv"), "default": True},
        {"id": "differs", "name": M("Matched to another id than its name declares"), "help": M("A title whose folder or file name declares an id, matched to an entry of another id at the same site: Plex matched it by its name, to another title. It’s matched to the id declared."), "kinds": ("movie", "tv"), "default": True}]
    flag_help = M("The title’s folder or file name declares an id ({imdb-tt…}, {tmdb-…}, {tvdb-…}) that its match in Plex isn’t: it has no match, or it’s matched to another title. Match Declared Ids matches it to the id declared, keeping what you edited. Nothing is renamed.")
    history: ClassVar[list[Any]] = [("old", M("Declared")), ("to", M("Matched to")), ("kept", M("Edits put back"))]

    def flag_lines(self, rows):
        """Each row's line for Library Health."""
        return [M("Its name declares {site} id {id}, which its match isn’t", site=SITE_NAME.get(r.get("site") or "", r.get("site") or ""), id=r.get("old_id") or "") for r in rows]

    def not_applicable(self, library: str) -> M | None:
        """Any movie or TV library: whichever its agent, a declared id is matched by."""
        return None

    def scan(self, data) -> dict:
        """A library's records whose names declare an id their match isn't ("site", "old_id": the id declared, the names
        Upgrade Agents' lookups go by)."""
        library = data.key
        lib = self.app.library_info(library)
        if not lib or lib.get("type") not in MODERN or lib.get("type") == MUSIC:
            raise ValueError(M("Only movie and TV libraries have matches to put right."))
        rows = []
        for rec in data.records:
            d = differs(rec)
            if d is None:
                continue
            rows.append({"id": "rec:" + rec["key"], "library": str(library), "title": rec.get("label") or rec.get("title"), "rk": rec["key"],
                         "site": d["site"], "old_id": d["id"], "has": d["has"], "clash": d["clash"], "issues": [d["issue"]], "now": side(rec)})
        rows.sort(key=lambda r: sort_key(r["title"]))
        return {"library": str(library), "rows": rows[:MAX_ROWS], "total": len(rows), "records": len(data.records), "mirror": self.mirrored(library)}

    def held(self, key: str, row: dict) -> tuple[dict | None, str, str]:
        """A row's entry, what holds it and why: "clash" where its files declare two ids, else as looked up."""
        if row.get("clash"):
            return None, "clash", ""
        got = self.looked_up(key, row)
        return (got.get("to"), got.get("hold") or "", got.get("why") or "") if got else (None, "looking", "")

    def look(self, client, row: dict) -> dict:
        """One title looked up: Plex's own entry under the id declared (Upgrade Agents' lookup) — and where Plex's own
        agent has none, the older agent's match of that id ("legacy": its site), if one matches such a record."""
        got = super().look(client, row)
        if got["hold"] not in ("none", "ids"):
            return got
        now = row.get("now") or {}
        lib = self.app.library_info(row["library"]) or {}
        kind = str(now.get("type") or lib.get("type") or "")
        guid = legacy_guid(kind, row["site"], row["old_id"], str(lib.get("language") or ""))
        if not guid:
            return got
        return {"hold": "", "to": {"guid": guid, "legacy": row["site"], "title": row.get("title") or "", "year": now.get("year") or "", "type": kind, "summary": "",
                                   "url": SITE_URL.get((row["site"], kind), "").format(id=row["old_id"]), "ids": [f"{row['site']}://{row['old_id']}"]}}

    def history_row(self, row: dict, outcome: dict) -> dict:
        """A row as its history shows it."""
        return {"old": f"{SITE_NAME.get(row.get('site') or '', row.get('site') or '')} {row.get('old_id') or ''}", "to": outcome.get("to") or (row.get("to") or {}).get("title") or "", "kept": len(outcome.get("kept") or [])}

    def said(self, row: dict, to: dict) -> tuple[M, M]:
        """A match made, as the run's log and the activity say it."""
        if to.get("legacy"):
            return (M("Matched by its {site} id, {id}, with {agent}: Plex’s own agent has no entry for it", site=SITE_NAME.get(row["site"], row["site"]), id=row["old_id"], agent=agent_name(str(BUILT_IN.get(row["site"], row["site"])))),
                    M("matched {title} by the id its name declares, with an older agent", title=row.get("title") or row["rk"]))
        return (M("Matched to {title}, the entry of the id its name declares", title=to.get("title") or to["guid"]),
                M("matched {title} by the id its name declares", title=row.get("title") or row["rk"]))

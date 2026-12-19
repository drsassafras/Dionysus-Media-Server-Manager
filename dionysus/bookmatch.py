"""Better matches for Audiobookshelf: two custom metadata providers Dionysus serves to it (Settings, Item Metadata Utils,
Custom Metadata Providers), each giving a book's Match tab (or Quick Match) its results best first.

* **LibriVox** (/provider/librivox) — LibriVox's recordings of a title (librivox.org's API), which Audiobookshelf has no
  provider for.
* **Best match** (/provider/best) — every provider Audiobookshelf has (its Audible stores, Google, iTunes, Open
  Library…: asked through its own search, SOURCES_SKIPPED aside) and LibriVox, all at once, one list: the same
  recording from several stores once, with each store named.

Audiobookshelf scores its Audible results itself (BookFinder: running time 70%, title 20%, author 10%), but tells a custom
provider only the title and author it searched for, shows no score for its results, and takes the first for Quick Match.
So the order is the score, and it's worked out here, against the book as Audiobookshelf has it (found by that title and
author, find_book: its running time, narrators and cover):

* **running time** (running) — Audiobookshelf's own curve: full marks within a minute, falling to nothing at ten;
* **title** and **author** — how alike the words are (similarity: Levenshtein, as Audiobookshelf's);
* **narrator** — the result's narrators (LibriVox's: every section's readers) against the book's, the closest;
* **cover** — the book's cover and the result's compared by their look (fingerprint: a difference hash, made with
  ffmpeg), which only ever adds: a cover of your own making matches nothing, and takes nothing away for it.

Where the book isn't found (or a field is empty), that part scores the same for every result, so the order is the
rest's. Each result's subtitle says its score and where it came from ("92% · audible.ca"): Audiobookshelf has no field
for either. Audiobookshelf waits ten seconds for a custom provider; what isn't in by DEADLINE is left out.

Each Audiobookshelf server has its own key for these (key_for: made from the app's own provider.key, which never leaves
it), sent by Audiobookshelf as the Authorization header it's given; a request without it, or from outside the local
network, is refused (server.py)."""

import concurrent.futures
import hashlib
import hmac
import html
import ipaddress
import json
import os
import re
import secrets
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request
from collections.abc import Sequence

API = "https://librivox.org/api/feed/audiobooks/"
LIMIT = 25                        # recordings asked for per search
MOST_BYTES = 8 * 1024 * 1024      # an answer or a cover bigger than this is refused
COVERS = 6                        # covers fetched and compared: the best so far, by everything else
WEIGHTS = {"running": 0.55, "title": 0.2, "author": 0.1, "narrator": 0.15}
COVER_BONUS = 0.15                # what a matching cover adds, at most (never past 1)
COVER_BITS = 10                   # fingerprints this many bits apart, or more, don't match
NEUTRAL = 1.0                     # a part with nothing to compare: the same for every result
DEADLINE = 8.5                    # seconds: Audiobookshelf gives up on a custom provider at ten
SOURCES_SKIPPED = ("audiobookcovers",)   # Audiobookshelf's providers not asked (covers only); its custom ones never are
FIELDS = ("title", "subtitle", "author", "narrator", "publisher", "publishedYear", "description", "cover", "isbn", "asin",
          "genres", "tags", "series", "language", "duration")   # a result's, as Audiobookshelf's custom provider answers it


def _local(host: str) -> bool:
    """Whether a host is an address rather than a name (a cover is always at a name), or a name only the home network
    knows."""
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return host.lower().endswith((".local", ".lan", ".home", ".internal", ".arpa", ".localhost"))


def _left(until: float) -> float:
    return max(0.5, until - time.monotonic())


def _fetch(url: str, timeout: float = 6) -> bytes:
    """An https answer, at most MOST_BYTES."""
    host = urllib.parse.urlsplit(url).hostname or ""
    if not url.startswith("https://") or "." not in host or _local(host):
        raise ValueError("only https, and never to the local network")   # (a result's cover is anyone's address: never one of the home network's)
    req = urllib.request.Request(url, headers={"User-Agent": "dionysus", "Accept": "application/json, image/*;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:   # (https only, above)
        body = resp.read(MOST_BYTES + 1)
    if len(body) > MOST_BYTES:
        raise ValueError("too big")
    return body


def _records(query: dict, fetch, until: float) -> list[dict]:
    q = {**query, "format": "json", "extended": "1", "coverart": "1", "limit": str(LIMIT)}   # (no coverart: no cover in the answer)
    try:
        got = json.loads(fetch(API + "?" + urllib.parse.urlencode(q), timeout=min(6.0, _left(until))) or b"{}")
    except (OSError, ValueError):
        return []
    books = got.get("books") if isinstance(got, dict) else None
    return [b for b in (books.values() if isinstance(books, dict) else books or []) if isinstance(b, dict) and b.get("id")]


def search(title: str, author: str = "", fetch=None, until: float | None = None) -> list[dict]:
    """LibriVox's recordings for a title: by the title as given, then by its first words (LibriVox's ^: begins with), then
    every recording of the author's (last name) — each tried only when the one before found nothing."""
    title, author = title.strip()[:200], author.strip()[:200]
    words = clean_title(title).split()
    last = clean_name(author.split(",")[0]).split()
    tries = [{"title": title}] if title else []
    if len(words) > 1:
        tries.append({"title": "^" + " ".join(words[:3])})
    if last:
        tries.append({"author": last[-1]})
    until, fetch = until or time.monotonic() + DEADLINE, fetch or _fetch
    for q in tries:
        if time.monotonic() >= until:
            break
        got = _records(q, fetch, until)
        if got:
            seen: dict[str, dict] = {}
            for r in got:
                seen.setdefault(str(r["id"]), r)
            return list(seen.values())
    return []


def _text(value) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", str(value or "")))).strip()


def readers_of(rec: dict) -> list[str]:
    """Every reader of a recording (its sections'), each once, in order."""
    out: list[str] = []
    for s in rec.get("sections") or []:
        for r in (s.get("readers") or []) if isinstance(s, dict) else []:
            name = _text(r.get("display_name")) if isinstance(r, dict) else ""
            if name and name not in out:
                out.append(name)
    return out


def authors_of(rec: dict) -> list[str]:
    """A recording's authors' names, in LibriVox's order."""
    return [n for n in (_text(f"{a.get('first_name') or ''} {a.get('last_name') or ''}") for a in rec.get("authors") or [] if isinstance(a, dict)) if n]


def match_of(rec: dict) -> dict:
    """A recording as Audiobookshelf's custom provider answers it (its BookMetadata)."""
    secs = rec.get("totaltimesecs")
    year = str(rec.get("copyright_year") or "")
    out = {"title": _text(rec.get("title")), "author": ", ".join(authors_of(rec)), "narrator": ", ".join(readers_of(rec)),
           "publisher": "LibriVox", "description": _text(rec.get("description")), "cover": str(rec.get("coverart_jpg") or ""),
           "language": _text(rec.get("language")), "genres": [_text(g.get("name")) for g in rec.get("genres") or [] if isinstance(g, dict) and g.get("name")],
           "duration": round(int(str(secs)) / 60) if str(secs or "").isdigit() else None,
           "publishedYear": year if year.isdigit() and len(year) == 4 else None}
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"(?<=\d)[,.](?=\d{3}\b)", "", s)          # 20,000 → 20000
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s)).strip()


def clean_title(s: str) -> str:
    """A title compared: folded, without what's in brackets, a subtitle, or a leading article."""
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]|\{[^}]*\}", " ", str(s or "")).split(":")[0]
    return re.sub(r"^(the|a|an) ", "", _fold(s))


def clean_name(s: str) -> str:
    """A person's name compared: folded, without initials' dots or a title (Dr, Mr…)."""
    return re.sub(r"^(dr|mr|mrs|ms|sir) ", "", _fold(s))


def similarity(a: str, b: str) -> float:
    """1 − Levenshtein distance ÷ the longer length (1: the same; 0: nothing alike)."""
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return 1 - prev[-1] / max(len(a), len(b))


def running(diff_minutes: float) -> float:
    """Audiobookshelf's score for a difference in running time: 1 within a minute, 0.6 at five, 0 at ten."""
    d = abs(diff_minutes)
    if d <= 1:
        return 1.0
    if d <= 5:
        return 1.1 - 0.1 * d
    if d <= 10:
        return max(0.0, 1.2 - 0.12 * d)
    return 0.0


def _best(wanted: Sequence[str], have: Sequence[str], clean) -> float:
    w, h = [clean(x) for x in wanted if x], [clean(x) for x in have if x]
    if not w:
        return NEUTRAL
    if not h:
        return 0.0
    return max(similarity(a, b) for a in w for b in h)


def fingerprint(image: bytes) -> int | None:
    """A picture's difference hash: shrunk to 9×8 grey by ffmpeg, each bit whether a pixel is brighter than the one to its
    right. Alike pictures (another size, another compression) differ in few bits. None: no picture ffmpeg could read."""
    from .optimize.tools import ToolError, run
    if not image:
        return None
    fd, path = tempfile.mkstemp(prefix="cover-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(image)
        px = run("ffmpeg", "-v", "error", "-i", path, "-frames:v", "1", "-vf", "scale=9:8:flags=area,format=gray",
                 "-f", "rawvideo", "pipe:1", timeout=20, binary=True)
    except (ToolError, OSError):
        return None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if len(px) != 72:
        return None
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return bits


def cover_score(a: int | None, b: int | None) -> float:
    """0 to 1: how alike two covers' fingerprints are (1 the same, 0 at COVER_BITS apart or more, or either unknown)."""
    if a is None or b is None:
        return 0.0
    return max(0.0, 1 - (a ^ b).bit_count() / COVER_BITS)


def score(match: dict, book: dict | None, title: str, author: str) -> dict:
    """Each part's score and the whole (without the cover's). ``book``: {"duration": seconds, "narrators": [...]}, or None."""
    book = book or {}
    secs, mins = book.get("duration") or 0, match.get("duration")
    parts = {"running": running(secs / 60 - mins) if secs and mins else (NEUTRAL if not secs else 0.0),
             "title": similarity(clean_title(title), clean_title(match.get("title") or "")),
             "author": _best([author] if author else [], (match.get("author") or "").split(", "), clean_name),
             "narrator": _best(list(book.get("narrators") or []), (match.get("narrator") or "").split(", "), clean_name)}
    parts["total"] = sum(WEIGHTS[k] * parts[k] for k in WEIGHTS)
    return parts


def librivox(title: str, author: str, fetch=None, until: float | None = None) -> list[dict]:
    """LibriVox's recordings of a title, as results."""
    return [m for m in (match_of(r) for r in search(title, author, fetch, until)) if m.get("title")]


def result_of(raw: dict) -> dict:
    """One of Audiobookshelf's own providers' results, kept to what a custom provider answers (FIELDS)."""
    out = {k: raw[k] for k in FIELDS if k in raw and raw[k] not in (None, "", [])}
    for k in ("title", "subtitle", "author", "narrator", "publisher", "description", "cover", "isbn", "asin", "language"):
        if k in out and not isinstance(out[k], str):
            out[k] = str(out[k]) if isinstance(out[k], (int, float)) else ""
    if "publishedYear" in out:
        out["publishedYear"] = str(out["publishedYear"])
    out["duration"] = round(raw["duration"]) if isinstance(raw.get("duration"), (int, float)) and raw["duration"] > 0 else None
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def _same(m: dict) -> tuple:
    """What makes two results one recording: its ASIN, else its title, author and running time."""
    if m.get("asin"):
        return ("asin", str(m["asin"]).upper())
    return ("t", clean_title(m.get("title") or ""), clean_name((m.get("author") or "").split(",")[0]), m.get("duration"))


def ranked(results: list[tuple[str, dict]], book: dict | None, title: str, author: str, fetch=None, print_of=None,
           until: float | None = None) -> list[dict]:
    """Results from their sources ([(source, result)]), the same recording once (its sources all named), best first: each
    with its ``score`` (0 to 1), the ``parts`` that made it, its ``sources``, and its subtitle saying the score and them."""
    until, fetch, print_of = until or time.monotonic() + DEADLINE, fetch or _fetch, print_of or fingerprint
    merged: dict[tuple, tuple[dict, list[str]]] = {}
    for src, m in results:
        if not m.get("title"):
            continue
        got = merged.setdefault(_same(m), (m, []))
        if src not in got[1]:
            got[1].append(src)
    scored = [(m, srcs, score(m, book, title, author)) for m, srcs in merged.values()]
    scored.sort(key=lambda x: -x[2]["total"])
    mine = (book or {}).get("cover_print")
    top = [x for x in scored[:COVERS] if str(x[0].get("cover") or "").startswith("https://")]
    if mine is not None and top:
        def cover(m: dict) -> int | None:
            try:
                return print_of(fetch(m["cover"], timeout=min(4.0, _left(until))))
            except (OSError, ValueError):
                return None
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=COVERS)
        futures = {pool.submit(cover, m): s for m, _srcs, s in top}
        done, _late = concurrent.futures.wait(futures, timeout=max(0.0, until - time.monotonic()))
        pool.shutdown(wait=False, cancel_futures=True)
        for f in done:
            s = futures[f]
            s["cover"] = cover_score(mine, f.result())
            s["total"] = min(1.0, s["total"] + COVER_BONUS * s["cover"])
        scored.sort(key=lambda x: -x[2]["total"])
    out = []
    for m, srcs, s in scored:
        label = f"{round(s['total'] * 100)}% · {', '.join(srcs)}"
        out.append({**m, "subtitle": label + (f" · {m['subtitle']}" if m.get("subtitle") else ""), "score": round(s["total"], 3),
                    "sources": srcs, "parts": {k: round(v, 3) for k, v in s.items() if k != "total"}})
    return out


def find_book(client, title: str, author: str) -> dict | None:
    """The book Audiobookshelf has by this title and author, as the score wants it: {"duration": seconds, "narrators",
    "cover_print"}; None where none is close enough."""
    item = client.find_book(title, author)
    if not item:
        return None
    cover_print = None
    if item.get("cover"):
        try:
            cover_print = fingerprint(client.thumb(item["cover"], width=200, height=200))
        except Exception:  # noqa: BLE001  (no cover to compare: the rest still scores)
            cover_print = None
    return {"duration": item.get("duration") or 0, "narrators": item.get("narrators") or [], "cover_print": cover_print}


def answer(app, sid: str, which: str, title: str, author: str = "") -> list[dict]:
    """A provider's answer (``which``: "librivox" or "best") to a search from the Audiobookshelf ``sid``: its results,
    best first. What isn't in by DEADLINE is left out."""
    until = time.monotonic() + DEADLINE
    client = app.server_client(sid, timeout=min(6.0, DEADLINE))
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=20)
    try:
        found = pool.submit(find_book, client, title, author)
        jobs = {pool.submit(librivox, title, author, until=until): "librivox"}
        if which == "best":
            try:
                names = [p for p in client.metadata_providers() if p not in SOURCES_SKIPPED and not p.startswith("custom-")]
            except Exception:  # noqa: BLE001  (its own providers unreachable: LibriVox's alone)
                names = []
            for p in names:
                jobs[pool.submit(client.provider_search, p, title, author)] = p
        done, _late = concurrent.futures.wait(jobs, timeout=max(0.0, until - 1.5 - time.monotonic()))
        results: list[tuple[str, dict]] = []
        for f, src in jobs.items():   # (in the order asked: LibriVox, then the server's own, as it lists them)
            if f not in done or f.exception():
                continue
            got = f.result()
            results += [(src, m) for m in got] if src == "librivox" else [(src, result_of(r)) for r in got]   # (dicts only: provider_search keeps no others)
        try:
            book = found.result(timeout=max(0.0, until - 1.5 - time.monotonic()))
        except Exception:  # noqa: BLE001  (the book not found in time: scored without it)
            book = None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return ranked(results, book, title, author, until=until)


# ------------------------------------------------------------------ the key Audiobookshelf sends
def _secret(app) -> bytes:
    """The app's own secret the keys are made from: provider.key in the config folder, made the first time (the owner's
    to read only)."""
    path = os.path.join(app.config_dir, "provider.key")
    try:
        with open(path, "rb") as fh:
            key = fh.read()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_bytes(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key)
    return key


def offered(app, sid: str) -> bool:
    """Whether a server has these providers turned on (its "Better matches" switch): an Audiobookshelf's alone."""
    from . import mediaserver
    sv = (app.settings.get().get("servers") or {}).get(str(sid)) or {}
    return bool(sv.get("match_provider")) and getattr(mediaserver.kind(sv.get("kind") or ""), "metadata_search", False)


def key_for(app, sid: str) -> str:
    """The Authorization value a server's Audiobookshelf sends these providers."""
    return hmac.new(_secret(app), f"provider:{sid}".encode(), hashlib.sha256).hexdigest()[:40]


def server_for(app, authorization: str | None) -> str | None:
    """The server whose key a request carries (one with the providers on), or None."""
    sent = (authorization or "").strip()
    if not sent:
        return None
    for sid in (app.settings.get().get("servers") or {}):
        if offered(app, sid) and hmac.compare_digest(key_for(app, sid), sent):
            return str(sid)
    return None

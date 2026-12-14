"""Routes (a shared library from MyStandards: routes): everything that can be asked of a server is declared, and one
front door holds every request to it before any of the app's code runs. The table says each route (its method and
path), each input it takes (in its query, in its body) with a kind and a limit, and what a route that isn't a read
changes. What isn't declared is refused: a route that isn't there (404), a field that isn't named, a value of the wrong
kind or past its limit (400), a body too big (413). The refusal says which field and which rule, never the value.

    TABLE = load(json_text_or_dict)   the table, as the app ships it (see below)
    @handler(TABLE)                   an http.server handler class: each do_GET, do_POST … of it asks the door first.
                                      What's checked is self.asked (query, body, rest, entry); the body can still be
                                      read from self.rfile, as it was sent
    wsgi(app, TABLE)                  the same for a WSGI app: environ["routes.asked"]
    TABLE.ask(method, target, length, content_type, read)   the door itself, for a server of another shape

The table: {"<METHOD> <path>": {"query": {<field>: <kind>}, "body": {<field>: <kind>}, "changes": "<what>", …}}.
A path is exact, or ends in /* (everything under it: what's left is "rest", a path unless "rest" says another kind). A
field is optional unless its name ends in "!". "body" is its fields (JSON, an object), or "any" (bytes the handler
reads: an upload), or absent (no body is taken). "max" is the most bytes a body may be (1 MiB unless said). The kinds,
the same in every project:

    text N          words, at most N characters           int LO..HI      a whole number in that range
    number LO..HI   a number in that range                bool            true or false
    one of a|b|c    one of those words                    id              letters, digits, _ and -, at most 128
    path            a path with no .. in it               url             an http or https address
    list of KIND    up to 1000 of that kind               object          a JSON object or list (the handler's to check: body only)
    json            any JSON value, null too (the handler's to check: body only)

A HEAD is asked as its GET; an OPTIONS of a declared path goes through. handler(TABLE, refuse=False) only says what
it would refuse (ROUTES_LOG: a file, a line of JSON each; the log: logging's "routes") and lets the request on, for a
server whose table is still being written; ROUTES_REFUSE=1 refuses whatever the code says (tests). A class answers a
refusal its own way (its own headers) with a method routes_refused(self, status, message).

The door also holds how often each client asks each route (anti-automation): BURST at once, PER_SECOND more each
second after, and past that 429 with Retry-After, before the table is asked. The table's own "limit" says otherwise:
{"limit": {"burst": 600, "per_second": 60}, "routes": {...}}. A client is the address the connection came from.

routes.go is its twin; both are held to cases.json. A copy of the template, kept in step with it: never edit it here."""

from __future__ import annotations

import functools
import io
import json
import logging
import math
import os
import re
import threading
import time
import urllib.parse

VERSION = 2
MAX_BODY = 1 << 20   # (bytes: a body's most, unless its route says "max")
MAX_LIST = 1000
LET_GO = 8 << 20     # (bytes of a refused request's unread body read and dropped before it's answered: see _let_go)
READS = ("GET", "HEAD", "OPTIONS", "TRACE")
KEYS = ("query", "body", "changes", "serves", "rest", "max", "note")   # (what an entry may say)
BURST, PER_SECOND = 300, 30   # (how often one client may ask one route: this many at once, this many more each second after)
CLIENTS = 10000      # (client and route pairs kept count of at once: past it, the longest quiet are let go)

log = logging.getLogger("routes")
_lock = threading.Lock()


class TableError(ValueError):
    """The table itself is wrong (a kind that isn't one, a key that isn't an entry's): found as it's loaded."""


class Refused(Exception):
    """A request the table doesn't allow: ``status`` to answer with, and why in words (never the value sent)."""

    def __init__(self, status: int, why: str, wait: float = 0.0):
        """A refusal: the status to answer with, and why (``wait``: the seconds till it may be asked again, a 429's)."""
        super().__init__(why)
        self.status, self.why, self.wait = status, why, wait


class Limit:
    """How often one client may ask one route (a token bucket): ``burst`` at once, ``per_second`` more each second
    after. ``wait(client, route)``: 0 where the request may go on (one is taken), else the seconds till one may."""

    def __init__(self, burst: int = BURST, per_second: float = PER_SECOND, clock=time.monotonic):
        """The limit, counted by ``clock`` (seconds)."""
        self.burst, self.per_second, self.clock = burst, per_second, clock
        self.held: dict[tuple[str, str], tuple[float, float]] = {}   # (client, route) -> (what's left, when)
        self.lock = threading.Lock()

    def wait(self, client: str, route: str) -> float:
        """0 where ``client`` may ask ``route`` now (one taken), else the seconds till it may."""
        now, key = self.clock(), (client, route)
        with self.lock:
            left, at = self.held.get(key, (float(self.burst), now))
            left = min(float(self.burst), left + max(0.0, now - at) * self.per_second)
            if left < 1:
                self.held[key] = (left, now)
                return (1 - left) / self.per_second
            if key not in self.held and len(self.held) >= CLIENTS:   # (the longest quiet half let go: they're the fullest)
                for old in sorted(self.held, key=lambda k: self.held[k][1])[:CLIENTS // 2]:
                    del self.held[old]
            self.held[key] = (left - 1, now)
            return 0.0


def _limit(said) -> Limit:
    """The table's "limit" ({"burst": n, "per_second": n}; BURST and PER_SECOND where it says none), read."""
    if said is None:
        return Limit()
    ok = isinstance(said, dict) and not set(said) - {"burst", "per_second"}
    burst, per = (said.get("burst", BURST), said.get("per_second", PER_SECOND)) if ok else (0, 0)
    if not ok or isinstance(burst, bool) or not isinstance(burst, int) or burst < 1 or isinstance(per, bool) or not isinstance(per, (int, float)) or not per > 0:
        raise TableError('"limit" is {"burst": a whole number, 1 or more, "per_second": a number more than 0}')
    return Limit(burst, float(per))


_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
_INT = re.compile(r"-?\d{1,18}\Z")
_NUM = re.compile(r"-?\d{1,18}(\.\d{1,18})?\Z")
_KIND = re.compile(r"(text) (\d+)\Z|(int|number) (-?\d+)\.\.(-?\d+)\Z|(bool|id|path|url|object|json)\Z|(one of) (\S(?:.*\S)?)\Z|(list of) (.+)\Z")


def kind(said: object) -> tuple:
    """A kind as the table says it, read: ("text", n), ("int", lo, hi), ("number", lo, hi), ("bool",), ("id",),
    ("path",), ("url",), ("object",), ("json",), ("one of", (words)), ("list of", kind). A TableError where it's none of them."""
    m = _KIND.match(said.strip()) if isinstance(said, str) else None
    if not m:
        raise TableError(f"{said!r} isn't a kind (text N, int LO..HI, number LO..HI, bool, one of a|b|c, id, path, url, list of KIND, object, json)")
    if m.group(1):
        return ("text", int(m.group(2)))
    if m.group(3):
        lo, hi = int(m.group(4)), int(m.group(5))
        if lo > hi:
            raise TableError(f"{said!r}: its range is the wrong way round")
        return (m.group(3), lo, hi)
    if m.group(6):
        return (m.group(6),)
    if m.group(7):
        words = tuple(w.strip() for w in m.group(8).split("|"))
        if not all(words):
            raise TableError(f"{said!r}: an empty word")
        return ("one of", words)
    inner = kind(m.group(10))
    if inner[0] in ("list of", "object", "json"):
        raise TableError(f"{said!r}: a list of lists, or of objects, is an object")
    return ("list of", inner)


def _fits(k: tuple, v, typed: bool) -> tuple[bool, object, str]:
    """Whether a value is of a kind: (it is, the value as the handler gets it, the rule it broke). ``typed``: a JSON
    value (a number is a number); else a word from a query (everything is text, read as its kind)."""
    name = k[0]
    if name == "list of":
        if not isinstance(v, list):
            return False, None, "isn't a list"
        if len(v) > MAX_LIST:
            return False, None, f"has more than {MAX_LIST}"
        out = []
        for x in v:
            ok, got, why = _fits(k[1], x, typed)
            if not ok:
                return False, None, f"has one that {why}"
            out.append(got)
        return True, out, ""
    if name == "json":
        return (True, v, "") if typed else (False, None, "isn't JSON")
    if name == "object":
        return (True, v, "") if typed and isinstance(v, (dict, list)) else (False, None, "isn't an object")
    if name == "bool":
        if typed:
            return (True, v, "") if isinstance(v, bool) else (False, None, "isn't true or false")
        return (True, v in ("1", "true"), "") if v in ("1", "0", "true", "false") else (False, None, "isn't true or false")
    if name in ("int", "number"):
        if typed:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or (name == "int" and not isinstance(v, int)) or (isinstance(v, float) and math.isnan(v)) or v in (float("inf"), float("-inf")):
                return False, None, "isn't a whole number" if name == "int" else "isn't a number"
            n = v
        else:
            if not isinstance(v, str) or not (_INT if name == "int" else _NUM).match(v):
                return False, None, "isn't a whole number" if name == "int" else "isn't a number"
            n = int(v) if name == "int" or "." not in v else float(v)
        return (True, n, "") if k[1] <= n <= k[2] else (False, None, f"isn't from {k[1]} to {k[2]}")
    if not isinstance(v, str):
        return False, None, "isn't text"
    if "\x00" in v:
        return False, None, "has a character no text has"
    if name == "text":
        return (True, v, "") if len(v) <= k[1] else (False, None, f"is longer than {k[1]}")
    if name == "one of":
        return (True, v, "") if v in k[1] else (False, None, "isn't one of its words")
    if name == "id":
        return (True, v, "") if _ID.match(v) else (False, None, "isn't an id (letters, digits, _ and -, at most 128)")
    if name == "path":
        ok = len(v) <= 4096 and ".." not in v.replace("\\", "/").split("/")
        return (True, v, "") if ok else (False, None, "isn't a path without .. in it")
    if name == "url":
        ok = len(v) <= 2048 and re.match(r"https?://[^\s/?#]+", v, re.IGNORECASE) is not None and not re.search(r"[\s\x00-\x1f]", v)
        return (True, v, "") if ok else (False, None, "isn't an http or https address")
    raise TableError(f"no such kind: {name}")


class Asked:
    """What a request asked, checked: ``query`` and ``body`` (each {field: value}; ``body`` the bytes of an "any"
    body, or None where there's none), ``rest`` (what a /* path had after it), ``entry`` (its route, as declared), and
    ``raw``: the body as it was sent."""

    def __init__(self, entry: str = "", query: dict | None = None, body=None, rest: str = "", raw: bytes = b""):
        """What was asked, each part as the door read it."""
        self.entry, self.query, self.body, self.rest, self.raw = entry, query or {}, body, rest, raw


class Table:
    """The table, read and held to its own rules (a TableError where it breaks one)."""

    def __init__(self, routes: object, limit=None):
        """The table from {route: entry}, each entry read and checked; ``limit`` its "limit" (see _limit)."""
        if not isinstance(routes, dict):
            raise TableError("the table isn't {route: entry}")
        self.limit = _limit(limit)
        self.exact: dict[tuple[str, str], dict] = {}
        self.under: list[tuple[str, str, dict]] = []
        self.paths: set[str] = set()
        for key, said in routes.items():
            m = re.match(r"([A-Z]+) (/\S*)\Z", key) if isinstance(key, str) else None
            if not m or m.group(1) in ("HEAD", "OPTIONS", "TRACE"):
                raise TableError(f"{key!r}: a route is \"<METHOD> /path\" (a HEAD is its GET's; an OPTIONS is any declared path's)")
            if not isinstance(said, dict) or set(said) - set(KEYS):
                raise TableError(f"{key}: an entry says {', '.join(KEYS)}, and nothing else")
            method, path = m.group(1), m.group(2)
            entry = {"key": key, "method": method, "path": path, "query": self._fields(key, said.get("query"), False), "any": said.get("body") == "any",
                     "body": None if said.get("body") in (None, "any") else self._fields(key, said.get("body"), True),
                     "max": said.get("max", MAX_BODY), "rest": kind(said.get("rest", "path")), "changes": said.get("changes") or "", "serves": said.get("serves") or ""}
            if isinstance(entry["max"], bool) or not isinstance(entry["max"], int) or entry["max"] < 0:
                raise TableError(f"{key}: \"max\" is a number of bytes")
            if method in READS and (entry["body"] is not None or entry["any"]):
                raise TableError(f"{key}: a read takes no body")
            if path.endswith("/*"):
                self.under.append((method, path[:-1], entry))
            elif "*" in path:
                raise TableError(f"{key}: a * is only a path's last part (/files/*)")
            else:
                self.exact[(method, path)] = entry
            self.paths.add(path)
        self.under.sort(key=lambda u: -len(u[1]))   # (the longest first: /a/b/* before /a/*)

    @staticmethod
    def _fields(key: str, said, body: bool) -> dict:
        if said is None:
            return {}
        if not isinstance(said, dict):
            raise TableError(f"{key}: its {'body' if body else 'query'} is {{field: kind}}" + (', or "any"' if body else ""))
        out = {}
        for name, k in said.items():
            got = kind(k)
            if not body and got[0] in ("object", "json"):
                raise TableError(f"{key}: {name}: a query has no objects")
            out[name.rstrip("!")] = (got, name.endswith("!"))
        return out

    def entry(self, method: str, path: str) -> tuple[dict | None, str]:
        """The route a request is for, and what its path had after a /* ("" where it's exact); None where none is."""
        method = "GET" if method == "HEAD" else method
        got = self.exact.get((method, path))
        if got:
            return got, ""
        for m, head, entry in self.under:
            if m == method and path.startswith(head):
                return entry, path[len(head):]
        return None, ""

    def wait(self, client: str, method: str, target: str) -> float:
        """How often ``client`` asks: 0 where this request may go on (counted against its route, each address under a
        /* route apart — its own file —, and every address that's no route as one), else the seconds till it may."""
        try:
            path = _plain((target or "").partition("?")[0].split("#", 1)[0], False)
        except ValueError:
            path = ""
        entry, rest = self.entry((method or "").upper(), path)
        return self.limit.wait(client, entry["key"] + rest if entry else "")

    def knows(self, path: str) -> bool:
        """Whether a path is some route's, by any method (an OPTIONS of it goes through)."""
        return any(p == path or (p.endswith("/*") and path.startswith(p[:-1])) for p in self.paths)

    def listing(self) -> list[dict]:
        """The table for a person to read: [{"route", "query": {field: kind}, "body", "changes", "serves"}]."""
        def said(fields: dict) -> dict:
            return {n + ("!" if need else ""): _say(k) for n, (k, need) in fields.items()}
        every = list(self.exact.values()) + [e for _, _, e in self.under]
        return [{"route": e["key"], "query": said(e["query"]), "body": "any" if e["any"] else said(e["body"]) if e["body"] is not None else None,
                 "changes": e["changes"], "serves": e["serves"]} for e in sorted(every, key=lambda e: (e["path"], e["method"]))]

    def ask(self, method: str, target: str, length: int | None = 0, content_type: str = "", read=None) -> Asked:
        """The door: a request held to the table. ``target`` its path and query as sent; ``length`` its body's bytes
        as it says (None: it doesn't); ``read(n)`` reads them. The checked request, or Refused."""
        method = (method or "").upper()
        path, _, query = (target or "").partition("?")
        try:
            path = _plain(path.split("#", 1)[0], False)
        except ValueError:
            raise Refused(400, "the path can't be read") from None
        if method == "OPTIONS":
            if self.knows(path):
                return Asked()
            raise Refused(404, "no such route")
        entry, rest = self.entry(method, path)
        if entry is None:
            raise Refused(405 if self.knows(path) else 404, "the route isn't asked that way" if self.knows(path) else "no such route")
        if rest:
            ok, _, why = _fits(entry["rest"], rest, False)
            if not ok:
                raise Refused(400, f"the path {why}")
        asked = Asked(entry["key"], rest=rest)
        seen: dict[str, list[str]] = {}
        try:   # (read here, the same in both libraries: each name=value between &s, a + a space, %XX a byte of UTF-8)
            parts = [p for p in query.split("&") if p]
            if len(parts) > MAX_LIST:
                raise ValueError("too many")
            for part in parts:
                name, _, v = part.partition("=")
                seen.setdefault(_plain(name, True), []).append(_plain(v, True))
        except ValueError:
            raise Refused(400, "the query can't be read") from None
        asked.query = self._held(entry["query"], seen, False, "query")
        length = 0 if length is None and method in READS else length
        if length is None:
            raise Refused(411, "the body doesn't say how long it is")
        if length and entry["body"] is None and not entry["any"]:
            raise Refused(400, "the route takes no body")
        if length > entry["max"]:
            raise Refused(413, f"the body is more than {entry['max']} bytes")
        asked.raw = read(length) if length and read else b""
        if entry["any"]:
            asked.body = asked.raw
        elif entry["body"] is not None:
            if not asked.raw.strip():
                data = {}
            else:
                if content_type and "json" not in content_type.lower():
                    raise Refused(400, "the body isn't sent as JSON")
                try:
                    data = json.loads(asked.raw, parse_constant=_no_constant)
                except (ValueError, RecursionError):
                    raise Refused(400, "the body isn't JSON") from None
                if not isinstance(data, dict):
                    raise Refused(400, "the body isn't an object")
            asked.body = self._held(entry["body"], data, True, "body")
        return asked

    @staticmethod
    def _held(fields: dict, sent: dict, typed: bool, where: str) -> dict:
        out = {}
        for name in sent:
            if name not in fields:
                raise Refused(400, f"the {where} has a field that isn't declared")
        for name, (k, needed) in fields.items():
            if name not in sent:
                if needed:
                    raise Refused(400, f"{name} (in the {where}) is missing")
                continue
            v = sent[name]
            if not typed:   # (a query: each field's words, one unless it's a list)
                if k[0] != "list of" and len(v) > 1:
                    raise Refused(400, f"{name} (in the {where}) is said twice")
                v = v if k[0] == "list of" else v[0]
            ok, got, why = _fits(k, v, typed)
            if not ok:
                raise Refused(400, f"{name} (in the {where}) {why}")
            out[name] = got
        return out


_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")


def _plain(s: str, plus: bool) -> str:
    """A part of an address as it was meant: each %XX a byte, the whole UTF-8 (in a query a + is a space). A ValueError
    where it's neither."""
    if _ESCAPE.search(s):
        raise ValueError("a % that starts no byte")
    return urllib.parse.unquote_to_bytes(s.replace("+", " ") if plus else s).decode("utf-8")


def _no_constant(name):
    raise ValueError(name)   # (NaN and Infinity aren't JSON)


def _say(k: tuple) -> str:
    return {"text": lambda: f"text {k[1]}", "int": lambda: f"int {k[1]}..{k[2]}", "number": lambda: f"number {k[1]}..{k[2]}",
            "one of": lambda: "one of " + "|".join(k[1]), "list of": lambda: "list of " + _say(k[1])}.get(k[0], lambda: k[0])()


def load(said) -> Table:
    """The table from its JSON (text, bytes, or already read): its "routes" where it has them, else itself."""
    data = json.loads(said) if isinstance(said, (str, bytes)) else said
    whole = isinstance(data, dict) and isinstance(data.get("routes"), dict)
    if whole and set(data) - {"routes", "limit"}:
        raise TableError('a table says "routes" and "limit", and nothing else')
    return Table(data["routes"] if whole else data, data.get("limit") if whole else None)


def refusing(refuse: bool = True) -> bool:
    """Whether what's not declared is refused: as the code says, or ROUTES_REFUSE=1 (tests) whatever it says."""
    return bool(refuse) or os.environ.get("ROUTES_REFUSE") == "1"


def said(method: str, target: str, status: int, why: str, refused: bool) -> None:
    """A request the table doesn't allow, kept (ROUTES_LOG) and said (the log), refused or only reported."""
    path = (target or "").split("?", 1)[0][:300]
    log.warning("%s %s: %s (%d%s)", method, path, why, status, "" if refused else ", let on: only reporting")
    kept = os.environ.get("ROUTES_LOG")
    if kept:
        try:
            with _lock, open(kept, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"method": method, "path": path, "status": status, "why": why, "refused": refused}) + "\n")
        except OSError:
            pass


def _let_go(stream, left: int | None, sock=None) -> None:
    """A refused request's body, what of it wasn't read, read and dropped before the answer is sent: closing on bytes
    still unread resets the connection, and who sent them loses the answer with it (a browser sends its whole body
    before it reads). Never kept, never more than LET_GO, and not waited on long: past that the connection just closes."""
    if not left or left < 0 or left > LET_GO:
        return
    try:
        if sock is not None:
            sock.settimeout(5)
        while left > 0:
            got = stream.read(min(left, 65536))
            if not got:
                break
            left -= len(got)
    except (OSError, ValueError):
        pass


def handler(table: Table, refuse: bool = True):
    """An http.server handler class behind the door: every ``do_<METHOD>`` of it asks the table first. Refused, the
    request is answered there (the class's own ``routes_refused(status, message)`` where it has one, so the answer
    carries its headers; else the bare status) and its own code never runs."""
    def wrap(cls):
        for name in dir(cls):
            fn = getattr(cls, name)
            if not name.startswith("do_") or not callable(fn) or getattr(fn, "routes_door", False):
                continue

            def run(self, *args, _fn=fn, _method=name[3:], **kwargs):
                size, taken = self.headers.get("Content-Length"), []
                sent, length = self.rfile, None

                def read(n):
                    taken.append(sent.read(n))
                    return taken[-1]
                try:
                    length = int(size) if size is not None else (None if self.headers.get("Transfer-Encoding") else 0)
                    if length is not None and length < 0:
                        raise ValueError(size)
                    wait = table.wait(str((getattr(self, "client_address", None) or ("",))[0]), _method, self.path)
                    if wait:
                        raise Refused(429, "too many requests: ask again later", wait)
                    self.asked = table.ask(_method, self.path, length, self.headers.get("Content-Type") or "", read)
                    self.rfile = io.BytesIO(self.asked.raw)   # (the body, still there for the code that reads it itself)
                except (Refused, ValueError) as e:
                    status, why = (e.status, e.why) if isinstance(e, Refused) else (400, "the body's length can't be read")
                    said(_method, self.path, status, why, refusing(refuse))
                    if refusing(refuse):
                        self.close_connection = True   # (what it sent and wasn't read goes with the connection)
                        _let_go(sent, length - sum(map(len, taken)) if length else 0, getattr(self, "connection", None))
                        if hasattr(self, "routes_refused"):
                            return self.routes_refused(status, why)
                        body = json.dumps({"error": why}).encode()
                        self.send_response(status)
                        if isinstance(e, Refused) and e.wait:
                            self.send_header("Retry-After", str(math.ceil(e.wait)))
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(body)))
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.end_headers()
                        if _method != "HEAD":
                            self.wfile.write(body)
                        return None
                    self.asked = Asked()
                    if taken:   # (only reported: the body the door read is there for the code still, as it was sent)
                        self.rfile = io.BytesIO(b"".join(taken))
                try:
                    return _fn(self, *args, **kwargs)
                finally:
                    self.rfile = sent   # (the connection's own stream back, for finish() to close: left open, it warns when it's dropped)
            functools.update_wrapper(run, fn)
            run.routes_door = True   # type: ignore[attr-defined]
            setattr(cls, name, run)
        return cls
    return wrap


def wsgi(app, table: Table, refuse: bool = True):
    """A WSGI app behind the door: environ["routes.asked"] is what was asked, checked; its body can still be read."""
    @functools.wraps(app)
    def run(environ, start_response):
        method = environ.get("REQUEST_METHOD", "")
        target = urllib.parse.quote(environ.get("PATH_INFO", "")) + ("?" + environ["QUERY_STRING"] if environ.get("QUERY_STRING") else "")
        taken, sent, length = [], environ.get("wsgi.input"), 0

        def read(n):
            taken.append(sent.read(n))
            return taken[-1]
        try:
            length = int(environ.get("CONTENT_LENGTH") or "0")
            wait = table.wait(str(environ.get("REMOTE_ADDR") or ""), method, target)
            if wait:
                raise Refused(429, "too many requests: ask again later", wait)
            asked = table.ask(method, target, length, environ.get("CONTENT_TYPE", ""), read if sent else None)
            environ["wsgi.input"] = io.BytesIO(asked.raw)
        except (Refused, ValueError) as e:
            status, why = (e.status, e.why) if isinstance(e, Refused) else (400, "the body's length can't be read")
            said(method, target, status, why, refusing(refuse))
            if refusing(refuse):
                if sent:
                    _let_go(sent, length - sum(map(len, taken)))
                body = json.dumps({"error": why}).encode()
                again = [("Retry-After", str(math.ceil(e.wait)))] if isinstance(e, Refused) and e.wait else []
                start_response(f"{status} Refused", [*again, ("Content-Type", "application/json"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")])
                return [body]
            asked = Asked()
            if taken:   # (only reported: the body the door read is there for the app still)
                environ["wsgi.input"] = io.BytesIO(b"".join(taken))
        environ["routes.asked"] = asked
        return app(environ, start_response)
    return run

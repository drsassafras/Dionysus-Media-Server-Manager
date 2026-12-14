"""Routes (a shared library from MyStandards: routes): the project held to declaring everything that can be asked of
its servers, as part of the project's own tests, each check a test of its own (test_<check>), and the library's own
tests with them (the copy works here as it does everywhere). ../routes.json says what's this project's:

    {"code": ["app/**/*.py", "cmd/**/*.go"],            the app's code (globs): where a server could be
     "runtime": {"app": ["routes.py"]},                 the app's own copy of the library: what it runs
     "table": "app/routes.json",                        the table the app ships and loads (routes.load, routes.Load);
                                                        a list of them where the project has more than one server
     "routes_in": ["app/pages.py"],                     a file that names routes and hands them to the code that answers
                                                        (a dispatch table): its paths are held to the table too
     "not_routes": {"/tmp": "a folder, not a route"},   a "/…" the serving code names that isn't a route, with why
     "reporting": "the table is still being written",   only where the door reports and doesn't refuse yet: why
     "untried": {"app/admin.json": "why"}}              a table the page checks' plan gives no server (tests/pagechecks.json
                                                        "table"), so its door is never really tried: why

With no "table" the project is at the Found level: nothing is declared, its routes are the ones found by reading its
code (the page checks ask each), and these checks have nothing to hold. Naming a table is the tighter level, Declared.

The table is the app's own file, because the app reads it as it runs: {"routes": {"GET /api/library": {"query":
{"id!": "id", "page": "int 1..10000"}}, "POST /api/settings": {"body": {"general": "object"}, "changes": "the
settings"}}} (routes.py says the whole of it). A check is left out only where the project's callboard.toml says why
([templates.routes.checks] <check> = "<reason>"; all of them, a project that serves nothing: [templates.routes]
opt_out = "<reason>"). What the door really refuses is checked where the pages are drawn, by the page checks. A copy
of the template, kept in step with it: never edit it here."""

import glob
import importlib.util
import io
import json
import os
import re
import socket
import tempfile
import threading
import time
import tomllib
import typing
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(os.path.dirname(HERE), "routes.json")
ROOT = os.path.dirname(os.path.dirname(HERE))
NAME = "routes"
REASON = 12   # (letters: fewer isn't a reason)

def _engine(name: str) -> str:
    """The library file these tests load: the app's own copy, where ../routes.json's "runtime" names one that's this
    copy byte for byte (the code the app runs: what the tests reach of it is counted where it runs, by a coverage tool
    that goes by file), else this copy."""
    mine = os.path.join(HERE, name)
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            said = json.load(fh).get("runtime")
        with open(mine, "rb") as fh:
            want = fh.read()
        for folder, files in (said.items() if isinstance(said, dict) else ()):
            theirs = os.path.join(ROOT, str(folder), name)
            if isinstance(files, list) and name in files and os.path.isfile(theirs) and os.path.realpath(theirs) != os.path.realpath(mine):
                with open(theirs, "rb") as fh:
                    if fh.read() == want:
                        return theirs
    except (OSError, ValueError, AttributeError):
        pass
    return mine


_spec = importlib.util.spec_from_file_location("callboard_routes_engine", _engine("routes.py"))   # (the app's own copy, where it's this one)
assert _spec is not None and _spec.loader is not None, "routes.py, beside this test, can't be loaded"
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)

with open(os.path.join(HERE, "template.toml"), "rb") as _fh:
    CHECKS = tomllib.load(_fh)["checks"]   # (each check and what it checks: the template's own list)

# What answers a request, by the kind of file (a Python handler, a Go one); what puts it through the door; and a door
# told only to report
_ANSWERS = {".py": re.compile(r"\.send_response\(|\bstart_response\("), ".go": re.compile(r"\bhttp\.ResponseWriter\b")}
_DOOR = {".py": re.compile(r"\broutes\.(handler|wsgi)\(|\.ask\("), ".go": re.compile(r"\.Middleware\(|\.Ask\(")}
# (a door refuses unless it's told not to: anything but a plain True there, a name or a setting, may not refuse)
_REPORTS = {".py": re.compile(r"\broutes\.(handler|wsgi)\([^)\n]*\brefuse\s*=\s*(?!True\s*[,)])"), ".go": re.compile(r"\bReport:\s*(?!false\b)")}
_TESTS = re.compile(r"(^test_.*\.py|_test\.(go|py)|\.test\.[cm]?[jt]s)$")   # (a test asks what it likes: no server of the app's)
# A path as code names one: a quoted "/…" of the letters an address has (a word after it, as "/ " or "//", is no path)
_MARK = re.compile(r"/\*.+\*/")   # (a comment a template leaves to be filled, "/*NAME*/": no path)
_NAMED = re.compile(r"""(["'`])(/(?:[A-Za-z0-9_.~{}*-]+/?)*)\1""")


def _opt_outs() -> tuple[str | None, dict]:
    """What the project's callboard.toml leaves out, and why: (the whole template's reason, {check: reason})."""
    try:
        with open(os.path.join(ROOT, "callboard.toml"), "rb") as fh:
            got = (tomllib.load(fh).get("templates") or {}).get(NAME) or {}
    except (OSError, tomllib.TOMLDecodeError, AttributeError):
        return None, {}
    reason = got.get("opt_out") if isinstance(got, dict) else None
    said = got.get("checks") if isinstance(got, dict) else None
    return reason, _needing(said if isinstance(said, dict) else {})


def _needing(said: dict) -> dict:
    """``said`` with the checks left out too that have nothing to check: each names what it needs (template.toml's
    [needs]: checks of this template, or "<template>.<check>" of another), and with every one of those left out in the
    project's callboard.toml it's left out as well, saying so as its reason."""
    try:
        with open(os.path.join(HERE, "template.toml"), "rb") as fh:
            needs = tomllib.load(fh).get("needs") or {}
        with open(os.path.join(ROOT, "callboard.toml"), "rb") as fh:
            all_said = tomllib.load(fh).get("templates") or {}
    except (OSError, tomllib.TOMLDecodeError):
        return said
    if not isinstance(needs, dict) or not isinstance(all_said, dict):
        return said

    def gone(ref: str) -> bool:
        template, _, check = ref.rpartition(".")
        if not template or template == NAME:
            return check in said
        if not os.path.isdir(os.path.join(ROOT, "tests", f"callboard_{template}")):
            return True   # (a shared test the project has no copy of: nothing of its is checked here)
        of = all_said.get(template)
        return isinstance(of, dict) and (isinstance(of.get("opt_out"), str) or (isinstance(of.get("checks"), dict) and check in of["checks"]))

    out = dict(said)
    for check, refs in needs.items():
        if check not in out and isinstance(refs, list) and refs and all(isinstance(r, str) and gone(r) for r in refs):
            out[check] = "needs " + " or ".join(r.rpartition(".")[2] for r in refs) + ", left out here"
    return out


def _settings() -> dict:
    """../routes.json as read: {} where it can't be."""
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            plan = json.load(fh)
    except (OSError, ValueError):
        return {}
    return plan if isinstance(plan, dict) else {}


def level(plan: dict) -> str:
    """How far the project holds what it can be asked: "found" (no table: its routes are the ones found by reading
    its code, as the page checks do), "reporting" (a table, at a door that only reports what it would refuse:
    "reporting" says why) or "declared" (a table, and a door that refuses the rest)."""
    if not _said_tables(plan):
        return "found"
    why = plan.get("reporting")
    return "reporting" if isinstance(why, str) and why.strip() else "declared"


def _plan(test: unittest.TestCase) -> dict:
    """../routes.json as read (the test failed where it can't be, or names no code)."""
    where = os.path.relpath(SETTINGS, ROOT)
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            plan = json.load(fh)
    except (OSError, ValueError) as e:
        test.fail(f"{where}: {e}: name the app's code there, or opt out in callboard.toml ([templates.{NAME}] opt_out = \"<why>\")")
    if not isinstance(plan, dict) or not isinstance(plan.get("code"), list) or not plan["code"]:
        test.fail(f"{where} names none of the app's code (\"code\": globs from the project's folder): name it, or opt out in "
                  f"callboard.toml ([templates.{NAME}] opt_out = \"<why>\": a project that serves nothing)")
    return plan


def _copies(root: str, plan: dict) -> set[str]:
    """The app's own copy's files, as paths: the library itself, which isn't held to itself."""
    said = plan.get("runtime")
    return {os.path.abspath(os.path.join(root, folder, name)) for folder, files in (said.items() if isinstance(said, dict) else ()) for name in files}


def _other_copies(root: str) -> set[str]:
    """The app's copies of the other shared libraries (each tests/<library>.json's "runtime", beside this one's), as
    paths from the project's folder: each is held to the shared one, file for file, by that library's own tests, and
    is that library's to check, not this one's."""
    out = set()
    for path in sorted(glob.glob(os.path.join(root, "tests", "*.json"))):
        if os.path.basename(path) == os.path.basename(SETTINGS):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                said = json.load(fh)
        except (OSError, ValueError):
            continue
        said = said.get("runtime") if isinstance(said, dict) else None
        for folder, files in (said.items() if isinstance(said, dict) else ()):
            out.update(os.path.normpath(os.path.join(folder, str(name))).replace(os.sep, "/") for name in (files if isinstance(files, list) else ()))
    return out


def _code(root: str, plan: dict) -> dict[str, str]:
    """The app's code as read, {path from the project's folder: text}: what "code" names, the library's copies, the
    other shared libraries' and the tests among it aside."""
    own, out = _copies(root, plan) | {os.path.abspath(os.path.join(root, p)) for p in _other_copies(root)}, {}
    for pattern in plan.get("code") or []:
        for path in sorted(glob.glob(os.path.join(root, pattern), recursive=True)):
            if _TESTS.search(os.path.basename(path)):
                continue
            if os.path.isfile(path) and os.path.abspath(path) not in own and not os.path.abspath(path).startswith(os.path.join(os.path.abspath(HERE), "")):
                with open(path, encoding="utf-8", errors="replace") as fh:
                    out[os.path.relpath(path, root).replace(os.sep, "/")] = fh.read()
    return out


def _servers(root: str, plan: dict) -> dict[str, str]:
    """The files of the app's code that answer requests, {path: text}."""
    return {path: text for path, text in _code(root, plan).items() if (_ANSWERS.get(os.path.splitext(path)[1]) or re.compile("$^")).search(text)}


class _Tables:
    """A project's tables as one: a path is known where any of them knows it; each entry says which table it's of."""

    def __init__(self, got: list):
        self.got = got   # ([(the file, the table)])
        self.paths = {p for _, t in got for p in t.paths}

    def knows(self, name: str) -> bool:
        return any(t.knows(name) for _, t in self.got)

    def listing(self) -> list[dict]:
        return [e | {"table": where} for where, t in self.got for e in t.listing()]


def _said_tables(plan: dict) -> list[str]:
    said = plan.get("table")
    return [said] if isinstance(said, str) and said.strip() else [t for t in said if isinstance(t, str) and t.strip()] if isinstance(said, list) else []


def table(root: str, plan: dict):
    """The project's tables, loaded: (the tables as one, "") or (None, why they can't be)."""
    where = os.path.relpath(SETTINGS, ROOT)
    files = _said_tables(plan)
    if not files:
        return None, f"{where}: \"table\" doesn't say where the app's table is (the file the app ships and loads: \"app/routes.json\"; a list where there's more than one server)"
    got = []
    for said in files:
        try:
            with open(os.path.join(root, said), encoding="utf-8") as fh:
                got.append((said, lib.load(fh.read())))
        except OSError as e:
            return None, f"{said}: {e.strerror or e}: the table the app loads"
        except (ValueError, lib.TableError) as e:
            return None, f"{said}: {e}"
    return _Tables(got), ""


def named(text: str) -> list[tuple[int, str]]:
    """Each path a file names, with its line: every quoted "/…" in it."""
    return [(text.count("\n", 0, m.start()) + 1, m.group(2)) for m in _NAMED.finditer(text) if not _MARK.match(m.group(2))]


def routes_declared(root: str, plan: dict) -> list[str]:
    """What keeps the table from being the whole of what can be asked: the app's copy not the library's, file for
    file; a table that can't be read; a path the serving code names that's no route of it; a route no code names."""
    where = os.path.relpath(SETTINGS, ROOT)
    said = plan.get("runtime")
    out = []
    if not isinstance(said, dict) or not said:
        out.append(f"{where}: \"runtime\" doesn't say where the app's own copy of the library is ({{\"<folder>\": [\"routes.py\"]}})")
    for folder, files in (said.items() if isinstance(said, dict) else ()):
        for name in files:
            mine, theirs = os.path.join(HERE, name), os.path.join(root, folder, name)
            if not os.path.isfile(mine):
                out.append(f"{folder}/{name}: not a file of the library")
            elif not os.path.isfile(theirs):
                out.append(f"{folder}/{name}: not there (copy it from {os.path.relpath(HERE, root)}/{name})")
            else:
                with open(mine, "rb") as a, open(theirs, "rb") as b:
                    if a.read() != b.read():
                        out.append(f"{folder}/{name}: not the library's copy (copy it again from {os.path.relpath(HERE, root)}/{name}: never edit it there)")
    got, why = table(root, plan)
    if got is None:
        return [*out, why]
    servers = _servers(root, plan)
    code, handed = _code(root, plan), _list(plan, "routes_in")
    naming = dict(servers)
    for pattern in handed:   # (a file that hands the answering code its routes: what it names is held to the table as well)
        hit = {os.path.relpath(p, root).replace(os.sep, "/") for p in glob.glob(os.path.join(root, pattern), recursive=True)}
        if not hit & set(code):
            out.append(f"{where}: \"routes_in\" {pattern}: no file of the app's code (\"code\")")
        naming.update({p: code[p] for p in hit & set(code)})
    tables = ", ".join(_said_tables(plan))
    if not servers:
        out.append(f"{where}: \"code\" names no file that answers a request (globs from the project's folder)")
    aside = _dict(plan, "not_routes")
    for name, reason in aside.items():
        if not isinstance(reason, str) or len(reason.strip()) < REASON:
            out.append(f"{where}: \"not_routes\" {name}: no word of why it isn't a route")
    seen = set()
    for path, text in sorted(naming.items()):
        for line, name in named(text):
            seen.add(name)
            # (a route, or the start of some: what code tests a path against — "/api/" before it looks further)
            if name in aside or got.knows(name) or (name.endswith("/") and any(p.startswith(name) for p in got.paths)) or name == "/":
                continue
            out.append(f"{path}:{line}: names {name}, which is no route of the table ({tables}): declare it, or say why it isn't one ({where} \"not_routes\")")
    for name in sorted(got.paths):
        head = name[:-1] if name.endswith("/*") else name
        if servers and not any(s == head or s == head.rstrip("/") or (name.endswith("/*") and s.startswith(head)) for s in seen):
            out.append(f"{tables}: {name} is a route no code that answers requests names: take it out, or it's answered somewhere \"code\" doesn't reach")
    out.extend(_untried(root, plan))
    for name in aside:
        if servers and name not in seen:
            out.append(f"{where}: \"not_routes\" {name}: no code that answers requests names it now: take it out")
    return out


def _list(plan: dict, key: str) -> list:
    """What the settings say under ``key`` where it's a list, else an empty one."""
    got = plan.get(key)
    return got if isinstance(got, list) else []


def _dict(plan: dict, key: str) -> dict:
    """What the settings say under ``key`` where it's a dict, else an empty one."""
    got = plan.get(key)
    return got if isinstance(got, dict) else {}


def _untried(root: str, plan: dict) -> list[str]:
    """Each table no server of the page checks' plan names (tests/pagechecks.json: a server's "table"), where the
    project has that plan: its door is never really asked what it refuses, unless "untried" says why."""
    where = os.path.relpath(SETTINGS, ROOT)
    try:
        with open(os.path.join(root, "tests", "pagechecks.json"), encoding="utf-8") as fh:
            servers = json.load(fh).get("servers")
    except (OSError, ValueError, AttributeError):
        return []
    tried = {os.path.normpath(str(s["table"])) for s in (servers.values() if isinstance(servers, dict) else ()) if isinstance(s, dict) and s.get("table")}
    why = _dict(plan, "untried")
    out = []
    for file in _said_tables(plan):
        if os.path.normpath(file) in tried:
            if file in why:
                out.append(f"{where}: \"untried\" {file}: the page checks try its door now: take it out")
        elif not isinstance(why.get(file), str) or len(why[file].strip()) < REASON:
            out.append(f"tests/pagechecks.json: no server's \"table\" is {file}, so the page checks never try its door: name it there, or say why not ({where} \"untried\")")
    return out


def inputs_through_door(root: str, plan: dict) -> list[str]:
    """Each file that answers requests and never puts them through the door; and a door that only reports with no
    word of why, or a word of why with no door that does."""
    where = os.path.relpath(SETTINGS, ROOT)
    out, reports = [], []
    for path, text in sorted(_servers(root, plan).items()):
        ext = os.path.splitext(path)[1]
        if not _DOOR[ext].search(text) or "routes" not in text:
            out.append(f"{path}: answers requests, and never puts them through the door (Python: @routes.handler(TABLE) on the handler class, or routes.wsgi(app, TABLE); Go: table.Middleware)")
        elif _REPORTS[ext].search(text):
            reports.append(path)
    why = plan.get("reporting")
    told = isinstance(why, str) and len(why.strip()) >= REASON
    for path in reports:
        if not told:
            out.append(f"{path}: its door only reports what it would refuse, and lets it on: have it refuse, or say why not yet ({where} \"reporting\")")
    if why is not None and not reports:
        out.append(f"{where}: \"reporting\" says why a door only reports, and none does now: take it out")
    return out


def changes_said(root: str, plan: dict) -> list[str]:
    """Each route that isn't a read with no word of what it changes, and each read that says it changes something."""
    got, why = table(root, plan)
    if got is None:
        return [why]
    out = []
    for e in got.listing():
        method = e["route"].split(" ", 1)[0]
        if method in lib.READS and e["changes"]:
            out.append(f"{e['table']}: {e['route']}: a read changes nothing: take its \"changes\" out, or make it a POST")
        if method not in lib.READS and len(e["changes"].strip()) < REASON:
            out.append(f"{e['table']}: {e['route']}: no word of what it changes (\"changes\")")
    return out


FOUND_BY = {"routes_declared": routes_declared, "inputs_through_door": inputs_through_door, "changes_said": changes_said}


def _check(name: str):
    def test(self):
        reason, said = _opt_outs()
        if isinstance(reason, str) and reason.strip():
            self.skipTest(f"opted out in callboard.toml: {reason.strip()}")
        if name in said:
            if not (isinstance(said[name], str) and said[name].strip()):
                self.fail(f"callboard.toml [templates.{NAME}.checks] {name}: left out with no reason: say why")
            self.skipTest(f"opted out in callboard.toml: {said[name].strip()}")
        if level(_settings()) == "found":
            self.skipTest(f"at the Found level: no table of routes is declared ({os.path.relpath(SETTINGS, ROOT)} \"table\"), so the routes are "
                          "the ones found by reading the code; declaring them is the tighter level")
        found = FOUND_BY[name](ROOT, _plan(self))
        self.assertEqual(found, [], "\n".join(found))
    test.__name__ = f"test_{name}"
    test.__doc__ = CHECKS[name]
    return test


class RoutesChecks(unittest.TestCase):
    """The project held to the one library, a test each."""

    def test_the_checks_are_the_templates(self):
        """Every check the template lists is one made here, and the other way round."""
        self.assertEqual(sorted(CHECKS), sorted(FOUND_BY))


for _name in CHECKS:
    setattr(RoutesChecks, f"test_{_name}", _check(_name))


# ---------------------------------------------------------------- the library's own tests
with open(os.path.join(HERE, "cases.json"), encoding="utf-8") as _fh:
    CASES = json.load(_fh)   # (what both libraries are held to: the Go library's tests read it too)


class _Env:
    """ROUTES_REFUSE and ROUTES_LOG as a test wants them, and put back after."""

    def __init__(self, refuse: bool = False, log: str = ""):
        self.want = {"ROUTES_REFUSE": "1" if refuse else "", "ROUTES_LOG": log}

    def __enter__(self):
        self.was = {k: os.environ.get(k) for k in self.want}
        os.environ.update(self.want)

    def __exit__(self, *exc):
        for k, v in self.was.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class LibraryTests(unittest.TestCase):
    """The library itself: the copy here works as the template's does."""

    def test_each_case_is_answered_as_it_says(self):
        """Every case of cases.json (what routes.go is held to as well): let through with what was asked, checked, or
        refused with its status and why, word for word; and a table that breaks its own rules isn't loaded."""
        got = lib.load(CASES["table"])
        self.assertGreater(len(CASES["cases"]), 50)
        for case in CASES["cases"]:
            raw = case["sent"].encode()
            with self.subTest(case["name"]):
                try:
                    a = got.ask(case["method"], case["target"], case["length"], case["type"], lambda n, raw=raw: raw[:n])
                    said = {"status": 200, "entry": a.entry, "query": a.query, "body": a.body.decode() if isinstance(a.body, bytes) else a.body, "rest": a.rest}
                except lib.Refused as e:
                    said = {"status": e.status, "why": e.why}
                self.assertEqual(said, {k: case[k] for k in said} | {"status": case["status"]})
                self.assertEqual("why" in said, "why" in case)
        for bad in CASES["bad_tables"]:
            with self.subTest(bad["name"]), self.assertRaises(lib.TableError):
                lib.load(bad["table"])

    def test_a_refusal_never_says_the_value(self):
        """Why a request is refused names the field and the rule, never what was sent: the answer can't be made to
        carry a sender's own text back."""
        got = lib.load(CASES["table"])
        mark = "zqxjkvzqxjkv"
        for target, body in ((f"/api/library?id=x&page={mark}", ""), (f"/api/library?id=x&{mark}=1", ""), (f"/api/library?id={mark}%2F", ""), (f"/{mark}", ""),
                             ("/api/settings", json.dumps({"mode": mark})), ("/api/settings", json.dumps({"mode": "a", mark: 1})), ("/api/settings", mark)):
            raw = body.encode()
            with self.subTest(target + body), self.assertRaises(lib.Refused) as no:
                got.ask("POST" if body else "GET", target, len(raw), "application/json", lambda n, raw=raw: raw[:n])
            self.assertNotIn(mark, no.exception.why)

    def test_a_handler_class_is_behind_the_door(self):
        """@handler(TABLE) on an http.server handler, asked for real: what's declared reaches its code, checked
        (self.asked), its body still there to read; what isn't is answered at the door and its code never runs — the
        class's own way where it has one; and a door told only to report lets it on, saying so (ROUTES_LOG)."""
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        ran = []

        class Base(BaseHTTPRequestHandler):
            asked: typing.Any   # (what the door checked: set by it before any of this runs)

            def log_message(self, *args, **kwargs):
                pass

            def do_GET(self):
                ran.append(("GET", self.asked.query, self.asked.rest))
                self.send_response(204)
                self.end_headers()

            do_HEAD = do_GET

            def do_POST(self):
                ran.append(("POST", self.asked.body, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(204)
                self.end_headers()

        class Own(Base):
            def routes_refused(self, status, message):
                self.send_response(status)
                self.send_header("X-Own", message)
                self.send_header("Content-Length", "0")
                self.end_headers()

        got = lib.load(CASES["table"])

        def ask(cls, method, target, body=None):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), cls)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{target}", data=body, method=method, headers={"Content-Type": "application/json"} if body else {})
                try:
                    with urllib.request.urlopen(req, timeout=10) as r:
                        return r.status, dict(r.headers), r.read()
                except urllib.error.HTTPError as e:
                    with e:   # (its response closed: an error left open warns when it's dropped)
                        return e.code, dict(e.headers), e.read()
            finally:
                srv.shutdown()
                srv.server_close()

        with tempfile.TemporaryDirectory() as tmp, _Env(False, os.path.join(tmp, "routes.log")), self.assertLogs("routes", "WARNING"):
            door = lib.handler(got)(type("Door", (Base,), {}))
            self.assertEqual(ask(door, "GET", "/api/library?id=x&page=2")[0], 204)
            self.assertEqual(ask(door, "POST", "/api/settings", b'{"mode": "a", "count": 3}')[0], 204)
            self.assertEqual(ran, [("GET", {"id": "x", "page": 2}, ""), ("POST", {"mode": "a", "count": 3}, {"mode": "a", "count": 3})])
            del ran[:]
            status, headers, body = ask(door, "POST", "/api/settings", b'{"mode": "a", "admin": true}')
            self.assertEqual((status, json.loads(body), headers["Content-Type"]), (400, {"error": "the body has a field that isn't declared"}, "application/json"))
            self.assertEqual(ask(door, "GET", "/nope")[0], 404)
            self.assertEqual(ask(door, "HEAD", "/nope")[::2], (404, b""))
            self.assertEqual(ask(door, "GET", "/api/library?id=x&page=0")[0], 400)
            status, headers, _ = ask(lib.handler(got)(type("OwnDoor", (Own,), {})), "GET", "/nope")
            self.assertEqual((status, headers["X-Own"]), (404, "no such route"))
            self.assertEqual(ran, [])   # (none of them reached the class's own code)
            self.assertIs(lib.handler(got)(door), door)   # (behind the door once, however often it's put there)
            report = lib.handler(got, refuse=False)(type("Report", (Base,), {}))
            self.assertEqual(ask(report, "GET", "/nope?x=1")[0], 204)
            self.assertEqual(ran, [("GET", {}, "")])
            with open(os.path.join(tmp, "routes.log"), encoding="utf-8") as fh:
                kept = [json.loads(line) for line in fh]
            self.assertEqual(kept[-1], {"method": "GET", "path": "/nope", "status": 404, "why": "no such route", "refused": False})
            self.assertEqual([k["refused"] for k in kept[:-1]], [True] * 5)
            read = []

            class Reads(BaseHTTPRequestHandler):   # (code that reads its body itself: what a server had before the door)
                def do_POST(self):
                    read.append(self.rfile.read(int(self.headers["Content-Length"])))
                    self.send_response(204)
                    self.end_headers()

                def log_message(self, *args, **kwargs):
                    pass
            reads = lib.handler(got, refuse=False)(Reads)
            self.assertEqual(ask(reads, "POST", "/api/settings", b'{"mode": "a", "admin": true}')[0], 204)
            self.assertEqual(ask(reads, "POST", "/nope", b'{"a": 1}')[0], 204)
            self.assertEqual(read, [b'{"mode": "a", "admin": true}', b'{"a": 1}'])   # (only reported: the body is there still, read by the door or not)
            # a body past its limit, sent whole before the answer is read (as a browser sends it): the answer still
            # reaches who sent it, the door having read and dropped what it wouldn't take before it closed
            gone = []

            class Small(Base):
                def setup(self):   # (what's read of the request, counted)
                    super().setup()
                    sent = self.rfile

                    class Counted:
                        readline, close, closed = sent.readline, sent.close, False

                        def read(self, n):
                            got = sent.read(n)
                            gone.append(len(got))
                            return got
                    typing.cast(typing.Any, self).rfile = Counted()
            small = lib.handler(lib.load({"POST /up": {"body": "any", "max": 10}}))(Small)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), small)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                with socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=10) as s:
                    s.sendall(b"POST /up HTTP/1.1\r\nHost: x\r\nContent-Length: 300000\r\n\r\n")
                    time.sleep(0.3)   # (the door has refused by now: without the body let go, it would have closed)
                    s.sendall(b"x" * 300000)
                    time.sleep(0.2)
                    self.assertEqual(s.recv(12), b"HTTP/1.0 413")
                self.assertEqual(sum(gone), 300000)   # (every byte it sent, read and dropped; none of them kept)
            finally:
                srv.shutdown()
                srv.server_close()
            with _Env(True, os.path.join(tmp, "routes.log")):
                self.assertEqual(ask(report, "GET", "/nope")[0], 404)   # (told to refuse whatever the code says: the tests)

    def test_a_client_that_asks_too_often_is_slowed(self):
        """The door holds how often each client asks each route: so many at once (burst), so many more each second
        after (per_second), and then 429 with Retry-After, before the table is asked; another route and another client
        are counted apart, and time lets it on again. The table's "limit" says how many, BURST and PER_SECOND where it
        says none, and one that isn't a limit is a TableError."""
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        now = [100.0]
        t = lib.load({"limit": {"burst": 3, "per_second": 2}, "routes": {"GET /a": {}, "GET /b": {}, "GET /f/*": {}}})
        t.limit.clock = lambda: now[0]
        self.assertEqual([t.wait("192.0.2.1", "GET", "/a?x=1") for _ in range(3)], [0, 0, 0])
        self.assertAlmostEqual(t.wait("192.0.2.1", "GET", "/a"), 0.5)
        self.assertEqual((t.wait("192.0.2.1", "GET", "/b"), t.wait("192.0.2.2", "GET", "/a")), (0, 0))
        now[0] += 0.5
        self.assertEqual(t.wait("192.0.2.1", "GET", "/a"), 0)
        self.assertGreater(t.wait("192.0.2.1", "GET", "/a"), 0)
        self.assertGreater([t.wait("192.0.2.3", "GET", f"/nope{i}") for i in range(4)][-1], 0)   # (every address that's no route: one count)
        self.assertEqual([t.wait("192.0.2.3", "GET", f"/f/{i}.js") for i in range(4)], [0, 0, 0, 0])   # (each file under a /* route: its own)
        plain = lib.load({"GET /a": {}})
        self.assertEqual((plain.limit.burst, plain.limit.per_second), (lib.BURST, lib.PER_SECOND))
        for bad in ({"burst": 0}, {"per_second": 0}, {"burst": 1.5}, {"burst": True}, {"rate": 3}, [], "fast"):
            with self.assertRaises(lib.TableError):
                lib.load({"limit": bad, "routes": {}})
        with self.assertRaises(lib.TableError):
            lib.load({"routes": {}, "other": 1})

        class Base(BaseHTTPRequestHandler):
            def log_message(self, *args, **kwargs):
                pass

            def do_GET(self):
                self.send_response(204)
                self.end_headers()

        door = lib.handler(lib.load({"limit": {"burst": 2, "per_second": 0.01}, "routes": {"GET /a": {}}}))(type("Door", (Base,), {}))
        srv = ThreadingHTTPServer(("127.0.0.1", 0), door)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        got = []
        try:
            with _Env(True, ""), self.assertLogs("routes", "WARNING"):
                for _ in range(3):
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/a", timeout=10) as r:
                            got.append((r.status, r.headers.get("Retry-After")))
                    except urllib.error.HTTPError as e:
                        with e:
                            got.append((e.code, e.headers.get("Retry-After")))
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(got[:2], [(204, None), (204, None)])
        self.assertEqual(got[2][0], 429)
        self.assertGreater(int(got[2][1]), 0)
        wsgi = lib.wsgi(lambda environ, start_response: start_response("204 No Content", []) or [], lib.load({"limit": {"burst": 1, "per_second": 0.01}, "routes": {"GET /a": {}}}))
        said = []
        env = {"REQUEST_METHOD": "GET", "PATH_INFO": "/a", "QUERY_STRING": "", "REMOTE_ADDR": "192.0.2.9"}
        wsgi(dict(env), lambda status, headers: said.append((status, dict(headers).get("Retry-After"))))
        with _Env(True, ""), self.assertLogs("routes", "WARNING"):
            wsgi(dict(env), lambda status, headers: said.append((status, dict(headers).get("Retry-After"))))
        self.assertEqual([s for s, _ in said], ["204 No Content", "429 Refused"])

    def test_a_wsgi_app_is_behind_the_door(self):
        """wsgi(app, TABLE): what was asked is environ["routes.asked"], its body still there to read; what isn't
        declared is answered at the door."""
        got = lib.load(CASES["table"])
        seen = []

        def app(environ, start_response):
            seen.append((environ["routes.asked"].body, environ["wsgi.input"].read()))
            start_response("204 No Content", [])
            return []

        said = []
        door = lib.wsgi(app, got)
        body = b'{"mode": "b"}'
        env = {"REQUEST_METHOD": "POST", "PATH_INFO": "/api/settings", "QUERY_STRING": "", "CONTENT_LENGTH": str(len(body)), "CONTENT_TYPE": "application/json", "wsgi.input": io.BytesIO(body)}
        self.assertEqual(door(dict(env), lambda status, headers: said.append(status)), [])
        self.assertEqual((seen, said), ([({"mode": "b"}, body)], ["204 No Content"]))
        with self.assertLogs("routes", "WARNING"):
            out = door(dict(env, PATH_INFO="/nope", **{"wsgi.input": io.BytesIO(body)}), lambda status, headers: said.append(status))
        self.assertEqual((json.loads(out[0]), said[-1], len(seen)), ({"error": "no such route"}, "404 Refused", 1))

    def test_a_body_thats_not_json_is_refused_and_a_door_that_only_reports_lets_it_on(self):
        """A body with NaN in it isn't JSON (refused at the door); behind a door that only reports, the request goes
        on to the app with nothing checked, its body still there to read as it was sent."""
        got = lib.load(CASES["table"])
        seen, said = [], []

        def app(environ, start_response):
            seen.append((environ["routes.asked"].body, environ["wsgi.input"].read()))
            start_response("204 No Content", [])
            return []
        body = b'{"mode": "a", "share": NaN}'
        env = {"REQUEST_METHOD": "POST", "PATH_INFO": "/api/settings", "QUERY_STRING": "", "CONTENT_LENGTH": str(len(body)), "CONTENT_TYPE": "application/json"}
        with _Env(), self.assertLogs("routes", "WARNING") as told:
            out = lib.wsgi(app, got)(dict(env, **{"wsgi.input": io.BytesIO(body)}), lambda status, headers: said.append(status))
            self.assertEqual((json.loads(out[0]), said, seen), ({"error": "the body isn't JSON"}, ["400 Refused"], []))
            self.assertEqual(lib.wsgi(app, got, refuse=False)(dict(env, **{"wsgi.input": io.BytesIO(body)}), lambda status, headers: said.append(status)), [])
        self.assertEqual((seen, said[-1]), ([(None, body)], "204 No Content"))
        self.assertIn("let on: only reporting", told.output[-1])
        with self.assertRaises(ValueError):
            lib._no_constant("Infinity")

    def test_the_table_is_listed_for_a_person(self):
        """listing(): each route with its inputs as the table says them, by path."""
        rows = lib.load(CASES["table"]).listing()
        self.assertEqual([r["route"] for r in rows][:3], ["GET /", "DELETE /api/item", "GET /api/library"])
        by = {r["route"]: r for r in rows}
        self.assertEqual(by["GET /api/library"]["query"]["id!"], "id")
        self.assertEqual(by["GET /api/library"]["query"]["tags"], "list of text 5")
        self.assertEqual((by["POST /api/upload"]["body"], by["POST /api/run"]["body"], by["POST /api/settings"]["changes"]), ("any", None, "the settings"))
        for said in ("text 5", "int -5..5", "number 0..100", "bool", "one of a|b", "id", "path", "url", "list of id", "object"):
            self.assertEqual(lib._say(lib.kind(said)), said)

    def test_the_project_checks_find_what_a_project_gets_wrong(self):
        """routes_declared, inputs_through_door and changes_said on a project made here."""
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "app"))

            def write(name, text):
                with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
                    fh.write(text)
            write("app/server.py", 'def do_GET(self):\n    if self.path == "/api/state": self.send_response(200)\n    if self.path.startswith("/static/"): pass\n'
                                   '    if self.path == "/api/hidden": pass\n    open("/tmp")\n')
            write("app/api.go", 'func serve(w http.ResponseWriter, r *http.Request) { if r.URL.Path == "/api/go" {} }\n')
            write("app/other.py", 'PATH = "/not/a/server"\n')
            plan: dict = {"code": ["app/*.py", "app/*.go"], "runtime": {"app": ["routes.py"]}, "table": "app/routes.json"}
            self.assertRegex("\n".join(routes_declared(root, plan)), r"app/routes.py: not there[^\n]*\napp/routes.json: [^\n]*the table the app loads$")
            with open(os.path.join(HERE, "routes.py"), "rb") as a, open(os.path.join(root, "app", "routes.py"), "wb") as b:
                b.write(a.read())
            write("app/routes.json", '{"routes": {"GET /api/state": {"query": {"x": "string"}}}}')
            self.assertRegex(routes_declared(root, plan)[0], r"^app/routes.json: 'string' isn't a kind")
            write("app/routes.json", json.dumps({"routes": {"GET /api/state": {"changes": "nothing, it says"}, "GET /static/*": {}, "POST /api/save": {}, "POST /api/go": {"changes": "what the Go server keeps"}}}))
            self.assertEqual([line.split(", which")[0].split(" is a route")[0] for line in routes_declared(root, plan)],
                             ["app/server.py:4: names /api/hidden", "app/server.py:5: names /tmp", "app/routes.json: /api/save"])
            self.assertEqual([line.split(": ")[1] for line in changes_said(root, plan)], ["POST /api/save", "GET /api/state"])
            self.assertEqual([line.split(": ")[0] for line in inputs_through_door(root, plan)], ["app/api.go", "app/server.py"])
            plan["not_routes"] = {"/tmp": "a folder the server reads, not a route", "/gone": "x"}
            write("app/routes.json", json.dumps({"routes": {"GET /api/state": {}, "GET /api/hidden": {}, "GET /static/*": {}, "POST /api/go": {"changes": "what the Go server keeps"}}}))
            self.assertEqual([line.split(": ", 1)[1][:22] for line in routes_declared(root, plan)], ['"not_routes" /gone: no', '"not_routes" /gone: no'])
            del plan["not_routes"]["/gone"]
            self.assertEqual(routes_declared(root, plan) + changes_said(root, plan), [])
            write("app/server.py", 'from app import routes\n\n\n@routes.handler(TABLE, refuse=False)\nclass H:\n    def do_GET(self):\n        if self.path == "/api/state": self.send_response(200)\n'
                                   '        if self.path.startswith("/static/") or self.path == "/api/hidden": open("/tmp")\n')
            write("app/api.go", 'import "x/routes"\nvar h = table.Middleware(mux, routes.Options{})\nfunc serve(w http.ResponseWriter, r *http.Request) { if r.URL.Path == "/api/go" {} }\n')
            self.assertRegex("\n".join(inputs_through_door(root, plan)), r"^app/server.py: its door only reports[^\n]*$")
            plan["reporting"] = "the table is new: a week of only reporting first"
            self.assertEqual(inputs_through_door(root, plan) + routes_declared(root, plan), [])
            with open(os.path.join(root, "app", "server.py"), encoding="utf-8") as fh:
                was = fh.read()
            write("app/server.py", was.replace("refuse=False", "refuse=SETTING"))   # (a name there may not refuse: the same)
            self.assertEqual(inputs_through_door(root, plan), [])
            self.assertRegex("\n".join(inputs_through_door(root, dict(plan, reporting=None))), r"only reports what it would refuse")
            write("app/server.py", was.replace(", refuse=False", ""))
            self.assertRegex("\n".join(inputs_through_door(root, plan)), r'"reporting" says why a door only reports, and none does now')


if __name__ == "__main__":
    unittest.main()

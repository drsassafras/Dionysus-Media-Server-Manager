"""Safe writes (a shared library from MyStandards: safewrites): the project held to changing nothing for a request
that only reads, as part of the project's own tests, each check a test of its own (test_<check>), and the library's own
tests with them (the copy works here as it does everywhere). ../safewrites.json says what's this project's:

    {"code": ["app/**/*.py", "cmd/**/*.go"],                 the app's code (globs): everything that could write
     "runtime": {"app": ["safewrites.py"]},                  the app's own copy of the library: what it runs
     "writers": {"app/settings.py": "saves the settings",    the files that write (a path, or a glob), each with what it
                 "app/jobs/*.py": "runs the jobs"},          changes: the one list of what can change anything
     "extra_writes": ["plex.put", "store.Save"]}             calls of the project's own that change something (a client
                                                             of another server, a store), held like the known ones

What counts as a write is known for each language (WRITES below: the same list in every project), and a project only
adds to it. A check is left out only where the project's callboard.toml says why ([templates.safewrites.checks]
<check> = "<reason>"; all of them, a project that serves nothing: [templates.safewrites] opt_out = "<reason>"). What a
read does when it's made is checked where the pages are drawn, by the page checks. A copy of the template, kept in
step with it: never edit it here."""

import ast
import fnmatch
import glob
import importlib.util
import json
import os
import re
import tempfile
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(os.path.dirname(HERE), "safewrites.json")
ROOT = os.path.dirname(os.path.dirname(HERE))
NAME = "safewrites"

def _engine(name: str) -> str:
    """The library file these tests load: the app's own copy, where ../safewrites.json's "runtime" names one that's this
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


_spec = importlib.util.spec_from_file_location("callboard_safewrites_engine", _engine("safewrites.py"))   # (the app's own copy, where it's this one)
assert _spec is not None and _spec.loader is not None, "safewrites.py, beside this test, can't be loaded"
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)

with open(os.path.join(HERE, "template.toml"), "rb") as _fh:
    CHECKS = tomllib.load(_fh)["checks"]   # (each check and what it checks: the template's own list)

# ---------------------------------------------------------------- what counts as a write, by language
# Python, read as Python reads it (its syntax tree: a call, never a word in a comment or a string). By the module it's
# called on:
PY_CALLS = {
    "os": ("replace", "rename", "renames", "remove", "unlink", "rmdir", "removedirs", "mkdir", "makedirs", "chmod", "chown", "lchown",
           "link", "symlink", "truncate", "utime", "system", "popen", "kill", "killpg", "posix_spawn", "posix_spawnp", "startfile",
           "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe",
           "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe"),
    "shutil": ("move", "copy", "copy2", "copyfile", "copytree", "rmtree", "copymode", "copystat", "chown", "make_archive", "unpack_archive"),
    "tempfile": ("mkstemp", "mkdtemp", "NamedTemporaryFile", "TemporaryDirectory"),
    "subprocess": ("run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput"),
    "requests": ("post", "put", "patch", "delete"),
    "httpx": ("post", "put", "patch", "delete"),
}
# and by its name alone, whatever it's called on (a path's own, a database's, a store's):
PY_METHODS = ("write_text", "write_bytes", "touch", "mkdir", "unlink", "rmdir", "rename", "symlink_to", "hardlink_to", "chmod",
              "executescript", "executemany", "commit",
              "insert_one", "insert_many", "update_one", "update_many", "replace_one", "delete_one", "delete_many", "bulk_write",
              "hset", "hdel", "lpush", "rpush", "sadd", "srem", "zadd", "zrem", "setex", "expire", "flushdb", "flushall")
SQL_READS = ("select", "pragma", "explain", "with", "values")   # (a statement that starts with one only reads)
HTTP_WRITES = ("POST", "PUT", "PATCH", "DELETE")
_MODE = re.compile(r"^[rwaxbt+U]{1,4}$")
# Go, by what it's called (the standard library's, and the common database and store clients'):
GO_CALLS = (
    (r"\bos\.(WriteFile|Create|CreateTemp|MkdirTemp|Rename|Remove|RemoveAll|Mkdir|MkdirAll|Chmod|Chown|Lchown|Chtimes|Symlink|Link|Truncate)\(", None),
    (r"\bos\.OpenFile\([^)\n]*\bO_(WRONLY|RDWR|APPEND|CREATE|TRUNC)\b", "os.OpenFile to write"),
    (r"\bioutil\.(WriteFile|TempFile|TempDir)\(", None),
    (r"\bexec\.(Command|CommandContext)\(", None),
    (r"\bsyscall\.(Exec|Kill|ForkExec)\(", None),
    (r"\.(Exec|ExecContext|MustExec|NamedExec)\(", "a statement or a command run (Exec)"),
    (r"\.(InsertOne|InsertMany|UpdateOne|UpdateMany|ReplaceOne|DeleteOne|DeleteMany|BulkWrite)\(", "a database written"),
    (r"\.(HSet|HDel|LPush|RPush|SAdd|SRem|ZAdd|ZRem|SetEx|SetNX|Expire|FlushDB|FlushAll)\(", "a store written"),
    (r"\bhttp\.(Post|PostForm)\(", None),
    (r"\bhttp\.NewRequest(WithContext)?\([^)\n]*(\"(POST|PUT|PATCH|DELETE)\"|http\.Method(Post|Put|Patch|Delete))", "a request that changes something sent"),
)
_GO = tuple((re.compile(pattern), what) for pattern, what in GO_CALLS)
# What answers a request, by the kind of file: a Python handler, a Go one
_ANSWERS = {".py": re.compile(r"\.send_response\(|\bstart_response\("), ".go": re.compile(r"\bhttp\.ResponseWriter\b")}
_TESTS = re.compile(r"(^test_.*\.py|_test\.(go|py)|\.test\.[cm]?[jt]s)$")   # (a test writes what it likes: no server of the app's)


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


def _plan(test: unittest.TestCase) -> dict:
    """../safewrites.json as read (the test failed where it can't be, or names no code)."""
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
    """The app's code as read, {path from the project's folder: text}: what "code" names, the library's copies and the
    tests among it aside."""
    own, out = _copies(root, plan), {}
    for pattern in plan.get("code") or []:
        for path in sorted(glob.glob(os.path.join(root, pattern), recursive=True)):
            if _TESTS.search(os.path.basename(path)):
                continue
            if os.path.isfile(path) and os.path.abspath(path) not in own and not os.path.abspath(path).startswith(os.path.join(os.path.abspath(HERE), "")):
                with open(path, encoding="utf-8", errors="replace") as fh:
                    out[os.path.relpath(path, root).replace(os.sep, "/")] = fh.read()
    return out


def _dotted(node: ast.AST) -> str:
    """A call's name as written (``os.path.join``), "" for one that isn't a plain name."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


_OPENERS = ("io", "codecs", "gzip", "bz2", "lzma")   # (modules whose open takes the path first, as the built-in does)


def _opens_to_write(call: ast.Call, name: str) -> bool:
    """Whether an ``open`` call opens to write: its mode says so, or is there and can't be read (so it might)."""
    if name == "os.open":
        return bool(re.search(r"O_(WRONLY|RDWR|CREAT|TRUNC|APPEND)", ast.dump(call)))
    own = "." in name and name.split(".")[0] not in _OPENERS   # (a path's own: p.open(mode))
    mode = next((kw.value for kw in call.keywords if kw.arg == "mode"), None) or next(iter(call.args[(0 if own else 1):][:1]), None)
    if mode is None:
        return False
    if isinstance(mode, ast.Constant):
        return isinstance(mode.value, str) and bool(_MODE.match(mode.value)) and any(c in mode.value for c in "wax+")
    return True


def py_writes(text: str, extra: tuple[str, ...] = ()) -> list[tuple[int, str]]:
    """Each call in a Python file that changes something: [(line, what it is)], in the order they're written."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func)
        last = node.func.attr if isinstance(node.func, ast.Attribute) else name
        head = name.split(".")[0] if "." in name else ""
        what = ""
        if any(name == e or name.endswith("." + e) for e in extra):
            what = name
        elif last == "open" and (name in ("open", "io.open", "os.open", "codecs.open", "gzip.open", "bz2.open", "lzma.open") or isinstance(node.func, ast.Attribute)):
            what = "a file opened to write" if head not in ("webbrowser", "urllib", "socket", "shelve", "dbm", "wave", "tarfile", "zipfile", "Image") and _opens_to_write(node, name) else ""
        elif head in PY_CALLS and last in PY_CALLS[head] and name.count(".") == 1:
            what = name
        elif last in PY_METHODS and isinstance(node.func, ast.Attribute):
            what = f".{last}()"
        elif last == "execute" and isinstance(node.func, ast.Attribute):
            first = node.args[0] if node.args else None
            sql = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else None
            what = "" if sql is not None and sql.lstrip().split(None, 1)[:1] and sql.lstrip().split(None, 1)[0].lower() in SQL_READS else ".execute() of a statement that isn't a read"
        elif last in ("Request", "urlopen", "request") and head in ("urllib", "request", "http", "httpx", "requests", "") or last == "Request":
            method = next((kw.value for kw in node.keywords if kw.arg == "method"), None)
            if isinstance(method, ast.Constant) and str(method.value).upper() in HTTP_WRITES:
                what = f"a {str(method.value).upper()} sent to another server"
            elif method is not None and not isinstance(method, ast.Constant):
                what = "a request sent to another server, by a method that isn't said here"
            elif method is None and last in ("Request", "urlopen") and any(kw.arg == "data" for kw in node.keywords):
                what = "a request with a body sent to another server"
        if what:
            out.append((node.lineno, what))
    return sorted(out)


def go_writes(text: str, extra: tuple[str, ...] = ()) -> list[tuple[int, str]]:
    """Each call in a Go file that changes something: [(line, what it is)]."""
    more = tuple((re.compile(r"\b" + re.escape(e) + r"\("), e) for e in extra)
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        code = re.sub(r"//.*$", "", line)
        for pattern, what in (*_GO, *more):
            m = pattern.search(code)
            if m:
                out.append((n, what or m.group(0).rstrip("(").lstrip(".")))
                break
    return out


def found_writes(path: str, text: str, extra: tuple[str, ...] = ()) -> list[tuple[int, str]]:
    """The writes in one file of the app's code, by its language (none in a file that's neither)."""
    return py_writes(text, extra) if path.endswith(".py") else go_writes(text, extra) if path.endswith(".go") else []


def _extra(plan: dict) -> tuple[str, ...]:
    said = plan.get("extra_writes")
    return tuple(str(e) for e in said if isinstance(e, str) and e.strip()) if isinstance(said, list) else ()


def _writers(plan: dict) -> dict[str, str]:
    said = plan.get("writers")
    return {str(k): v for k, v in said.items()} if isinstance(said, dict) else {}


def _declared(path: str, writers: dict) -> bool:
    return any(path == w or fnmatch.fnmatchcase(path, w) for w in writers)


def writers_declared(root: str, plan: dict) -> list[str]:
    """What keeps the library from holding the app: its copy not the app's own, file for file; a file that answers
    requests and never says which; no writer declared, or one with no word of what it changes, or that isn't there."""
    where = os.path.relpath(SETTINGS, ROOT)
    said = plan.get("runtime")
    out = []
    if not isinstance(said, dict) or not said:
        out.append(f"{where}: \"runtime\" doesn't say where the app's own copy of the library is ({{\"<folder>\": [\"safewrites.py\"]}})")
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
    code = _code(root, plan)
    if not code:
        out.append(f"{where}: \"code\" names none of the app's code (globs from the project's folder)")
    serves = [path for path, text in code.items() if (_ANSWERS.get(os.path.splitext(path)[1]) or re.compile("$^")).search(text)]
    others = _other_copies(root)   # (another shared library's copy: handed the request by the app's own code, which says it)
    for path in serves:
        if "safewrites" not in code[path] and path not in others:
            out.append(f"{path}: answers requests, and never tells safewrites which (Python: @safewrites.handler on the handler class, or with safewrites.request(method, path); Go: safewrites.Middleware)")
    if any(p.endswith(".py") for p in serves) and not any("safewrites.install(" in text for text in code.values()):
        out.append("no code of the app's calls safewrites.install(): the server calls it once as it starts, so every write Python makes is seen")
    writers = _writers(plan)
    if not writers:
        out.append(f"{where}: \"writers\" declares no file that writes ({{\"<file or glob>\": \"what it changes\"}}): the one list of what can change anything")
    for w, why in writers.items():
        if not isinstance(why, str) or len(why.strip()) < lib.REASON:
            out.append(f"{where}: \"writers\" {w}: no word of what it changes")
        if code and not any(path == w or fnmatch.fnmatchcase(path, w) for path in code):
            out.append(f"{where}: \"writers\" {w}: no file of the app's code is that")
    return out


def writes_behind_writers(root: str, plan: dict) -> list[str]:
    """Each file of the app's code that writes and isn't a declared writer, with where and what."""
    writers, extra, out = _writers(plan), _extra(plan), []
    others = _other_copies(root)   # (another shared library's copy: what it writes is its own tests' to hold)
    for path, text in sorted(_code(root, plan).items()):
        if _declared(path, writers) or path in others:
            continue
        found = found_writes(path, text, extra)
        if found:
            kinds = list(dict.fromkeys(what for _, what in found))
            lines = ", ".join(str(n) for n, _ in found[:6]) + (f" and {len(found) - 6} more" if len(found) > 6 else "")
            out.append(f"{path}: writes (line {lines}: {', '.join(kinds[:4])}{' …' if len(kinds) > 4 else ''}) and isn't a declared writer: "
                       f"move the write into one, or declare this file in {os.path.relpath(SETTINGS, ROOT)} \"writers\" with what it changes")
    return out


_PY_ALLOW = ("allowed",)
# (Go: Allow and MustAllow take the context first; Allowed takes the kind and the reason, then what's run)
_GO_ALLOW = re.compile(r"\bsafewrites\.(?:(?:MustAllow|Allow)\(\s*[^,]+,|Allowed\()\s*(\"(?:[^\"\\]|\\.)*\"|[^,]+),\s*(\"(?:[^\"\\]|\\.)*\"|[^,)]*)")


def exceptions(root: str, plan: dict) -> list[dict]:
    """Every write the app's code lets a read make: [{"path", "line", "kind", "why"}], kind and why "" where they
    aren't written there as plain strings."""
    out = []
    for path, text in _code(root, plan).items():
        if path.endswith(".py"):
            try:
                tree = ast.parse(text)
            except (SyntaxError, ValueError):
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and _dotted(node.func) in ("safewrites.allowed", "allowed") and "safewrites" in text:
                    args = [a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else "" for a in node.args[:2]] + ["", ""]
                    out.append({"path": path, "line": node.lineno, "kind": args[0], "why": args[1]})
        elif path.endswith(".go"):
            for n, line in enumerate(text.splitlines(), 1):
                for m in _GO_ALLOW.finditer(re.sub(r"//.*$", "", line)):
                    kind, why = (re.fullmatch(r'\s*"((?:[^"\\]|\\.)*)"\s*', part) for part in (m.group(1), m.group(2)))
                    out.append({"path": path, "line": n, "kind": kind.group(1) if kind else "", "why": why.group(1) if why else ""})
    return sorted(out, key=lambda e: (e["path"], e["line"]))


def exceptions_explained(root: str, plan: dict) -> list[str]:
    """Each write a read is let make that doesn't say, there in the code, a kind there is and a reason."""
    out = []
    for e in exceptions(root, plan):
        if e["kind"] not in lib.KINDS:
            out.append(f"{e['path']}:{e['line']}: a read is let write here with no kind written out ({', '.join(lib.KINDS)}): say it as a plain string")
        elif len(e["why"].strip()) < lib.REASON:
            out.append(f"{e['path']}:{e['line']}: a read is let write here ({e['kind']}) with no reason written out: say why, as a plain string")
    return out


FOUND_BY = {"writers_declared": writers_declared, "writes_behind_writers": writes_behind_writers, "exceptions_explained": exceptions_explained}


def _check(name: str):
    def test(self):
        reason, said = _opt_outs()
        if isinstance(reason, str) and reason.strip():
            self.skipTest(f"opted out in callboard.toml: {reason.strip()}")
        if name in said:
            if not (isinstance(said[name], str) and said[name].strip()):
                self.fail(f"callboard.toml [templates.{NAME}.checks] {name}: left out with no reason: say why")
            self.skipTest(f"opted out in callboard.toml: {said[name].strip()}")
        found = FOUND_BY[name](ROOT, _plan(self))
        self.assertEqual(found, [], "\n".join(found))
    test.__name__ = f"test_{name}"
    test.__doc__ = CHECKS[name]
    return test


class SafeWritesChecks(unittest.TestCase):
    """The project held to the one library, a test each."""

    def test_the_checks_are_the_templates(self):
        """Every check the template lists is one made here, and the other way round."""
        self.assertEqual(sorted(CHECKS), sorted(FOUND_BY))


for _name in CHECKS:
    setattr(SafeWritesChecks, f"test_{_name}", _check(_name))


# ---------------------------------------------------------------- the library's own tests
with open(os.path.join(HERE, "cases.json"), encoding="utf-8") as _fh:
    CASES = json.load(_fh)   # (what both libraries are held to: the Go library's tests read it too)


class _Env:
    """SAFEWRITES_STRICT and SAFEWRITES_LOG as a test wants them, and put back after."""

    def __init__(self, strict: bool, log: str = ""):
        self.want = {"SAFEWRITES_STRICT": "1" if strict else "", "SAFEWRITES_LOG": log}

    def __enter__(self):
        self.was = {k: os.environ.get(k) for k in self.want}
        os.environ.update(self.want)
        lib.forget()

    def __exit__(self, *exc):
        for k, v in self.was.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        lib.forget()


class LibraryTests(unittest.TestCase):
    """The library itself: what it refuses, and what it lets through."""

    def test_each_case_is_held_as_it_says(self):
        """Each case's request reaches a write (or a process started): a breach, and refused, exactly where the case
        says."""
        self.assertTrue(CASES["cases"])
        for case in CASES["cases"]:
            with self.subTest(case["name"]), _Env(case["strict"]), self.assertNoLogs("safewrites", "ERROR"):
                ran = []

                def save(case=case, ran=ran):
                    lib.check("a process started" if case.get("process") else "writer settings", process=bool(case.get("process")))
                    ran.append(1)

                def go(case=case, save=save):
                    if case["allowed"]:
                        with lib.allowed(case["allowed"], "a reason long enough to be one"):
                            save()
                    else:
                        save()
                refused = False
                logging_off = lib.log.disabled
                lib.log.disabled = True
                try:
                    if case["method"] is None:
                        go()
                    else:
                        with lib.request(case["method"], "/a/page?with=a+query"):
                            go()
                except lib.WriteDuringRead:
                    refused = True
                finally:
                    lib.log.disabled = logging_off
                self.assertEqual(len(lib.breaches()) == 1, case["breach"], lib.breaches())
                self.assertEqual((refused, bool(ran)), (case["refused"], not case["refused"]))
                if case["breach"]:
                    self.assertEqual(lib.breaches()[0]["path"], "/a/page")

    def test_what_cannot_be_allowed_is_refused(self):
        """A kind there isn't, or no reason: never allowed."""
        self.assertTrue(CASES["allow_errors"])
        for case in CASES["allow_errors"]:
            with self.subTest(case["name"]), self.assertRaises(ValueError):
                lib.allowed(case["kind"], case["why"])

    def test_every_write_python_makes_is_seen(self):
        """With the hook in, a read that opens a file to write, renames one, removes one, makes a folder or starts a
        process is refused, and nothing is changed; the same under a POST, or with nothing answered, goes through; a
        file only read does too; and what's allowed is let, and kept as a read's to write."""
        import subprocess
        import sys
        lib.install()
        lib.install()   # (once: a second asking adds nothing)
        with tempfile.TemporaryDirectory() as tmp:
            kept, there = os.path.join(tmp, "kept"), os.path.join(tmp, "there")
            with open(there, "w", encoding="utf-8") as fh:
                fh.write("as it was")

            def open_to_write():
                with open(os.path.join(tmp, "new"), "w", encoding="utf-8"):
                    pass

            def open_to_add():
                with open(there, "a", encoding="utf-8"):
                    pass
            tries = {"a file opened to write": open_to_write,
                     "a file opened to add to": open_to_add,
                     "os.open to write": lambda: os.open(os.path.join(tmp, "new"), os.O_WRONLY | os.O_CREAT),
                     "a rename": lambda: os.replace(there, os.path.join(tmp, "moved")),
                     "a removal": lambda: os.remove(there),
                     "a folder": lambda: os.mkdir(os.path.join(tmp, "folder")),
                     "a process": lambda: subprocess.run([sys.executable, "-c", "pass"], check=True)}
            with _Env(True, kept):
                for what, attempt in tries.items():
                    with self.subTest(what):
                        with self.assertRaises(lib.WriteDuringRead), lib.request("GET", "/page"):
                            attempt()
                        self.assertEqual(sorted(os.listdir(tmp)), ["kept", "there"])
                with lib.request("GET", "/page"):
                    with open(there, encoding="utf-8") as fh:   # (only read)
                        self.assertEqual(fh.read(), "as it was")
                    with lib.allowed("log", "the access log, only appended to"), open(os.path.join(tmp, "log"), "a", encoding="utf-8"):
                        pass
                    with lib.allowed("read", "a command that only reads, for the page"), lib.allowed("cache", "what it read, kept to answer faster"):
                        subprocess.run([sys.executable, "-c", "pass"], check=True)   # (one inside another lets both)
                    ran = []

                    @lib.writes("settings")
                    def save():
                        ran.append(1)
                    with self.assertRaises(lib.WriteDuringRead):
                        save()   # (a declared writer, reached by a read)
                    self.assertEqual(ran, [])
                    with lib.allowed("read", "a command that only reads, for the page"):
                        subprocess.run([sys.executable, "-c", "pass"], check=True)
                with lib.request("POST", "/save"), open(os.path.join(tmp, "saved"), "w", encoding="utf-8"):
                    pass
                with open(os.path.join(tmp, "own"), "w", encoding="utf-8"):   # (nothing answered: the server's own work)
                    pass
                self.assertEqual(len(lib.breaches()), len(tries) + 1)
            with open(kept, encoding="utf-8") as fh:
                lines = [json.loads(line) for line in fh]
            self.assertEqual([e["write"] for e in lines if "write" in e],
                             ["a file opened to write", "a file opened to write", "a file opened to write", "os.rename", "os.remove", "os.mkdir", "a process started", "writer settings"])
            self.assertEqual([(e["allowed"], os.path.basename(e["path"])) for e in lines if "allowed" in e], [("log", "log")])
            with _Env(False), self.assertLogs("safewrites", "WARNING") as said, lib.request("HEAD", "/page"):   # (in use: said, and let go on)
                with open(os.path.join(tmp, "in use"), "w", encoding="utf-8"):
                    pass
            self.assertIn("HEAD /page wrote while only reading: a file opened to write", said.output[0])
            self.assertTrue(os.path.isfile(os.path.join(tmp, "in use")))

    def test_pythons_own_cache_of_a_module_is_no_write_of_the_apps(self):
        """A module first imported while a read is answered is compiled and kept by Python itself
        (__pycache__/<module>.pyc): not refused, not said, and the module is there. A file of the app's own in a folder
        of that name, or a .pyc anywhere else, is a write like any other."""
        import importlib
        import sys
        lib.install()
        with tempfile.TemporaryDirectory() as tmp, _Env(True):
            with open(os.path.join(tmp, "late_module_of_safewrites.py"), "w", encoding="utf-8") as fh:
                fh.write("VALUE = 7\n")
            sys.path.insert(0, tmp)
            was = sys.dont_write_bytecode
            sys.dont_write_bytecode = False
            try:
                lib.forget()
                with lib.request("GET", "/page"):
                    got = importlib.import_module("late_module_of_safewrites")
                    with self.assertRaises(lib.WriteDuringRead):
                        open(os.path.join(tmp, "__pycache__", "notes.txt"), "w").close()
                    with self.assertRaises(lib.WriteDuringRead):
                        open(os.path.join(tmp, "module.pyc"), "w").close()
                said = lib.breaches()
            finally:
                sys.dont_write_bytecode = was
                sys.path.remove(tmp)
                sys.modules.pop("late_module_of_safewrites", None)
            self.assertEqual(got.VALUE, 7)
            self.assertEqual([f.endswith(".pyc") for f in os.listdir(os.path.join(tmp, "__pycache__"))], [True])   # (kept, and nothing else made there)
            self.assertEqual(len(said), 2, said)   # (the two of the app's own, and nothing of the module's)

    def test_a_handler_class_says_each_request(self):
        """@handler on an http.server handler: its do_GET is a read, its do_POST isn't; and a WSGI app the same."""
        seen = []

        @lib.handler
        class Handler:
            path = "/a/page?x=1"

            def do_GET(self):
                seen.append(lib.reading())

            def do_HEAD(self):
                self.do_GET()

            def do_POST(self):
                seen.append(lib.reading())

        for name in ("do_GET", "do_HEAD", "do_POST"):
            getattr(Handler(), name)()
        self.assertEqual(seen, [True, True, False])
        self.assertIs(lib.handler(Handler), Handler)   # (wrapped once, however often it's asked)
        self.assertFalse(lib.reading())
        app = lib.wsgi(lambda environ, start_response: [str(lib.reading()).encode()])
        self.assertEqual([app({"REQUEST_METHOD": m, "PATH_INFO": "/"}, None) for m in ("GET", "POST")], [[b"True"], [b"False"]])

    def test_a_database_refuses_a_write_during_a_read(self):
        """An SQLite connection that's guarded reads during a read, and refuses to write."""
        import sqlite3
        db = sqlite3.connect(":memory:")
        db.execute("create table t (x)")
        db.execute("insert into t values (1)")
        lib.guard_sqlite(db)
        with _Env(True):
            with lib.request("GET", "/rows"):
                self.assertEqual(db.execute("select x from t").fetchall(), [(1,)])
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute("insert into t values (2)")
            with lib.request("POST", "/rows"):
                db.execute("insert into t values (3)")
            self.assertEqual(db.execute("select x from t order by x").fetchall(), [(1,), (3,)])
            self.assertEqual([e["write"] for e in lib.breaches()], ["the database written"])
        db.close()

    def test_each_write_is_decided_as_the_hook_decides_it(self):
        """What the hook decides, asked of it directly (Python counts no line run inside an audit hook, so a coverage
        tool never sees it run there): each event a read makes, what only reads or is Python's own cache let by, a
        declared writer as a block and an allowance as a function, a declared writer a write reaches, a database
        written while only reported, and a breach still said where its log can't be written."""
        import pathlib
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp, _Env(True):
            target = os.path.join(tmp, "f")
            lib._hook("open", (target, "w", 0))   # (nothing answered: the server's own work)
            with lib.request("GET", "/page?x=1"):
                lib._hook("compile", (b"", "x"))   # (not an event it looks at)
                for args in [(target, "r", 0), (3, "w", 0), (None, "w", 0), (os.devnull, "w", 0), (target, None, os.O_RDONLY), (os.fsencode(target), "rb", 0),
                             (os.path.join(tmp, "__pycache__", "m.cpython-315.pyc.123"), "w", 0)]:
                    lib._hook("open", args)   # (only read, no file, the null device, Python's own cache: let by)
                lib._hook("os.mkdir", (os.path.join(tmp, "__pycache__"),))
                self.assertEqual(lib.breaches(), [])
                self.assertEqual((lib._bytecode(None), lib._bytecode(4), lib._bytecode(pathlib.Path(tmp, "__pycache__", "notes.txt")), lib._opened((target,))),
                                 (False, False, False, ""))
                tries = [("open", (target, "a", 0)), ("open", (pathlib.Path(target), None, os.O_WRONLY | os.O_CREAT)), ("os.remove", (os.fsencode(target),)),
                         ("os.rename", (target, target + "2")), ("subprocess.Popen", ("git", ["git", "status"], None, None)), ("os.system", (b"ls",))]
                for event, args in tries:
                    with self.subTest(event), self.assertRaises(lib.WriteDuringRead):
                        lib._hook(event, args)
                with lib.allowed("read", "a command that only reads, for the page"):
                    lib._hook("subprocess.Popen", ("git", ["git", "log"], None, None))
                with self.assertRaises(lib.WriteDuringRead), lib.writing("settings"):
                    self.fail("never reached")

                @lib.allowed("cache", "what it read, kept to answer faster")
                def keep(n):
                    lib.check("a file opened to write", os.path.join(tmp, "kept"))
                    return n
                self.assertEqual(keep(3), 3)
                with self.assertRaises(lib.WriteDuringRead):
                    lib.check("a file opened to write", target)   # (the allowance is the function's alone)

            @lib.writes("settings")
            def save(n):
                return n
            with lib.request("POST", "/save"), lib.writing("settings"):
                lib._hook("open", (target, "w", 0))
                self.assertEqual(save(4), 4)   # (a declared writer, under a request that writes: let)
            self.assertEqual([(b["method"], b["path"], b["write"]) for b in lib.breaches()],
                             [("GET", "/page", w) for w in ("a file opened to write", "a file opened to write", "os.remove", "os.rename", "a process started",
                                                            "a process started", "writer settings", "a file opened to write")])
            self.assertEqual(lib.breaches()[4]["detail"], "git status")
        with tempfile.TemporaryDirectory() as tmp, _Env(False, os.path.join(tmp, "no such folder", "log")):   # (its log can't be written: still said)
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            db.execute("create table t (x)")
            lib.guard_sqlite(db)
            with self.assertLogs("safewrites", "WARNING") as said, lib.request("GET", "/rows"):
                db.execute("insert into t values (1)")   # (not strict: said, and let go on)
                with lib.allowed("cache", "what it read, kept to answer faster"):
                    db.execute("insert into t values (2)")   # (a write the read may make: let, and not said)
            self.assertEqual(db.execute("select count(*) from t").fetchone()[0], 2)
            self.assertEqual(({b["write"] for b in lib.breaches()}, len(lib.breaches())), ({"the database written"}, len(said.output)))
            self.assertIn("GET /rows wrote while only reading: the database written", said.output[0])

    def test_the_writes_of_each_language_are_found(self):
        """What counts as a write in Python and in Go, found in code that does it; and what only reads isn't."""
        py = "\n".join((
            "import os, shutil, subprocess, sqlite3, urllib.request",
            "open(p, 'w')", "open(p)", "open(p, 'rb')", "open(p, mode=m)", "p.open('a')", "p.open()", "os.open(p, os.O_WRONLY | os.O_CREAT)", "os.open(p, os.O_RDONLY)",
            "os.replace(a, b)", "os.path.join(a, b)", "os.listdir(a)", "shutil.rmtree(a)", "subprocess.run(['x'])", "p.write_text('x')", "p.read_text()", "p.mkdir()",
            "'a b'.replace('a', 'b')", "db.execute('SELECT 1')", "db.execute('insert into t values (1)')", "db.execute(sql)", "db.commit()",
            "urllib.request.Request(u, method='POST')", "urllib.request.Request(u)", "urllib.request.urlopen(u, data=b)", "plex.put(u)",
            "# os.remove(p) in a comment", "s = 'os.remove(p) in a string'"))
        self.assertEqual([n for n, _ in py_writes(py, ("plex.put",))], [2, 5, 6, 8, 10, 13, 14, 15, 17, 20, 21, 22, 23, 25, 26])
        self.assertEqual(py_writes("def broken(:\n"), [])
        go = "\n".join((
            "package x", "os.WriteFile(p, b, 0o600)", "os.ReadFile(p)", "os.OpenFile(p, os.O_RDONLY, 0)", "os.OpenFile(p, os.O_CREATE|os.O_WRONLY, 0o600)",
            "exec.Command(\"git\", \"status\")", "db.Exec(\"delete from t\")", "db.Query(\"select 1\")", "http.NewRequest(\"POST\", u, nil)", "http.NewRequest(\"GET\", u, nil)",
            "http.NewRequestWithContext(ctx, http.MethodPut, u, nil)", "// os.Remove(p) in a comment", "store.Save(x)"))
        self.assertEqual([n for n, _ in go_writes(go, ("store.Save",))], [2, 5, 6, 7, 9, 11, 13])

    def test_the_project_checks_find_what_a_project_gets_wrong(self):
        """writers_declared, writes_behind_writers and exceptions_explained on a project made here."""
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "app"))

            def put(name: str, text: str) -> None:
                with open(os.path.join(root, "app", name), "w", encoding="utf-8") as fh:
                    fh.write(text)
            plan = {"code": ["app/*.py", "app/*.go"], "runtime": {"app": ["safewrites.py"]}, "writers": {}}
            put("server.py", "self.send_response(200)\n")
            put("store.py", "import os\ndef save(p):\n    with open(p, 'w') as fh:\n        fh.write('x')\n    os.replace(p, p)\n")
            put("views.py", "def page(p):\n    return open(p).read()\n")
            put("api.go", "package app\nfunc serve(w http.ResponseWriter) { os.WriteFile(\"x\", nil, 0o600) }\n")
            put("test_store.py", "open('x', 'w')\n")   # (a test writes what it likes: passed over)
            said = "\n".join(writers_declared(root, plan))
            for want in ("app/safewrites.py: not there", "app/server.py: answers requests, and never tells safewrites which", "app/api.go: answers requests",
                         "calls safewrites.install()", "declares no file that writes"):
                self.assertIn(want, said)
            self.assertEqual([line.split(": ")[0] for line in writes_behind_writers(root, plan)], ["app/api.go", "app/store.py"])
            self.assertIn("line 3, 5: a file opened to write, os.replace", writes_behind_writers(root, plan)[1])
            with open(os.path.join(HERE, "safewrites.py"), "rb") as a, open(os.path.join(root, "app", "safewrites.py"), "wb") as b:
                b.write(a.read())
            put("server.py", "from app import safewrites\nsafewrites.install()\nwith safewrites.request('GET', '/'):\n    self.send_response(200)\n")
            put("api.go", "package app\nfunc serve(w http.ResponseWriter) { safewrites.Middleware(nil); os.WriteFile(\"x\", nil, 0o600) }\n")
            plan["writers"] = {"app/store.py": "saves the settings to their file", "app/*.go": "the Go server's own state"}
            self.assertEqual(writers_declared(root, plan) + writes_behind_writers(root, plan), [])   # (the copy writes too, and is passed over)
            plan["writers"].update({"app/gone.py": "what was here once, long ago", "app/views.py": "x"})
            said = "\n".join(writers_declared(root, plan))
            self.assertIn("\"writers\" app/gone.py: no file of the app's code is that", said)
            self.assertIn("\"writers\" app/views.py: no word of what it changes", said)
            with open(os.path.join(root, "app", "safewrites.py"), "a", encoding="utf-8") as fh:
                fh.write("# edited\n")
            self.assertIn("app/safewrites.py: not the library's copy", "\n".join(writers_declared(root, plan)))
            self.assertIn("names none of the app's code", "\n".join(writers_declared(root, {**plan, "code": ["nothing/*.py"]})))
            put("views.py", "def page(p):\n    plex.put(p)\n")
            self.assertIn("plex.put", writes_behind_writers(root, {**plan, "writers": {}, "code": ["app/views.py"], "extra_writes": ["plex.put"]})[0])
            put("views.py", "from app import safewrites\nwith safewrites.allowed('log', 'the access log, only appended to'):\n    pass\n"
                            "with safewrites.allowed('log', 'short'):\n    pass\nwith safewrites.allowed(kind, why):\n    pass\n")
            put("api.go", "package app\nvar a = safewrites.MustAllow(ctx, \"cache\", \"the page's own cache, thrown away\")\nvar b = safewrites.MustAllow(ctx, \"cache\", why)\n"
                          "var c = safewrites.Allowed(\"log\", \"the access log, appended to, never read\", func() error { return nil })\nvar d = safewrites.Allowed(kind, why, fn)\n")
            self.assertEqual([(e["path"], e["line"], e["kind"]) for e in exceptions(root, plan)],
                             [("app/api.go", 2, "cache"), ("app/api.go", 3, "cache"), ("app/api.go", 4, "log"), ("app/api.go", 5, ""), ("app/views.py", 2, "log"), ("app/views.py", 4, "log"), ("app/views.py", 6, "")])
            self.assertEqual([line.split(": ")[0] for line in exceptions_explained(root, plan)], ["app/api.go:3", "app/api.go:5", "app/views.py:4", "app/views.py:6"])


if __name__ == "__main__":
    unittest.main()

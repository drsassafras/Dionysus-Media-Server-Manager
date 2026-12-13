"""Safe writes (a shared library from MyStandards: safewrites): a request that only reads never changes anything. HTTP
says a GET, HEAD, OPTIONS or TRACE is safe (RFC 9110, 9.2.1): the person asking didn't ask for anything to change, a
browser sends one for any link or picture another site shows, and what guards a server against another site's
requests (its Origin check, SameSite cookies) lets them through for that. So a read that writes is a hole, and nothing
else finds it. This does, where it happens: the server says which request it's answering, and anything that writes
while that's a read is a breach.

    with request(method, path):      around the answering of one request (the server's dispatch)
    @handler                         the same for an http.server handler class: each do_GET, do_POST … of it
    wsgi(app)                        and for a WSGI app
    install()                        once, as the server starts: every write Python itself makes is seen (an audit hook:
                                     a file opened to write, renamed, removed, a folder made, a process started), with
                                     nothing wrapped by hand
    @writes("settings")              a writer the hook can't see (it changes something elsewhere: another server, what's
    with writing("settings"):        kept in memory): declared, so a read that reaches it is a breach too
    with allowed("log", "why"):      a write a read may make: "log" (appended to, never read back to decide anything),
    @allowed("cache", "why")         "cache" (thrown away with nothing a person sees changing), "scratch" (a file made
                                     to work in and removed) — each lets files be written, never a process started;
                                     and "read": a command run that only reads (a process started, never a file
                                     written). One inside another lets both. Its reason is said where it's allowed,
                                     and the project's tests hold every one to having one
    guard_sqlite(connection)         an SQLite connection refuses to write during a read (its authorizer)
    breaches()                       what's been found since the server started (tests)

A breach is kept (SAFEWRITES_LOG: a file it's appended to, a line of JSON each, which the page checks read) and said
(the log: logging's "safewrites"); with SAFEWRITES_STRICT=1 (tests, the demo the page checks draw) it's refused too:
WriteDuringRead, raised where the write was tried, so nothing is changed. Without it the write goes on, said: a server
in use is never broken by its guard. What has no request (the server starting, its scheduler, a job of its own) writes
as it likes: only what's run for a read is held. A thread started for a read doesn't carry the request with it: start
the work through a declared writer, so the read is caught handing it over.

safewrites.go is its twin; both are held to cases.json. A copy of the template, kept in step with it: never edit it
here."""

from __future__ import annotations

import contextvars
import functools
import json
import logging
import os
import re
import sys
import threading

VERSION = 1
READS = ("GET", "HEAD", "OPTIONS", "TRACE")   # (HTTP's safe methods: RFC 9110, 9.2.1)
KINDS = ("log", "cache", "scratch", "read")   # (what a read may write, each where it's allowed, with why)
REASON = 12   # (letters: fewer isn't a reason)

# What Python says of itself as it happens (its audit events) that changes something: files and folders, and a process
# started (which could change anything). "open" is looked at for how (to write, or only to read).
EVENTS = frozenset((
    "open", "os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.chmod", "os.chown", "os.link", "os.symlink", "os.truncate",
    "os.utime", "os.chflags", "os.setxattr", "os.removexattr", "shutil.move", "shutil.copyfile", "shutil.copymode",
    "shutil.copystat", "shutil.copytree", "shutil.rmtree", "shutil.chown", "shutil.make_archive", "shutil.unpack_archive",
    "tempfile.mkstemp", "tempfile.mkdtemp", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn",
    "os.startfile", "os.kill", "os.killpg"))
_STARTS = ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.startfile")
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND

log = logging.getLogger("safewrites")


class WriteDuringRead(RuntimeError):
    """Something was written while a request that only reads was answered (strict: the write is refused)."""


_request: contextvars.ContextVar[tuple[str, str] | None] = contextvars.ContextVar("safewrites_request", default=None)
_allowed: contextvars.ContextVar[tuple[tuple[str, str], ...]] = contextvars.ContextVar("safewrites_allowed", default=())   # (each (kind, why) in force)
_busy = threading.local()   # (the guard's own writes: the breach it keeps, the line it logs)
_lock = threading.Lock()
_found: list[dict] = []
_installed = False


def strict() -> bool:
    """Whether a breach is refused (SAFEWRITES_STRICT=1), not only said."""
    return os.environ.get("SAFEWRITES_STRICT") == "1"


def reading() -> bool:
    """Whether what's running is answering a request that only reads."""
    now = _request.get()
    return now is not None and now[0] in READS


class request:
    """Around the answering of one request: ``with request("GET", "/api/state"):``."""

    def __init__(self, method: str, path: str = ""):
        """Hold the request: its method, in capitals, and its path, without the query."""
        self.now = (str(method).upper(), str(path).split("?", 1)[0])

    def __enter__(self):
        """Say this is the request being answered, until the block ends."""
        self.token = _request.set(self.now)
        return self

    def __exit__(self, *exc):
        """Say it's answered: the request before it (or none) is the one being answered again. An error goes on up."""
        _request.reset(self.token)
        return False


def handler(cls):
    """An http.server handler class with each request it answers said: every ``do_<METHOD>`` of it runs inside
    ``request(<METHOD>, self.path)``. ``@handler`` on the class, or ``handler(cls)``."""
    for name in dir(cls):
        fn = getattr(cls, name)
        if not name.startswith("do_") or not callable(fn) or getattr(fn, "safewrites_request", False):
            continue

        def run(self, *args, _fn=fn, _method=name[3:], **kwargs):
            with request(_method, getattr(self, "path", "") or ""):
                return _fn(self, *args, **kwargs)
        functools.update_wrapper(run, fn)
        run.safewrites_request = True   # type: ignore[attr-defined]
        setattr(cls, name, run)
    return cls


def wsgi(app):
    """A WSGI app with each request it answers said (what it does as it's called; a body it hands back to be read
    later is read outside it)."""
    @functools.wraps(app)
    def run(environ, start_response):
        with request(environ.get("REQUEST_METHOD", ""), environ.get("PATH_INFO", "")):
            return app(environ, start_response)
    return run


class allowed:
    """A write a read may make, of a kind (KINDS), with why: a block (``with allowed("log", "…"):``) or a function
    (``@allowed("cache", "…")``)."""

    def __init__(self, kind: str, why: object):
        """Take the kind of write and why a read may make it: a kind there isn't, or no reason, is refused (ValueError)."""
        if kind not in KINDS:
            raise ValueError(f"allowed({kind!r}, …): not a kind of write a read may make ({', '.join(KINDS)})")
        if not isinstance(why, str) or len(why.strip()) < REASON:
            raise ValueError(f"allowed({kind!r}, …): no reason: say why a read may write this")
        self.said = (kind, why.strip())
        self.tokens: list = []

    def __enter__(self):
        """Let a read make this kind of write, until the block ends."""
        self.tokens.append(_allowed.set((*_allowed.get(), self.said)))
        return self

    def __exit__(self, *exc):
        """Stop letting it: what was allowed before the block is again all that is. An error goes on up."""
        _allowed.reset(self.tokens.pop())
        return False

    def __call__(self, fn):
        """Wrap a function so that, while it runs, a read may make this kind of write."""
        said = self.said

        @functools.wraps(fn)
        def run(*args, **kwargs):
            token = _allowed.set((*_allowed.get(), said))
            try:
                return fn(*args, **kwargs)
            finally:
                _allowed.reset(token)
        return run


def _keep(entry: dict) -> None:
    """One line of what was found, kept (SAFEWRITES_LOG) for whoever reads it after: the guard's own write."""
    where = os.environ.get("SAFEWRITES_LOG")
    if not where:
        return
    _busy.on = True
    try:
        with _lock, open(where, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
    except OSError:
        pass
    finally:
        _busy.on = False


def _breach(what: str, detail: str) -> None:
    now = _request.get() or ("", "")
    entry = {"method": now[0], "path": now[1], "write": what, "detail": detail[:300]}
    with _lock:
        _found.append(entry)
    _keep(entry)
    said = f"{now[0]} {now[1] or '(a request)'} wrote while only reading: {what}" + (f" ({detail[:300]})" if detail else "")
    if strict():
        raise WriteDuringRead(said)
    _busy.on = True
    try:
        log.warning("%s", said)
    finally:
        _busy.on = False


def check(what: str, detail: str = "", process: bool = False) -> None:
    """A write about to be made, said (``process``: a process about to be started): a breach while a read is answered,
    but where it's allowed — a write under "log", "cache" or "scratch", a process under "read"."""
    if getattr(_busy, "on", False) or not reading():
        return
    let = next((said for said in reversed(_allowed.get()) if (said[0] == "read") == process), None)
    if let is None:
        _breach(what, detail)
    elif detail and not process:
        _keep({"allowed": let[0], "why": let[1], "path": detail[:300]})   # (so what checks the data afterwards knows this file was a read's to write)


class writing:
    """A declared writer: a block (``with writing("settings"):``). A read that reaches it is a breach."""

    def __init__(self, name: str):
        """Name the writer, as it's declared."""
        self.name = str(name)

    def __enter__(self):
        """Say the writer is about to write: a breach if a read is being answered."""
        check(f"writer {self.name}")
        return self

    def __exit__(self, *exc):
        """Nothing to undo when the writer's done. An error goes on up."""
        return False


def writes(name: str):
    """A declared writer: a function (``@writes("settings")``). A read that reaches it is a breach."""
    def mark(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            check(f"writer {name}")
            return fn(*args, **kwargs)
        run.safewrites = name   # type: ignore[attr-defined]
        return run
    return mark


def _opened(args: tuple) -> str:
    """The file an "open" event opens to write ("" where it only reads, or is no file: a descriptor, the null device)."""
    path, mode, flags = (*args, None, None, None)[:3]
    if isinstance(path, int) or path is None:
        return ""
    name = os.fsdecode(path) if isinstance(path, (bytes, os.PathLike)) else str(path)
    if name == os.devnull:
        return ""
    if isinstance(mode, str):
        return name if any(c in mode for c in "wax+") else ""
    return name if isinstance(flags, int) and flags & _WRITE_FLAGS else ""


_PYC = re.compile(r"\.py[co](\.\d+)?$")   # (a compiled module, and the name it's written under before it's moved into place)


def _bytecode(path) -> bool:
    """Whether a path is Python's own cache of a module it compiled (__pycache__/<module>.pyc, or that folder): written
    by the interpreter the first time a module is imported, whichever request happens to import it first. Not a write
    of the app's: nothing it keeps changes, and the same code runs with it or without."""
    if isinstance(path, int) or path is None:
        return False
    name = os.fsdecode(path) if isinstance(path, (bytes, os.PathLike)) else str(path)
    head, tail = os.path.split(name.rstrip("/\\"))
    return tail == "__pycache__" or (os.path.basename(head) == "__pycache__" and bool(_PYC.search(tail)))


def _hook(event: str, args: tuple) -> None:
    if event not in EVENTS or getattr(_busy, "on", False):
        return
    now = _request.get()
    if now is None or now[0] not in READS:
        return
    if event in ("open", "os.rename", "os.mkdir", "os.remove") and args and _bytecode(args[0]):
        return
    if event == "open":
        name = _opened(args)
        if name:
            check("a file opened to write", name)
        return
    first = args[0] if args else ""
    if event == "subprocess.Popen" and len(args) > 1 and isinstance(args[1], (list, tuple)):
        first = args[1]   # (the command as it's run, not only its program)
    detail = " ".join(map(str, first)) if isinstance(first, (list, tuple)) else os.fsdecode(first) if isinstance(first, (bytes, os.PathLike)) else str(first)
    check("a process started" if event in _STARTS else event, detail, process=event in _STARTS)


def install() -> None:
    """Every write Python makes is seen from here on (once: an audit hook stays for the life of the process)."""
    global _installed
    with _lock:
        if _installed:
            return
        _installed = True
    sys.addaudithook(_hook)


_SQL_READS = None


def guard_sqlite(connection) -> None:
    """``connection`` (sqlite3) refuses to write while a read is answered: its authorizer says no to anything but
    reading (strict), or says it and lets it go on."""
    import sqlite3
    global _SQL_READS
    if _SQL_READS is None:
        _SQL_READS = frozenset((sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE))
    reads = _SQL_READS

    def says(action, *what):
        if action in reads or not reading() or any(kind != "read" for kind, _ in _allowed.get()):
            return sqlite3.SQLITE_OK
        try:
            _breach("the database written", " ".join(str(w) for w in what if w))
        except WriteDuringRead:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    connection.set_authorizer(says)


def breaches() -> list[dict]:
    """What's been found since the process started: [{"method", "path", "write", "detail"}]."""
    with _lock:
        return list(_found)


def forget() -> None:
    """What's been found, forgotten (tests)."""
    with _lock:
        _found.clear()

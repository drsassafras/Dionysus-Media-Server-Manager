"""Page checks (a shared test from MyStandards: pagechecks): runs pagechecks.js on the pages ../pagechecks.json names, as
part of the project's own tests, each page a test of its own (test_page_<n>_<page>, made from pagechecks.json's own list
of pages, so a page added there is a test without anything else done; and a page the menu reaches that isn't there
fails every page's test: all_pages), passed as soon as its page is done; and one more for what's found of the pages
together (test_pages_together: what the project declares and no page uses). A check is left out only where the
project's callboard.toml says why ([templates.pagechecks.checks] <check> = "<reason>"; all of them: [templates.pagechecks]
opt_out = "<reason>"): left out any other way (pagechecks.json's "probes" or "skip"), it fails. What the checks pass
over on every page is said there too, each with why ([templates.pagechecks.leave_out] "<CSS selector>" = "<reason>").
A copy of the template,
kept in step with it: never edit it here."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import tomllib
import unittest
from collections.abc import Callable

try:   # (run by callboard's Unit Tests: its pinned Playwright, a need not met said as missing, not skipped, and the pages borrowed of the computer's workers)
    from callboard import budget, checks
    from callboard.needs import needs
except ImportError:
    budget = checks = needs = None

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(os.path.dirname(HERE), "pagechecks.json")
ROOT = os.path.dirname(os.path.dirname(HERE))
NAME = "pagechecks"

with open(os.path.join(HERE, "template.toml"), "rb") as _fh:
    CHECKS = tomllib.load(_fh)["checks"]   # (each check and what it checks: the template's own list)


def _leave_out() -> dict:
    """What the checks pass over on every page, and why: callboard.toml's [templates.pagechecks.leave_out]."""
    try:
        with open(os.path.join(ROOT, "callboard.toml"), "rb") as fh:
            got = ((tomllib.load(fh).get("templates") or {}).get(NAME) or {}).get("leave_out")
    except (OSError, tomllib.TOMLDecodeError, AttributeError):
        return {}
    return got if isinstance(got, dict) else {}


def _opt_outs() -> tuple[str | None, dict]:
    """What the project's callboard.toml leaves out, and why: (the whole template's reason, {check: reason})."""
    try:
        with open(os.path.join(ROOT, "callboard.toml"), "rb") as fh:
            got = (tomllib.load(fh).get("templates") or {}).get(NAME) or {}
    except (OSError, tomllib.TOMLDecodeError, AttributeError):
        return None, {}
    if not isinstance(got, dict):
        return None, _needing({})
    reason, said = got.get("opt_out"), got.get("checks")
    return (reason if isinstance(reason, str) or reason is None else ""), _needing(said if isinstance(said, dict) else {})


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


def _plan() -> dict:
    with open(SETTINGS, encoding="utf-8") as fh:
        got = json.load(fh)
    if not isinstance(got, dict):
        raise ValueError("not a JSON object")
    return got


_RAN: dict = {}
TOGETHER = "the pages together"   # (pagechecks.js's own word for its last line of a page: what's found of them all)
TIMEOUT = 1800   # (s: the whole run, every page)


def _run(test: unittest.TestCase, page: int) -> dict:
    """The page's findings, {"findings": […]}, as soon as its page is done (pagechecks.js run once for every test here,
    each reading its own page's), or the test skipped or failed as the run couldn't be made, or failed as its page
    couldn't be checked (its "error": that page's test alone)."""
    if "got" not in _RAN:
        _RAN["got"] = _launch()
    got = _RAN["got"]
    if "pages" in got:
        got = got["pages"](page)
    if got.get("skip"):
        test.skipTest(got["skip"])
    if got.get("fail"):
        test.fail(got["fail"])
    if got.get("error"):   # (this page couldn't be checked: it fails alone, with what was found on it before; the others are checked)
        found = [f["message"] for f in got.get("findings") or [] if isinstance(f, dict) and f.get("severity") == "error"]
        test.fail("\n".join([f"{got.get('label') or 'this page'} couldn't be checked: {got['error']}", *found]))
    return got


def _launch() -> dict:
    env = dict(os.environ)
    try:
        pages = _plan().get("pages")
    except (OSError, ValueError):
        pages = None   # (pagechecks.js says what's wrong with it)
    if needs is not None and checks is not None:
        needs(command="node")()
        folder = checks.own_packages("playwright", ROOT) if pages else ""   # (the project's own, in its root or its dev folder)
        if pages and not folder:   # (none of the project's own: callboard's, at its pin)
            needs(tool="pages")()
            folder, why = checks.packages("pages")
            if folder is None:
                return {"fail": f"the page checks didn't run: {why}"}
        if folder:
            env["NODE_PATH"] = os.pathsep.join(p for p in (os.path.join(folder, "node_modules"), env.get("NODE_PATH", "")) if p)
    elif not shutil.which("node"):
        return {"skip": "the page checks need Node"}
    _, said = _opt_outs()
    left = ",".join(k for k, v in said.items() if isinstance(v, str) and v.strip())
    over = [f"--leave-out={k}" for k, v in _leave_out().items() if isinstance(v, str) and v.strip()]
    # (the pages it draws at once, borrowed of the computer's workers while it runs — callboard's budget.Borrowed: as many
    # as it's told, else the plan's, else pagechecks.js's own guess, but only what's free of the run's other workers and
    # the other runs', who wait for them in turn; each page is several of a browser's processes at work, and drawn
    # beside a whole suite's workers they starved till pages timed out)
    lent = None
    if budget is not None and hasattr(budget, "Borrowed"):
        try:
            asked = int(env.get("PAGECHECKS_WORKERS") or _plan().get("workers") or min(6, max(2, os.cpu_count() or 1)))
        except (OSError, ValueError, TypeError, AttributeError):
            asked = min(6, max(2, os.cpu_count() or 1))
        lent = _Pages(budget.Borrowed(asked), len(pages) if isinstance(pages, list) else 0)
        env["PAGECHECKS_WORKERS"], env["PAGECHECKS_PAGES_FILE"] = str(lent.held.asked), lent.file   # (the most it may draw; how many now)
    # (the last whole run that found nothing, said again where nothing it ran with has changed — what the pages'
    # servers read, the plan, this template's code, the tools: callboard's readset, where it's there to say)
    ran_as = _said(left, over, env) if pages else None
    if ran_as is not None:
        again = _again(ran_as)
        if again is not None:
            if lent is not None:
                lent.close()
            return again
        env = _recording(env)
    try:
        proc = subprocess.Popen(["node", os.path.join(HERE, "pagechecks.js"), SETTINGS, "--stream", *([f"--skip={left}"] if left else []), *over],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=ROOT)
    except BaseException:
        if lent is not None:
            lent.close()
        raise
    stream = _Stream(proc, lent.close if lent is not None else None, ran_as, env.get("CALLBOARD_READS", ""))
    if lent is not None:
        lent.follow(stream)
    return {"pages": stream.page, "stop": lambda: (stream.finish(), _stop(proc))}


KEPT_AS = "pagechecks-clean"   # (the last clean whole run's name in the project's cache: callboard/checks.py's answer_file)


def _node_version() -> str:
    """The Node that runs the checks, as it says ("v22.11.0"); "" where it can't."""
    try:
        return subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=30, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _said(left: str, over: list[str], env: dict) -> list | None:
    """What a run is told and runs with, beside what its servers read (callboard's readset.context): this template's
    files, the plan, what's left out, the Playwright it draws with, Node. None where callboard isn't here to keep it,
    or it can't be known: the run is simply made."""
    if checks is None or os.path.realpath(str(getattr(checks, "ROOT", ""))) != os.path.realpath(ROOT):   # (callboard's cache is its project's)
        return None
    try:
        from callboard import readset
        node = _node_version()
        drawer = next((p for p in env.get("NODE_PATH", "").split(os.pathsep) if p), "")
        files = [(n, os.path.join(HERE, n)) for n in ("pagechecks.js", "test_pagechecks.py", "template.toml")] + [("pagechecks.json", SETTINGS)]
        installs = [os.path.join(drawer, "playwright-core", "package.json"), os.path.join(drawer, "playwright", "package.json")] if drawer else []
        told = sorted((k, v) for k, v in env.items() if k.startswith("PAGECHECKS_") and k not in ("PAGECHECKS_WORKERS", "PAGECHECKS_PAGES_FILE"))
        return readset.context(_plan().get("servers") or {}, files, installs, node, [NAME, left, over, told])
    except (ImportError, AttributeError, OSError, ValueError, subprocess.SubprocessError):
        return None


def _recording(env: dict) -> dict:
    """The run's environment, its servers each saying what they read as it goes (callboard's readset), in a folder of
    its own; as it was where that can't be."""
    try:
        from callboard import readset
        return readset.recording(tempfile.mkdtemp(prefix="pagechecks-reads-"), env)
    except (ImportError, AttributeError, OSError):
        return env


def _again(said: list) -> dict | None:
    """The last whole run that found nothing, where it ran as ``said`` and all its servers read is as it was then (within
    the day; never with callboard --fresh): each page's answer as it was said, nothing drawn. None where there's none."""
    try:
        from callboard import readset
        kept = readset.kept(KEPT_AS, said)
    except (ImportError, AttributeError, OSError, ValueError):
        return None
    answer = (kept or {}).get("answer")
    if not isinstance(answer, dict) or not isinstance(answer.get("done"), dict):
        return None
    done = {int(k): v for k, v in answer["done"].items()}
    return {"pages": lambda i: done.get(i) or {"fail": "the page checks ended with this page not checked"}, "stop": lambda: None}


def _errors(said: dict) -> bool:
    """Whether a page's answer (or the run's) found an error: what fails its test (a warning doesn't)."""
    return any(not isinstance(f, dict) or f.get("severity") == "error" for f in said.get("findings") or [])


def _keep_clean(said: list | None, records: str, done: dict, end: dict | None, started: float) -> None:
    """A whole run with no error on any page (what fails a test here: a warning is said, and said again as it was), kept
    for the next with all its servers read (callboard's readset): only where every server said what it read; an error
    found, a page not checked, or a run cut short, nothing."""
    if said is None or not records or not isinstance(end, dict) or _errors(end) or end.get("fail") or end.get("skip") or end.get("error"):
        return
    try:
        pages = _plan().get("pages") or []
        from callboard import readset
    except (ImportError, OSError, ValueError, AttributeError):
        return
    if any(i not in done or _errors(done[i]) or done[i].get("error") for i in range(len(pages) + 1)):
        return
    got = readset.collect(records)
    if got is None or not readset.covers(got, _plan().get("servers") or {}):
        return
    readset.keep(KEPT_AS, said, got, {"done": {str(k): v for k, v in done.items()}}, started=started)


def _stop(proc: subprocess.Popen) -> None:
    """The run stopped part way: told to (so it stops the servers it started), else, after 10 s, killed."""
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()


def _ended(said: str, err: str) -> dict:
    """What the run's last line says of the run as a whole: {"findings": […]}, or why it couldn't be made."""
    try:
        said_back = json.loads(said)
    except ValueError:
        said_back = None
    if not isinstance(said_back, dict):
        return {"fail": f"the page checks didn't run: {err.strip() or said.strip()}"}
    if said_back.get("error"):
        err = said_back["error"]
        if "playwright" in err.lower() and ("cannot find" in err.lower() or "install" in err.lower()):
            return {"skip": f"the page checks need Playwright: {err}"}
        return {"fail": f"the page checks didn't run: {err}"}
    return said_back


_STARTED: dict[str, str] = {}   # (the run now going: "served", the fingerprint of the files as it started)


class _Stream:
    """pagechecks.js --stream as it runs: each page's findings kept as its line comes ({page, label, findings}), and the
    last line, the run's own, read as _ended reads it."""

    def __init__(self, proc: subprocess.Popen, ended: Callable[[], None] | None = None, said: list | None = None, records: str = "") -> None:
        """``ended``: called once the run has ended (its pages given back to the computer's workers: budget.Borrowed);
        ``said`` and ``records``: what it runs with and where its servers say what they read, for a clean run to be
        kept (_keep_clean)."""
        self.proc, self.done, self.end, self.err, self.kept, self.ended = proc, {}, None, [], False, ended
        self.said, self.records, self.started = said, records, time.time()
        _STARTED["served"] = _served()   # (what the servers are started from, as this run starts: kept with its record)
        self.until = time.monotonic() + TIMEOUT
        self.cond = threading.Condition()
        threading.Thread(target=self._read_err, daemon=True).start()   # (never left full)
        threading.Thread(target=self._read, daemon=True).start()

    def _read_err(self) -> None:
        """What the run says on stderr, kept for what's wrong with it; the pipe closed once it's read to its end (left
        to be closed when it's collected, it's a ResourceWarning in a run that makes every warning one)."""
        err = self.proc.stderr
        if err is None:
            return
        try:
            self.err.extend(err)
        finally:
            err.close()

    def _read(self) -> None:
        last = ""
        try:
            for line in self.proc.stdout or []:
                try:
                    got = json.loads(line)
                except ValueError:
                    got = None
                with self.cond:
                    if isinstance(got, dict) and isinstance(got.get("page"), int) and "findings" in got:
                        self.done[got["page"]] = got
                        self.cond.notify_all()
                        continue
                    if line.strip():
                        last = line
                # (the run's own last line, its whole answer: kept as soon as it's said, never left till the run has ended.
                # A server's program can outlive it — "go run" stopped leaves what it ran, its output still open — and the
                # tests are done by then: a run that ended with them, its record not yet kept, kept nothing)
                if isinstance(got, dict) and ("findings" in got or "error" in got) and self.end is None:
                    self._settle(line)
        finally:   # (however its reading ends, an error in it too: the run settled, never a page waited for to TIMEOUT)
            if self.proc.stdout is not None:
                self.proc.stdout.close()   # (read to its end: closed, as stderr is — _read_err)
            self.proc.wait()
            if self.ended is not None:
                self.ended()
            time.sleep(0.05)   # (what's left of stderr read)
            if self.end is None:
                self._settle(last)

    def _settle(self, last: str) -> None:
        """The run's end as its last line says it (_ended), and the run kept (_keep)."""
        with self.cond:
            self.end = _ended(last, "".join(self.err))
            self.cond.notify_all()
        _keep(self.done, self.end)
        _keep_clean(self.said, self.records, self.done, self.end, self.started)
        if self.records:
            shutil.rmtree(self.records, ignore_errors=True)
        with self.cond:
            self.kept = True
            self.cond.notify_all()

    def finish(self, wait: float = 30.0) -> None:
        """A run whose every page is done, let end by itself (its last line said, and the run kept: _keep) before it's
        stopped; one stopped part way isn't waited for."""
        with self.cond:
            if any(got.get("label") == TOGETHER for got in self.done.values()):
                self.cond.wait_for(lambda: self.kept, wait)

    def page(self, i: int) -> dict:
        with self.cond:
            self.cond.wait_for(lambda: i in self.done or self.end is not None, max(0.0, self.until - time.monotonic()))
            if i in self.done:
                return self.done[i]
            if self.end is None:
                _stop(self.proc)
                return {"fail": f"the page checks didn't finish within {TIMEOUT // 60} minutes"}
            if self.end.get("skip") or self.end.get("fail"):
                return self.end
            return {"fail": "the page checks ended with this page not checked"}


class _Pages:
    """The pages pagechecks.js draws at once, borrowed of the computer's workers (callboard's budget.Borrowed) and said
    to it as the run goes, in a file of its own (PAGECHECKS_PAGES_FILE): every EVERY seconds asked again, as many as
    there are pages not yet done — more as the rest of the run's workers are done, fewer as the pages run out — and
    given back once the run has ended (``close``)."""

    EVERY = 1.0

    def __init__(self, held, total: int) -> None:
        self.held, self.total, self.over = held, total, threading.Event()
        self.folder = tempfile.mkdtemp(prefix="pagechecks-pages-")
        self.file = os.path.join(self.folder, "pages")
        self._say(held.count)

    def _say(self, n: int) -> None:
        """How many it may draw now, written whole (never read half written)."""
        try:
            with open(self.file + ".new", "w", encoding="utf-8") as fh:
                fh.write(str(n))
            os.replace(self.file + ".new", self.file)
        except OSError:
            pass   # (its folder gone: the run's over)

    def follow(self, stream: _Stream) -> None:
        """Asked again as the run's pages are done, till it ends (a callboard with no asking again: what it has at the start)."""
        again = getattr(self.held, "again", None)
        if not callable(again):
            return

        def lend() -> None:
            while not self.over.wait(self.EVERY):
                with stream.cond:
                    done = sum(1 for k in stream.done if k < self.total)
                got = again(max(1, self.total - done))
                if isinstance(got, int):
                    self._say(got)
        threading.Thread(target=lend, name="pages", daemon=True).start()

    def close(self) -> None:
        """The run over: the pages given back, the file gone."""
        self.over.set()
        self.held.close()
        shutil.rmtree(self.folder, ignore_errors=True)


def _record_file() -> str:
    """Where a whole run's record is kept, for what reads it afterwards (callboard's Web Security: its page of how each
    page stands): $PAGECHECKS_RECORD, else, run by callboard, where it keeps the project's (callboard/websecurity.py's
    record_file); "" where there's nowhere (run by hand: nothing is kept)."""
    named = os.environ.get("PAGECHECKS_RECORD", "")
    if named or checks is None:
        return named
    try:
        from callboard import websecurity
    except ImportError:
        return ""
    return websecurity.record_file(ROOT)


def _served() -> str:
    """A fingerprint of what the pages are served from, as the files stand now (callboard/websecurity.py's served): kept
    with the run, so what reads the record afterwards can tell a run drawn from other code than there is by then. ""
    where callboard isn't here to say."""
    if checks is None:
        return ""
    try:
        from callboard import websecurity
        return str(websecurity.served(ROOT))
    except (ImportError, AttributeError, OSError):
        return ""


def _keep(done: dict, end: dict | None) -> None:
    """A run that checked every page, kept whole (_record_file): when, the checks the project leaves out, each page (its
    label, its address, its server, what was found on it, what was heard of its security: the headers' policies, what
    they let in, what was used, what was blocked, its cookies, what a foreign request was answered), what was found of
    the pages together, and what the project declares and what was used of it. A run cut short keeps nothing: the last
    whole one stands."""
    where = _record_file()
    if not where or not isinstance(end, dict) or "findings" not in end:
        return
    try:
        pages = _plan().get("pages") or []
    except (OSError, ValueError, AttributeError):
        return
    if any(i not in done for i in range(len(pages))):
        return
    whole = end.get("security")
    if not isinstance(whole, dict):
        whole = {}
    out = {"template": NAME, "at": time.time(), "served": _STARTED.get("served", ""), "left_out": {k: v for k, v in _opt_outs()[1].items() if isinstance(v, str)},
           "pages": [{"label": done[i].get("label", ""), "path": str(job.get("path") or job.get("url") or "") if isinstance(job, dict) else "",
                      "server": str(job.get("server") or "") if isinstance(job, dict) else "",
                      "findings": done[i].get("findings") or [], "security": done[i].get("security")} for i, job in enumerate(pages)],
           "together": (done.get(len(pages)) or {}).get("findings") or [],
           "declared": whole.get("declared"), "used": whole.get("used") or [], "routes": whole.get("routes") or []}
    try:
        os.makedirs(os.path.dirname(where) or ".", exist_ok=True)
        with open(where + ".part", "w", encoding="utf-8") as fh:
            json.dump(out, fh)
        os.replace(where + ".part", where)
    except OSError:
        pass   # (nowhere to keep it: the tests' own answer is the same)


def _ready(test: unittest.TestCase) -> dict:
    """What every test here asks first: what the project leaves out said with why, and a plan that can be used (the
    plan, read); else the test skipped or failed with what to do."""
    reason, said = _opt_outs()
    if isinstance(reason, str) and reason.strip():
        test.skipTest(f"opted out in callboard.toml: {reason.strip()}")
    for name, why in said.items():
        if not (isinstance(why, str) and why.strip()):
            test.fail(f"callboard.toml [templates.{NAME}.checks] {name}: left out with no reason: say why")
    for what, why in _leave_out().items():
        if not (isinstance(why, str) and why.strip()):
            test.fail(f"callboard.toml [templates.{NAME}.leave_out] {what}: passed over with no reason: say why")
    if not os.path.isfile(SETTINGS):
        test.fail(f"no {os.path.relpath(SETTINGS, ROOT)}: name the pages to check there, or opt out in callboard.toml "
                  f"([templates.{NAME}] opt_out = \"<why>\")")
    try:
        plan = _plan()
    except (OSError, ValueError) as e:
        raise test.failureException(f"{os.path.relpath(SETTINGS, ROOT)}: {e}") from e
    only, skip = plan.get("probes"), plan.get("skip") or []
    for name in CHECKS:
        if name in said:
            continue
        if (isinstance(only, list) and name not in only) or name in skip:
            test.fail(f"{os.path.relpath(SETTINGS, ROOT)} leaves {name} out ({'skip' if name in skip else 'probes'}) with no reason: "
                      f"say why in callboard.toml [templates.{NAME}.checks] {name} = \"<why>\", or let it run")
    if not plan.get("pages"):
        test.fail(f"{os.path.relpath(SETTINGS, ROOT)} names no pages: name them, or opt out in callboard.toml "
                  f"([templates.{NAME}] opt_out = \"<why>\")")
    return plan


def _page(i: int, label: str):
    def test(self):
        _ready(self)
        errors = [f["message"] for f in _run(self, i).get("findings", []) if f.get("severity") == "error"]
        self.assertEqual(errors, [], "\n".join(errors))   # (a warning is said by callboard, never here)
    test.__doc__ = f"Every page check on {label}: an error found fails; a warning is said by callboard, never here."
    return test


def _together(i: int):
    def test(self):
        _ready(self)
        errors = [f["message"] for f in _run(self, i).get("findings", []) if f.get("severity") == "error"]
        self.assertEqual(errors, [], "\n".join(errors))
    test.__doc__ = "What's found of the pages together (what the project declares and no page uses): an error found fails."
    return test


def _plan_test(self):
    """What the project leaves out says why, and pagechecks.json names the pages: a test of its own, so it's said where
    there's no page to test."""
    _ready(self)


def _left_out(name: str, why: str):
    def test(self):
        self.skipTest(f"opted out in callboard.toml: {why.strip()}")   # (the rest said by test_00_plan)
    test.__doc__ = CHECKS.get(name, name)
    return test


class PageChecks(unittest.TestCase):
    """The page checks on the project's pages, a test each, in the order pagechecks.json names them; and a check the
    project leaves out, a test skipped with why."""

    # (callboard's test runner gives this class a worker of its own, from the start: one run of every page is minutes,
    # and dealt a share of the suite as any other class it was the last thing left running, the rest of it done)
    own_worker = "one run of pagechecks.js checks every page, for minutes: on a worker of its own it runs beside the rest"

    @classmethod
    def setUpClass(cls):
        """One run of pagechecks.js for the whole class (every test reads its own page's findings from it, as the run
        says them, a page at a time), so the class is set up once: a runner that shares tests out keeps a class with
        setUpClass together. Without it, each test went to a worker of its own, and each worker drew every page in a
        Chromium of its own, all at once, till a page timed out under the load (page.reload: Timeout 30000ms
        exceeded)."""
        super().setUpClass()
        _RAN.clear()

    @classmethod
    def tearDownClass(cls):
        """The run stopped, where it's still going (only some of the pages' tests run)."""
        if callable(_RAN.get("got", {}).get("stop")):
            _RAN["got"]["stop"]()
        _RAN.clear()
        super().tearDownClass()


def make_tests() -> None:
    """The class's tests, made from what pagechecks.json and callboard.toml say now: a page's test for each page named
    (test_page_<n>_<page>, numbered so a runner that sorts them by name runs them in the plan's order, the order the
    run checks them in), the plan's own test, and a skipped test for each check left out."""
    for k in [k for k in vars(PageChecks) if k.startswith("test_")]:
        delattr(PageChecks, k)
    PageChecks.test_00_plan = _plan_test  # type: ignore[attr-defined]
    try:
        pages = _plan().get("pages")
    except (OSError, ValueError, AttributeError):
        pages = None
    pages = pages if isinstance(pages, list) else []
    width = len(str(len(pages)))
    for i, job in enumerate(pages):
        label = str((job.get("label") or job.get("url") or job.get("path") or "") if isinstance(job, dict) else "")
        slug = re.sub(r"[^0-9a-z]+", "_", label.lower()).strip("_") or "page"
        setattr(PageChecks, f"test_page_{i + 1:0{width}d}_{slug}", _page(i, label))
    if pages:
        PageChecks.test_pages_together = _together(len(pages))  # type: ignore[attr-defined]
    whole, each = _opt_outs()
    for name, why in ({} if isinstance(whole, str) and whole.strip() else each).items():   # (the whole of it left out: no check is one by one)
        if isinstance(why, str) and why.strip():
            setattr(PageChecks, f"test_left_out_{name}", _left_out(name, why))


make_tests()


if __name__ == "__main__":
    unittest.main()

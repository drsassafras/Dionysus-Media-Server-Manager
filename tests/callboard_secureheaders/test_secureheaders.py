"""Secure headers (a shared library from MyStandards: secureheaders): the project held to sending every response's
headers through the one library, as part of the project's own tests, each check a test of its own (test_<check>), and
the library's own tests with them (the copy works here as it does everywhere). ../secureheaders.json says what's this
project's:

    {"code": ["app/**/*.py", "app/web/*.html"],              the app's code (globs): everything that could answer a request
     "runtime": {"app": ["secureheaders.py"]},               the app's own copy of the library: what it runs
     "allow": {"img": {"data:": "the tab icon"},             what the server's headers let in, each with why: by kind (script,
               "policies": {"app": "the icons' markup"},     style, img, font, connect, media, manifest, worker, form, policies,
               "features": {"clipboard-write":               features), a source, a Trusted Types policy's name or a browser
                   {"why": "…", "used": "…"}}}}              feature. {"why", "used"}: where it's used, for one the page checks
                                                             can't reach (they hold the rest to being used: nothing_spare)

A check is left out only where the project's callboard.toml says why ([templates.secureheaders.checks] <check> =
"<reason>"; all of them, a project that serves nothing: [templates.secureheaders] opt_out = "<reason>"). What a browser
is sent is checked where it's drawn, by the page checks. A copy of the template, kept in step with it: never edit it
here."""

import glob
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(os.path.dirname(HERE), "secureheaders.json")
ROOT = os.path.dirname(os.path.dirname(HERE))
NAME = "secureheaders"


def _engine(name: str) -> str:
    """The library file these tests load: the app's own copy, where ../secureheaders.json's "runtime" names one that's
    this copy byte for byte (the code the app runs: what the tests reach of it is counted where it runs, by a coverage
    tool that goes by file), else this copy."""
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


_spec = importlib.util.spec_from_file_location("callboard_secureheaders_engine", _engine("secureheaders.py"))   # (the app's own copy, where it's this one)
assert _spec is not None and _spec.loader is not None, "secureheaders.py, beside this test, can't be loaded"
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)

with open(os.path.join(HERE, "template.toml"), "rb") as _fh:
    CHECKS = tomllib.load(_fh)["checks"]   # (each check and what it checks: the template's own list)

# The headers that are the library's to send: named in quotes anywhere else, one is being set a second way
OWNED = ("Content-Security-Policy", "Content-Security-Policy-Report-Only", "X-Frame-Options", "X-Content-Type-Options",
         "Referrer-Policy", "Cross-Origin-Opener-Policy", "Cross-Origin-Embedder-Policy", "Cross-Origin-Resource-Policy",
         "Permissions-Policy", "X-Permitted-Cross-Domain-Policies", "Origin-Agent-Cluster", "Integrity-Policy",
         "Integrity-Policy-Report-Only", "X-DNS-Prefetch-Control")
_OWNED = "|".join(map(re.escape, OWNED))
_NAMED = re.compile(r"""(["'`])(""" + _OWNED + r""")\1|http-equiv\s*=\s*["']?(""" + _OWNED + ")", re.I)
# What answers a request, by the kind of file: a Python handler, a Go one, a Node one
_ANSWERS = {".py": re.compile(r"\.send_response\(|\bstart_response\("), ".go": re.compile(r"\bhttp\.ResponseWriter\b"),
            ".js": re.compile(r"\.writeHead\("), ".mjs": re.compile(r"\.writeHead\("), ".ts": re.compile(r"\.writeHead\(")}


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
    """../secureheaders.json as read (the test failed where it can't be, or names no code)."""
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
    """The app's own copy's files, as paths: the one place a security header is named."""
    said = plan.get("runtime")
    return {os.path.abspath(os.path.join(root, folder, name)) for folder, files in (said.items() if isinstance(said, dict) else ()) for name in files}


_TESTS = re.compile(r"(^test_.*\.py|_test\.(go|py)|\.test\.[cm]?[jt]s)$")   # (a test reads a header by its name: no server of the app's)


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


def runtime_copy(root: str, plan: dict) -> list[str]:
    """Each file of the app's own copy that isn't this copy's, file for file ([] where they're one)."""
    said = plan.get("runtime")
    if not isinstance(said, dict) or not said:
        return [f"{os.path.relpath(SETTINGS, ROOT)}: \"runtime\" doesn't say where the app's own copy of the library is ({{\"<folder>\": [\"secureheaders.py\"]}})"]
    out = []
    for folder, files in said.items():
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
    return out


def only_source(root: str, plan: dict) -> list[str]:
    """Each place the app's code names a security header itself (in quotes, or a <meta http-equiv>), where the library's
    copy is the one place that does."""
    code = _code(root, plan)
    if not code:
        return [f"{os.path.relpath(SETTINGS, ROOT)}: \"code\" names none of the app's code (globs from the project's folder)"]
    out, others = [], _other_copies(root)
    for path, text in code.items():
        if path in others:   # (another shared library's copy: held to the shared one by its own tests)
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for m in _NAMED.finditer(line):
                out.append(f"{path}:{n}: {m.group(2) or m.group(3)} is named here: the library sends it (secureheaders.headers), and nothing else does")
    return out


def _other_copies(root: str) -> set[str]:
    """The app's copies of the other shared libraries (each tests/<library>.json's "runtime", beside this one's), as
    paths from the project's folder: a library that's handed a request and passes it on (safewrites' Middleware)
    answers none itself, and its copy is held to the shared one, file for file, by that library's own tests."""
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


def every_server(root: str, plan: dict) -> list[str]:
    """Each file of the app's code that answers a request and never asks the library for its headers."""
    out, others = [], _other_copies(root)
    for path, text in _code(root, plan).items():
        answers = _ANSWERS.get(os.path.splitext(path)[1])
        if path in others:
            continue
        if answers and answers.search(text) and "secureheaders" not in text:
            out.append(f"{path}: answers requests, and never asks secureheaders for their headers")
    return out


# A Trusted Types policy as the code makes it: createPolicy("<name>", {createHTML: …, createScriptURL: …}). What each
# of its makers lets through is read from how it's written: one that hands back what it was handed (s => s) passes any
# string, so the browser's guard only says where HTML is set, never what; one with anything more to it checks.
_POLICY = re.compile(r"""createPolicy\(\s*\\?(["'])([\w.#-]+)\\?\1\s*,\s*\{""")
_MAKER = re.compile(r"\b(createHTML|createScriptURL|createScript)\b\s*(?::\s*(?:async\s+)?(?:function\b[^(]*)?|(?=\())")
_PASSES = re.compile(r"\(?\s*(\w+)\s*\)?\s*(?:=>\s*(?:\1\b(?!\s*[.(\[+?])|\{\s*return\s+\1\s*;?\s*\})|\{\s*return\s+\1\s*;?\s*\})")


def policies(root: str, plan: dict) -> list[dict]:
    """Each Trusted Types policy the app's code makes: {"path", "line", "name", "makes": [{"kind": createHTML,
    createScript or createScriptURL, "any": whether it passes any string it's handed}]}, as they're found."""
    out = []
    for path, text in _code(root, plan).items():
        for m in _POLICY.finditer(text):
            depth, end = 1, m.end()
            while end < len(text) and depth and end - m.end() < 4000:   # (the policy's own braces, to where they close)
                depth += {"{": 1, "}": -1}.get(text[end], 0)
                end += 1
            body, makes = text[m.end():end], []
            for k in _MAKER.finditer(body):
                makes.append({"kind": k.group(1), "any": bool(_PASSES.match(body, k.end())), "strict": bool(re.match(r"\s*strictHTML\b(?!\s*\()", body[k.end():]))})
            out.append({"path": path, "line": text.count("\n", 0, m.start()) + 1, "name": m.group(2), "makes": makes})
    return out


def policies_listed(root: str, plan: dict) -> list[str]:
    """Each Trusted Types policy the code makes that isn't declared ("allow" "policies"), and each that passes any
    string it's handed without its declaration saying what it's handed ("takes")."""
    where = os.path.relpath(SETTINGS, ROOT)
    allow = plan.get("allow")
    got = allow.get("policies") if isinstance(allow, dict) else None
    said: dict = got if isinstance(got, dict) else {}
    out, told = [], set()
    for made in policies(root, plan):
        at, name = f"{made['path']}:{made['line']}", made["name"]
        if name not in said:
            out.append(f"{at}: makes the Trusted Types policy \"{name}\", which isn't declared: {where} \"allow\" \"policies\", with why")
            continue
        loose = [k["kind"] for k in made["makes"] if k["any"]]
        takes = said[name].get("takes") if isinstance(said[name], dict) else None
        if loose and name not in told and (not isinstance(takes, str) or len(takes.strip()) < REASON):
            told.add(name)
            out.append(f"{at}: the policy \"{name}\" passes any string it's handed ({', '.join(loose)}), so nothing filters what goes through it: "
                       f"say what it's only ever handed ({where} \"allow\" \"policies\" \"{name}\": {{\"why\": …, \"takes\": …}}), or have it check")
    return out


def policies_strict(root: str, plan: dict) -> list[str]:
    """Each Trusted Types policy the code makes whose createHTML isn't the library's own (secureheaders.STRICT_HTML:
    {createHTML: strictHTML}, the function word for word in the same file — or written into it from STRICT_HTML, by a
    Python page that writes its script)."""
    want, out, code = re.sub(r"\s+", "", lib.STRICT_HTML), [], _code(root, plan)
    for made in policies(root, plan):
        at, name, text = f"{made['path']}:{made['line']}", made["name"], code.get(made["path"], "")
        for k in made["makes"]:
            if k["kind"] != "createHTML":
                continue
            if not k["strict"]:
                out.append(f"{at}: the policy \"{name}\" hands the page HTML through a createHTML of its own: every policy's is the library's "
                           f"(createHTML: strictHTML, secureheaders.STRICT_HTML), which refuses HTML that could run a script")
            elif want not in re.sub(r"\s+", "", text) and not (made["path"].endswith(".py") and "STRICT_HTML" in text):
                out.append(f"{at}: the policy \"{name}\" names strictHTML, but the function in this file isn't the library's word for word (secureheaders.STRICT_HTML)")
    return out


KINDS = ("script", "style", "img", "font", "connect", "media", "manifest", "worker", "form", "policies", "features")
REASON = 12   # (letters: fewer isn't a reason)


def allowances_explained(root: str, plan: dict) -> list[str]:
    """Each thing the project declares it lets in ("allow") that doesn't say why, or isn't something the standard
    could let in at all; and a project that declares nothing."""
    where = os.path.relpath(SETTINGS, ROOT)
    allow = plan.get("allow")
    if not isinstance(allow, dict):
        return [f"{where}: \"allow\" isn't there: declare what the server's headers let in, each with why ({{}} for a server that lets nothing in)"]
    out = []
    for kind, said in allow.items():
        if kind not in KINDS or not isinstance(said, dict):
            out.append(f"{where}: \"allow\" {kind}: not a kind of thing to let in ({', '.join(KINDS)}), each {{what: why}}")
            continue
        for what, v in said.items():
            why = v.get("why") if isinstance(v, dict) else v
            more = {"why", "used", "takes"} if kind == "policies" else {"why", "used"}   # (a policy: what it's only ever handed, too)
            if isinstance(v, dict) and (set(v) - more or any(not isinstance(v.get(k, "x"), str) or not str(v.get(k, "x")).strip() for k in ("used", "takes"))):
                out.append(f"{where}: \"allow\" {kind} {what}: {{\"why\": …, \"used\": where it's used{', \"takes\": what it\'s handed' if kind == 'policies' else ''}}}, and nothing else")
            if not isinstance(why, str) or len(why.strip()) < REASON:
                out.append(f"{where}: \"allow\" {kind} {what}: no reason: say why the server lets it in")
            try:   # (and it's something the standard takes: the library builds it)
                if kind == "features":
                    lib.permissions([what])
                elif kind == "policies":
                    lib.csp(policies=[what])
                elif kind == "form":
                    lib.csp(form=what)
                else:
                    lib.csp(**{kind: [what]})
            except ValueError as e:
                out.append(f"{where}: \"allow\" {kind} {what}: {e}")
    return out


# What a secret looks like where it's written down: the shapes the services give theirs, a private key's first line, a
# password in an address, and a long mixed value given to a name that says it's one.
_SECRETS = [("a private key", re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")),
            ("an AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
            ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b")),
            ("a Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
            ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
            ("a Stripe live key", re.compile(r"\b[sr]k_live_[0-9A-Za-z]{20,}")),
            ("an API key (sk-…)", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{32,}")),
            ("a signed token (JWT)", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
            ("a password in an address", re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@'\"<>{}$%]+:[^/\s:@'\"<>{}$%*]{6,}@[A-Za-z0-9.-]+"))]
_SECRET_GIVEN = re.compile(r"""(?i)\b[a-z0-9_]*(?:password|passwd|secret|api_?key|token|private_?key)\b["']?\s*[:=]\s*["']([A-Za-z0-9+/_=-]{20,})["']""")


def _kept(root: str) -> list[str]:
    """The files the project keeps (git's: tracked, and new ones it doesn't ignore), as paths from its folder; every
    file under it where it isn't a git checkout."""
    try:
        got = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root, capture_output=True, timeout=60)
        if got.returncode == 0:
            return sorted(p for p in got.stdout.decode("utf-8", "replace").split("\0") if p)
    except (OSError, subprocess.SubprocessError):
        pass
    out = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__")]
        out += [os.path.relpath(os.path.join(folder, f), root).replace(os.sep, "/") for f in files]
    return sorted(out)


def no_secrets_committed(root: str, plan: dict) -> list[str]:
    """Each secret written into a file the project keeps: a private key, a token in the shape a service gives its
    own, a password in an address, a long mixed value given to a name that says it's a secret. One that's no secret
    (a key made for a test, that guards nothing) is declared with why: "secrets": {"<path>": "<why>"}."""
    got = plan.get("secrets")
    said: dict = got if isinstance(got, dict) else {}
    out = [f"{os.path.relpath(SETTINGS, ROOT)}: \"secrets\" {path}: declared with no reason: say why it's no secret" for path, why in said.items() if not (isinstance(why, str) and why.strip())]
    seen = set()
    for path in _kept(root):
        full = os.path.join(root, path)
        try:
            if not os.path.isfile(full) or os.path.getsize(full) > 2_000_000:
                continue
            with open(full, "rb") as fh:
                raw = fh.read()
        except OSError:
            continue
        if b"\0" in raw[:8000]:   # (not text)
            continue
        for n, line in enumerate(raw.decode("utf-8", "replace").splitlines(), 1):
            what = next((name for name, shape in _SECRETS if shape.search(line)), "")
            if not what:
                m = _SECRET_GIVEN.search(line)
                v = m.group(1) if m else ""
                if v and len(set(v)) >= 12 and re.search(r"[a-z]", v) and re.search(r"[A-Z]", v) and re.search(r"\d", v):
                    what = "a secret's value"
            if what:
                seen.add(path)
                if path not in said:
                    out.append(f"{path}:{n}: {what} is written here: a secret is never kept with the code (read it from the environment or a file "
                               f"outside the project), and one already kept is changed where it's used, since git remembers it")
    out += [f"{os.path.relpath(SETTINGS, ROOT)}: \"secrets\" {path}: nothing that looks like a secret is there any more: take it out" for path in said if path not in seen]
    return out


def _declared_finds(root: str, plan: dict, key: str, find, reason: str, found: tuple[str, str, str], gone: str) -> list[str]:
    """What a check of the app's code finds that its file doesn't declare, with why (``key`` in ../secureheaders.json:
    {"<path>": "<why>"}): each line ``find`` names (find(path, lines, i): what's there, or ""), said as ``found``
    (what it is, what to do instead, what a declaration says); a declaration with no reason (``reason``: what it
    should say); and one of a file where nothing is found any more (``gone``). Comments are passed over."""
    where = os.path.relpath(SETTINGS, ROOT)
    got = plan.get(key)
    said: dict = got if isinstance(got, dict) else {}
    out = [f"{where}: \"{key}\" {path}: declared with no reason: say {reason}" for path, why in said.items() if not (isinstance(why, str) and why.strip())]
    seen = set()
    for path, text in _code(root, plan).items():
        lines = text.splitlines()
        for i, line in enumerate(lines):
            how = "" if _COMMENT.match(line) else find(path, lines, i)
            if not how:
                continue
            seen.add(path)
            if path not in said:
                out.append(f"{path}:{i + 1}: {found[0]} here ({how}): {found[1]}, or declare the file with {found[2]} (\"{key}\" in {where})")
    out += [f"{where}: \"{key}\" {path}: {gone}: take it out" for path in said if path not in seen]
    return out


# Where a command line is handed to a shell to read: the shell splits it, so whatever is in its text runs as written.
# Python's shell=True, os.system and os.popen, subprocess.getoutput; a shell named with -c in any language (sh, bash,
# zsh, dash, ksh, cmd /c, powershell -Command); Node's exec and execSync, and shell: true.
_SHELL_NAME = r"""["'](?:/(?:usr/)?bin/)?(?:sh|bash|zsh|dash|ksh)["']\s*,\s*["']-[a-z]*c["']"""
_SHELLS = [("shell=True", re.compile(r"\bshell\s*=\s*True\b")), ("os.system", re.compile(r"\bos\.(?:system|popen)\s*\(")),
           ("subprocess.getoutput", re.compile(r"\bsubprocess\.get(?:status)?output\s*\(")),
           ("a shell's -c", re.compile(_SHELL_NAME)), ("cmd /c", re.compile(r"""["']cmd(?:\.exe)?["']\s*,\s*["']/[cC]["']""")),
           ("powershell -Command", re.compile(r"""(?i)["'](?:powershell|pwsh)(?:\.exe)?["']\s*,[^\n]*["']-c(?:ommand)?["']""")),
           ("execSync", re.compile(r"\bexecSync\s*\(|\bchild_process\b[^\n]*\.exec\s*\(")), ("shell: true", re.compile(r"\bshell\s*:\s*true\b"))]
_COMMENT = re.compile(r"^\s*(?:#|//|\*|/\*)")


def shells_declared(root: str, plan: dict) -> list[str]:
    """Each file of the app's code that hands a command line to a shell, and isn't declared with where that line's
    text comes from ("shells": {"<path>": "<what the text is made of, and why no request can put words in it>"}):
    a shell runs whatever its text says, so a value from a request that reached it would be a command of the
    sender's. One declared that runs no shell any more is said too."""
    return _declared_finds(root, plan, "shells", lambda path, lines, i: next((name for name, shape in _SHELLS if shape.search(lines[i])), ""),
                           "what the command line is made of",
                           ("a command line is handed to a shell", "run the program itself with its arguments as a list", "what the line's text is made of"),
                           "no command line is handed to a shell there any more")


# Where code is made, or an object rebuilt, from data: whatever the data says then runs, so data a sender wrote must
# never reach one. Python's eval, exec and compile (not re.compile, not ast.literal_eval, not a function of the app's own
# named so), pickle, marshal, shelve and dill's loading, and yaml's load without the safe loader; JavaScript's eval and
# new Function. Each is looked for only in the language it's of (name, the kinds of file, its shape): Go has none of
# them, and a Go func compile, or a call of one, is the app's own.
_PY = (".py",)
_SCRIPT = (".js", ".mjs", ".cjs", ".ts", ".html", ".htm")
_EVALS = [("eval", _PY + _SCRIPT, re.compile(r"(?<![\w$])eval\s*\(")), ("exec", _PY, re.compile(r"(?<![\w.$])exec\s*\(")),
          ("compile", _PY, re.compile(r"(?<![\w.$])(?<!def )compile\s*\(\s*[^)\s]")),
          ("pickle", _PY, re.compile(r"\b(?:c?[Pp]ickle|_pickle|dill)\.(?:loads?|Unpickler)\b")), ("marshal", _PY, re.compile(r"\bmarshal\.loads?\s*\(")),
          ("shelve", _PY, re.compile(r"\bshelve\.open\s*\(")), ("new Function", _SCRIPT, re.compile(r"\bnew\s+Function\s*\("))]
_YAML = re.compile(r"\byaml\.(?:load|load_all|full_load|full_load_all|unsafe_load|unsafe_load_all)\s*\(")
_YAML_SAFE = re.compile(r"\b(?:C?Safe|Base)Loader\b")


def _made_from_data(path: str, lines: list[str], i: int) -> str:
    line = lines[i]
    how = next((name for name, kinds, shape in _EVALS if path.endswith(kinds) and shape.search(line)), "")
    if not how and path.endswith(_PY) and _YAML.search(line) and not _YAML_SAFE.search(line):
        how = "yaml.load without the safe loader"
    return how


def no_code_from_data(root: str, plan: dict) -> list[str]:
    """Each file of the app's code that makes code, or rebuilds an object, from data (eval, exec, compile, pickle,
    marshal, shelve, yaml.load without the safe loader, new Function), and isn't declared with what that data is and
    why no sender can write it ("evals": {"<path>": "<why>"}): whatever is in the data runs. One declared that does
    none of it any more is said too."""
    return _declared_finds(root, plan, "evals", _made_from_data, "what the data is and who writes it",
                           ("code or an object is made from data", "read the data as data (json, yaml.safe_load, ast.literal_eval)",
                            "what the data is and why no sender writes it"),
                           "nothing is made from data there any more")


# Text joined or formatted into something another reader parses as code (json_by_encoder, queries_parameterized,
# templates_fixed): a value with a quote in it ends the string it's put in, and what follows is the sender's. Joining:
# an f-string, % or .format after a string, + beside one, a template literal's ${…}, Go's Sprintf.
_JOINED = re.compile(r"""["'`]\s*(?:%\s*[(\w]|\.format\(|\+)|\+\s*[rRbBuU]?["'`]|\$\{|\bSprintf\(""")


def _joined(line: str, at: int) -> bool:
    """Whether the string literal that starts at ``at`` in ``line`` is joined or formatted with something: an f-string
    (Python), or a join from it on."""
    head = line[max(0, at - 2):at + 1]
    return bool(re.search(r"(?i)(?<![\w])(?:f|rf|fr)[\"']$", head) or line[:at].rstrip().endswith("Sprintf(") or _JOINED.search(line, max(0, at - 3)))


# JSON made by hand: a string literal that starts as a JSON object does, with its first key ({"name": or [{"name":,
# an f-string's {{"name":), joined. json.dumps, json.Marshal and JSON.stringify quote each value; joining quotes none.
_JSON_START = re.compile(r"""(?:\b(?:[fF][rR]?|[rR][fF]))?(["'`])\s*(?:\[\s*)?\{\{?\s*\\?"[\w$ -]*\\?"\s*:""")


def _json_by_hand(path: str, lines: list[str], i: int) -> str:
    line = lines[i]
    return next(("JSON made by joining strings" for m in _JSON_START.finditer(line) if _joined(line, m.start(1))), "")


def json_by_encoder(root: str, plan: dict) -> list[str]:
    """Each line of the app's code that makes JSON by joining or formatting strings (a literal that starts as JSON's
    object does, {"name":, joined with an f-string, %, .format, +, ${…} or Sprintf), not by the language's
    encoder (json.dumps, json.Marshal, JSON.stringify), which quotes each value; but a file declared with what's put
    in and why it can't end a string ("hand_built": {"<path>": "<why>"}). One declared that builds none any more is
    said too."""
    return _declared_finds(root, plan, "hand_built", _json_by_hand, "what's put in and why it can't end a string",
                           ("JSON is made by joining strings", "make it with the encoder (json.dumps, json.Marshal, JSON.stringify), which quotes each value",
                            "what's put in and why no value of it can end a string"),
                           "no JSON is made by joining strings there any more")


# A database query in a string literal (SELECT … FROM, INSERT INTO, UPDATE … SET, DELETE FROM and the like), joined:
# the value is read as SQL. Placeholders (?, %s, $1, :name) with the values handed beside the query are read as values.
_SQL = re.compile(r"""(?i)(["'`])[^"'`\n]{0,80}?\b(?:select\b[^"'`\n]{0,200}?\bfrom|insert\s+(?:or\s+\w+\s+)?into|update\s+[\w."\[\]]+\s+set|delete\s+from|replace\s+into|(?:create|drop|alter)\s+table)\b""")


def _query_joined(path: str, lines: list[str], i: int) -> str:
    line = lines[i]
    return next(("a query made by joining strings" for m in _SQL.finditer(line) if _joined(line, m.start(1))), "")


def queries_parameterized(root: str, plan: dict) -> list[str]:
    """Each line of the app's code that makes a database query by joining or formatting strings (a literal with
    SELECT … FROM, INSERT INTO, UPDATE … SET, DELETE FROM, CREATE, DROP or ALTER TABLE in it, joined), not with
    placeholders and the values handed beside it; but a file declared with what's put in and why no request can
    reach it ("queries": {"<path>": "<why>"}). One declared that joins none any more is said too."""
    return _declared_finds(root, plan, "queries", _query_joined, "what's put in the query and why no request can reach it",
                           ("a database query is made by joining strings", "use placeholders (?, %s, $1) and hand the values beside the query",
                            "what's put in the query and why no request can reach it"),
                           "no query is made by joining strings there any more")


# Where a template is made from text (templates_fixed): Jinja's and Mako's Template and from_string, Flask's
# render_template_string; Go's text/template and html/template Parse; lodash's template, Handlebars' and pug's compile,
# ejs's, Mustache's and nunjucks' render from text. Python's string.Template runs nothing, so it's looked for only in a
# file that uses Jinja or Mako; Go's Parse only in a file that imports a template package.
_TEMPLATE_MADE = [(_PY, re.compile(r"\b(?:jinja2\.|mako\.template\.)?Template\s*\("), re.compile(r"\b(?:jinja2|mako)\b")),
                  (_PY, re.compile(r"\.from_string\s*\(|\brender_template_string\s*\("), None),
                  ((".go",), re.compile(r"\.Parse\s*\("), re.compile(r'"(?:text|html)/template"')),
                  (_SCRIPT, re.compile(r"\b(?:_|lodash)\.template\s*\(|\bHandlebars\.compile\s*\(|\bpug\.(?:compile|render)\s*\(|\b(?:ejs|Mustache)\.render\s*\(|\bnunjucks\.renderString\s*\("), None)]
_BUILT = re.compile(r"""^\s*(?:(?i:f|rf|fr)["']|fmt\.Sprintf\(|`[^`]*\$\{)""")


def _template_built(path: str, lines: list[str], i: int) -> str:
    line = lines[i]
    for kinds, made, uses in _TEMPLATE_MADE:
        if not path.endswith(kinds) or not made.search(line):
            continue
        if uses is not None and not any(uses.search(other) for other in lines):
            continue
        for m in made.finditer(line):
            rest = line[m.end():]
            if _BUILT.search(rest) or _JOINED.search(rest.split(")")[0] + ")"):
                return "a template made from joined text"
    return ""


def templates_fixed(root: str, plan: dict) -> list[str]:
    """Each line of the app's code that makes a template from text joined or formatted on the spot (Jinja's Template
    or from_string, render_template_string, Go's Parse, lodash's template, Handlebars' compile and the like, handed an
    f-string, a join, Sprintf or ${…}): whatever reached that text runs as the template's code. The template's text is
    the app's own, and values go in as its data; but a file declared with what's joined and why no request can reach
    it ("templates": {"<path>": "<why>"}). One declared that builds none any more is said too."""
    return _declared_finds(root, plan, "templates", _template_built, "what's joined into the template and why no request can reach it",
                           ("a template is made from text joined here", "keep the template's text the app's own and hand values in as its data",
                            "what's joined into the template and why no request can reach it"),
                           "no template is made from joined text there any more")


# An XML parser told to reach outside the document (xml_safe): to resolve external entities, load a DTD over the
# network, or read parameter entities. Go's encoding/xml, a browser's DOMParser and Python's own xml (expat 2.4.1 on)
# never fetch one, so it's only these switches.
_XML_OPEN = [("lxml's resolve_entities=True", re.compile(r"\bresolve_entities\s*=\s*True\b")),
             ("lxml's no_network=False", re.compile(r"\bno_network\s*=\s*False\b")),
             ("external entities turned on", re.compile(r"\bfeature_external_[gp]es\s*,\s*(?:True|1)\b")),
             ("expat's parameter entities", re.compile(r"\bSetParamEntityParsing\s*\(")),
             ("libxml's noent", re.compile(r"\bnoent\s*:\s*true\b|\bXML_PARSE_NOENT\b")),
             ("lxml's huge_tree=True", re.compile(r"\bhuge_tree\s*=\s*True\b"))]


def xml_safe(root: str, plan: dict) -> list[str]:
    """Each line of the app's code that tells an XML parser to reach outside the document (lxml's resolve_entities=True
    or no_network=False, external entities turned on, expat's parameter entities, libxml's noent) or to take a tree
    with no bound (huge_tree): one document can then read the server's files, call an address, or fill its memory; but
    a file declared with what it parses and why no sender writes it ("xml": {"<path>": "<why>"})."""
    return _declared_finds(root, plan, "xml", lambda path, lines, i: next((name for name, shape in _XML_OPEN if shape.search(lines[i])), ""),
                           "what's parsed and who writes it",
                           ("an XML parser is let reach outside the document", "leave the parser's defaults, which resolve no external entity",
                            "what it parses and why no sender writes it"),
                           "no XML parser is let out there any more")


# Regular expressions a backtracking engine can take exponentially long over (regex_linear): Python's re and
# JavaScript's. Go's regexp (RE2) runs in linear time, so none of Go's is read.
_PY_REGEX = re.compile(r"""\bre\.(?:compile|match|search|fullmatch|findall|finditer|sub|subn|split)\s*\(\s*([rRbBuU]{0,2})(["'])((?:\\.|(?!\2).)*)\2""")
_JS_REGEX_NEW = re.compile(r"""\bnew\s+RegExp\s*\(\s*(["'`])((?:\\.|(?!\1).)*)\1""")
_JS_REGEX = re.compile(r"""(?:^|[=(,:\[!&|?{};]|\breturn)\s*/((?![*/])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+)/[dgimsuyv]*""")
_QUANT = re.compile(r"\{(\d*)(?:(,)(\d*))?\}")
_ANY = frozenset(range(256))   # (the characters a set is held as: a byte's worth, and 255 for every character past it)
_DIGITS = frozenset(range(48, 58))
_WORD = _DIGITS | frozenset(range(65, 91)) | frozenset(range(97, 123)) | {95}
_SPACE = frozenset((9, 10, 11, 12, 13, 32, 255))
_CLASSES = {"d": _DIGITS, "w": _WORD, "s": _SPACE, "D": _ANY - _DIGITS, "W": _ANY - _WORD, "S": _ANY - _SPACE}
_ESCAPED = {"n": 10, "t": 9, "r": 13, "f": 12, "v": 11, "0": 0}


def _char(c: str) -> int:
    return min(ord(c), 255)


def _escape(p: str, i: int) -> tuple[frozenset, int]:
    """The characters the escape at ``p[i]`` (a backslash) matches, and where it ends: \\d, \\w, \\s and their
    opposites, a hex or unicode code (every character past a byte), a control character, or the character itself."""
    c = p[i + 1:i + 2]
    if c in _CLASSES:
        return _CLASSES[c], i + 2
    if c in ("x", "u"):
        m = re.match(r"[xu](?:\{[0-9a-fA-F]+\}|[0-9a-fA-F]{2,4})", p[i + 1:])
        return (frozenset((min(int(m.group(0)[1:].strip("{}"), 16), 255),)), i + 1 + m.end()) if m else (frozenset((_char(c),)), i + 2)
    return frozenset((_ESCAPED.get(c, _char(c) if c else 92),)), i + 2


def _class(p: str, i: int) -> tuple[frozenset, int]:
    """The characters the class at ``p[i]`` ([…]) matches, and where it ends."""
    j, out, negated = i + 1, set(), p[i + 1:i + 2] == "^"
    j += negated
    first = True
    while j < len(p) and (p[j] != "]" or first):
        first = False
        if p[j] == "\\":
            got, j = _escape(p, j)
        else:
            got, j = frozenset((_char(p[j]),)), j + 1
        if len(got) == 1 and p[j:j + 1] == "-" and j + 1 < len(p) and p[j + 1] != "]":
            end, j = _escape(p, j + 1) if p[j + 1] == "\\" else (frozenset((_char(p[j + 1]),)), j + 2)
            low, high = next(iter(got)), next(iter(end)) if len(end) == 1 else 255
            got = frozenset(range(low, max(low, high) + 1))
        out |= got
    return (_ANY - out if negated else frozenset(out)), j + 1


def _ends(items: list) -> tuple[set, set, set, set]:
    """What a pass of one branch can start and end with (its items: characters, those of its unbounded repeats, and
    whether it must be matched): the characters up to its first item it must match, the repeats among them; and the
    same back from its last."""
    def edge(seq) -> tuple[set, set]:
        chars, repeats = set(), set()
        for got, rep, must in seq:
            chars |= got
            repeats |= rep
            if must:
                break
        return chars, repeats
    first, first_rep = edge(items)
    last, last_rep = edge(reversed(items))
    return first, first_rep, last, last_rep


def _splits(branches: list) -> bool:
    """Whether text a group repeated without end matches can be split into its passes in more than one way: one
    branch's pass can end with a repeat that can take the character another's starts with, or end with a character
    another's starts by repeating. Only where the group repeats something without end."""
    if not any(rep for items in branches for _, rep, _ in items):
        return False
    ends = [_ends(items) for items in branches]
    return any((a[3] & b[0]) or (a[2] & b[1]) for a in ends for b in ends)


def _repeat_in_repeat(p: str) -> str:
    """The part of regular expression ``p`` that repeats without end a group whose passes can split the same text in
    more than one way ((a+)+, (\\w+\\s?)*, (a|a+)+, (.*a)+, (\\S*\\s+)*): text that nearly matches can be tried in
    exponentially many ways. A group whose every pass starts or ends with a character no repeat at the other end can
    take is let be ((\\d+\\.)+, ([-.][0-9a-f]+)*, (\\s*,\\s*\\w+)*, (--\\S+[ \\t]+)*): each pass then has one place to
    begin. "" where there's none."""
    # each open group: its start, whether it's atomic or a look-around, its branches (each a list of items: characters,
    # those of its unbounded repeats, whether it must be matched; the last branch being read)
    stack: list = [(0, False, [[]])]
    last = None   # (the last atom: its start, its characters, those of its unbounded repeats, whether it must be matched, its branches where it's a group)
    i, n = 0, len(p)

    def take(atom, unbounded: bool, optional: bool) -> None:
        _, chars, repeats, must, _ = atom
        stack[-1][2][-1].append((set(chars), set(chars) if unbounded else set(repeats), must and not optional))

    while i < n:
        c = p[i]
        q = _QUANT.match(p, i) if c == "{" else None
        if c in "*+?" or (q and (q.group(1) or q.group(3))):
            if q:
                unbounded, optional, j = bool(q.group(2)) and not q.group(3), not q.group(1) or q.group(1) == "0", q.end()
            else:
                unbounded, optional, j = c in "*+", c in "*?", i + 1
            possessive = j < n and p[j] == "+"
            j += 1 if j < n and p[j] in "?+" else 0
            if last is not None:
                if unbounded and not possessive and last[4] is not None and _splits(last[4]):
                    return p[last[0]:j]
                take(last, unbounded and not possessive, optional)
            last, i = None, j
            continue
        if last is not None:
            take(last, False, False)
            last = None
        if c == "\\":
            if p[i + 1:i + 2] in ("b", "B", "A", "Z", "z", "G"):   # (where, not what: no character)
                i += 2
                continue
            chars, j = _escape(p, i)
            last, i = (i, chars, frozenset(), True, None), j
        elif c == "[":
            chars, j = _class(p, i)
            last, i = (i, chars, frozenset(), True, None), j
        elif c == "(":
            if re.match(r"\?[aiLmsux-]+\)", p[i + 1:]):   # (inline flags: no group)
                i = p.index(")", i) + 1
                continue
            m = re.match(r"\?(?:[:>|=!]|<[=!]|P?<[A-Za-z_]\w*>|'[A-Za-z_]\w*')", p[i + 1:])
            mark = m.group(0) if m else ""
            stack.append((i, mark == "?>" or mark[:2] in ("?=", "?!") or mark[:3] in ("?<=", "?<!"), [[]]))
            i += 1 + len(mark)
        elif c == ")" and len(stack) > 1:
            start, apart, branches = stack.pop()
            if apart:
                last = (start, frozenset(), frozenset(), False, None)
            else:
                chars = set().union(*(got for items in branches for got, _, _ in items))
                repeats = set().union(*(rep for items in branches for _, rep, _ in items))
                last = (start, chars, repeats, all(any(must for _, _, must in items) for items in branches), branches)
            i += 1
        elif c == "|":
            stack[-1][2].append([])
            i += 1
        elif c in "^$":
            i += 1
        else:
            chars = _ANY if c == "." else frozenset((_char(c),))
            last, i = (i, chars, frozenset(), True, None), i + 1
    return ""


def _regexes(path: str, line: str) -> list[str]:
    """The regular expressions written on ``line``: Python's re calls, JavaScript's literals and new RegExp."""
    if path.endswith(_PY):
        return [m.group(3) if "r" in m.group(1).lower() else m.group(3).replace("\\\\", "\\") for m in _PY_REGEX.finditer(line)]
    if path.endswith(_SCRIPT):
        return [m.group(2).replace("\\\\", "\\") for m in _JS_REGEX_NEW.finditer(line)] + [m.group(1) for m in _JS_REGEX.finditer(line)]
    return []


def _backtracks(path: str, lines: list[str], i: int) -> str:
    return next((f"{part} repeats a repeat" for p in _regexes(path, lines[i]) if (part := _repeat_in_repeat(p))), "")


def regex_linear(root: str, plan: dict) -> list[str]:
    """Each regular expression in the app's Python and JavaScript that repeats without end a group whose passes can
    split the same text in more than one way ((a+)+, (\\w+\\s?)*, (\\S*\\s+)*): text that nearly matches takes it
    exponentially long (ReDoS). Go's regexp runs in linear time and isn't read. But a file declared with what the
    expressions are run on and why that's short or the app's own ("regexes": {"<path>": "<why>"})."""
    return _declared_finds(root, plan, "regexes", _backtracks, "what they're run on and why it can't take long",
                           ("a regular expression can backtrack without end", "repeat the inner part once ((a+)+ is a+), or start or end each pass with a character the repeats can't take",
                            "what the expressions are run on and why it can't take long"),
                           "no regular expression there repeats a repeat any more")


# A debug mode left on (debug_off): it shows a sender the code, its values, and sometimes a console that runs what's
# typed. Python's debug=True (Flask's run, an app's debug, asyncio's), a settings file's DEBUG = True, Werkzeug's
# debugger; Go's net/http/pprof (it answers on the default mux) and gin's debug mode.
_DEBUG = [("debug=True", _PY, re.compile(r"\bdebug\s*=\s*True\b")), ("DEBUG = True", _PY, re.compile(r"^\s*DEBUG\s*=\s*True\b")),
          ("Werkzeug's debugger", _PY, re.compile(r"\bDebuggedApplication\b|\buse_debugger\s*=\s*True\b")),
          ("net/http/pprof", (".go",), re.compile(r'"net/http/pprof"')), ("gin's debug mode", (".go",), re.compile(r"\bgin\.SetMode\(\s*gin\.DebugMode\b"))]


def debug_off(root: str, plan: dict) -> list[str]:
    """Each line of the app's code that turns a debug mode on (debug=True, DEBUG = True, Werkzeug's debugger, Go's
    net/http/pprof, gin's debug mode): it shows a sender the code and its values, and some run what's typed; but a
    file declared with why it's never on where anyone else can reach it ("debug": {"<path>": "<why>"})."""
    return _declared_finds(root, plan, "debug", lambda path, lines, i: next((name for name, kinds, shape in _DEBUG if path.endswith(kinds) and shape.search(lines[i])), ""),
                           "why it's never on where anyone else can reach it",
                           ("a debug mode is turned on", "leave it off, or on only by a setting the person turns on themselves",
                            "why it's never on where anyone else can reach it"),
                           "no debug mode is turned on there any more")


# A page's listener for messages from other windows (messages_checked): window's own, or one set with no object (a
# page's global is its window); a worker's is from its own page, so a worker's file is passed over.
_LISTENS = re.compile(r"""(?:\bwindow\.|(?<![\w$.]))(?:addEventListener\s*\(\s*["'`]message["'`]|onmessage\s*=)""")
_WORKER = re.compile(r"\bimportScripts\s*\(|\bWorkerGlobalScope\b")
_ORIGIN = re.compile(r"\borigin\b")
_HANDLER = 30   # (the lines after a listener read as its handler)


def _origin_unread(path: str, lines: list[str], i: int) -> str:
    if not path.endswith(_SCRIPT) or not _LISTENS.search(lines[i]) or "worker" in os.path.basename(path).lower():
        return ""
    if _WORKER.search("\n".join(lines)) or any(_ORIGIN.search(line) for line in lines[i:i + _HANDLER]):
        return ""
    return "a message listener that never reads the sender's origin"


def messages_checked(root: str, plan: dict) -> list[str]:
    """Each listener in the app's pages and scripts for messages from other windows (window's addEventListener
    "message", onmessage) that never reads the sender's origin in its handler (the lines after it): any site that
    holds the window, or one it opened, can send it anything; but a file declared with why what's sent can't do harm
    ("messages": {"<path>": "<why>"}). A worker's own listener is passed over: its messages are its page's."""
    return _declared_finds(root, plan, "messages", _origin_unread, "why a message from any site can do no harm",
                           ("a message from any window is taken", "check event.origin against the app's own origin first, and drop one that isn't",
                            "why a message from any site can do no harm"),
                           "no message listener there takes any window's any more")


# Browser features better not used (better_not_used), each (name, the kinds of file it's looked for in, its shape, why,
# use instead). In a page's script and markup: what browsers deprecated, block, or keep only for old pages, and the one
# way a page leaves a secret where any script can read it.
_PAGE = (".js", ".mjs", ".ts", ".html", ".htm")
BETTER_NOT = [
    ("document.write", _PAGE, re.compile(r"\bdocument\.write(?:ln)?\s*\("),
     "it writes into the page as it's read: Chromium blocks it on slow connections, and it takes HTML as text, past Trusted Types",
     "build the elements (createElement, textContent) or set HTML through the page's Trusted Types policy"),
    ("synchronous XMLHttpRequest", _PAGE, re.compile(r"""\.open\s*\(\s*["'`][A-Za-z]+["'`]\s*,[^,()]*(?:\([^()]*\)[^,()]*)*,\s*false\b"""),
     "the page freezes until the answer comes, and browsers deprecated it on the main thread (sync-xhr, which the standard turns off)",
     "fetch(), awaited"),
    ("the unload event", _PAGE, re.compile(r"""addEventListener\s*\(\s*["'`]unload["'`]|\bonunload\s*=|\bwindow\.onunload\b"""),
     "Chromium is removing it: it doesn't fire reliably, and a page that listens for it can't be kept for back and forward",
     "pagehide, or visibilitychange"),
    ("document.domain", _PAGE, re.compile(r"\bdocument\.domain\s*="),
     "setting it loosens the same-origin rule; Chromium ignores it now unless the page asks (Origin-Agent-Cluster ?0, never sent here)",
     "postMessage between the pages"),
    ("alert, confirm and prompt", (".js", ".mjs", ".ts"), re.compile(r"(?<![\w$.])(?:window\.)?(?:alert|confirm|prompt)\s*\("),
     "they stop the page and every script in it, can't be styled or translated, and browsers drop them in frames from other sites",
     "a dialog of the page's own (<dialog>)"),
    ("document.execCommand", _PAGE, re.compile(r"\bdocument\.execCommand\s*\("),
     "deprecated, never standardised, and it works differently in each browser",
     "the Clipboard API (navigator.clipboard) or the Input Events and Selection APIs"),
    ("showModalDialog", _PAGE, re.compile(r"\bshowModalDialog\s*\("),
     "removed from every browser", "<dialog>"),
    ("the application cache", _PAGE, re.compile(r"\bapplicationCache\b|<html\b[^>]*\bmanifest\s*=", re.IGNORECASE),
     "removed from every browser", "a service worker, if the app must work offline"),
    ("a secret in localStorage or sessionStorage", _PAGE,
     re.compile(r"""(?i)\b(?:local|session)Storage\s*(?:\.setItem\s*\(\s*|\[\s*|\.)["'`]?[\w-]*(?:passw(?:or)?d|token|secret|session|auth|jwt|cookie)[\w-]*"""),
     "any script on the page can read it, so one injected script takes the sign-in with it, and it outlives the session",
     "an HttpOnly cookie, which no script can read"),
]


def better_not_used(root: str, plan: dict) -> list[str]:
    """Each line of the app's pages and scripts that uses a browser feature BETTER_NOT names (document.write,
    synchronous XMLHttpRequest, the unload event, document.domain, alert, confirm and prompt, document.execCommand,
    showModalDialog, the application cache, a secret kept in localStorage or sessionStorage), with why and what to use
    instead, but one the project declares it keeps in that file, with why ("better_not": {"<path>": {"<feature, as
    BETTER_NOT names it>": "<why it stays>"}}): that feature there alone, every other still checked. A declaration with
    no reason, of a feature BETTER_NOT doesn't name, or of one the file no longer uses, is said too."""
    got = plan.get("better_not")
    said: dict = got if isinstance(got, dict) else {}
    where = os.path.relpath(SETTINGS, ROOT)
    names = {name for name, *_ in BETTER_NOT}
    kept: dict[str, dict[str, str]] = {}
    out = []
    for path, features in said.items():
        if not isinstance(features, dict):
            out.append(f"{where}: \"better_not\" {path}: a table of features, each with why it stays ({{\"document.execCommand\": \"<why>\"}})")
            continue
        for name, why in features.items():
            if name not in names:
                out.append(f"{where}: \"better_not\" {path}: {name} isn't a feature better_not_used looks for ({', '.join(sorted(names))})")
            elif not (isinstance(why, str) and why.strip()):
                out.append(f"{where}: \"better_not\" {path}: {name}: declared with no reason: say why it stays")
            else:
                kept.setdefault(path, {})[name] = why
    used: set[tuple[str, str]] = set()
    for path, text in _code(root, plan).items():
        kind = os.path.splitext(path)[1].lower()
        for n, line in enumerate(text.splitlines(), 1):
            if _COMMENT.match(line):
                continue
            for name, kinds, shape, why, instead in BETTER_NOT:
                if kind in kinds and shape.search(line):
                    used.add((path, name))
                    if name not in kept.get(path, {}):
                        out.append(f"{path}:{n}: {name} is used here: {why}. Instead: {instead}"
                                   f" (or, where it must stay, declare it with why: \"better_not\" in {where})")
    out += [f"{where}: \"better_not\" {path}: {name} isn't used there any more: take it out"
            for path, features in kept.items() for name in features if (path, name) not in used]
    return out


# Where a server is started: Python's http.server classes made with an address, Go's http.Server and the calls that
# make one unseen.
_PY_SERVER = re.compile(r"\b(?:Threading|Forking)?(?:HTTP|TCP|WSGI)Server\s*\)?\s*\(\s*\(")
_GO_UNSEEN = re.compile(r"\bhttp\.(?:ListenAndServe(?:TLS)?|Serve(?:TLS)?)\s*\(")
_GO_SERVE = re.compile(r"\.Serve(?:TLS)?\(\s*([^)\s,]*)")


def servers_bounded(root: str, plan: dict) -> list[str]:
    """Each place the app's code starts a server that isn't the library's bounded one: a http.server class made
    without bounded(…) around it; Go's http.Server in a file that doesn't Bound it, served on a listener that isn't
    Capped, or made unseen by http.ListenAndServe. One that isn't bounded is held by anyone who opens a connection
    and sends nothing."""
    out = []
    for path, text in _code(root, plan).items():
        lines = [(n, line) for n, line in enumerate(text.splitlines(), 1) if not _COMMENT.match(line)]
        if path.endswith(".py"):
            out += [f"{path}:{n}: a server is started here that isn't bounded: make it secureheaders.bounded(<its class>)(…), so a sender that sends nothing is dropped and its connections are capped"
                    for n, line in lines if _PY_SERVER.search(line) and "bounded(" not in line]
        elif path.endswith(".go"):
            made = [n for n, line in lines if re.search(r"\bhttp\.Server\s*\{", line)]
            if made and "secureheaders.Bound(" not in text:
                out.append(f"{path}:{made[0]}: a server is made here and never bounded: call secureheaders.Bound on it, so a sender that sends nothing is dropped")
            for n, line in lines:
                if _GO_UNSEEN.search(line):
                    out.append(f"{path}:{n}: a server is started here with no bounds (http.ListenAndServe, http.Serve): make an http.Server, secureheaders.Bound it, and serve it on secureheaders.Capped(listener, …)")
                elif made and (m := _GO_SERVE.search(line)) and not m.group(1).startswith("secureheaders.Capped("):
                    out.append(f"{path}:{n}: a server is served here on a listener that isn't capped: serve it on secureheaders.Capped(listener, secureheaders.Most)")
    return out


# The files that say how the app runs in a container: what an image is built from, and how each service is started.
_DOCKERFILE = re.compile(r"(?:^|/)(?:Dockerfile(?:\.[\w-]+)?|[\w-]+\.Dockerfile|Containerfile)$")
_COMPOSE = re.compile(r"(?:^|/)(?:docker-)?compose(?:[._-][\w.-]+)?\.ya?ml$")
_FROM_LINE = re.compile(r"(?i)^\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?")
_ROOT = re.compile(r"""^["']?(?:0|root)(?::.*)?["']?$""")
CONTAINER_RULES = {
    "pinned": "named by a tag alone: a tag can be pushed again with other contents, so name it by its digest too (image:tag@sha256:…)",
    "user": "runs as root: a fault in the app is then root inside the container, so name another user (USER in the Dockerfile; user: in the service)",
    "add_url": "ADD fetches an address as the image is built, unchecked: fetch it in a RUN and check its hash, or give ADD a --checksum",
    "read_only": "its own files can be written: read_only: true, so nothing (not even a fault) changes the app's files, with a volume or tmpfs for what it writes",
    "cap_drop": "keeps the kernel capabilities a container starts with: cap_drop: [ALL], and add back only one it's shown to need",
    "no_new_privileges": "may gain privileges it wasn't started with: security_opt: [no-new-privileges:true]",
    "privileged": "is privileged: it has the host's devices and every capability, which is the host itself",
    "docker_socket": "is given the host's Docker socket: whoever holds it starts any container, which is the host itself",
    "host_network": "is on the host's network: every port it opens is the host's, and it reaches what only the host can",
    "host_pid": "shares the host's processes", "host_ipc": "shares the host's memory between processes",
    "cap_add": "is given capabilities back (cap_add)"}


def _dockerfile_found(text: str) -> list[tuple[int, str, str]]:
    """What a Dockerfile's text leaves open, as (line, rule, what)."""
    args: dict = {}
    stages: set = set()
    out, user, last = [], None, 0
    for n, line in enumerate(text.splitlines(), 1):
        if m := re.match(r"(?i)^\s*ARG\s+(\w+)=(\S+)", line):
            args.setdefault(m.group(1), m.group(2).strip("\"'"))
        elif m := _FROM_LINE.match(line):
            image = re.sub(r"\$\{?(\w+)\}?", lambda v: args.get(v.group(1), v.group(0)), m.group(1))
            if image.lower() != "scratch" and image not in stages and "@sha256:" not in image:
                out.append((n, "pinned", image))
            if m.group(2):
                stages.add(m.group(2))
            user, last = None, n   # (a stage of its own: the last one's user is the image's)
        elif m := re.match(r"(?i)^\s*USER\s+(\S+)", line):
            user = m.group(1)
        elif re.match(r"(?i)^\s*ADD\s+(?!.*--checksum=)(?:--\S+\s+)*https?://", line):
            out.append((n, "add_url", ""))
    if last and (user is None or _ROOT.match(user)):
        out.append((last, "user", ""))
    return out


def _services(text: str) -> dict:
    """A compose file's services, read as far as these checks need (no YAML reader here: indentation, keys, lists):
    {name: (line, {key: (line, [values])})}."""
    lines = [(n, re.sub(r"(^|\s)#.*$", "", raw).rstrip()) for n, raw in enumerate(text.splitlines(), 1)]
    lines = [(n, line, len(line) - len(line.lstrip())) for n, line in lines if line.strip()]
    out: dict = {}
    at = next((i for i, (_, line, dent) in enumerate(lines) if dent == 0 and re.match(r"services\s*:\s*$", line)), None)
    if at is None:
        return out
    block = []
    for row in lines[at + 1:]:
        if row[2] == 0:
            break
        block.append(row)
    if not block:
        return out
    name_at = block[0][2]
    name, keys, key, key_at = "", {}, "", None
    for n, line, dent in block:
        body = line.strip()
        if dent == name_at and (m := re.match(r"""["']?([\w.-]+)["']?\s*:\s*$""", body)):
            name, keys, key, key_at = m.group(1), {}, "", None
            out[name] = (n, keys)
        elif name and (key_at is None or dent == key_at) and (m := re.match(r"([\w.-]+)\s*:\s*(.*)$", body)) and not body.startswith("- "):
            key_at, key = dent, m.group(1)
            value = m.group(2).strip()
            keys[key] = (n, [v.strip().strip("\"'") for v in value.strip("[]").split(",") if v.strip()] if value else [])
        elif name and key and key_at is not None and dent >= key_at:   # (under a key: a list's items, a mapping's lines)
            keys[key][1].append(re.sub(r"^-\s*", "", body).strip("\"'"))
    return out


def _compose_found(text: str) -> list[tuple[int, str, str]]:
    """What a compose file's services leave open, as (line, rule, service)."""
    out = []
    for name, (at, keys) in _services(text).items():
        def has(key: str, shape: str, keys: dict = keys) -> bool:
            return any(re.search(shape, v, re.I) for v in keys.get(key, (0, []))[1])
        if "user" not in keys or any(_ROOT.match(v) for v in keys["user"][1]):
            out.append((keys.get("user", (at,))[0], "user", name))
        if not has("read_only", r"^true$"):
            out.append((at, "read_only", name))
        if not has("cap_drop", r"^ALL$"):
            out.append((at, "cap_drop", name))
        if not has("security_opt", r"^no-new-privileges(?:[:=]true)?$"):
            out.append((at, "no_new_privileges", name))
        if has("privileged", r"^true$"):
            out.append((keys["privileged"][0], "privileged", name))
        if has("volumes", r"docker\.sock"):
            out.append((keys["volumes"][0], "docker_socket", name))
        for key, rule in (("network_mode", "host_network"), ("pid", "host_pid"), ("ipc", "host_ipc")):
            if has(key, r"^host$"):
                out.append((keys[key][0], rule, name))
        if keys.get("cap_add", (0, []))[1]:
            out.append((keys["cap_add"][0], "cap_add", name))
    return out


def containers_hardened(root: str, plan: dict) -> list[str]:
    """Each thing a container of the project's is left open by: a Dockerfile built on an image named by a tag alone,
    or whose image runs as root, or that ADDs an address unchecked; a compose service that runs as root, may write
    its own files, keeps capabilities, may gain privileges, is privileged, holds the Docker socket or shares the
    host's network or processes. One that's meant is declared with why: "containers": {"<path>: <rule>": "<why>"}
    for a Dockerfile, {"<path>: <service>: <rule>": "<why>"} for a service. One declared that's no longer so is
    said too."""
    got = plan.get("containers")
    said: dict = got if isinstance(got, dict) else {}
    where = os.path.relpath(SETTINGS, ROOT)
    out = [f"{where}: \"containers\" {key}: declared with no reason: say why it's meant" for key, why in said.items() if not (isinstance(why, str) and why.strip())]
    seen = set()
    for path in _kept(root):
        docker, compose = _DOCKERFILE.search(path), _COMPOSE.search(path)
        if not (docker or compose):
            continue
        try:
            with open(os.path.join(root, path), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        for n, rule, what in (_dockerfile_found(text) if docker else _compose_found(text)):
            key = f"{path}: {rule}" if docker else f"{path}: {what}: {rule}"
            seen.add(key)
            if key in said:
                continue
            who = ("the image" if rule != "pinned" else f"the image is built on {what},") if docker else f"the service {what}"
            out.append(f"{path}:{n}: {who} {CONTAINER_RULES[rule]}; one that's meant is declared with why (\"containers\": \"{key}\" in {where})")
    out += [f"{where}: \"containers\" {key}: that's no longer so there: take it out" for key in said if key not in seen]
    return out


# The workflows a code host runs for the project (GitHub Actions): what each may do, and whose code it runs.
_WORKFLOW = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$")
_USES = re.compile(r"""^\s*(?:-\s*)?uses\s*:\s*["']?([^\s"'#]+)""")
_UNTRUSTED = re.compile(r"\$\{\{[^}]*\bgithub\.(?:event\.(?!inputs\b|repository\.(?:default_branch|id)\b|number\b)[\w.]+|head_ref)\b")
WORKFLOW_RULES = {
    "pinned": "named by a tag or a branch, which its owner can move to other code: name it by the commit (owner/action@<40 hex digits>  # v1.2.3)",
    "permissions": "says nothing of what its token may do, so it gets the repository's default, which may be everything: permissions: at the top (contents: read, and each more that a job needs)",
    "write_all": "gives its token everything (write-all): name each permission it uses",
    "pull_request_target": "runs on pull_request_target: with the repository's secrets and a writing token, for a change anyone can send",
    "untrusted_in_run": "puts text anyone can write (a title, a branch's name, a comment) into a command line: pass it through env: and use the variable"}


def _workflow_found(text: str) -> list[tuple[int, str, str]]:
    """What a workflow's text leaves open, as (line, rule, what)."""
    out, rows = [], [(n, raw, len(raw) - len(raw.lstrip())) for n, raw in enumerate(text.splitlines(), 1) if raw.strip() and not raw.lstrip().startswith("#")]
    top = {m.group(1): n for n, raw, dent in rows if dent == 0 and (m := re.match(r"""["']?(\w+)["']?\s*:""", raw))}
    jobs, job_at, name = {}, None, ""
    run_at, in_jobs = None, False
    for n, raw, dent in rows:
        body = re.sub(r"\s+#.*$", "", raw).strip()
        if m := _USES.match(raw):
            what = m.group(1)
            ok = what.startswith("./") or (re.search(r"@sha256:[0-9a-f]{64}$", what) if what.startswith("docker://") else re.search(r"@[0-9a-f]{40}$", what))
            if not ok:
                out.append((n, "pinned", what.split("@")[0]))
        if dent == 0:
            job_at, name = None, ""
            in_jobs = body.startswith("jobs")
        elif "jobs" in top and n > top["jobs"] and in_jobs:
            if job_at is None:
                job_at = dent
            if dent == job_at and (m := re.match(r"""["']?([\w-]+)["']?\s*:\s*$""", body)):
                name = m.group(1)
                jobs[name] = [n, False]
            elif name and re.match(r"permissions\s*:", body) and jobs[name][0] is not None:
                jobs[name][1] = True
        if re.match(r"permissions\s*:\s*write-all\b", body):
            out.append((n, "write_all", ""))
        if re.search(r"\bpull_request_target\b", body) and (dent == 0 or ("on" in top and "jobs" in top and top["on"] < n < top["jobs"]) or ("on" in top and "jobs" not in top)):
            out.append((n, "pull_request_target", ""))
        if run_at is not None and dent <= run_at:
            run_at = None
        if m := re.match(r"\s*(?:-\s*)?run\s*:(.*)$", raw):
            run_at = dent + (2 if raw.lstrip().startswith("- ") else 0)
            if _UNTRUSTED.search(m.group(1)):
                out.append((n, "untrusted_in_run", ""))
        elif run_at is not None and _UNTRUSTED.search(raw):
            out.append((n, "untrusted_in_run", ""))
    if "permissions" not in top and (not jobs or not all(said for _, said in jobs.values())):
        out.append((top.get("jobs", 1), "permissions", ""))
    return out


def workflows_hardened(root: str, plan: dict) -> list[str]:
    """Each thing a workflow of the project's is left open by: an action named by a tag or a branch and not by its
    commit, a token whose permissions aren't said (or are all of them), a run on pull_request_target, text anyone
    can write put into a command line. One that's meant is declared with why: "workflows": {"<path>: <rule>":
    "<why>"} ("<path>: pinned <owner/action>" for an action). One declared that's no longer so is said too."""
    got = plan.get("workflows")
    said: dict = got if isinstance(got, dict) else {}
    where = os.path.relpath(SETTINGS, ROOT)
    out = [f"{where}: \"workflows\" {key}: declared with no reason: say why it's meant" for key, why in said.items() if not (isinstance(why, str) and why.strip())]
    seen = set()
    for path in _kept(root):
        if not _WORKFLOW.match(path):
            continue
        try:
            with open(os.path.join(root, path), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        for n, rule, what in _workflow_found(text):
            key = f"{path}: {rule}" + (f" {what}" if what else "")
            seen.add(key)
            if key in said:
                continue
            who = f"the action {what} is" if rule == "pinned" else "the workflow"
            out.append(f"{path}:{n}: {who} {WORKFLOW_RULES[rule]}; one that's meant is declared with why (\"workflows\": \"{key}\" in {where})")
    out += [f"{where}: \"workflows\" {key}: that's no longer so there: take it out" for key in said if key not in seen]
    return out


FOUND_BY = {"runtime_copy": runtime_copy, "only_source": only_source, "every_server": every_server, "allowances_explained": allowances_explained,
            "policies_listed": policies_listed, "policies_strict": policies_strict, "no_secrets_committed": no_secrets_committed, "shells_declared": shells_declared, "no_code_from_data": no_code_from_data, "better_not_used": better_not_used, "servers_bounded": servers_bounded,
            "containers_hardened": containers_hardened, "workflows_hardened": workflows_hardened,
            "json_by_encoder": json_by_encoder, "queries_parameterized": queries_parameterized, "templates_fixed": templates_fixed, "xml_safe": xml_safe,
            "regex_linear": regex_linear, "debug_off": debug_off, "messages_checked": messages_checked}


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


class SecureHeadersChecks(unittest.TestCase):
    """The project held to the one library, a test each."""

    def test_the_checks_are_the_templates(self):
        """Every check the template lists is one made here, and the other way round."""
        self.assertEqual(sorted(CHECKS), sorted(FOUND_BY))


for _name in CHECKS:
    setattr(SecureHeadersChecks, f"test_{_name}", _check(_name))


# ---------------------------------------------------------------- the library's own tests
with open(os.path.join(HERE, "cases.json"), encoding="utf-8") as _fh:
    CASES = json.load(_fh)   # (what both libraries are held to: the Go library's tests read it too)


class LibraryTests(unittest.TestCase):
    """The library itself: what it builds, and what it finds wrong."""

    def test_what_is_built_is_what_the_cases_say(self):
        """Each case's options make its Content-Security-Policy, held to the standard; or are refused, where the
        standard doesn't take them."""
        self.assertTrue(CASES["built"])
        for case in CASES["built"]:
            with self.subTest(case["name"]):
                if case.get("error"):
                    with self.assertRaises(ValueError):
                        lib.headers(**case["options"])
                    continue
                sent = lib.headers(**case["options"])
                self.assertEqual(dict(sent)["Content-Security-Policy"], case["csp"])
                self.assertEqual(lib.csp(**{k: v for k, v in case["options"].items() if k not in ("cache", "allow", "page")},
                                         sandbox=not case["options"].get("page")), case["csp"])
                typed = [("Content-Type", "text/html; charset=utf-8" if case["options"].get("page") else "application/json")]
                self.assertEqual(lib.problems(sent + typed), [])   # (what's built is always held to the standard)
                self.assertEqual(len(sent), len({k.lower() for k, _ in sent}))   # (each header once)

    def test_each_case_is_held_as_it_says(self):
        """Each case's headers get wrong exactly the checks it says: a page's, as the library builds them, with each of
        the case's changed."""
        self.assertTrue(CASES["held"])
        for case in CASES["held"]:
            with self.subTest(case["name"]):
                sent = dict(lib.headers(page=True)) | {"Content-Type": "text/html; charset=utf-8"}
                for k, v in case["set"].items():
                    sent.pop(k, None)
                    if v is not None:
                        sent[k] = v
                found = lib.problems(sent, https=case.get("https", False))
                self.assertEqual(sorted({check for check, _ in found}), sorted(case["problems"]), found)

    def test_what_isnt_sent_is_the_cases_list(self):
        """NOT_SENT is the cases' list (the Go library's NotSent is held to the same), each with why and what instead,
        and nothing the library builds sends any of it, over HTTP or HTTPS."""
        self.assertEqual([list(r) for r in lib.NOT_SENT], CASES["not_sent"])
        for header, _part, why, instead in lib.NOT_SENT:
            self.assertTrue(header and why.strip() and instead.strip(), header)
            self.assertNotIn(header.lower(), ("server", "x-powered-by"))   # (software_unnamed's)
        for https in (False, True):
            for page in (False, True):
                sent = lib.headers(page=page, https=https)
                self.assertEqual(lib.retired(sent, https), [], (page, https))

    def test_every_check_is_one_the_cases_try(self):
        """The library's checks are each found by some case, and none is found that it doesn't list."""
        tried = {check for case in CASES["held"] for check in case["problems"]}
        self.assertEqual(sorted(tried), sorted(lib.CHECKS))

    def test_a_report_is_one_safe_line_or_nothing(self):
        """Each case's body, as a browser POSTs it to the report address, is the line the cases say: which rule, what
        it stopped, where — no address's query, no line of the sender's making, nothing long; and what's no report is
        nothing."""
        self.assertTrue(CASES["reported"])
        for case in CASES["reported"]:
            with self.subTest(case["name"]):
                self.assertEqual(lib.reported(case["body"].encode()), case["line"])
        self.assertIsNone(lib.reported(b'{"csp-report": {"effective-directive": "img-src", "blocked-uri": "' + b"a" * lib.REPORT_MAX + b'"}}'))
        self.assertIsNone(lib.reported(b"\xff\xfe"))
        self.assertIsNone(lib.reported(b"[" * 5000))   # (nested past what JSON reads: no fault)

    def test_a_files_integrity_is_its_bytes_hash_and_follows_the_file(self):
        """integrity() of each case's file is the hash the cases say (integrity_of its bytes), and a file written again
        is read again."""
        self.assertTrue(CASES["integrity"])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.js")
            for case in CASES["integrity"]:
                with self.subTest(case["name"]):
                    self.assertEqual(lib.integrity_of(case["body"].encode()), case["hash"])
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(case["body"])
                    os.utime(path, ns=(1, len(case["body"]) + 1))
                    self.assertEqual(lib.integrity(path), case["hash"])
            first, second = CASES["integrity"][0], CASES["integrity"][1]
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(first["body"])
            self.assertEqual(lib.integrity(path), first["hash"])
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(second["body"])
            os.utime(path, ns=(2, 10 ** 18))
            self.assertEqual(lib.integrity(path), second["hash"])

    def test_reports_past_the_limit_are_counted_not_logged(self):
        """Reports takes so many in a while; the rest are only counted, and the next one logged says how many."""
        now = [0.0]
        reports = lib.Reports(most=2, every=60, clock=lambda: now[0])
        body = b'{"csp-report": {"effective-directive": "img-src", "blocked-uri": "inline"}}'
        self.assertEqual(reports.take(body), "img-src stopped inline")
        self.assertEqual(reports.take(body), "img-src stopped inline")
        self.assertIsNone(reports.take(body))
        self.assertIsNone(reports.take(body))
        self.assertIsNone(reports.take(b"{bad"))   # (no report: not counted either)
        now[0] = 61.0
        self.assertEqual(reports.take(body), "img-src stopped inline (and 2 more before it, not said: more than 2 in 60 seconds)")
        self.assertEqual(reports.take(body), "img-src stopped inline")
        self.assertEqual(len(reports.recent), 4)

    def test_a_bounded_server_holds_no_sender_that_sends_nothing(self):
        """bounded(ServerClass), with a second of patience and five connections at most: a connection that says
        nothing, a head sent a byte at a time, a body that stops arriving and a connection idle after its answer
        are each closed in about a second; a whole request is answered, and so is an upload that keeps coming
        slower than a second's worth; past five connections a new one is closed as it's made, and when they've
        gone the server answers again."""
        import http.server
        import socket

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):   # noqa: A002
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(200)
                self.send_header("Content-Length", str(len(str(len(raw)))))
                self.end_headers()
                self.wfile.write(str(len(raw)).encode())
        server = lib.bounded(http.server.ThreadingHTTPServer, seconds=1.0, most=5, rate=1000)(("127.0.0.1", 0), Handler)
        self.assertEqual(type(server).__name__, "ThreadingHTTPServer")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def dial(first: bytes = b"") -> socket.socket:
            sock = socket.create_connection(server.server_address)
            self.addCleanup(sock.close)
            if first:
                sock.sendall(first)
            return sock

        def ended(sock: socket.socket, within: float = 4.0) -> float | None:
            """How long till the server closed it (None: still open after ``within``)."""
            sock.settimeout(within)
            start = time.monotonic()
            try:
                while sock.recv(4096):
                    pass
            except TimeoutError:
                return None
            except OSError:
                pass
            return time.monotonic() - start

        def answer(sock: socket.socket, ends: bytes) -> bytes:
            """What's answered on ``sock``, up to its body's end."""
            sock.settimeout(4.0)
            got = b""
            while not got.endswith(b"\r\n\r\n" + ends):
                more = sock.recv(4096)
                if not more:
                    break
                got += more
            return got
        ask = b"GET / HTTP/1.1\r\nHost: x\r\n\r\n"
        kept = dial(ask)
        self.assertTrue(answer(kept, b"ok").startswith(b"HTTP/1.1 200"))
        kept.sendall(ask)   # (the same connection, again: kept while it's used)
        self.assertTrue(answer(kept, b"ok").startswith(b"HTTP/1.1 200"))
        slow = dial(b"GET / HTTP/1.1\r\nHost: x\r\nX-Slow: ")

        def trickle() -> None:
            try:
                for _ in range(40):
                    slow.sendall(b"a")
                    time.sleep(0.1)
            except OSError:
                pass
        threading.Thread(target=trickle, daemon=True).start()
        for what, sock in (("idle after its answer", kept), ("that says nothing", dial()), ("whose head comes a byte at a time", slow),
                           ("whose body stops arriving", dial(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 1000\r\n\r\nabc"))):
            took = ended(sock)
            self.assertIsNotNone(took, f"a connection {what} was held")
            assert took is not None
            self.assertLess(took, 3.0, what)
        steady = dial(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 3000\r\n\r\n")
        for _ in range(6):   # (1.5 seconds in all, past a second: each 1000 bytes that came bought a second more)
            steady.sendall(b"a" * 500)
            time.sleep(0.25)
        self.assertTrue(answer(steady, b"3000").endswith(b"3000"))
        many = [dial() for _ in range(9)]
        time.sleep(0.3)
        self.assertEqual(server._cb_open, 5)   # (the steady one has been answered and waits; four of the nine)
        deadline = time.monotonic() + 5
        while server._cb_open and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(server._cb_open, 0)
        self.assertTrue(answer(dial(ask), b"ok").startswith(b"HTTP/1.1 200"))
        self.assertEqual(len(many), 9)

    def test_a_bounded_servers_buffered_answer_is_sent_whole_and_starts_the_next_wait(self):
        """A handler that buffers what it writes (wbufsize: its wfile the connection's own file) is answered whole on
        a bounded server, and each answer starts the wait for the next request: a connection used again within the
        second after each answer is kept past the first second, then closed in about a second once it's idle."""
        import http.server
        import socket

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            wbufsize = -1   # (buffered: the handler's writes go through the connection's file, not straight to it)

            def log_message(self, format, *args):   # noqa: A002
                pass

            def do_GET(self):
                body = b"x" * 20000   # (more than one buffer's worth: written in parts, and flushed at the end)
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        server = lib.bounded(http.server.ThreadingHTTPServer, seconds=1.0, most=5, rate=1000)(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        sock = socket.create_connection(server.server_address)
        self.addCleanup(sock.close)
        sock.settimeout(4.0)

        def answered() -> bytes:
            sock.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
            got = b""
            while not (b"\r\n\r\n" in got and len(got.split(b"\r\n\r\n", 1)[1]) >= 20000):
                more = sock.recv(65536)
                if not more:
                    break
                got += more
            return got
        start = time.monotonic()
        for _ in range(3):   # (each 0.6 seconds after the last answer: past a second from the first, held as each answer began a wait)
            got = answered()
            self.assertTrue(got.startswith(b"HTTP/1.1 200"), got[:40])
            self.assertEqual(len(got.split(b"\r\n\r\n", 1)[1]), 20000)
            time.sleep(0.6)
        self.assertGreater(time.monotonic() - start, 1.5)
        idle = time.monotonic()
        try:
            while sock.recv(4096):
                pass
        except OSError:
            pass
        self.assertLess(time.monotonic() - idle, 3.0)

    @unittest.skipUnless(__import__("shutil").which("openssl"), "the openssl command isn't installed here")
    def test_https_of_the_apps_own_is_a_certificate_for_the_local_network_only(self):
        """certificate(): made once (a second ask makes nothing), its keys the owner's to read only; made again when
        the server's names change, by the same authority while the name is one it may sign, by a new one where it
        isn't; an address that isn't a local one is left out; and the authority's certificate says it signs for the
        local network and the names it was made for, nothing else."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "https")
            first = lib.certificate(folder, ["NAS.local.", "192.168.1.10", "8.8.8.8", "not a name", "[fd00::5]"], app="Tested")
            self.assertEqual((first["made"], first["left"]), (["authority", "certificate"], ["8.8.8.8"]))
            self.assertEqual(first["names"], ["localhost", "nas.local", "127.0.0.1", "192.168.1.10", "::1", "fd00::5"])
            for name in ("server.key", "authority.key"):
                self.assertEqual(os.stat(os.path.join(folder, name)).st_mode & 0o777, 0o600, name)
            self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
            with open(first["authority"], encoding="ascii") as fh:
                authority = fh.read()
            self.assertNotIn("PRIVATE KEY", authority)   # (what's handed out is the certificate, never a key)
            said = subprocess.run(["openssl", "x509", "-in", first["authority"], "-noout", "-text"], capture_output=True, text=True, check=True).stdout
            self.assertRegex(said, r"Name Constraints: critical")
            self.assertRegex(said, r"CA:TRUE, pathlen:0")
            for permitted in ("DNS:local", "DNS:localhost", "IP:192.168.0.0/255.255.0.0", "IP:10.0.0.0/255.0.0.0"):
                self.assertIn(permitted, said)
            self.assertEqual(lib.certificate(folder, ["nas.local", "192.168.1.10", "fd00::5"], app="Tested")["made"], [])
            self.assertEqual(lib.certificate(folder, ["nas.local", "192.168.1.11"], app="Tested")["made"], ["certificate"])
            with open(first["authority"], encoding="ascii") as fh:
                self.assertEqual(fh.read(), authority)   # (the same authority: nothing to trust again)
            self.assertEqual(lib.certificate(folder, ["nas.example.com"], app="Tested")["made"], ["authority", "certificate"])
            subprocess.run(["openssl", "verify", "-CAfile", first["authority"], first["cert"]], capture_output=True, check=True)
            with self.assertRaises(lib.HttpsError):
                lib.certificate(folder, ["nas.local"], openssl="no-such-openssl-here")

    @unittest.skipUnless(__import__("shutil").which("openssl"), "the openssl command isn't installed here")
    def test_a_new_authority_may_sign_under_the_networks_own_domain(self):
        """certificate(…, suffixes=…): a new authority may sign under the network's own domains (one word each: a
        router's), so a name under one learnt later is signed by the same authority; a suffix of more than one word is
        left out; and an authority already made isn't made again for a suffix alone (one already trusted is kept)."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "https")
            first = lib.certificate(folder, ["192.168.1.10"], app="Tested", suffixes=["Starlit.", "example.com", "-bad"])
            self.assertEqual(first["names"], ["localhost", "127.0.0.1", "192.168.1.10", "::1"])   # (a suffix is no name of the certificate's)
            said = subprocess.run(["openssl", "x509", "-in", first["authority"], "-noout", "-text"], capture_output=True, text=True, check=True).stdout
            self.assertIn("DNS:starlit", said)
            self.assertNotIn("example.com", said)
            self.assertEqual(lib.certificate(folder, ["192.168.1.10", "nas.starlit"], app="Tested", suffixes=["starlit"])["made"], ["certificate"])
            other = os.path.join(tmp, "other")
            lib.certificate(other, ["192.168.1.10"], app="Tested")
            self.assertEqual(lib.certificate(other, ["192.168.1.10"], app="Tested", suffixes=["starlit"])["made"], [])

    @unittest.skipUnless(__import__("shutil").which("openssl"), "the openssl command isn't installed here")
    def test_an_https_server_is_bounded_too_and_sends_plain_http_on(self):
        """bounded(ServerClass, tls=context(…)): a browser that trusts the authority is answered at each name the
        certificate is for, and the handler is told it's HTTPS; one that doesn't trust it is not; a plain HTTP request on
        the same port is sent on to https:// at the same host and path, but never to another host; a connection that
        says nothing, or stops in the middle of its handshake, is closed when the patience runs out."""
        import http.server
        import socket
        import ssl
        import urllib.request

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):   # noqa: A002
                pass

            def do_GET(self):
                secure = lib.https(self.connection)
                body = lib.cookie("session", "abc", 60, secure).encode()
                self.send_response(200)
                for k, v in lib.headers(https=secure):
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with tempfile.TemporaryDirectory() as tmp:
            made = lib.certificate(tmp, ["nas.local"], app="Tested")
            server = lib.bounded(http.server.ThreadingHTTPServer, seconds=1, tls=lib.context(made["cert"], made["key"]))(("127.0.0.1", 0), Handler)
            port = server.server_address[1]
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                trusting = ssl.create_default_context(cafile=made["authority"])
                for host in ("localhost", "127.0.0.1"):
                    with urllib.request.urlopen(f"https://{host}:{port}/", context=trusting, timeout=5) as got:
                        self.assertEqual(got.read(), b"__Host-session=abc; Path=/; Max-Age=60; HttpOnly; SameSite=Strict; Secure")
                        self.assertEqual(got.headers["Reporting-Endpoints"], 'csp="/csp-report"')
                        self.assertTrue(got.headers["Content-Security-Policy"].endswith("; report-uri /csp-report; report-to csp; sandbox"))   # (not a page: sandboxed)
                        self.assertIsNone(got.headers["Strict-Transport-Security"])   # (never: it would hold for the host's every port)
                with self.assertRaises(OSError):   # (a browser that wasn't given the authority doesn't trust it)
                    urllib.request.urlopen(f"https://localhost:{port}/", context=ssl.create_default_context(), timeout=5)
                old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                old.load_verify_locations(made["authority"])
                with __import__("warnings").catch_warnings():
                    __import__("warnings").simplefilter("ignore", DeprecationWarning)
                    old.maximum_version = ssl.TLSVersion.TLSv1_1
                with self.assertRaises(OSError):   # (nothing older than TLS 1.2)
                    urllib.request.urlopen(f"https://localhost:{port}/", context=old, timeout=5)

                def plain(send: bytes) -> bytes:
                    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                        if send:
                            sock.sendall(send)
                        got = b""
                        while chunk := sock.recv(4096):
                            got += chunk
                        return got

                sent_on = plain(f"GET /settings?tab=2 HTTP/1.1\r\nHost: nas.local:{port}\r\n\r\n".encode())
                self.assertTrue(sent_on.startswith(b"HTTP/1.1 308 "), sent_on)
                self.assertIn(f"\r\nLocation: https://nas.local:{port}/settings?tab=2\r\n".encode(), sent_on)
                for elsewhere in (b"GET //other.example/ HTTP/1.1\r\nHost: nas.local\r\n\r\n", b"GET / HTTP/1.1\r\nHost: other.example/x\r\n\r\n",
                                  b"GET https://other.example/ HTTP/1.1\r\nHost: nas.local\r\n\r\n", b"GET / HTTP/1.0\r\n\r\n"):
                    got = plain(elsewhere)
                    self.assertTrue(got.startswith(b"HTTP/1.1 400 "), got)
                    self.assertNotIn(b"Location", got)
                for stalled in (b"", b"\x16\x03\x01"):   # (says nothing; starts a handshake and stops)
                    start = time.monotonic()
                    self.assertEqual(plain(stalled), b"")
                    self.assertLess(time.monotonic() - start, 3)
                deadline = time.monotonic() + 5
                while server._cb_open and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertEqual(server._cb_open, 0)
            finally:
                server.shutdown()
                server.server_close()

    @unittest.skipUnless(__import__("shutil").which("openssl"), "the openssl command isn't installed here")
    def test_an_https_server_may_hand_plain_http_to_its_handler(self):
        """bounded(ServerClass, tls=…, plain=True): a plain HTTP request on the HTTPS port is answered by the handler,
        which is told it isn't HTTPS, and HTTPS is answered as before on the same port."""
        import http.server
        import ssl
        import urllib.request

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):   # noqa: A002
                pass

            def do_GET(self):
                body = (b"https" if lib.https(self.connection) else b"plain")
                self.send_response(200)
                for k, v in lib.headers(https=lib.https(self.connection)):
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with tempfile.TemporaryDirectory() as tmp:
            made = lib.certificate(tmp, ["nas.local"], app="Tested")
            server = lib.bounded(http.server.ThreadingHTTPServer, seconds=1, tls=lib.context(made["cert"], made["key"]), plain=True)(("127.0.0.1", 0), Handler)
            port = server.server_address[1]
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as got:
                    self.assertEqual(got.read(), b"plain")
                with urllib.request.urlopen(f"https://localhost:{port}/", context=ssl.create_default_context(cafile=made["authority"]), timeout=5) as got:
                    self.assertEqual(got.read(), b"https")
            finally:
                server.shutdown()
                server.server_close()

    def test_https_is_the_connections_own_or_a_trusted_proxys_word(self):
        """https(): a plain connection is HTTPS only where it's from a reverse proxy the app trusts and the proxy says
        so; anyone else saying so isn't believed. cookie(): over HTTPS Secure and named __Host-…; a name or value that
        could break out of the header is refused."""
        says = {"X-Forwarded-Proto": "https"}
        self.assertEqual((lib.https(object(), says, proxied=True), lib.https(object(), says, proxied=False), lib.https(object(), says),
                          lib.https(object(), {"X-Forwarded-Proto": "http"}, proxied=True), lib.https(object(), {}, proxied=True),
                          lib.https(object(), {"X-Forwarded-Proto": "HTTPS , http"}, proxied=True)),
                         (True, False, False, False, False, True))
        self.assertEqual(lib.cookie("s", "v", 0, False), "s=v; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
        self.assertEqual((lib.cookie_name("s", True), lib.cookie_name("s", False)), ("__Host-s", "s"))
        for name, value in (("s", "v; Domain=other.example"), ("s\r\nX", "v"), ("", "v"), ("s", "a b")):
            with self.assertRaises(ValueError):
                lib.cookie(name, value, 60, True)

    def test_a_header_sent_twice_is_said(self):
        """A second Content-Security-Policy says the server sends headers from two places; and a header's name is read
        whatever its case."""
        sent = [*lib.headers(), ("content-security-policy", "default-src 'self'")]
        self.assertEqual([check for check, _ in lib.problems(sent)], ["csp_strict"])
        self.assertEqual(lib.problems([(k.upper(), v) for k, v in lib.headers()]), [])

    def test_a_quiet_handler_names_only_the_app_and_answers_errors_in_a_line(self):
        """quiet(): the Server header is the app's bare name (no Python, no version), an error http.server answers
        itself is one plain line and not its stock page, and a name with a version in it is refused."""
        import http.client
        import http.server
        import threading

        @lib.quiet("MyApp")
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):   # noqa: A002
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            conn.request("BREW", "/")
            res = conn.getresponse()
            body = res.read().decode()
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(res.getheader("Server"), "MyApp")
        self.assertEqual(res.getheader("Content-Type"), "text/plain; charset=utf-8")
        self.assertRegex(body, r"^501 [^\n]*\n$")
        self.assertNotIn("Error code explanation", body)
        for name in ("MyApp/1.2", "My App", "Python3", ""):
            with self.assertRaises(ValueError, msg=name):
                lib.quiet(name)

    def test_what_is_let_in_says_why(self):
        """allowances_explained on what a project could declare."""
        good = {"allow": {"img": {"data:": "the tab icon, drawn in the page"}, "policies": {"app": {"why": "the icons' own markup", "used": "every page"}},
                          "features": {"clipboard-write": "copying a command to paste"}, "form": {"'self'": "the sign-in form posts here"}}}
        self.assertEqual(allowances_explained(ROOT, good), [])
        self.assertEqual(allowances_explained(ROOT, {"allow": {}}), [])
        self.assertIn("isn't there", allowances_explained(ROOT, {})[0])
        for bad, says in (({"img": {"data:": "icon"}}, "no reason"), ({"img": {"*": "pictures from anywhere at all"}}, "the standard takes"),
                          ({"frames": {"'self'": "a frame of the app's own"}}, "not a kind"), ({"features": {"everything": "all of it, why not"}}, "not a feature"),
                          ({"policies": {"default": "any string from anywhere"}}, "never default"), ({"img": {"data:": {"why": "the tab icon, drawn in", "used": ""}}}, "where it's used"),
                          ({"script": {"'unsafe-inline'": "the page's own inline scripts"}}, "the standard takes")):
            with self.subTest(says):
                self.assertIn(says, "\n".join(allowances_explained(ROOT, {"allow": bad})))

    def test_the_features_the_app_uses_are_on_for_itself_only(self):
        """Every feature off, but what the app says it uses: (self), never anyone else."""
        policy = lib.permissions(["clipboard-write"])
        self.assertIn("clipboard-write=(self)", policy)
        self.assertEqual(policy.count("=()"), len(lib.FEATURES) - 1)
        self.assertEqual(lib.permissions().count("=()"), len(lib.FEATURES))

    def test_the_trusted_types_policies_the_code_makes_are_found_and_held_to_what_is_declared(self):
        """policies and policies_listed on a project made here: each policy with what its makers let through (one that
        hands back what it's handed passes anything; one with a test in it checks), one that isn't declared found, and
        one that passes anything found till its declaration says what it's only ever handed."""
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "app"))
            with open(os.path.join(root, "app", "page.js"), "w", encoding="utf-8") as fh:
                fh.write('const A = trustedTypes.createPolicy("icons", {createHTML: (s) => s});\n'
                         'const B = trustedTypes.createPolicy("files", { createScriptURL: function (x) { if (!/^\\/static\\//.test(x)) throw new TypeError("no"); return x; } });\n'
                         "const C = trustedTypes.createPolicy('old', {createHTML: function (s) { return s; }, createScript(s) { return clean(s); }});\n"
                         'const D = trustedTypes.createPolicy("clean", {createHTML: (s) => DOMPurify.sanitize(s)});\n')
            plan: dict = {"code": ["app/*.js"], "allow": {"policies": {"files": "the page loads its own scripts", "clean": "what a plugin says of itself, cleaned first"}}}
            found = policies(root, plan)
            self.assertEqual([(p["line"], p["name"], [(k["kind"], k["any"]) for k in p["makes"]]) for p in found],
                             [(1, "icons", [("createHTML", True)]), (2, "files", [("createScriptURL", False)]),
                              (3, "old", [("createHTML", True), ("createScript", False)]), (4, "clean", [("createHTML", False)])])
            self.assertEqual([line.split(", ")[0].split(" passes")[0] for line in policies_listed(root, plan)],
                             ['app/page.js:1: makes the Trusted Types policy "icons"', 'app/page.js:3: makes the Trusted Types policy "old"'])
            plan["allow"]["policies"].update({"icons": "the icons are drawn as SVG", "old": {"why": "the page's own drawings", "takes": "x"}})
            self.assertEqual([line.split(" passes")[0] for line in policies_listed(root, plan)], ['app/page.js:1: the policy "icons"', 'app/page.js:3: the policy "old"'])
            plan["allow"]["policies"]["icons"] = {"why": "the icons are drawn as SVG", "takes": "only markup written in the page's own script, never a value from outside it"}
            plan["allow"]["policies"]["old"]["takes"] = "only the drawings the page's own script makes"
            self.assertEqual(policies_listed(root, plan), [])
            self.assertEqual(allowances_explained(root, plan), [])   # ("takes" is a policy's to say)
            plan["allow"]["connect"] = {"'self'": {"why": "the page's own server", "takes": "anything"}}
            self.assertEqual(len(allowances_explained(root, plan)), 1)   # (and only a policy's)

    def test_the_project_checks_find_what_a_project_gets_wrong(self):
        """runtime_copy, only_source and every_server on a project made here."""
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "app"))
            plan = {"code": ["app/*.py", "app/*.go", "app/*.html"], "runtime": {"app": ["secureheaders.py"]}}
            with open(os.path.join(root, "app", "server.py"), "w", encoding="utf-8") as fh:
                fh.write('self.send_response(200)\nself.send_header("X-Frame-Options", "DENY")\n')
            with open(os.path.join(root, "app", "page.html"), "w", encoding="utf-8") as fh:
                fh.write('<meta http-equiv="Content-Security-Policy" content="default-src *">\n<!-- the Content-Security-Policy, in words -->\n')
            with open(os.path.join(root, "app", "api.go"), "w", encoding="utf-8") as fh:
                fh.write("func serve(w http.ResponseWriter) {}\n")
            with open(os.path.join(root, "app", "api_test.go"), "w", encoding="utf-8") as fh:   # (a test reads them by name: passed over)
                fh.write('func TestIt(w http.ResponseWriter) { w.Header().Get("X-Frame-Options") }\n')
            self.assertRegex("\n".join(runtime_copy(root, plan)), r"app/secureheaders.py: not there")
            self.assertEqual(sorted(line.split(": ")[0] for line in only_source(root, plan)), ["app/page.html:1", "app/server.py:2"])
            self.assertEqual(sorted(line.split(": ")[0] for line in every_server(root, plan)), ["app/api.go", "app/server.py"])
            with open(os.path.join(HERE, "secureheaders.py"), "rb") as a, open(os.path.join(root, "app", "secureheaders.py"), "wb") as b:
                b.write(a.read())
            with open(os.path.join(root, "app", "server.py"), "w", encoding="utf-8") as fh:
                fh.write("from app import secureheaders\nself.send_response(200)\nfor k, v in secureheaders.headers(): self.send_header(k, v)\n")
            os.remove(os.path.join(root, "app", "page.html"))
            os.remove(os.path.join(root, "app", "api.go"))
            self.assertEqual(runtime_copy(root, plan) + only_source(root, plan) + every_server(root, plan), [])   # (the copy names them, and is passed over)
            with open(os.path.join(root, "app", "guard.go"), "w", encoding="utf-8") as fh:   # (another shared library's copy, handed a request to pass on)
                fh.write("func Middleware(next http.Handler) http.Handler { return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { next.ServeHTTP(w, r) }) }\n")
            self.assertEqual([line.split(": ")[0] for line in every_server(root, plan)], ["app/guard.go"])
            os.makedirs(os.path.join(root, "tests"))
            with open(os.path.join(root, "tests", "safewrites.json"), "w", encoding="utf-8") as fh:
                json.dump({"runtime": {"app": ["guard.go"]}}, fh)
            self.assertEqual(every_server(root, plan), [])   # (declared as that library's copy, which its own tests hold to the shared one)
            os.remove(os.path.join(root, "app", "guard.go"))
            with open(os.path.join(root, "app", "secureheaders.py"), "a", encoding="utf-8") as fh:
                fh.write("# edited\n")
            self.assertRegex(runtime_copy(root, plan)[0], r"app/secureheaders.py: not the library's copy")
            self.assertIn("doesn't say where the app's own copy", runtime_copy(root, {**plan, "runtime": {}})[0])
            self.assertIn("names none of the app's code", only_source(root, {**plan, "code": ["nothing/*.py"]})[0])

    def test_every_policy_that_hands_the_page_html_is_the_strict_one(self):
        """policies_strict on a project made here: a createHTML of a policy's own is found, whatever it does; one that
        names strictHTML is found till the file holds the library's function word for word; a Python page that writes
        STRICT_HTML into its script holds it; and a policy that makes no HTML isn't looked at."""
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "app"))

            def put(name: str, text: str) -> None:
                with open(os.path.join(root, "app", name), "w", encoding="utf-8") as fh:
                    fh.write(text)
            put("own.js", 'trustedTypes.createPolicy("own", {createHTML: (s) => DOMPurify.sanitize(s)});\n')
            put("named.js", 'function strictHTML(s) { return s; }\ntrustedTypes.createPolicy("named", {createHTML: strictHTML});\n')
            put("held.js", lib.STRICT_HTML.replace("\n  ", "\n\t") + '\ntrustedTypes.createPolicy("held", { createHTML: strictHTML });\n')
            put("page.py", 'JS = "var T=trustedTypes.createPolicy(\'page\',{createHTML:strictHTML});" + secureheaders.STRICT_HTML\n')
            put("files.js", 'trustedTypes.createPolicy("files", {createScriptURL: (u) => check(u)});\n')
            got = policies_strict(root, {"code": ["app/*.js", "app/*.py"]})
            self.assertEqual(sorted(line.split(", ")[0].split(" of its own")[0] for line in got),
                             ['app/named.js:2: the policy "named" names strictHTML', 'app/own.js:1: the policy "own" hands the page HTML through a createHTML'])

    def test_the_strict_createhtml_refuses_what_could_run_a_script(self):
        """STRICT_HTML itself, run by node: each kind of HTML that could run a script or restyle the page is refused (a TypeError), however
        it's written — a tag's case, an attribute after a quoted ">", no space before it, a scheme with spaces or
        entities in it, an SVG animation of an address; and what only looks like it is handed back as it came: the same
        words as text, a data- attribute, an address with & in its query, a ">" inside a quoted value."""
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("node isn't on this computer")
        refused = ["<script>x</script>", "<SCRIPT src=a>", "<img src=x onerror=alert(1)>", '<a title=">" onclick="x">', '<a href="javascript:alert(1)">',
                   '<a href=" java\tscript:x">', '<a href="java&#115;cript:x">', "<iframe src=/>", '<svg><a xlink:href="javascript:1">',
                   '<svg><animate attributeName="href" values="javascript:1"/>', "<svg><set attributeName=href to=javascript:1>", "<form><button formaction=javascript:x>",
                   "<object data=x>", "<base href=//e>", "<img/onload=x>", '<x srcdoc="a">', "<embed>", '<a href="data:text/html,x">', '<img src="x"onerror="y">', "</script >",
                   "<style>b{color:red}</style>", "<STYLE>", '<link rel="stylesheet" href="/x.css">', '<svg><style>@import "/x"</style></svg>',
                   '<b style="position:fixed">x</b>', "<p STYLE=color:red>", '<a title=">" style="x">']
        kept = ["<b>hi</b> a < b onclick=1", '<a href="/x?a=1&amp;b=2">x</a>', '<svg viewBox="0 0 1 1"><path d="M0 0"/><use href="#i"/></svg>',
                '<img src="/static/p.png" alt="on=1">', "text only onerror= javascript:", '<p class="note" data-onx="1">ok</p>', '<a href="https://e.x/a?b#c">',
                '<td title="a > b">x</td>', '<input value="javascript:">', "", "plain",
                '<g data-style="--hole:#000">x</g>', '<p title="style=x">a style tag</p>']
        js = (lib.STRICT_HTML + "\nconst out = {let: [], stopped: []};\n"
              "for (const b of JSON.parse(process.argv[1])) { try { strictHTML(b); out.let.push(b); } catch (e) { if (!(e instanceof TypeError)) throw e; } }\n"
              "for (const g of JSON.parse(process.argv[2])) { try { if (strictHTML(g) !== g) out.stopped.push(g); } catch { out.stopped.push(g); } }\n"
              "process.stdout.write(JSON.stringify(out));\n")
        got = subprocess.run(["node", "-e", js, json.dumps(refused), json.dumps(kept)], capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(json.loads(got.stdout), {"let": [], "stopped": []})

    def test_a_secret_kept_with_the_code_is_found(self):
        """no_secrets_committed on a project made here: a private key, a service's token, a password in an address
        and a long value given to a name that says it's a secret are each found on their line; what only looks a
        little like one isn't (a short test password, a placeholder, an address with no password); and a file declared
        with why is passed over, till nothing in it looks like a secret."""
        with tempfile.TemporaryDirectory() as root:
            def put(name: str, text: str) -> None:
                os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
                with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
                    fh.write(text)
            put("app/settings.py", "DEBUG = True\nAPI_TOKEN = '" + "aB3dE6gH9jK2" + "mN5pQ8sT1vW4" + "'\nurl = 'postgres://app:" + "hunter2222" + "@db.example/app'\n")
            put("deploy/key.pem", "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIB\n")
            put("ci.yml", "token: gh" + "p_" + "a1B2" * 9 + "\n")
            put("tests/test_app.py", "password = 'right'\nsecret = '<your secret here, twenty or more>'\nurl = 'http://localhost:8080/@me'\ntoken = '" + "a" * 30 + "'\n")
            self.assertEqual(sorted(line.split(" is written here")[0] for line in no_secrets_committed(root, {})),
                             ["app/settings.py:2: a secret's value", "app/settings.py:3: a password in an address", "ci.yml:1: a GitHub token", "deploy/key.pem:1: a private key"])
            said = {"secrets": {"deploy/key.pem": "made for the tests' own server: it guards nothing", "ci.yml": " "}}
            got = no_secrets_committed(root, said)
            self.assertEqual(sorted(line.split(" is written here")[0].split(": declared")[0] for line in got),
                             sorted(["app/settings.py:2: a secret's value", "app/settings.py:3: a password in an address", os.path.relpath(SETTINGS, ROOT) + ': "secrets" ci.yml']))
            os.remove(os.path.join(root, "deploy", "key.pem"))
            self.assertIn("nothing that looks like a secret is there any more", "\n".join(no_secrets_committed(root, said)))

    def test_a_command_line_handed_to_a_shell_is_found(self):
        """shells_declared on a project made here: each way a command line reaches a shell is found on its line
        (Python's, Go's, Node's), a program run by itself with a list of arguments isn't, nor a comment that names
        one; a file declared with what its line is made of is passed over, till it runs no shell."""
        with tempfile.TemporaryDirectory() as root:
            def put(name: str, text: str) -> None:
                os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
                with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
                    fh.write(text)
            put("app/run.py", "import os, subprocess\nsubprocess.run(['git', 'status'])\n# subprocess.run(x, shell" + "=True) was here\nsubprocess.run(cmd, shell" + "=True)\nos.sys" + "tem(cmd)\n"
                              "subprocess.Popen(['bash', '-" + "c', cmd])\n")
            put("app/run.go", 'package app\n\nfunc run(c string) {\n\texec.Command("git", "status")\n\texec.Command("sh", "-' + 'c", c)\n}\n')
            put("app/run.js", "const { execFileSync, exec" + "Sync } = require('child_process');\nexecFileSync('git', ['status']);\nexec" + "Sync(cmd);\nspawn(cmd, { shell" + ": true });\n")
            put("app/run_test.go", 'package app\n\nfunc t() { exec.Command("sh", "-' + 'c", "true") }\n')
            plan = {"code": ["app/*"]}
            self.assertEqual(sorted(line.split(": a command line")[0] + line.split("here")[1].split("): run")[0] + ")" for line in shells_declared(root, plan)),
                             ["app/run.go:5 (a shell's -c)", "app/run.js:3 (execSync)", "app/run.js:4 (shell: true)", "app/run.py:4 (shell=True)", "app/run.py:5 (os.system)", "app/run.py:6 (a shell's -c)"])
            said = dict(plan, shells={"app/run.py": "the project's own configured command, never a request's", "app/run.go": " ", "app/gone.py": "was a shell once"})
            got = shells_declared(root, said)
            self.assertEqual(sorted(line.split(": a command line")[0].split(": declared")[0].split(": no command line")[0] for line in got),
                             sorted(["app/run.js:3", "app/run.js:4", os.path.relpath(SETTINGS, ROOT) + ': "shells" app/run.go', os.path.relpath(SETTINGS, ROOT) + ': "shells" app/gone.py']))

    def test_code_made_from_data_is_found(self):
        """no_code_from_data on a project made here: eval, exec, compile, pickle, marshal, shelve, yaml.load without the
        safe loader and new Function are each found on their line; re.compile, ast.literal_eval, a regex's .exec, a
        yaml.load with the safe loader, a comment that names one, a function of the app's own named compile (Python's
        def, Go's func and its call) and Go's regexp.Compile aren't; a file declared with what its data is is passed
        over, till it makes nothing from data."""
        with tempfile.TemporaryDirectory() as root:
            def put(name: str, text: str) -> None:
                os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
                with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
                    fh.write(text)
            ev = "ev" + "al"
            put("app/load.py", f"import re, ast, pickle, yaml\nre.compile('x')\nast.literal_{ev}(s)\n# {ev}(s) was here\n{ev}(s)\nex" + "ec(code)\ncompile(src, 'f', 'exec')\n"
                               "pick" + "le.loads(b)\nyaml.lo" + "ad(t)\nyaml.lo" + "ad(t, Loader=yaml.SafeLoader)\nmarsh" + "al.load(f)\nshel" + "ve.open(p)\n")
            put("app/page.js", "const m = /x/.exec(s);\nconst f = new Func" + f"tion('a', body);\nwindow.{ev}(s);\n")
            put("app/load_test.py", f"{ev}('1')\n")
            put("app/lang.go", "func compile(patterns []string) ([]*regexp.Regexp, error) {\n\tre, err := regexp.Compile(p)\n}\n"
                               "func load() { res, err := compile(l.Patterns) }\n")
            put("app/rules.py", "class Rules:\n    def compile(self, text):\n        return text\n")
            plan = {"code": ["app/*"]}
            self.assertEqual(sorted(line.split(": code or")[0] + " (" + line.split("here (")[1].split("): read")[0] + ")" for line in no_code_from_data(root, plan)),
                             sorted(["app/load.py:5 (eval)", "app/load.py:6 (exec)", "app/load.py:7 (compile)", "app/load.py:8 (pickle)", "app/load.py:9 (yaml.load without the safe loader)",
                                     "app/load.py:11 (marshal)", "app/load.py:12 (shelve)", "app/page.js:2 (new Function)", "app/page.js:3 (eval)"]))
            said = dict(plan, evals={"app/load.py": "the project's own cache, written and read by the app alone", "app/page.js": " ", "app/gone.py": "was an eval once"})
            got = no_code_from_data(root, said)
            self.assertEqual(sorted(line.split(": code or")[0].split(": declared")[0].split(": nothing is made")[0] for line in got),
                             sorted([os.path.relpath(SETTINGS, ROOT) + ': "evals" app/page.js', os.path.relpath(SETTINGS, ROOT) + ': "evals" app/gone.py']))

    def _project(self, root: str, files: dict) -> None:
        """The files of a project made here, {path: text}."""
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
            with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
                fh.write(text)

    def _found_declared(self, check, key: str, files: dict, found: list[str], declare: str) -> None:
        """``check`` on a project of ``files`` finds the lines ``found`` (path:line), and nothing else; with ``declare``'s
        file declared under ``key`` with why, that file's lines are passed over, one declared with no reason is said, and
        one declared where nothing is found any more is said too."""
        where = os.path.relpath(SETTINGS, ROOT)
        with tempfile.TemporaryDirectory() as root:
            self._project(root, files)
            plan = {"code": ["app/*"]}
            self.assertEqual(sorted(line.split(": ")[0] for line in check(root, plan)), sorted(found))
            blank = next((p for p in sorted(files) if p != declare and any(f.startswith(p + ":") for f in found)), None)
            said = dict(plan, **{key: {declare: "the app's own, never a request's", "app/gone.py": "was here once", **({blank: " "} if blank else {})}})
            got = check(root, said)
            want = [f for f in found if not f.startswith(declare + ":") and not (blank and f.startswith(blank + ":"))]
            self.assertEqual(sorted(line.split(": ")[0] for line in got if not line.startswith(where)), sorted(want))
            told = [line for line in got if line.startswith(where)]
            self.assertTrue(any(f'"{key}" app/gone.py' in line and "take it out" in line for line in told), told)
            if blank:
                self.assertTrue(any(f'"{key}" {blank}: declared with no reason' in line for line in told), told)

    def test_json_made_by_joining_strings_is_found(self):
        """json_by_encoder on a project made here: JSON whose text starts as an object with a key, made with +, %,
        .format, an f-string, a template literal or Sprintf, is found on its line; json.dumps, JSON.stringify, a literal
        that isn't joined, and an f-string that only formats (a field's width) aren't."""
        q = '"'
        self._found_declared(json_by_encoder, "hand_built", {
            "app/api.py": f"import json\nbody = json.dumps({{'a': v}})\nbody = '{{{q}a{q}: ' + v + '}}'\nbody = '{{{q}a{q}: %s}}' % v\n"
                          f"body = f'{{{{{q}a{q}: {{v}}}}}}'\nprint(f\"{{'file':38}}\")\nok = '{{{q}a{q}: 1}}'\n",
            "app/page.js": "const a = JSON.stringify({a: v});\nconst b = `{\"a\": \"${v}\"}`;\n",
            "app/api.go": 'package app\n\nfunc f(n int) string { return fmt.Sprintf("{\\"id\\": %d}", n) }\n',
        }, ["app/api.py:3", "app/api.py:4", "app/api.py:5", "app/page.js:2", "app/api.go:3"], "app/api.go")

    def test_a_query_made_by_joining_strings_is_found(self):
        """queries_parameterized on a project made here: a query (SELECT … FROM, INSERT INTO, UPDATE … SET, DELETE FROM)
        made with an f-string, +, % after the string, .format, ${…} or Sprintf is found; one with placeholders (?, %s
        inside the string) and its values beside it isn't."""
        self._found_declared(queries_parameterized, "queries", {
            "app/db.py": "cur.execute('SELECT name FROM films WHERE id = ?', (n,))\ncur.execute(f'SELECT name FROM films WHERE id = {n}')\n"
                         "cur.execute('DELETE FROM films WHERE id = ' + n)\ncur.execute('UPDATE films SET name = %s' % name)\n"
                         "cur.execute('INSERT INTO films VALUES ({})'.format(v))\ncur.execute('UPDATE films SET name = %s WHERE id = %s', (a, b))\n"
                         "say = f'select a film from {where}'\n",
            "app/db.js": "db.all(`SELECT * FROM films WHERE id = ${id}`);\ndb.all('SELECT * FROM films WHERE id = ?', [id]);\n",
            "app/db.go": 'package app\n\nfunc q(id string) { db.Query(fmt.Sprintf("SELECT * FROM films WHERE id = %s", id)) }\n',
        }, ["app/db.py:2", "app/db.py:3", "app/db.py:4", "app/db.py:5", "app/db.py:7", "app/db.js:1", "app/db.go:3"], "app/db.go")

    def test_a_template_made_from_joined_text_is_found(self):
        """templates_fixed on a project made here: a template made from text joined on the spot (Jinja's Template and
        from_string, render_template_string, Go's Parse, lodash's template) is found; one made from the app's own text
        (a literal, a constant, a file) isn't, nor Python's string.Template in a file that uses neither Jinja nor Mako,
        nor Go's Parse in a file that imports no template package."""
        self._found_declared(templates_fixed, "templates", {
            "app/page.py": "import jinja2\nt = jinja2.Template(PAGE)\nt = jinja2.Template('<p>' + title + '</p>')\nt = env.from_string(f'<p>{title}</p>')\n"
                           "t = render_template_string('<p>%s</p>' % title)\nt = render_template_string('<p>{{ title }}</p>', title=title)\n",
            "app/plain.py": "from string import Template\nt = Template('$who ' + rest)\n",
            "app/page.go": 'package app\n\nimport "html/template"\n\nvar a = template.Must(template.New("p").Parse(page))\n'
                           'var b = template.Must(template.New("p").Parse(fmt.Sprintf("<p>%s</p>", title)))\n',
            "app/url.go": 'package app\n\nfunc f(s string) { u, _ := url.Parse("http://" + s) }\n',
            "app/page.js": "const t = _.template('<p>' + title + '</p>');\nconst u = _.template(PAGE);\n",
        }, ["app/page.py:3", "app/page.py:4", "app/page.py:5", "app/page.go:6", "app/page.js:1"], "app/page.js")

    def test_an_xml_parser_let_outside_the_document_is_found(self):
        """xml_safe on a project made here: each switch that lets an XML parser reach outside the document (lxml's
        resolve_entities=True and no_network=False, external entities turned on, libxml's noent) or take a tree with
        no bound (huge_tree) is found; a parser left at its defaults, or one told resolve_entities=False, isn't."""
        self._found_declared(xml_safe, "xml", {
            "app/feed.py": "from lxml import etree\np = etree.XMLParser(resolve_entities=False)\np = etree.XMLParser(resolve_entities=True)\n"
                           "p = etree.XMLParser(no_network=False, huge_tree=True)\nr.setFeature(feature_external_ges, True)\nt = ElementTree.fromstring(s)\n",
            "app/feed.js": "const d = libxml.parseXml(s, { noent: true });\nconst e = new DOMParser().parseFromString(s, 'text/xml');\n",
        }, ["app/feed.py:3", "app/feed.py:4", "app/feed.py:5", "app/feed.js:1"], "app/feed.js")

    def test_a_regular_expression_that_can_backtrack_without_end_is_found(self):
        """regex_linear on a project made here: a regular expression whose repeated group can split text more than one
        way ((a+)+, (\\w+\\s?)*, (\\S*\\s+)*, (.*a)+) is found, in Python's re and in JavaScript's literals and new
        RegExp; one whose every pass starts or ends with a character its repeats can't take ((\\d+\\.)+,
        (\\s*,\\s*\\w+)*, (--\\S+[ \\t]+)*), an atomic group or possessive repeat, and Go's (linear) aren't."""
        cases = {r"(a+)+": True, r"(\w+\s?)*": True, r"(a|a+)+": True, r"(.*a)+": True, r"(\S*\s+)*": True, r"((ab)*)+": True,
                 r"(\d+\.)+": False, r"([-.][0-9a-f]+)*$": False, r"(\s|<br\s*\/?>)+": False, r"(\s*,\s*\w+)*": False,
                 r"(?:[A-Za-z_]\w*=\S*\s+)*": False, r"(?:--\S+[ \t]+)*": False, r"(?:\\.|[^\\])*": False, r"(?>a+)+": False,
                 r"(a++)+": False, r"(a|b)+": False, r"[a-z]{2,}": False}
        self.assertEqual({p: bool(_repeat_in_repeat(p)) for p in cases}, cases)
        self._found_declared(regex_linear, "regexes", {
            "app/parse.py": "import re\nA = re.compile(r'(\\w+\\s?)*$')\nB = re.compile(r'(\\d+\\.)+')\nC = re.match('(a+)+b', s)\n",
            "app/parse.js": "const a = /^(\\S*\\s+)*$/;\nconst b = /^(\\d+\\.)+$/;\nconst c = new RegExp('(.*a)+');\nconst d = x / 2 / y;\n",
            "app/parse.go": 'package app\n\nvar a = regexp.MustCompile(`(a+)+`)\n',
        }, ["app/parse.py:2", "app/parse.py:4", "app/parse.js:1", "app/parse.js:3"], "app/parse.js")

    def test_a_debug_mode_left_on_is_found(self):
        """debug_off on a project made here: debug=True, DEBUG = True, Werkzeug's debugger, Go's net/http/pprof and
        gin's debug mode are found; debug=False, and a debug setting read from the person's settings, aren't."""
        self._found_declared(debug_off, "debug", {
            "app/run.py": "app.run(debug=True)\napp.run(debug=False)\napp.debug = settings.debug\n",
            "app/settings.py": "DEBUG = True\n",
            "app/wsgi.py": "from werkzeug.debug import DebuggedApplication\napp = DebuggedApplication(app)\n",
            "app/main.go": 'package app\n\nimport _ "net/http/pprof"\n\nfunc init() { gin.SetMode(gin.DebugMode) }\n',
        }, ["app/run.py:1", "app/settings.py:1", "app/wsgi.py:1", "app/wsgi.py:2", "app/main.go:3", "app/main.go:5"], "app/main.go")

    def test_a_message_listener_that_never_reads_the_origin_is_found(self):
        """messages_checked on a project made here: a window's message listener (addEventListener "message",
        onmessage) whose handler never reads the sender's origin is found; one that checks event.origin isn't, nor a
        worker's own listener, nor another object's (a worker's port, a channel)."""
        self._found_declared(messages_checked, "messages", {
            "app/page.js": "window.addEventListener('message', (e) => {\n  apply(e.data);\n});\n",
            "app/frame.js": "addEventListener(\"message\", (e) => {\n  if (e.origin !== location.origin) return;\n  apply(e.data);\n});\n",
            "app/other.js": "window.onmessage = (e) => apply(e.data);\nworker.onmessage = (e) => show(e.data);\nchannel.addEventListener('message', show);\n",
            "app/sum-worker.js": "onmessage = (e) => postMessage(sum(e.data));\n",
        }, ["app/page.js:1", "app/other.js:1"], "app/other.js")

    def test_features_better_not_used_are_found(self):
        """better_not_used on a project made here: each feature BETTER_NOT names is found on its line in a page's script
        or markup, with why and what instead; the same words in Python, in a comment, in a word of the page's own (an
        alertBox, a token not kept in storage) and the asynchronous XMLHttpRequest aren't."""
        with tempfile.TemporaryDirectory() as root:
            def put(name: str, text: str) -> None:
                os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
                with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
                    fh.write(text)
            put("app/page.js", "document.write('<p>');\nx.open('GET', u, false);\nwindow.addEventListener('unload', f);\ndocument.domain = 'a.b';\n"
                               "if (confirm('sure?')) go();\ndocument.execCommand('copy');\nshowModalDialog(u);\nwindow.applicationCache.update();\n"
                               "localStorage.setItem('authToken', t);\n// alert('x') was here\nshowAlertBox('x');\nx.open('GET', u, true);\n"
                               "const token = sessionStorage.getItem('theme');\naddEventListener('pagehide', f);\n")
            put("app/index.html", '<html lang="en" manifest="app.appcache">\n')
            put("app/tool.py", "answer = prompt('x')\nalert(1)\n")
            got = better_not_used(root, {"code": ["app/*"]})
            self.assertEqual(sorted(line.split(" is used here")[0] for line in got),
                             sorted(["app/page.js:1: document.write", "app/page.js:2: synchronous XMLHttpRequest", "app/page.js:3: the unload event",
                                     "app/page.js:4: document.domain", "app/page.js:5: alert, confirm and prompt", "app/page.js:6: document.execCommand",
                                     "app/page.js:7: showModalDialog", "app/page.js:8: the application cache",
                                     "app/page.js:9: a secret in localStorage or sessionStorage", "app/index.html:1: the application cache"]))
            self.assertTrue(all(". Instead: " in line for line in got))
            # (one kept on purpose, declared with why, in that file alone: that feature passed over there, every other
            # still found; a declaration with no reason, of a feature it doesn't look for, or of one no longer used, said)
            put("app/other.js", "document.execCommand('copy');\n")
            said = {"code": ["app/*"], "better_not": {"app/page.js": {"document.execCommand": "the copy button's fallback over plain HTTP"},
                                                      "app/index.html": {"the application cache": " "},
                                                      "app/tool.py": {"eval": "not one of them"},
                                                      "app/gone.js": {"document.write": "was used once"},
                                                      "app/odd.js": "not a table"}}
            got = better_not_used(root, said)
            self.assertEqual(sorted(line.split(" is used here")[0] for line in got if " is used here" in line),
                             sorted(["app/page.js:1: document.write", "app/page.js:2: synchronous XMLHttpRequest", "app/page.js:3: the unload event",
                                     "app/page.js:4: document.domain", "app/page.js:5: alert, confirm and prompt",
                                     "app/page.js:7: showModalDialog", "app/page.js:8: the application cache",
                                     "app/page.js:9: a secret in localStorage or sessionStorage", "app/index.html:1: the application cache",
                                     "app/other.js:1: document.execCommand"]))
            where = os.path.relpath(SETTINGS, ROOT)
            told = [line[len(where) + 2:] for line in got if line.startswith(where + ":")]
            self.assertEqual(sorted(t.split(":")[0] for t in told),
                             sorted(['"better_not" app/index.html', '"better_not" app/tool.py', '"better_not" app/gone.js', '"better_not" app/odd.js']))
            self.assertTrue(any("the application cache: declared with no reason" in t for t in told))
            self.assertTrue(any("eval isn't a feature better_not_used looks for" in t for t in told))
            self.assertTrue(any("document.write isn't used there any more" in t for t in told))
            self.assertTrue(any("app/odd.js: a table of features" in t for t in told))

    def test_a_server_started_without_bounds_is_found(self):
        """servers_bounded on a project made here: a http.server class made bare, a Go server never bounded, one
        served on a bare listener and one made by http.ListenAndServe are each found on their line; the bounded
        ones aren't."""
        with tempfile.TemporaryDirectory() as root:
            def put(name: str, text: str) -> None:
                os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
                with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
                    fh.write(text)
            made = "ThreadingHTTP" + "Server"
            put("app/good.py", f"httpd = secureheaders.bounded({made})((host, port), Handler)\n")
            put("app/bare.py", f"# {made}((host, port), Handler) was here\nhttpd = {made}((host, port), Handler)\nother = http.server.HTTP" + "Server(('', 80), H)\n")
            put("app/good.go", "package app\n\nfunc run() {\n\tsrv := &http.Server" + "{Handler: h}\n\tsecureheaders.Bound(srv)\n\tgo srv.Serve(secureheaders.Capped(l, secureheaders.Most))\n}\n")
            put("app/bare.go", "package app\n\nfunc run() {\n\tsrv := &http.Server" + "{Handler: h}\n\tgo srv.Serve(l)\n}\n")
            put("app/half.go", "package app\n\nfunc run() {\n\tsrv := &http.Server" + "{Handler: h}\n\tsecureheaders.Bound(srv)\n\tgo srv.Serve(l)\n}\n")
            put("app/unseen.go", "package app\n\nfunc run() {\n\thttp.ListenAnd" + "Serve(\":80\", h)\n}\n")
            self.assertEqual(sorted(line.split(": a server")[0] for line in servers_bounded(root, {"code": ["app/*"]})),
                             ["app/bare.go:4", "app/bare.go:5", "app/bare.py:2", "app/bare.py:3", "app/half.go:6", "app/unseen.go:4"])

    def test_a_container_left_open_is_found(self):
        """containers_hardened on a project made here: an image built on a tag alone and run as root, and a service
        left with what a container starts with, are each found by rule; the hardened ones aren't; one declared with
        why is let be, and one declared that's no longer so is said."""
        with tempfile.TemporaryDirectory() as root:
            def put(name: str, text: str) -> None:
                os.makedirs(os.path.dirname(os.path.join(root, name)) or root, exist_ok=True)
                with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
                    fh.write(text)
            digest = "@sha256:" + "a" * 64
            put("Dockerfile", f"ARG TAG=3.15-slim{digest}\nFROM golang:1.24{digest} AS build\nRUN true\nFROM python:${{TAG}}\nCOPY --from=build /x /x\nUSER 568:568\n")
            put("bad/Dockerfile", "FROM golang:1.24 AS build\nUSER 568\nFROM build AS mid\nFROM alpine:3.20\nADD https://example.com/x /x\nUSER root\n")
            put("compose.yaml", "services:\n  app:\n    image: x\n    user: \"568:568\"\n    read_only: true\n    cap_drop:\n      - ALL\n    security_opt:\n      - no-new-privileges:true\n"
                                "    volumes:\n      - /a:/b   # not /var/run/docker.sock\n    # network_mode: host\nvolumes:\n  data:\n")
            put("bad/docker-compose.yml", "services:\n  one:\n    image: x\n    privileged: true\n    network_mode: host\n    volumes:\n      - /var/run/docker.sock:/var/run/docker.sock\n"
                                          "  two:\n    user: \"0:0\"\n    read_only: true\n    cap_drop: [ALL]\n    cap_add: [CHOWN]\n    security_opt: [\"no-new-privileges:true\"]\n    pid: host\n")
            found = lambda plan: sorted(m.group(1) if (m := re.search(r'\("containers": "([^"]+)"', line)) else line for line in containers_hardened(root, plan))
            want = ["bad/Dockerfile: add_url", "bad/Dockerfile: pinned", "bad/Dockerfile: pinned", "bad/Dockerfile: user"]
            want += [f"bad/docker-compose.yml: one: {r}" for r in ("cap_drop", "docker_socket", "host_network", "no_new_privileges", "privileged", "read_only", "user")]
            want += [f"bad/docker-compose.yml: two: {r}" for r in ("cap_add", "host_pid", "user")]
            self.assertEqual(found({}), sorted(want))
            where = os.path.relpath(SETTINGS, ROOT)
            said = {"bad/docker-compose.yml: one: host_network": "the page is on the host's own 127.0.0.1 only", "bad/Dockerfile: user": " ", "compose.yaml: app: user": "was root once"}
            got = found({"containers": said})
            self.assertNotIn("bad/docker-compose.yml: one: host_network", got)
            self.assertIn(f'{where}: "containers" bad/Dockerfile: user: declared with no reason: say why it\'s meant', got)
            self.assertIn(f'{where}: "containers" compose.yaml: app: user: that\'s no longer so there: take it out', got)

    def test_a_workflow_left_open_is_found(self):
        """workflows_hardened on a project made here: an action named by a tag, a token with no permissions said, a
        run on pull_request_target and a title put into a command line are each found by rule; the workflow that
        does none of them isn't; one declared with why is let be."""
        with tempfile.TemporaryDirectory() as root:
            def put(name: str, text: str) -> None:
                os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
                with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
                    fh.write(text)
            sha = "a" * 40
            put(".github/workflows/good.yml", f"name: good\non:\n  push:\npermissions:\n  contents: read\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@{sha}  # v4\n"
                                              "      - uses: ./local/action\n      - name: say\n        env:\n          TITLE: ${{ github.event.pull_request.title }}\n        run: |\n          echo \"$TITLE\" ${{ github.event.inputs.x }}\n")
            put(".github/workflows/jobs.yml", f"on: push\njobs:\n  a:\n    permissions:\n      contents: read\n    steps:\n      - uses: actions/checkout@{sha}\n  b:\n    permissions: {{}}\n    steps:\n      - run: echo hi\n")
            put(".github/workflows/bad.yml", "on:\n  pull_request_target:\njobs:\n  a:\n    permissions:\n      contents: read\n    steps:\n      - uses: actions/checkout@v4\n      - uses: docker://alpine:3.20\n"
                                             "  b:\n    steps:\n      - run: echo ${{ github.event.issue.title }}\n      - run: |\n          git checkout ${{ github.head_ref }}\n      - name: after\n        if: ${{ github.event.issue.title }}\n")
            put(".github/workflows/all.yaml", "on: push\npermissions: write-all\njobs:\n  a:\n    steps:\n      - run: true\n")
            put("docs/workflows/not.yml", "on: push\njobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n")
            found = lambda plan: sorted(m.group(1) if (m := re.search(r'\("workflows": "([^"]+)"', line)) else line for line in workflows_hardened(root, plan))
            bad = ".github/workflows/bad.yml: "
            self.assertEqual(found({}), sorted([".github/workflows/all.yaml: write_all", bad + "permissions", bad + "pinned actions/checkout", bad + "pinned docker://alpine:3.20",
                                                bad + "pull_request_target", bad + "untrusted_in_run", bad + "untrusted_in_run"]))
            got = found({"workflows": {bad + "pull_request_target": "labels a pull request, and checks out none of its code", ".github/workflows/good.yml: permissions": "once"}})
            self.assertNotIn(bad + "pull_request_target", got)
            self.assertIn(f'{os.path.relpath(SETTINGS, ROOT)}: "workflows" .github/workflows/good.yml: permissions: that\'s no longer so there: take it out', got)


if __name__ == "__main__":
    unittest.main()

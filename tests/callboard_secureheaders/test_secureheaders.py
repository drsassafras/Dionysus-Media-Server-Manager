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
import tempfile
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(os.path.dirname(HERE), "secureheaders.json")
ROOT = os.path.dirname(os.path.dirname(HERE))
NAME = "secureheaders"

_spec = importlib.util.spec_from_file_location("callboard_secureheaders_engine", os.path.join(HERE, "secureheaders.py"))
assert _spec is not None and _spec.loader is not None, "secureheaders.py, beside this test, can't be loaded"
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)

with open(os.path.join(HERE, "template.toml"), "rb") as _fh:
    CHECKS = tomllib.load(_fh)["checks"]   # (each check and what it checks: the template's own list)

# The headers that are the library's to send: named in quotes anywhere else, one is being set a second way
OWNED = ("Content-Security-Policy", "Content-Security-Policy-Report-Only", "X-Frame-Options", "X-Content-Type-Options",
         "Referrer-Policy", "Cross-Origin-Opener-Policy", "Cross-Origin-Embedder-Policy", "Cross-Origin-Resource-Policy",
         "Permissions-Policy", "X-Permitted-Cross-Domain-Policies", "Origin-Agent-Cluster")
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
    return reason, _above_level(said if isinstance(said, dict) else {})


def _above_level(said: dict) -> dict:
    """``said`` with the checks above the project's level left out too. callboard's Web Security groups the checks
    about security into settings, each asked up to a level (template.toml's [levels]: the setting a check belongs to
    and the level it's asked from); a project asks every level unless its callboard.toml sets one lower, with why
    ([websecurity] <setting> = "<level>", <setting>_why = "<why>"). A check above that level is left out with that
    reason (none given: "", said as a check left out with no reason)."""
    try:
        with open(os.path.join(HERE, "template.toml"), "rb") as fh:
            levels = tomllib.load(fh).get("levels") or {}
        with open(os.path.join(ROOT, "callboard.toml"), "rb") as fh:
            asked = tomllib.load(fh).get("websecurity") or {}
    except (OSError, tomllib.TOMLDecodeError):
        return said
    if not isinstance(asked, dict) or not isinstance(levels, dict):
        return said
    out = dict(said)
    for check, place in levels.items():
        try:
            setting, level = place
            at = int(asked[setting])
        except (KeyError, TypeError, ValueError):
            continue   # (no level set for its setting: every level asked)
        if level > at and check not in out:
            why = asked.get(f"{setting}_why")
            out[check] = why if isinstance(why, str) else ""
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
    out = []
    for path, text in code.items():
        for n, line in enumerate(text.splitlines(), 1):
            for m in _NAMED.finditer(line):
                out.append(f"{path}:{n}: {m.group(2) or m.group(3)} is named here: the library sends it (secureheaders.headers), and nothing else does")
    return out


def every_server(root: str, plan: dict) -> list[str]:
    """Each file of the app's code that answers a request and never asks the library for its headers."""
    out = []
    for path, text in _code(root, plan).items():
        answers = _ANSWERS.get(os.path.splitext(path)[1])
        if answers and answers.search(text) and "secureheaders" not in text:
            out.append(f"{path}: answers requests, and never asks secureheaders for their headers")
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
            if isinstance(v, dict) and (set(v) - {"why", "used"} or not isinstance(v.get("used", "x"), str) or not str(v.get("used", "x")).strip()):
                out.append(f"{where}: \"allow\" {kind} {what}: {{\"why\": …, \"used\": where it's used}}, and nothing else")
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


FOUND_BY = {"runtime_copy": runtime_copy, "only_source": only_source, "every_server": every_server, "allowances_explained": allowances_explained}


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
                self.assertEqual(lib.csp(**{k: v for k, v in case["options"].items() if k not in ("cache", "allow")}), case["csp"])
                self.assertEqual(lib.problems(sent), [])   # (what's built is always held to the standard)
                self.assertEqual(len(sent), len({k.lower() for k, _ in sent}))   # (each header once)

    def test_each_case_is_held_as_it_says(self):
        """Each case's headers get wrong exactly the checks it says."""
        self.assertTrue(CASES["held"])
        for case in CASES["held"]:
            with self.subTest(case["name"]):
                sent = {k: v for k, v in lib.headers()}
                for k, v in case["set"].items():
                    sent.pop(k, None)
                    if v is not None:
                        sent[k] = v
                self.assertEqual(sorted({check for check, _ in lib.problems(sent)}), sorted(case["problems"]), lib.problems(sent))

    def test_every_check_is_one_the_cases_try(self):
        """The library's checks are each found by some case, and none is found that it doesn't list."""
        tried = {check for case in CASES["held"] for check in case["problems"]}
        self.assertEqual(sorted(tried), sorted(lib.CHECKS))

    def test_a_header_sent_twice_is_said(self):
        """A second Content-Security-Policy says the server sends headers from two places; and a header's name is read
        whatever its case."""
        sent = [*lib.headers(), ("content-security-policy", "default-src 'self'")]
        self.assertEqual([check for check, _ in lib.problems(sent)], ["csp_strict"])
        self.assertEqual(lib.problems([(k.upper(), v) for k, v in lib.headers()]), [])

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
            with open(os.path.join(root, "app", "secureheaders.py"), "a", encoding="utf-8") as fh:
                fh.write("# edited\n")
            self.assertRegex(runtime_copy(root, plan)[0], r"app/secureheaders.py: not the library's copy")
            self.assertIn("doesn't say where the app's own copy", runtime_copy(root, {**plan, "runtime": {}})[0])
            self.assertIn("names none of the app's code", only_source(root, {**plan, "code": ["nothing/*.py"]})[0])


if __name__ == "__main__":
    unittest.main()

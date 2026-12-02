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
                makes.append({"kind": k.group(1), "any": bool(_PASSES.match(body, k.end()))})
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


FOUND_BY = {"runtime_copy": runtime_copy, "only_source": only_source, "every_server": every_server, "allowances_explained": allowances_explained,
            "policies_listed": policies_listed}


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
            plan = {"code": ["app/*.js"], "allow": {"policies": {"files": "the page loads its own scripts", "clean": "what a plugin says of itself, cleaned first"}}}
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
            plan["allow"]["script"] = {"'self'": {"why": "the page's own scripts", "takes": "anything"}}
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


if __name__ == "__main__":
    unittest.main()

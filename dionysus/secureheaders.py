"""Secure headers (a shared library from MyStandards: secureheaders): what every response of every server of mine sends,
built in one place, and the standard it's held to, checked in one place. The strictest a browser takes:

    Content-Security-Policy        default-src 'none', and only what's named after it: scripts and styles by this
                                   response's nonce or a hash alone, never 'self' (a file of the server's own runs
                                   only from a tag that carries the nonce); never 'unsafe-inline', 'unsafe-eval', a
                                   wildcard, a scheme or another host. No <base>, no form sent anywhere but here, never
                                   framed, and Trusted Types: a script hands HTML to the page only through a policy
                                   the header names (none named: none at all). And what a page does that the policy
                                   stops, its browser reports to the server itself (report-uri REPORTS): a rule broken
                                   is heard of, not only stopped. A response that isn't a page (JSON, a file, a
                                   download, an error's line) is sandboxed too (a bare sandbox): opened as a document of
                                   its own it runs nothing and has no origin (every engine: Chromium 25, Firefox 50,
                                   Safari 7, by MDN's browser-compat-data, read 2026-12-05)
    Cross-Origin-Opener-Policy     same-origin: no other site's window keeps a hold on the page, nor it on theirs
    Cross-Origin-Embedder-Policy   require-corp: nothing loaded from elsewhere that doesn't say it may be
    Cross-Origin-Resource-Policy   same-origin: no other site loads what's served
    Permissions-Policy             every feature a page could ask the browser for, off (camera, microphone, location …),
                                   but the ones the app says it uses, for itself only. Chromium alone reads it today:
                                   Firefox and Safari ignore the header (MDN's browser-compat-data, read 2026-12-05)
    Integrity-Policy               blocked-destinations=(script): a script loaded without an integrity hash (and
                                   crossorigin, so it's fetched in cors mode) is refused, so a file changed on the
                                   server or on the way never runs. Enforced for scripts by Chromium 138, Firefox 145
                                   and Safari 26 (partly); style isn't asked, as no engine enforces it yet (Firefox
                                   only behind a flag) — MDN's browser-compat-data, read 2026-12-05
    X-Content-Type-Options         nosniff
    X-Frame-Options                DENY (for a browser that doesn't read frame-ancestors)
    Referrer-Policy                no-referrer
    X-Permitted-Cross-Domain-Policies   none
    Origin-Agent-Cluster           ?1
    X-DNS-Prefetch-Control         off: no name the page holds is looked up before it's asked for (Chromium and Firefox
                                   read it; Safari doesn't, and no standard says it: MDN's browser-compat-data, read
                                   2026-12-05)
    Cache-Control                  no-store, unless the response says otherwise (no-cache or private: never a shared cache)

Over HTTPS (``https=True``: the app's own HTTPS, or a reverse proxy's it trusts), a rule broken is reported by the
Reporting API too (report-to, and Reporting-Endpoints naming REPORTS), which a browser takes from an HTTPS page only.
Never sent: Strict-Transport-Security. It holds for a host's every port, so a server that shares its host's name
with others still on HTTP (a NAS's own page, a media server) would lock a browser out of them; a reverse proxy with a
name of its own is the place to say it. Nor upgrade-insecure-requests: nothing is loaded from anywhere but the
server itself. Nor anything NOT_SENT names (headers_retired): headers and parts of them that browsers have dropped or
MDN's browser-compat-data marks deprecated (read 2026-12-05), and the few this standard leaves out because they cause
trouble for no gain. Each says why, and what to use instead.

    headers(nonce, script=…, …)    the headers of one response, as (name, value) pairs; a ValueError for a value the
                                   standard doesn't take, so a loose one is never sent. ``page``: the response is a
                                   page (HTML), which isn't sandboxed; anything else is
    integrity(path)                a file's integrity hash as it's served ('sha384-…': what the integrity attribute of
                                   the <script src> that loads it says), read from its bytes, again only once it changes
    csp(nonce, script=…, …)        its Content-Security-Policy alone
    @quiet(name)                   a Python handler class (http.server's) made to give nothing away: its Server header
                                   the app's bare ``name`` (no software, no version), its errors one plain line — never
                                   http.server's stock page. (Go's net/http names nothing and has no stock page)
    bounded(ServerClass)           a http.server server class made to hold no connection that isn't sending, and no
                                   more than MOST at once: a request must arrive within PATIENCE seconds (and a
                                   second more for each RATE bytes of it), a connection that says nothing is closed
                                   after as long, and one past MOST is closed as it's made. (Go: Bound, Capped)
    certificate(folder, names)     HTTPS of the app's own, off unless it asks: a certificate for ``names`` (the names and
                                   addresses the server is reached by), signed by an authority made beside it that
                                   signs for the local network's names and addresses and nothing else. Made with the
                                   ``openssl`` command; the keys are the owner's to read only. authority's file is what
                                   a browser's computer is given to trust (never a key). context(cert, key) is what
                                   bounded(ServerClass, tls=…) then serves with: TLS 1.2 and up, and a plain HTTP
                                   request on the same port is sent on to https:// (or, plain=True, handed to the
                                   handler to answer). ``suffixes``: the network's own domains a new authority may
                                   sign under too. (Go: Certificate, Secured, SecuredOrPlain)
    https(connection, headers, proxied)   whether a request came over HTTPS: on the app's own, or as a reverse proxy
                                   says (X-Forwarded-Proto), taken from a proxy the app trusts only (``proxied``)
    cookie(name, value, max_age, secure)  a Set-Cookie's value: HttpOnly, SameSite=Strict, the whole site's; over HTTPS
                                   Secure and named __Host-…, so no other host or plain HTTP page can set or read it
    Reports()                      what takes those reports at REPORTS (a POST the app's server routes to it):
                                   reports.take(body) is the line to log, or None — a body that's no report, or more
                                   reports than it takes in a minute. Nothing of a report is kept but what broke which
                                   rule where, cut short, with no address's query (it could hold a code)
    STRICT_HTML                    the one createHTML of every Trusted Types policy (JavaScript, as text): it refuses
                                   HTML that could run a script or restyle the page
    problems(headers)              what a response's headers get wrong, as (check, what) pairs: none, held to the
                                   standard. The checks: CHECKS (the page checks' own, by the same names)

secureheaders.go is its twin; both are held to cases.json. A copy of the template, kept in step with it: never edit it
here."""

from __future__ import annotations

import base64
import collections
import hashlib
import io
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from typing import Any

VERSION = 1

# Every feature a page could ask the browser for (Permissions-Policy), each off unless the app says it uses it: every one
# on Chromium's own list (document.featurePolicy.features(), Chromium 159) but its client hints (ch-…), and web-share
# (Chrome's on Windows, ChromeOS and Android). The page checks hold a page's header to its browser's own list, so one a
# browser adds is found (permissions_policy). Not here: the ad features of Chrome's own build (browsing-topics,
# attribution-reporting, shared-storage, shared-storage-select-url, join-ad-interest-group, run-ad-auction) and
# interest-cohort: Chromium doesn't know them, and says so on every page ("Unrecognized feature").
FEATURES = ("accelerometer", "aria-notify", "autoplay", "bluetooth", "camera", "captured-surface-control", "clipboard-read",
            "clipboard-write", "compute-pressure", "cross-origin-isolated", "deferred-fetch", "deferred-fetch-minimal",
            "digital-credentials-create", "digital-credentials-get", "display-capture", "encrypted-media",
            "focus-without-user-activation", "fullscreen", "gamepad", "geolocation", "gyroscope", "hid",
            "identity-credentials-get", "idle-detection", "keyboard-map", "language-detector", "language-model", "local-fonts",
            "local-network", "local-network-access", "loopback-network", "magnetometer", "media-playback-while-not-visible",
            "microphone", "midi", "on-device-speech-recognition", "otp-credentials", "payment", "picture-in-picture",
            "private-state-token-issuance", "private-state-token-redemption", "publickey-credentials-create",
            "publickey-credentials-get", "screen-wake-lock", "serial", "speaker-selection", "storage-access", "summarizer",
            "sync-xhr", "translator", "unload", "usb", "web-app-installation", "web-share", "window-management",
            "xr-spatial-tracking")

# The standard's checks, by the names the page checks know them by (MyStandards' templates/pagechecks)
CHECKS = {
    "headers_basic": "Every response says nosniff, no-referrer, never framed, same-origin only, no DNS prefetching (Chromium and Firefox; Safari ignores it), and never a shared cache.",
    "csp_strict": "Every response's Content-Security-Policy starts from default-src 'none'; its scripts and styles run by nonce or hash alone (never 'self'), and the rest is the server's own files: nothing unsafe, no wildcard, scheme or other host.",
    "trusted_types": "Every response's Content-Security-Policy asks for Trusted Types, and names the policies a script may make (or none).",
    "isolation": "Every response keeps other sites' windows and files apart: Cross-Origin-Opener-Policy same-origin, Cross-Origin-Embedder-Policy require-corp.",
    "permissions_policy": "Every response turns off every browser feature, but the ones the app uses, for itself only (Chromium alone reads it; Firefox and Safari ignore it).",
    "integrity_policy": "Every response says Integrity-Policy: blocked-destinations=(script), so a script without an integrity hash is refused (Chromium 138, Firefox 145, Safari 26 partly; style isn't asked, as no engine enforces it yet: MDN's browser-compat-data, read 2026-12-05).",
    "sandboxed": "Every response that isn't a page (JSON, a file, a download) has a bare sandbox in its Content-Security-Policy, so opened on its own it runs nothing; a page has none.",
    "reports_sent": "Every response's Content-Security-Policy says where its browser reports a rule broken: to the server itself (report-uri /csp-report), and nowhere else.",
    "headers_retired": "No response sends a header, or a part of one, that NOT_SENT names: ones browsers dropped or MDN marks deprecated, and ones left out because they cause trouble for no gain.",
}

# What no response sends (headers_retired): (header, part, why, use instead). ``part`` is None for the whole header;
# else a Content-Security-Policy directive, a Permissions-Policy or Document-Policy feature, or an Accept-CH hint.
# Server and X-Powered-By aren't here: quiet() and software_unnamed hold them. Deprecated or removed: by MDN's
# browser-compat-data (http.headers, 8.1.12, read 2026-12-05), and the ones gone from it altogether.
NOT_SENT = (
    ("X-XSS-Protection", None, "the XSS auditor it switched on is gone from every browser (Chromium 78), and its filter could be used to cut a page's own scripts out", "Content-Security-Policy, scripts by nonce or hash"),
    ("Expect-CT", None, "Certificate Transparency is required of every certificate now, and Chromium dropped the header (107)", "nothing: browsers check Certificate Transparency themselves"),
    ("Public-Key-Pins", None, "removed from Chromium and Firefox (72): one wrong pin locked a site's visitors out for months", "nothing: Certificate Transparency does the job"),
    ("Public-Key-Pins-Report-Only", None, "removed with Public-Key-Pins (Chromium and Firefox 72)", "nothing: Certificate Transparency does the job"),
    ("Feature-Policy", None, "replaced by Permissions-Policy, which has another syntax; a browser that reads both lets Permissions-Policy win", "Permissions-Policy"),
    ("X-Content-Security-Policy", None, "a prefixed policy from before the standard: browsers ignore it, or an old one applies an old rule set", "Content-Security-Policy"),
    ("X-WebKit-CSP", None, "a prefixed policy from before the standard: browsers ignore it, or an old one applies an old rule set", "Content-Security-Policy"),
    ("P3P", None, "a privacy policy in code that only Internet Explorer ever read", "nothing"),
    ("Access-Control-Allow-Private-Network", None, "Private Network Access's preflight answer: Chromium dropped Private Network Access for Local Network Access, a permission the user grants", "nothing: Local Network Access asks the user (Permissions-Policy local-network-access)"),
    ("Report-To", None, "the first Reporting API header, deprecated", "Reporting-Endpoints"),
    ("Warning", None, "deprecated by HTTP caching (RFC 9111): nothing reads it", "nothing"),
    ("Pragma", None, "HTTP/1.0's no-cache, deprecated by HTTP caching (RFC 9111)", "Cache-Control"),
    ("Content-DPR", None, "an image's density as a response header: deprecated and gone from Chromium", "srcset or image-set()"),
    ("Attribution-Reporting-Register-Source", None, "the Attribution Reporting API: deprecated, and Chromium took it out (152)", "nothing"),
    ("Attribution-Reporting-Register-Trigger", None, "the Attribution Reporting API: deprecated, and Chromium took it out (152)", "nothing"),
    ("Observe-Browsing-Topics", None, "the Topics API: deprecated", "nothing"),
    ("Accept-CH", "dpr", "a client hint deprecated for its Sec-CH- name", "Sec-CH-DPR"),
    ("Accept-CH", "width", "a client hint deprecated for its Sec-CH- name", "Sec-CH-Width"),
    ("Accept-CH", "viewport-width", "a client hint deprecated for its Sec-CH- name", "Sec-CH-Viewport-Width"),
    ("Accept-CH", "device-memory", "a client hint deprecated for its Sec-CH- name", "Sec-CH-Device-Memory"),
    ("Accept-CH", "content-dpr", "a client hint deprecated, and gone from Chromium", "srcset or image-set()"),
    ("Content-Security-Policy", "block-all-mixed-content", "deprecated: browsers upgrade or block mixed content on their own", "nothing: the standard loads nothing from elsewhere"),
    ("Content-Security-Policy", "prefetch-src", "never standard, and taken out of the spec", "default-src 'none' covers it"),
    ("Content-Security-Policy", "plugin-types", "plugins are gone from every browser, and the directive with them", "object-src 'none', or default-src 'none'"),
    ("Content-Security-Policy", "report-uri", "deprecated for report-to: held over HTTPS only, as over plain HTTP a browser takes no report-to and one named silences report-uri", "report-to csp, with Reporting-Endpoints, beside report-uri"),
    # Left out on purpose: trouble for no gain
    ("Content-Security-Policy", "webrtc", "no engine enforces it (MDN, read 2026-12-05), and Chromium says so on every page: Unrecognized Content-Security-Policy directive", "nothing: connect-src and Permissions-Policy hold what a page reaches"),
    ("Document-Policy", "force-load-at-top", "it starts every reload at the top and stops #fragment links scrolling, so a reload loses its place (the page checks' survives_reload)", "nothing"),
    ("Permissions-Policy", "browsing-topics", "Chromium doesn't know it, and says so on every page (Unrecognized feature); MDN marks it deprecated", "nothing: the feature is gone"),
    ("Permissions-Policy", "attribution-reporting", "Chromium took the API out (152) and says Unrecognized feature on every page; MDN marks it deprecated", "nothing: the feature is gone"),
    ("Permissions-Policy", "shared-storage", "Chromium says Unrecognized feature on every page", "nothing"),
    ("Permissions-Policy", "shared-storage-select-url", "Chromium says Unrecognized feature on every page", "nothing"),
    ("Permissions-Policy", "join-ad-interest-group", "Chromium says Unrecognized feature on every page", "nothing"),
    ("Permissions-Policy", "run-ad-auction", "Chromium says Unrecognized feature on every page", "nothing"),
    ("Permissions-Policy", "interest-cohort", "FLoC, long gone: Chromium says Unrecognized feature on every page", "nothing"),
)

BASIC = (("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
         ("Cross-Origin-Resource-Policy", "same-origin"), ("X-Permitted-Cross-Domain-Policies", "none"), ("Origin-Agent-Cluster", "?1"),
         ("X-DNS-Prefetch-Control", "off"))
INTEGRITY = ("Integrity-Policy", "blocked-destinations=(script)")   # (style left out: no engine enforces it yet)
ISOLATION = (("Cross-Origin-Opener-Policy", "same-origin"), ("Cross-Origin-Embedder-Policy", "require-corp"))
CACHE = ("no-store", "no-cache", "private")   # (one of these in every Cache-Control)

# What a Content-Security-Policy may name, by directive: for scripts and styles a nonce or a hash alone (a file of the
# server's own runs from a tag with the response's nonce on it: never 'self', which runs any file the server serves,
# one it was got to serve too); for the rest 'self', and for pictures and fonts data: too (a tab icon, a font put in the
# stylesheet). Never anything else.
FETCH = ("script-src", "style-src", "img-src", "font-src", "connect-src", "media-src", "manifest-src", "worker-src")
DATA_TOO = ("img-src", "font-src")
_NONCE = re.compile(r"'nonce-[A-Za-z0-9+/_-]{16,}={0,2}'")
_HASH = re.compile(r"'sha(256|384|512)-[A-Za-z0-9+/_-]{43,}={0,2}'")
_POLICY = re.compile(r"[A-Za-z0-9#=_/@.%-]+")

# Where a browser reports what a page did that its policy stopped: this path of the server's own, on every server (a
# POST, of the browser's own making: no token of the page's goes with it). Said by report-uri alone: report-to (the
# Reporting API) is taken by a browser from an HTTPS page only, and one that's named silences report-uri, so over
# HTTP it would lose every report.
REPORTS = "/csp-report"
ENDPOINT = "csp"                      # (over HTTPS: the Reporting API's name for the same address — report-to csp)
ENDPOINTS = "Reporting-Endpoints"     # (the header that says where that name is: csp="/csp-report")
REPORT_MAX = 16 << 10    # (bytes: the most a report's body may be — its route's "max")


def _source(directive: str, word: str) -> bool:
    """Whether a directive may name this source."""
    if directive in ("script-src", "style-src"):
        return bool(_NONCE.fullmatch(word) or _HASH.fullmatch(word))
    return word == "'self'" or (directive in DATA_TOO and word == "data:")


def _takes(directive: str) -> str:
    """What a directive may name, as it's said of one that names something else."""
    if directive in ("script-src", "style-src"):
        return "a nonce or a hash (never 'self')"
    return "'self'" + (" or data:" if directive in DATA_TOO else "")


def csp(nonce: str = "", *, script: Iterable[str] = (), style: Iterable[str] = (), img: Iterable[str] = (),
        font: Iterable[str] = (), connect: Iterable[str] = (), media: Iterable[str] = (), manifest: Iterable[str] = (),
        worker: Iterable[str] = (), form: str = "'none'", policies: Iterable[str] = (), https: bool = False,
        sandbox: bool = False) -> str:
    """One response's Content-Security-Policy: nothing but what's named. ``nonce``: this response's, for its own
    script and style tags and its stylesheet links; each of the rest the sources that kind of thing may come from (for
    scripts and styles a hash; for the rest 'self', and data: for pictures and fonts), none where it isn't said.
    ``form``: where a form may be sent ('none', 'self'). ``policies``: the Trusted Types policies the page's scripts make
    (none: no script may hand HTML to the page at all). ``https``: the page is reached over HTTPS, so its browser takes
    the Reporting API's word too (report-to). ``sandbox``: the response isn't a page, so it's sandboxed (a bare sandbox:
    opened on its own, it runs nothing and has no origin)."""
    own = (f"'nonce-{nonce}'",) if nonce else ()
    said = {"script-src": (*own, *script), "style-src": (*own, *style), "img-src": tuple(img), "font-src": tuple(font),
            "connect-src": tuple(connect), "media-src": tuple(media), "manifest-src": tuple(manifest), "worker-src": tuple(worker)}
    parts = ["default-src 'none'"]
    for directive in FETCH:
        sources = said[directive]
        for word in sources:
            if not _source(directive, word):
                raise ValueError(f"{directive} {word}: the standard takes {_takes(directive)} there")
        if sources or directive in ("script-src", "style-src"):   # (scripts and styles always said, as none where there are none)
            parts.append(f"{directive} {' '.join(dict.fromkeys(sources)) or "'none'"}")
    if form not in ("'none'", "'self'"):
        raise ValueError(f"form-action {form}: 'none' or 'self'")
    names = tuple(dict.fromkeys(policies))
    for name in names:
        if not _POLICY.fullmatch(name) or name in ("default", "allow-duplicates"):
            raise ValueError(f"trusted-types {name}: a policy's own name (never default, which takes any string from anywhere)")
    parts += ["base-uri 'none'", f"form-action {form}", "frame-ancestors 'none'", "require-trusted-types-for 'script'",
              f"trusted-types {' '.join(names) or "'none'"}", f"report-uri {REPORTS}"]
    if https:
        parts.append(f"report-to {ENDPOINT}")
    if sandbox:
        parts.append("sandbox")
    return "; ".join(parts)


def permissions(allow: Iterable[str] = ()) -> str:
    """The Permissions-Policy: every feature off, but those in ``allow``, for the page itself only."""
    allow = tuple(allow)
    for name in allow:
        if name not in FEATURES:
            raise ValueError(f"Permissions-Policy {name}: not a feature the standard knows ({', '.join(FEATURES)})")
    return ", ".join(f"{name}=({'self' if name in allow else ''})" for name in FEATURES)


def headers(nonce: str = "", *, cache: str = "no-store", allow: Iterable[str] = (), https: bool = False, page: bool = False,
            **sources) -> list[tuple[str, str]]:
    """What one response sends, as (name, value) pairs: its Content-Security-Policy (``nonce`` and ``sources`` as csp
    takes them), the rest of the standard, and its Cache-Control (``cache``: no-store unless said; no-cache or private
    with it otherwise). ``allow``: the browser features the app uses (Permissions-Policy). ``https``: the request came
    over HTTPS (https(…)), so the Reporting API is told where reports go too. ``page``: the response is a page (HTML);
    anything else (JSON, a file, a download, an error's line) is sandboxed."""
    if not any(word in CACHE for word in re.split(r"[,\s]+", cache.lower())):
        raise ValueError(f"Cache-Control {cache}: no-store, no-cache or private (never a shared cache)")
    return [("Content-Security-Policy", csp(nonce, https=https, sandbox=not page, **sources)), *BASIC, *ISOLATION,
            ("Permissions-Policy", permissions(allow)), INTEGRITY, ("Cache-Control", cache),
            *(((ENDPOINTS, f'{ENDPOINT}="{REPORTS}"'),) if https else ())]


_INTEGRITY: dict[str, tuple[tuple[int, int], str]] = {}   # (each file's: (its size, when it was written), its hash)
_INTEGRITY_LOCK = threading.Lock()


def integrity_of(body: bytes) -> str:
    """What an integrity attribute says of these bytes: 'sha384-' and their SHA-384 in base64."""
    return "sha384-" + base64.b64encode(hashlib.sha384(body).digest()).decode("ascii")


def integrity(path: str) -> str:
    """The integrity hash of a file the server serves as it is (integrity_of its bytes), for the <script src> that loads
    it (with crossorigin too, so the browser fetches it in cors mode and checks it: Integrity-Policy refuses a script
    without both). Read once, and again only when the file changes (its size, or when it was written). An OSError where
    it can't be read."""
    st = os.stat(path)
    key = (st.st_size, st.st_mtime_ns)
    with _INTEGRITY_LOCK:
        kept = _INTEGRITY.get(path)
    if kept and kept[0] == key:
        return kept[1]
    with open(path, "rb") as fh:
        said = integrity_of(fh.read())
    with _INTEGRITY_LOCK:
        _INTEGRITY[path] = (key, said)
    return said


# What every Trusted Types policy of mine that hands the page HTML (createHTML) is: this function, word for word, in the
# script that makes the policy ({createHTML: strictHTML}) — a Python page that writes its script puts STRICT_HTML in it.
# It reads each tag of what it's handed, and refuses (a TypeError) one that could run a script whatever the page's
# Content-Security-Policy says, or none: <script>, a frame, <object>, <embed>, <base>; an on… attribute or srcdoc; an
# address that's javascript:, vbscript: or data:, or whose scheme is written in entities; an SVG animation of a link's
# address. And what could restyle the page, should the policy ever let styles in: <style>, <link>, a style attribute
# (CSS can lay a fake page over the real one, or read the page out a character at a time). What it lets through is handed back as it came. The projects' tests hold each policy to it (policies_strict),
# and the page checks hand each policy of a drawn page what it must refuse (policies_refuse).
STRICT_HTML = r'''function strictHTML(/** @type {string} */ s) {
  s = String(s);
  const no = function (/** @type {string} */ why) { throw new TypeError("refused by the page's Trusted Types policy: HTML with " + why); };
  const held = function (/** @type {string} */ name, /** @type {string} */ given) {
    if (name.charCodeAt(0) === 111 && name.charCodeAt(1) === 110) no("an " + name + " attribute in it");
    if (name === "srcdoc" || name === "style") no("a " + name + " attribute in it");
    if (name === "attributename" && /href/i.test(given)) no("an animation of a link's address in it");
    if (/^(href|xlink:href|src|action|formaction|data|poster|background|ping|to|values|from|by)$/.test(name)) {
      const start = (given.replace(/[\0-\x20]+/g, "").split(/[/?#]/)[0] || "").toLowerCase();
      if (start.indexOf("&") !== -1 || /^(javascript|vbscript|data):/.test(start)) no("a " + name + " that could run a script");
    }
  };
  const n = s.length;
  for (let i = s.indexOf("<"); i !== -1; i = s.indexOf("<", i + 1)) {
    let j = i + 1, c = s.charCodeAt(j);
    if (c === 47) c = s.charCodeAt(++j);
    if (!((c > 64 && c < 91) || (c > 96 && c < 123))) continue;
    let k = j;
    while (k < n && (c = s.charCodeAt(k)) > 32 && c !== 47 && c !== 62) k++;
    const tag = s.slice(j, k).toLowerCase();
    if (/^(script|iframe|frame|frameset|object|embed|base|style|link)$/.test(tag)) no("a <" + tag + "> in it");
    while (k < n && s.charCodeAt(k) !== 62) {
      while (k < n && ((c = s.charCodeAt(k)) <= 32 || c === 47)) k++;
      let a = k;
      while (k < n && (c = s.charCodeAt(k)) > 32 && c !== 61 && c !== 62 && c !== 47) k++;
      const name = s.slice(a, k).toLowerCase();
      while (k < n && s.charCodeAt(k) <= 32) k++;
      let given = "";
      if (s.charCodeAt(k) === 61) {
        k++;
        while (k < n && s.charCodeAt(k) <= 32) k++;
        const q = s.charCodeAt(k);
        if (q === 34 || q === 39) { a = k + 1; k = s.indexOf(s.charAt(k), a); if (k === -1) k = n; given = s.slice(a, k); k++; }
        else { a = k; while (k < n && (c = s.charCodeAt(k)) > 32 && c !== 62) k++; given = s.slice(a, k); }
      } else if (!name && k < n && s.charCodeAt(k) !== 62) k++;
      held(name, given);
    }
  }
  return s;
}'''


def quiet(name: str):
    """A decorator for a http.server.BaseHTTPRequestHandler class (``@quiet("MyApp")``): it gives nothing away of
    what serves it. Server says ``name`` alone (a bare word: the app's), and an error http.server answers itself (no
    such method, a request it can't read) is one plain line."""
    if not re.fullmatch(r"[A-Za-z][A-Za-z-]*", name):
        raise ValueError(f"Server {name}: a bare name (letters and -), so it says no version and no software")

    def made(handler: type) -> type:
        handler.server_version, handler.sys_version = name, ""
        handler.version_string = lambda self: name   # (http.server's own joins the two with a space: "MyApp ")
        handler.error_message_format = "%(code)d %(message)s\n"
        handler.error_content_type = "text/plain; charset=utf-8"
        return handler
    return made


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")
# (a report's fields, as a browser names them by report-uri and by the Reporting API: what broke, which rule, where)
_FIELDS = (("rule", ("effective-directive", "effectiveDirective", "violated-directive")), ("blocked", ("blocked-uri", "blockedURL")),
           ("page", ("document-uri", "documentURL")), ("file", ("source-file", "sourceFile")), ("line", ("line-number", "lineNumber")))


def _short(value: object) -> str:
    """One field of a report, safe to log: a line of its own (no control character), no address's query or fragment
    (a one-time code, a search), at most 200 characters."""
    text = _CONTROL.sub(" ", str(value)).strip()
    text = re.split(r"[?#]", text, maxsplit=1)[0]
    return text[:200]


def reported(body: bytes) -> str | None:
    """A browser's report of a rule broken (the body POSTed to REPORTS), as one line to log: which rule, what it
    stopped, on which page (and the file and line, where the browser says). None for what's no report: too big, not
    JSON, not the shape a browser sends, nothing in it."""
    if len(body) > REPORT_MAX:
        return None
    try:
        got = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if isinstance(got, list):   # (the Reporting API: a list, each {"type": "csp-violation", "body": {…}})
        got = next((r.get("body") for r in got if isinstance(r, dict) and r.get("type") == "csp-violation"), None)
    elif isinstance(got, dict):
        got = got.get("csp-report")
    if not isinstance(got, dict):
        return None
    said = {}
    for name, keys in _FIELDS:
        value = next((got[k] for k in keys if isinstance(got.get(k), (str, int)) and not isinstance(got.get(k), bool) and got[k] != ""), None)
        if value is not None and _short(value):
            said[name] = _short(value)
    if "rule" not in said:
        return None
    line = f"{said['rule']} stopped {said.get('blocked', 'something of the page\'s own')}"
    if "page" in said:
        line += f" on {said['page']}"
    if "file" in said:
        line += f" ({said['file']}{':' + said['line'] if 'line' in said else ''})"
    return line


class Reports:
    """What takes a server's reports: ``take(body)`` is the line to log for one, or None where there's nothing to
    log — no report, or more than ``most`` in ``every`` seconds (a page stuck breaking a rule, somebody filling the
    log: the rest are counted, and the next one logged says how many went unsaid). ``recent`` keeps the last fifty."""

    def __init__(self, most: int = 20, every: float = 60.0, clock=time.monotonic):
        """Its limit: ``most`` reports logged in any ``every`` seconds."""
        self.most, self.every, self._clock = most, every, clock
        self._lock = threading.Lock()
        self._times: collections.deque[float] = collections.deque()
        self._unsaid = 0
        self.recent: collections.deque[str] = collections.deque(maxlen=50)

    def take(self, body: bytes) -> str | None:
        """One report's body: its line to log, or None."""
        line = reported(body)
        if line is None:
            return None
        with self._lock:
            now = self._clock()
            while self._times and now - self._times[0] >= self.every:
                self._times.popleft()
            if len(self._times) >= self.most:
                self._unsaid += 1
                return None
            self._times.append(now)
            if self._unsaid:
                line += f" (and {self._unsaid} more before it, not said: more than {self.most} in {self.every:g} seconds)"
                self._unsaid = 0
            self.recent.append(line)
        return line


# How long a sender is waited for, and how many connections a server holds. A server that waits for ever is held by
# anyone who opens a connection and says nothing, or sends a request a byte at a time (each takes a thread, till
# none is left). PATIENCE: the seconds a request has to arrive in, from the connection's start or the last answer;
# each RATE bytes of it that have come buy a second more (an upload on a slow line isn't cut off, a trickle is).
# WRITE: the seconds one send of an answer may make no way (a reader that takes nothing). MOST: the connections
# held at once; one more is closed as it's made.
PATIENCE = 10.0
RATE = 64 << 10
WRITE = 60.0
MOST = 256


class _Reads(io.RawIOBase):
    """What a connection sends, read with patience that runs out (a TimeoutError, which http.server takes as the
    connection's end)."""

    def __init__(self, held: _Held):
        """Reads of ``held``'s connection."""
        super().__init__()
        self._held = held

    def readable(self) -> bool:
        """It's read from."""
        return True

    def readinto(self, into) -> int:
        """The next bytes, waited for only as long as the request has left."""
        held = self._held
        left = held.until - time.monotonic()
        if left <= 0:
            raise TimeoutError("the request took too long to arrive")
        held.sock.settimeout(left)
        try:
            n = held.sock.recv_into(into)
        except (ConnectionError, ssl.SSLError):   # (a TLS connection dropped without its goodbye: its end, as a plain one's is)
            n = 0
        finally:
            try:
                held.sock.settimeout(held.write)
            except OSError:
                pass
        held.until += n / held.rate
        return n


class _Writes(io.RawIOBase):
    """What's sent back on a connection: each answer starts the wait for the next request."""

    def __init__(self, held: _Held):
        """Writes to ``held``'s connection."""
        super().__init__()
        self._held = held

    def writable(self) -> bool:
        """It's written to."""
        return True

    def write(self, data) -> int:
        """All of ``data`` sent."""
        self._held.sendall(data)
        return len(data)


class _Held:
    """A connection's socket as a handler is given it: the socket itself, but for how long its reads wait."""

    def __init__(self, sock, seconds: float, rate: int, write: float):
        """``sock``, a request on it given ``seconds`` to arrive and a second more for each ``rate`` bytes."""
        self.sock, self.seconds, self.rate, self.write = sock, seconds, rate, write
        self.until = time.monotonic() + seconds

    def __getattr__(self, name: str):
        """Everything else is the socket's own."""
        return getattr(self.sock, name)

    def makefile(self, mode: str = "r", buffering: int | None = None, **more):
        """The connection as a file: its reads patient, its writes starting the next wait."""
        size = buffering if buffering and buffering > 0 else io.DEFAULT_BUFFER_SIZE
        if mode in ("rb", "br"):
            return io.BufferedReader(_Reads(self), size)
        if mode in ("wb", "bw"):
            return _Writes(self) if buffering == 0 else io.BufferedWriter(_Writes(self), size)
        return self.sock.makefile(mode, buffering, **more)

    def sendall(self, data, *flags) -> None:
        """``data`` sent, and the wait for the next request started."""
        self.sock.settimeout(self.write)
        self.sock.sendall(data, *flags)
        self.until = time.monotonic() + self.seconds


def _sent_on(sock, seconds: float) -> None:
    """A plain HTTP request on an HTTPS port, sent on to https:// at the same host and path (a browser that was given
    the address without its scheme); one that names no host a browser could be sent to is told why in a line."""
    data = b""
    try:
        sock.settimeout(seconds)
        while b"\r\n\r\n" not in data and len(data) < 8192:
            got = sock.recv(4096)
            if not got:
                break
            data += got
        head = data.split(b"\r\n\r\n")[0].decode("latin-1").split("\r\n")
        words = head[0].split(" ")
        host = next((line.partition(":")[2].strip() for line in head[1:] if line.lower().startswith("host:")), "")
        path = words[1] if len(words) == 3 and words[1].startswith("/") and not words[1].startswith("//") else ""
        if path and re.fullmatch(r"[A-Za-z0-9.-]+(:\d{1,5})?|\[[0-9A-Fa-f:.]+\](:\d{1,5})?", host) and re.fullmatch(r"[!-~]+", path):
            body = b"This server answers over HTTPS.\n"
            answer = f"HTTP/1.1 308 Permanent Redirect\r\nLocation: https://{host}{path}\r\n"
        else:
            body = b"This server answers over HTTPS only.\n"
            answer = "HTTP/1.1 400 Bad Request\r\n"
        sock.sendall((answer + f"Content-Type: text/plain; charset=utf-8\r\nContent-Length: {len(body)}\r\nCache-Control: no-store\r\n"
                               "X-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n").encode("latin-1") + body)
    except (OSError, ValueError):
        pass


LINGER = 1.0   # (seconds a closing TLS connection reads on for, at most: see _linger)


def _linger(sock, seconds: float = LINGER) -> None:
    """``sock`` closed gently: its write side first, then what the sender still had on the way read and dropped for up
    to ``seconds``, then closed. An answer sent before a request's body was read (a 400 for a bad length, a 413 for one
    too big) then reaches the sender: closed at once with bytes unread, the connection is reset, and over TLS the
    sender loses the answer to it (a browser sees a network error)."""
    try:
        sock.shutdown(socket.SHUT_WR)
        until = time.monotonic() + seconds
        while (left := until - time.monotonic()) > 0:
            sock.settimeout(left)
            if not sock.recv(65536):
                break
    except (OSError, ValueError):
        pass
    finally:
        try:
            sock.close()
        except OSError:
            pass


def bounded(server: type[Any], seconds: float = PATIENCE, most: int = MOST, rate: int = RATE, write: float = WRITE,
            tls: ssl.SSLContext | Callable[[], ssl.SSLContext | None] | None = None, plain: bool = False) -> type:
    """A http.server server class (``bounded(ThreadingHTTPServer)((host, port), Handler)``) that no sender can hold:
    a request has ``seconds`` to arrive in (a second more for each ``rate`` bytes that have), a connection that
    sends nothing is closed after as long, a send that makes no way for ``write`` seconds ends its connection, and
    past ``most`` connections at once a new one is closed as it's made. ``tls``: what makes it an HTTPS server
    (context(…), or a function that gives the one to use now: None for plain HTTP this time) — each connection's
    handshake has the same ``seconds``, in the connection's own thread, and a plain HTTP request is sent on to https://
    — or, ``plain``, handed to the handler as one (https(…) False for it), which then says what plain HTTP is given: a
    page that helps a device trust the authority before it's sent on, say, and nothing that's signed in."""
    threaded = hasattr(server, "process_request_thread")

    class Bounded(server):
        """``server``, bounded."""

        def _fewer(self) -> None:
            with self._cb_lock:
                self._cb_open -= 1

        def process_request(self, request, client_address):
            """A new connection: taken, or closed where the server holds its most."""
            lock = self.__dict__.setdefault("_cb_lock", threading.Lock())
            with lock:
                held = self.__dict__.setdefault("_cb_open", 0)
                if held < most:
                    self._cb_open = held + 1
            if held >= most:
                return self.shutdown_request(request)
            try:
                super().process_request(request, client_address)
            except BaseException:
                self._fewer()
                raise
            if not threaded:
                self._fewer()
            return None

        def process_request_thread(self, request, client_address):
            """The connection's own thread: counted till it ends."""
            try:
                super().process_request_thread(request, client_address)
            finally:
                self._fewer()

        def finish_request(self, request, client_address):
            """The handler given the connection with its reads patient (over TLS, where the server is HTTPS)."""
            using = tls() if callable(tls) else tls
            if using is None:
                return super().finish_request(_Held(request, seconds, rate, write), client_address)
            try:
                request.settimeout(seconds)
                first = request.recv(1, socket.MSG_PEEK)
            except OSError:
                return None
            if not first:
                return None
            if first != b"\x16":   # (not a TLS hello: a plain HTTP request)
                if plain:
                    return super().finish_request(_Held(request, seconds, rate, write), client_address)
                return _sent_on(request, seconds)
            try:
                secure = using.wrap_socket(request, server_side=True)   # (the handshake, with the socket's patience)
            except OSError:   # (ssl.SSLError is one: no handshake made, or not in time)
                return None
            try:
                return super().finish_request(_Held(secure, seconds, rate, write), client_address)
            finally:
                _linger(secure)

    Bounded.__name__ = Bounded.__qualname__ = server.__name__
    return Bounded


# ---------------------------------------------------------------- HTTPS of the app's own
# Off unless the app asks. Its certificate is signed by an authority made beside it (a browser's computer is given the
# authority's certificate to trust, once), and the authority may sign only for the local network: its certificate's
# name constraints are LOCAL_NAMES, LOCAL_NETS, the names it was made for and the network's own domains it was told of
# (a router's: one word each), so its key, were it ever taken, signs for no bank and no mail (100.64.0.0/10: a VPN's own range into the network, Tailscale's). AUTHORITY_DAYS, CERTIFICATE_DAYS: how long each holds; the certificate is made again
# RENEW_DAYS before it ends, or when the server's names change (the authority only when a name isn't one it may sign).
AUTHORITY_DAYS = 3650
CERTIFICATE_DAYS = 397
RENEW_DAYS = 30
LOCAL_NAMES = ("localhost", "local", "lan", "home", "home.arpa", "internal", "localdomain")
LOCAL_NETS = ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10", "::1/128", "fc00::/7", "fe80::/10")
_NAME = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))*")


class HttpsError(Exception):
    """HTTPS couldn't be set up: said in a line (no ``openssl``, a folder that can't be written)."""


def _names(names: Iterable[str]) -> tuple[list[str], list[str]]:
    """``names`` as a certificate takes them: (the DNS names, the IP addresses), each once, lower case, sorted; what's
    neither is left out."""
    dns, ips = set(), set()
    for raw in names:
        name = str(raw).strip().lower().strip("[]").rstrip(".")
        try:
            ips.add(str(ipaddress.ip_address(name.split("%")[0])))
        except ValueError:
            if _NAME.fullmatch(name) and len(name) <= 253:
                dns.add(name)
    return sorted(dns), sorted(ips)


def _signable(dns: list[str], ips: list[str], permitted: list[str]) -> bool:
    """Whether an authority made for ``permitted`` (its DNS names) may sign for these: each address a local one, each
    name one of the permitted or under one."""
    nets = [ipaddress.ip_network(n) for n in LOCAL_NETS]
    if not all(any(ipaddress.ip_address(ip) in net for net in nets if net.version == ipaddress.ip_address(ip).version) for ip in ips):
        return False
    return all(any(name == p or name.endswith("." + p) for p in permitted) for name in dns)


def _openssl(openssl: str, *args: str) -> str:
    try:
        got = subprocess.run([openssl, *args], capture_output=True, text=True, timeout=60, check=False)
    except FileNotFoundError:
        raise HttpsError(f"HTTPS needs the {openssl} command, and it isn't installed here") from None
    except (OSError, subprocess.TimeoutExpired) as e:
        raise HttpsError(f"{openssl} {args[0]} didn't run: {e}") from None
    if got.returncode:
        raise HttpsError(f"{openssl} {args[0]} failed: {(got.stderr or got.stdout).strip().splitlines()[-1:] or ['no reason given']}")
    return got.stdout


def _key(openssl: str, path: str) -> None:
    """A new private key at ``path`` (an elliptic curve's, P-256), its owner's to read only from the first byte."""
    pem = _openssl(openssl, "ecparam", "-name", "prime256v1", "-genkey", "-noout")
    fd = os.open(path + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write(pem)
    os.chmod(path + ".new", 0o600)
    os.replace(path + ".new", path)


def certificate(folder: str, names: Iterable[str], app: str = "This app", openssl: str = "openssl", suffixes: Iterable[str] = ()) -> dict:
    """The app's own HTTPS certificate for ``names`` (every name and address its server is reached by; localhost and
    this computer's own are always among them), kept in ``folder`` and made only when it must be: {"cert": the
    certificate's file (what the server sends), "key": its key's, "authority": the authority's certificate (what a
    browser's computer is given to trust), "made": what was made this time — [] when all of it still held, else
    "authority" and/or "certificate"}. An HttpsError where it can't be done. Names that are no local address or name
    are left out with the rest kept: "left" names them. ``suffixes``: the local network's own domains (a router's, such
    as ``lan`` or ``home``; one word each, others are left out) that a new authority may sign under too, so a name
    under one learnt later needs no new authority (none is made for them alone: one already trusted is kept)."""
    dns, ips = _names([*names, "localhost", "127.0.0.1", "::1"])
    wide = [s for s in _names(suffixes)[0] if "." not in s]
    nets = [ipaddress.ip_network(n) for n in LOCAL_NETS]
    left = [ip for ip in ips if not any(ipaddress.ip_address(ip) in net for net in nets if net.version == ipaddress.ip_address(ip).version)]
    ips = [ip for ip in ips if ip not in left]
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
    except OSError as e:
        raise HttpsError(f"the folder for the HTTPS certificate can't be made ({folder}): {e}") from None
    at = {name: os.path.join(folder, file) for name, file in (("cert", "server.crt"), ("key", "server.key"), ("authority", "authority.crt"),
                                                                  ("authority_key", "authority.key"), ("said", "https.json"))}
    try:
        with open(at["said"], encoding="utf-8") as fh:
            said = json.load(fh)
        said = said if isinstance(said, dict) else {}
    except (OSError, ValueError):
        said = {}
    made = []
    permitted = [str(p) for p in said.get("permitted") or []]
    have_authority = all(os.path.isfile(at[k]) for k in ("authority", "authority_key")) and permitted
    if have_authority:
        try:
            _openssl(openssl, "x509", "-checkend", str(RENEW_DAYS * 86400), "-noout", "-in", at["authority"])
        except HttpsError as e:
            if "isn't installed" in str(e):
                raise
            have_authority = False
    if not have_authority or not _signable(dns, ips, permitted):
        permitted = sorted({*LOCAL_NAMES, *wide, *dns})
        made.append("authority")
    try:
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            conf = os.path.join(tmp, "openssl.cnf")
            alt = [*(f"DNS:{n}" for n in dns), *(f"IP:{ip}" for ip in ips)]
            limits = [*(f"permitted;DNS:{p}" for p in permitted),
                      *(f"permitted;IP:{net.network_address}/{net.netmask}" for net in nets)]
            with open(conf, "w", encoding="utf-8") as fh:
                fh.write("[req]\ndistinguished_name = dn\nprompt = no\n[dn]\nCN = placeholder\n"
                         "[authority]\nbasicConstraints = critical, CA:TRUE, pathlen:0\nkeyUsage = critical, keyCertSign, cRLSign\n"
                         "subjectKeyIdentifier = hash\nnameConstraints = critical, " + ", ".join(limits) + "\n"
                         "[server]\nbasicConstraints = critical, CA:FALSE\nkeyUsage = critical, digitalSignature\n"
                         "extendedKeyUsage = serverAuth\nsubjectKeyIdentifier = hash\nauthorityKeyIdentifier = keyid\n"
                         "subjectAltName = " + ", ".join(alt) + "\n")
            if "authority" in made:
                _key(openssl, at["authority_key"])
                _openssl(openssl, "req", "-new", "-x509", "-sha256", "-key", at["authority_key"], "-days", str(AUTHORITY_DAYS), "-config", conf,
                         "-extensions", "authority", "-subj", f"/O={app}/CN={app} local authority {secrets.token_hex(3)}",
                         "-set_serial", "0x" + secrets.token_hex(16), "-out", os.path.join(tmp, "authority.crt"))
                os.replace(os.path.join(tmp, "authority.crt"), at["authority"])
            fresh = ("authority" not in made and said.get("names") == [dns, ips] and os.path.isfile(at["cert"]) and os.path.isfile(at["key"]))
            if fresh:
                try:
                    _openssl(openssl, "x509", "-checkend", str(RENEW_DAYS * 86400), "-noout", "-in", at["cert"])
                except HttpsError:
                    fresh = False
            if not fresh:
                _key(openssl, os.path.join(tmp, "server.key"))
                _openssl(openssl, "req", "-new", "-sha256", "-key", os.path.join(tmp, "server.key"), "-config", conf, "-subj", f"/O={app}/CN={app}",
                         "-out", os.path.join(tmp, "server.csr"))
                _openssl(openssl, "x509", "-req", "-sha256", "-in", os.path.join(tmp, "server.csr"), "-CA", at["authority"], "-CAkey", at["authority_key"],
                         "-set_serial", "0x" + secrets.token_hex(16), "-days", str(CERTIFICATE_DAYS), "-extfile", conf, "-extensions", "server",
                         "-out", os.path.join(tmp, "server.crt"))
                # (key first: a server that reads between the two finds a pair that doesn't match and keeps its last)
                os.replace(os.path.join(tmp, "server.key"), at["key"])
                os.replace(os.path.join(tmp, "server.crt"), at["cert"])
                made.append("certificate")
            if made:
                with open(os.path.join(tmp, "https.json"), "w", encoding="utf-8") as fh:
                    json.dump({"names": [dns, ips], "permitted": permitted}, fh)
                os.replace(os.path.join(tmp, "https.json"), at["said"])
    except OSError as e:
        raise HttpsError(f"the HTTPS certificate couldn't be written in {folder}: {e}") from None
    return {"cert": at["cert"], "key": at["key"], "authority": at["authority"], "made": made, "left": left, "names": [*dns, *ips]}


def context(cert: str, key: str) -> ssl.SSLContext:
    """What a server answers HTTPS with (bounded(…, tls=…)): the certificate and its key, TLS 1.2 and up."""
    made = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    made.minimum_version = ssl.TLSVersion.TLSv1_2
    made.load_cert_chain(cert, key)
    return made


def https(connection, headers=None, proxied: bool = False) -> bool:
    """Whether a request came over HTTPS: its ``connection`` (a handler's) is the app's own TLS, or — ``proxied``: the
    connection is from a reverse proxy the app trusts, never anyone else — the proxy says the browser's was
    (X-Forwarded-Proto: https)."""
    sock = getattr(connection, "sock", connection)
    if isinstance(sock, ssl.SSLSocket):
        return True
    return bool(proxied and headers is not None and (headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower() == "https")


def cookie_name(name: str, secure: bool) -> str:
    """What a cookie is called: over HTTPS ``__Host-`` before its name, which a browser takes only with Secure, for the
    whole site, from this host alone (no other host of the domain, and no plain HTTP page, can set one over it)."""
    return ("__Host-" if secure else "") + name


def cookie(name: str, value: str, max_age: int, secure: bool) -> str:
    """A Set-Cookie's value: ``name`` (cookie_name's) given ``value`` for ``max_age`` seconds (0 takes it back),
    HttpOnly, SameSite=Strict, the whole site's; ``secure`` (https(…)): Secure, and never sent over plain HTTP."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or not re.fullmatch(r"[A-Za-z0-9._~+/=-]*", value):
        raise ValueError("a cookie's name and value: letters, digits and - _ . ~ + / = only")
    return f"{cookie_name(name, secure)}={value}; Path=/; Max-Age={int(max_age)}; HttpOnly; SameSite=Strict" + ("; Secure" if secure else "")


def _directives(policy: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for part in policy.split(";"):
        words = part.split()
        if words:
            out.setdefault(words[0].lower(), words[1:])   # (a directive said twice: the browser takes the first)
    return out


def _parts(header: str, value: str) -> set[str]:
    """The parts of a header NOT_SENT names them by, lowercased: a policy's directives or features, Accept-CH's hints."""
    if header == "content-security-policy":
        return set(_directives(value))
    if header in ("permissions-policy", "document-policy"):
        return {p.strip().partition("=")[0].strip().lower() for p in value.split(",") if p.strip()}
    return {p.strip().lower() for p in value.split(",") if p.strip()}


def retired(sent: Mapping[str, str] | Iterable[tuple[str, str]], https: bool = False) -> list[tuple[str, str]]:
    """What a response sends that NOT_SENT names, as ("headers_retired", what) pairs. ``https``: it came over HTTPS,
    where report-uri without report-to is held too."""
    got: dict[str, list[str]] = {}
    for k, v in (sent.items() if isinstance(sent, Mapping) else sent):
        got.setdefault(str(k).lower(), []).append(str(v).strip())
    out = []
    for header, part, why, instead in NOT_SENT:
        values = got.get(header.lower())
        if not values:
            continue
        if part is None:
            out.append(("headers_retired", f"{header} sent ({why}; instead: {instead})"))
            continue
        parts = set().union(*(_parts(header.lower(), v) for v in values))
        if part not in parts:
            continue
        if part == "report-uri" and (not https or "report-to" in parts):
            continue
        out.append(("headers_retired", f"{header}: {part}{' without report-to' if part == 'report-uri' else ''} ({why}; instead: {instead})"))
    return out


def problems(sent: Mapping[str, str] | Iterable[tuple[str, str]], https: bool = False) -> list[tuple[str, str]]:
    """What a response's headers get wrong by the standard, as (check, what) pairs; none where they hold to it. A header
    sent twice is taken as the browser takes it: its values joined (a second Content-Security-Policy could only
    tighten the first, but says the server sends headers from two places: said). A response is a page where its
    Content-Type says HTML; any other, or one that says none, is held to being sandboxed. ``https``: the response came
    over HTTPS (retired: report-uri alone is held there)."""
    got: dict[str, list[str]] = {}
    for k, v in (sent.items() if isinstance(sent, Mapping) else sent):
        got.setdefault(str(k).lower(), []).append(str(v).strip())
    out: list[tuple[str, str]] = []

    def one(name: str) -> str | None:
        values = got.get(name.lower())
        return None if not values else ", ".join(values)

    for name, want in BASIC:
        have = one(name)
        if have is None or have.lower() != want.lower():
            out.append(("headers_basic", f"{name}: {have if have is not None else 'not sent'} (the standard: {want})"))
    cache = one("Cache-Control")
    if cache is None or not any(word in CACHE for word in re.split(r"[,\s]+", cache.lower())):
        out.append(("headers_basic", f"Cache-Control: {cache if cache is not None else 'not sent'} (the standard: no-store, no-cache or private)"))
    for name, want in ISOLATION:
        have = one(name)
        if have is None or have.lower() != want:
            out.append(("isolation", f"{name}: {have if have is not None else 'not sent'} (the standard: {want})"))

    policy = got.get("content-security-policy")
    if not policy:
        out.append(("csp_strict", "Content-Security-Policy: not sent"))
        out.append(("trusted_types", "Content-Security-Policy: not sent"))
        out.append(("reports_sent", "Content-Security-Policy: not sent"))
    else:
        if len(policy) > 1:
            out.append(("csp_strict", "Content-Security-Policy: sent twice (one, from the one place that builds it)"))
        d = _directives(policy[0])
        for directive, want in (("default-src", ["'none'"]), ("base-uri", ["'none'"]), ("frame-ancestors", ["'none'"])):
            if d.get(directive) != want:
                out.append(("csp_strict", f"Content-Security-Policy: {directive} {' '.join(d[directive]) if directive in d else 'not said'} (the standard: {directive} 'none')"))
        if d.get("form-action") not in (["'none'"], ["'self'"]):
            out.append(("csp_strict", f"Content-Security-Policy: form-action {' '.join(d['form-action']) if 'form-action' in d else 'not said'} (the standard: 'none' or 'self')"))
        for directive, sources in d.items():
            if directive in ("default-src", "base-uri", "frame-ancestors", "form-action", "require-trusted-types-for", "trusted-types", "report-uri", "report-to", "sandbox"):
                continue
            if sources == ["'none'"]:   # (anything turned off outright is as tight as it gets)
                continue
            if directive not in FETCH:
                out.append(("csp_strict", f"Content-Security-Policy: {directive} {' '.join(sources)} (not a directive the standard takes, but as 'none')"))
                continue
            for word in sources:
                if not _source(directive, word):
                    out.append(("csp_strict", f"Content-Security-Policy: {directive} {word} (the standard: {_takes(directive)})"))
        if d.get("require-trusted-types-for") != ["'script'"]:
            out.append(("trusted_types", "Content-Security-Policy: require-trusted-types-for 'script' not said"))
        names = d.get("trusted-types")
        if not names:
            out.append(("trusted_types", "Content-Security-Policy: trusted-types not said (the policies a script may make, or 'none')"))
        elif names != ["'none'"]:
            for name in names:
                if not _POLICY.fullmatch(name) or name in ("default", "allow-duplicates"):
                    out.append(("trusted_types", f"Content-Security-Policy: trusted-types {name} (a policy's own name: never default, a wildcard or 'allow-duplicates')"))

        if d.get("report-uri") != [REPORTS]:
            out.append(("reports_sent", f"Content-Security-Policy: report-uri {' '.join(d['report-uri']) if 'report-uri' in d else 'not said'} (the standard: report-uri {REPORTS}, the server's own)"))
        where = one(ENDPOINTS)
        if "report-to" in d or where is not None:   # (HTTPS's: the pair of them, naming the same address, or neither)
            if d.get("report-to") != [ENDPOINT] or where != f'{ENDPOINT}="{REPORTS}"':
                out.append(("reports_sent", (f"Content-Security-Policy: report-to {' '.join(d.get('report-to') or ['not said'])}, {ENDPOINTS}: "
                                             f"{where if where is not None else 'not sent'} (over HTTPS, the standard: report-to {ENDPOINT} and "
                                             f"{ENDPOINTS}: {ENDPOINT}=\"{REPORTS}\"; over HTTP neither, as report-to silences report-uri there)")))
        # (a page's own script runs, so it's never sandboxed; what isn't a page is, bare, so opened on its own it runs nothing)
        page = (one("Content-Type") or "").split(";")[0].strip().lower() == "text/html"
        if page and "sandbox" in d:
            out.append(("sandboxed", f"Content-Security-Policy: {' '.join(['sandbox', *d['sandbox']])} on a page (the standard: a page is never sandboxed)"))
        elif not page and d.get("sandbox") != []:
            out.append(("sandboxed", (f"Content-Security-Policy: {' '.join(['sandbox', *d['sandbox']]) if 'sandbox' in d else 'no sandbox'} on a "
                                      "response that isn't a page (the standard: a bare sandbox, so opened on its own it runs nothing)")))

    want = one(INTEGRITY[0])
    blocked = re.match(r"\s*blocked-destinations=\(([a-z ]*)\)", want or "")
    if not blocked or "script" not in blocked.group(1).split():
        out.append(("integrity_policy", f"{INTEGRITY[0]}: {want if want is not None else 'not sent'} (the standard: {INTEGRITY[1]})"))

    policy = one("Permissions-Policy")
    if policy is None:
        out.append(("permissions_policy", "Permissions-Policy: not sent"))
    else:
        said = {}
        for part in policy.split(","):
            name, eq, value = part.strip().partition("=")
            if eq:
                said[name.strip().lower()] = value.strip()
        for name in FEATURES:
            if name not in said:
                out.append(("permissions_policy", f"Permissions-Policy: {name} not said (the standard: {name}=())"))
        for name, value in said.items():
            if value not in ("()", "(self)", "self"):
                out.append(("permissions_policy", f"Permissions-Policy: {name}={value} (the standard: () or (self))"))
    return out + retired(sent, https)

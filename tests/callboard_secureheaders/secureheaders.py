"""Secure headers (a shared library from MyStandards: secureheaders): what every response of every server of mine sends,
built in one place, and the standard it's held to, checked in one place. The strictest a browser takes:

    Content-Security-Policy        default-src 'none', and only what's named after it: scripts and styles by this
                                   response's nonce, a hash, or the server's own files ('self'); never 'unsafe-inline',
                                   'unsafe-eval', a wildcard, a scheme or another host. No <base>, no form sent anywhere
                                   but here, never framed, and Trusted Types: a script hands HTML to the page only
                                   through a policy the header names (none named: none at all)
    Cross-Origin-Opener-Policy     same-origin: no other site's window keeps a hold on the page, nor it on theirs
    Cross-Origin-Embedder-Policy   require-corp: nothing loaded from elsewhere that doesn't say it may be
    Cross-Origin-Resource-Policy   same-origin: no other site loads what's served
    Permissions-Policy             every feature a page could ask the browser for, off (camera, microphone, location …),
                                   but the ones the app says it uses, for itself only
    X-Content-Type-Options         nosniff
    X-Frame-Options                DENY (for a browser that doesn't read frame-ancestors)
    Referrer-Policy                no-referrer
    X-Permitted-Cross-Domain-Policies   none
    Origin-Agent-Cluster           ?1
    Cache-Control                  no-store, unless the response says otherwise (no-cache or private: never a shared cache)

Not sent: Strict-Transport-Security and upgrade-insecure-requests, which are HTTPS's; these servers answer on this
computer or the local network, over HTTP.

    headers(nonce, script=…, …)    the headers of one response, as (name, value) pairs; a ValueError for a value the
                                   standard doesn't take, so a loose one is never sent
    csp(nonce, script=…, …)        its Content-Security-Policy alone
    problems(headers)              what a response's headers get wrong, as (check, what) pairs: none, held to the
                                   standard. The checks: CHECKS (the page checks' own, by the same names)

secureheaders.go is its twin; both are held to cases.json. A copy of the template, kept in step with it: never edit it
here."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

VERSION = 1

# Every feature a page could ask the browser for (Permissions-Policy), each off unless the app says it uses it
FEATURES = ("accelerometer", "autoplay", "bluetooth", "camera", "clipboard-read", "clipboard-write", "display-capture",
            "encrypted-media", "fullscreen", "gamepad", "geolocation", "gyroscope", "hid", "idle-detection", "local-fonts",
            "magnetometer", "microphone", "midi", "payment", "picture-in-picture", "publickey-credentials-create",
            "publickey-credentials-get", "screen-wake-lock", "serial", "usb", "web-share", "window-management",
            "xr-spatial-tracking")

# The standard's checks, by the names the page checks know them by (MyStandards' templates/pagechecks)
CHECKS = {
    "headers_basic": "Every response says nosniff, no-referrer, never framed, same-origin only, and never a shared cache.",
    "csp_strict": "Every response's Content-Security-Policy starts from default-src 'none' and names only the server's own files, nonces and hashes: nothing unsafe, no wildcard, scheme or other host.",
    "trusted_types": "Every response's Content-Security-Policy asks for Trusted Types, and names the policies a script may make (or none).",
    "isolation": "Every response keeps other sites' windows and files apart: Cross-Origin-Opener-Policy same-origin, Cross-Origin-Embedder-Policy require-corp.",
    "permissions_policy": "Every response turns off every browser feature, but the ones the app uses, for itself only.",
}

BASIC = (("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
         ("Cross-Origin-Resource-Policy", "same-origin"), ("X-Permitted-Cross-Domain-Policies", "none"), ("Origin-Agent-Cluster", "?1"))
ISOLATION = (("Cross-Origin-Opener-Policy", "same-origin"), ("Cross-Origin-Embedder-Policy", "require-corp"))
CACHE = ("no-store", "no-cache", "private")   # (one of these in every Cache-Control)

# What a Content-Security-Policy may name, by directive: 'self', and for scripts and styles a nonce or a hash; pictures
# and fonts data: too (a tab icon, a font put in the stylesheet). Never anything else.
FETCH = ("script-src", "style-src", "img-src", "font-src", "connect-src", "media-src", "manifest-src", "worker-src")
DATA_TOO = ("img-src", "font-src")
_NONCE = re.compile(r"'nonce-[A-Za-z0-9+/_-]{16,}={0,2}'")
_HASH = re.compile(r"'sha(256|384|512)-[A-Za-z0-9+/_-]{43,}={0,2}'")
_POLICY = re.compile(r"[A-Za-z0-9#=_/@.%-]+")


def _source(directive: str, word: str) -> bool:
    """Whether a directive may name this source."""
    if word == "'self'":
        return True
    if directive in ("script-src", "style-src") and (_NONCE.fullmatch(word) or _HASH.fullmatch(word)):
        return True
    return directive in DATA_TOO and word == "data:"


def csp(nonce: str = "", *, script: Iterable[str] = (), style: Iterable[str] = (), img: Iterable[str] = (),
        font: Iterable[str] = (), connect: Iterable[str] = (), media: Iterable[str] = (), manifest: Iterable[str] = (),
        worker: Iterable[str] = (), form: str = "'none'", policies: Iterable[str] = ()) -> str:
    """One response's Content-Security-Policy: nothing but what's named. ``nonce``: this response's, for its own
    script and style tags; each of the rest the sources that kind of thing may come from ('self', a hash; data: for
    pictures and fonts), none where it isn't said. ``form``: where a form may be sent ('none', 'self'). ``policies``:
    the Trusted Types policies the page's scripts make (none: no script may hand HTML to the page at all)."""
    own = (f"'nonce-{nonce}'",) if nonce else ()
    said = {"script-src": (*own, *script), "style-src": (*own, *style), "img-src": tuple(img), "font-src": tuple(font),
            "connect-src": tuple(connect), "media-src": tuple(media), "manifest-src": tuple(manifest), "worker-src": tuple(worker)}
    parts = ["default-src 'none'"]
    for directive in FETCH:
        sources = said[directive]
        for word in sources:
            if not _source(directive, word):
                raise ValueError(f"{directive} {word}: the standard takes 'self'"
                                 + (", a nonce or a hash" if directive in ("script-src", "style-src") else "")
                                 + (" or data:" if directive in DATA_TOO else "") + " there")
        if sources or directive in ("script-src", "style-src"):   # (scripts and styles always said, as none where there are none)
            parts.append(f"{directive} {' '.join(dict.fromkeys(sources)) or "'none'"}")
    if form not in ("'none'", "'self'"):
        raise ValueError(f"form-action {form}: 'none' or 'self'")
    names = tuple(dict.fromkeys(policies))
    for name in names:
        if not _POLICY.fullmatch(name) or name in ("default", "allow-duplicates"):
            raise ValueError(f"trusted-types {name}: a policy's own name (never default, which takes any string from anywhere)")
    parts += ["base-uri 'none'", f"form-action {form}", "frame-ancestors 'none'", "require-trusted-types-for 'script'",
              f"trusted-types {' '.join(names) or "'none'"}"]
    return "; ".join(parts)


def permissions(allow: Iterable[str] = ()) -> str:
    """The Permissions-Policy: every feature off, but those in ``allow``, for the page itself only."""
    allow = tuple(allow)
    for name in allow:
        if name not in FEATURES:
            raise ValueError(f"Permissions-Policy {name}: not a feature the standard knows ({', '.join(FEATURES)})")
    return ", ".join(f"{name}=({'self' if name in allow else ''})" for name in FEATURES)


def headers(nonce: str = "", *, cache: str = "no-store", allow: Iterable[str] = (), **sources) -> list[tuple[str, str]]:
    """What one response sends, as (name, value) pairs: its Content-Security-Policy (``nonce`` and ``sources`` as csp
    takes them), the rest of the standard, and its Cache-Control (``cache``: no-store unless said; no-cache or private
    with it otherwise). ``allow``: the browser features the app uses (Permissions-Policy)."""
    if not any(word in CACHE for word in re.split(r"[,\s]+", cache.lower())):
        raise ValueError(f"Cache-Control {cache}: no-store, no-cache or private (never a shared cache)")
    return [("Content-Security-Policy", csp(nonce, **sources)), *BASIC, *ISOLATION, ("Permissions-Policy", permissions(allow)),
            ("Cache-Control", cache)]


def _directives(policy: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for part in policy.split(";"):
        words = part.split()
        if words:
            out.setdefault(words[0].lower(), words[1:])   # (a directive said twice: the browser takes the first)
    return out


def problems(sent: Mapping[str, str] | Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """What a response's headers get wrong by the standard, as (check, what) pairs; none where they hold to it. A header
    sent twice is taken as the browser takes it: its values joined (a second Content-Security-Policy could only
    tighten the first, but says the server sends headers from two places: said)."""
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
            if directive in ("default-src", "base-uri", "frame-ancestors", "form-action", "require-trusted-types-for", "trusted-types"):
                continue
            if sources == ["'none'"]:   # (anything turned off outright is as tight as it gets)
                continue
            if directive not in FETCH:
                out.append(("csp_strict", f"Content-Security-Policy: {directive} {' '.join(sources)} (not a directive the standard takes, but as 'none')"))
                continue
            for word in sources:
                if not _source(directive, word):
                    out.append(("csp_strict", f"Content-Security-Policy: {directive} {word} (the standard: 'self'"
                                + (", a nonce or a hash" if directive in ("script-src", "style-src") else "")
                                + (" or data:" if directive in DATA_TOO else "") + ")"))
        if d.get("require-trusted-types-for") != ["'script'"]:
            out.append(("trusted_types", "Content-Security-Policy: require-trusted-types-for 'script' not said"))
        names = d.get("trusted-types")
        if not names:
            out.append(("trusted_types", "Content-Security-Policy: trusted-types not said (the policies a script may make, or 'none')"))
        elif names != ["'none'"]:
            for name in names:
                if not _POLICY.fullmatch(name) or name in ("default", "allow-duplicates"):
                    out.append(("trusted_types", f"Content-Security-Policy: trusted-types {name} (a policy's own name: never default, a wildcard or 'allow-duplicates')"))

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
    return out

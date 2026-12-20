#!/usr/bin/env node
// Page checks: how each page of the project behaves for the person using it, drawn in Chromium by Playwright.
// callboard-template: pagechecks 8
// This file is a copy of a template (MyStandards' templates/pagechecks/, else callboard's callboard/templates/pagechecks/),
// kept in step with it: callboard says when the two differ. Say what's this project's in its settings file (the
// project's tests/pagechecks.json), never here.
//
//     node pagechecks.js [pagechecks.json] [--json | --stream] [--skip=check,check] [--leave-out=<CSS selector>]...
//     node pagechecks.js -h, --help | --version
//
// pagechecks.json: {"servers": {name: {"cmd": [...], "env": {...}, "ready": "/path"}} (each given a free port as
// {port}, and a temp folder of its own as TMPDIR, where what it keeps is looked at before and after a read; "https":
// true, it answers HTTPS at that port, and is drawn and asked over it (its certificate isn't checked as a browser would,
// the tests' own as it is: tls_modern holds it to what a sound one is); "data":
// other folders it keeps things in, from the project's folder; "routes_from": the files of its code that name the
// addresses it answers, as globs, and "routes": addresses besides — each is asked with a GET; "routes_skip":
// {address: why} the ones not to ask; "table": the file of its table of routes, from the project's folder (MyStandards'
// routes: everything it can be asked, held at its door — each route of it is asked too, and the door is tried), "quiet": ms a page is left to itself while it's only read (1000), "still": ms what a server keeps goes unchanged before a page of it is only read (twice "quiet", 2000 at least; a minute at most), "pages": [{"url"} or {"server", "path"}, with "label", "scheme": "light" | "dark", "storage": {key: value}],
// "wait_for": a selector the page has once it's drawn, "settle": ms after it, "live_wait", "settings", "skip": the
// checks to leave out (none, not set; "probes": the only ones to run, where a project names them that way), "workers":
// how many pages are checked at once (PAGECHECKS_WORKERS says it too; not set: one a core, 2 to 6)}. Each page has
// the servers to itself, started for it (ahead, while the pages before it are checked) and stopped after; a server's
// "warm" (ms) is how long it runs before its page is checked. --skip=a,b
// leaves those out too (the copy's tests: the ones callboard.toml says why of). --leave-out=<selector> (one each):
// what every check passes over, on every page (the copy's tests: callboard.toml's [templates.pagechecks.leave_out],
// each with its reason). It prints each finding, or with --json one object: {"pages", "findings":
// [{"severity", "message", "code"}]} or {"error"}; with --stream, a line for each page first, as soon as it's done:
// {"page": its index in the plan, "label", "findings"} (the copy's tests: a test a page), and "error" where that page
// couldn't be checked (the pages after it are checked all the same; the run's own line then is {"error"} naming each
// page it couldn't check). Exit 0 nothing found (warnings only too), 1 an error found, 2 it couldn't run, or a page
// couldn't be checked. Playwright is the project's own (its node_modules), or NODE_PATH's.
"use strict";

const fs = require("fs");
const path = require("path");

// (the plan, its servers' specs and what Playwright hands back are JSON or Playwright's, whose types aren't fetched with
// TypeScript: read as they come, each field as the check that uses it reads it)
/** @typedef {Record<string, any>} Spec */
/** @typedef {{ name: string, needed: boolean, kind: string }} RouteField */
/** @typedef {{ key: string, method: string, path: string, under: boolean, query: RouteField[], body: RouteField[] | "any" | null, max: number }} Route */
/** @typedef {{ url: string, stop: () => void, name: string, spec: Spec, tmp: string, kept: string, door: string, dirs: string[], table: Route[] | null, said: () => string,
 *   times?: Map<string, number>, watch?: ReturnType<typeof setInterval> }} Server */
/** @typedef {{ name: string, value: string }} Header */
/** @typedef {Map<string, string>} Snapshot */
// (Playwright's own objects, a browser's context, a page, a request or answer: Playwright is the tools' own, loaded where
// they're kept, so its types aren't at hand where these scripts are checked)
/** @typedef {any} Pw */
/** @typedef {Record<string, any>} Job */
/** @typedef {(p: Pw, label: string, fresh: () => Promise<{ ctx: Pw, p: Pw }>, tables: () => Route[] | null) => Promise<void>} Check */
/** @typedef {{ responses: Array<Promise<any> | any>, origins: Set<string>, blocked: Map<string, boolean>, asked: Set<string>, used: Set<string>,
 *   loose: Set<string>, changes: Map<string, { method: string, url: string, data: Buffer | null }>, foreign: Map<string, number | null>,
 *   neighbour: Map<string, number | null>, wrong_host: Map<string, number | null>, cors: Map<string, string>, path: string, scans: Pw[],
 *   deprecated: Map<string, boolean>, known?: string[] | null }} Ear */

// How a server of the plan is reached by this file's own requests and sockets: over TLS where its address is https:
// (its plan's "https"), else plain. Its certificate is the tests' own, so it isn't checked here (tls_modern looks at it).
/** @param {string | URL} at */
function wire(at) {
  const tls = new URL(String(at)).protocol === "https:";
  const trust = tls ? { rejectUnauthorized: false } : {};
  return {
    http: require(tls ? "https" : "http"), trust,
    connect: (/** @type {{ host?: string, port: number }} */ o, /** @type {() => void} */ done) => (tls ? require("tls").connect({ ...o, ...trust, ALPNProtocols: ["http/1.1"] }, done) : require("net").connect(o, done)),
  };
}

/** @param {string} name @param {Spec} spec @param {string} root @param {{ tmp?: boolean, strict?: boolean, inject?: string }} [guard] @returns {Promise<Server>} */
async function startServer(name, spec, root, guard = {}) {
  const net = require("net"), { spawn } = require("child_process");
  // (a temp folder of the server's own, where the reads are held: what a demo keeps it keeps there (TMPDIR), so it can be
  // looked at before and after a read, and it's gone with the server; and the guard's own file, where safewrites keeps
  // what a read wrote — SAFEWRITES_LOG — with a write during a read refused: SAFEWRITES_STRICT)
  const tmp = guard.tmp ? fs.mkdtempSync(path.join(fs.realpathSync(require("os").tmpdir()), "pagechecks-")) : "";
  const data = tmp ? path.join(tmp, "data") : "", kept = tmp ? path.join(tmp, "safewrites.log") : "", door = tmp ? path.join(tmp, "routes.log") : "";
  if (tmp) fs.mkdirSync(data);
  const held = { ...(tmp ? { TMPDIR: data, TMP: data, TEMP: data, SAFEWRITES_LOG: kept, ROUTES_LOG: door, ...(guard.strict ? { SAFEWRITES_STRICT: "1" } : {}) } : {}),
    ...(guard.inject ? { PAGECHECKS_INJECT: guard.inject } : {}) };
  const port = await new Promise(/** @param {(p: number) => void} ok */ (ok) => { const srv = net.createServer().listen(0, "127.0.0.1", () => { const p = /** @type {import("net").AddressInfo} */ (srv.address()).port; srv.close(() => ok(p)); }); });
  /** @type {string[]} */
  const cmd = spec.cmd.map((/** @type {unknown} */ a) => String(a).replace("{port}", String(port)));
  // What the server prints is kept (its last few thousand characters), so a server that didn't start says why here:
  // its own error, not only that it didn't; and how far it got, one still starting when the minute was up. (A Python
  // server's printing let through as it prints, not held till its buffer fills: PYTHONUNBUFFERED, where the plan doesn't
  // say otherwise.)
  const began = Date.now();
  const proc = spawn(cmd[0] || "", cmd.slice(1), { cwd: root, env: { ...process.env, PYTHONUNBUFFERED: "1", ...held, ...(spec.env || {}) }, stdio: ["ignore", "pipe", "pipe"] });
  let printed = "", spawned = "", tried = "", all = "";   // (all: what it's printed since it started, its last two million characters — read by secrets_unsaid)
  for (const out of [proc.stdout, proc.stderr]) out.on("data", (/** @type {Buffer} */ d) => { printed = (printed + d).slice(-4000); all = (all + d).slice(-2e6); });
  proc.on("error", (e) => { spawned = e.message; });   // (the command itself couldn't be run: not found, not allowed)
  const url = `${spec.https === true ? "https" : "http"}://127.0.0.1:${port}`, ready = spec.ready || "/";
  const stop = () => {
    try { proc.kill(); } catch { /* gone */ }
    if (tmp) try { fs.rmSync(tmp, { recursive: true, force: true, maxRetries: 2 }); } catch { /* still in use: the system's to clear */ }
  };
  // (the folders its data is in: its temp folder, and the ones the plan names — "data", from the project's folder)
  const dirs = tmp ? [data, ...(Array.isArray(spec.data) ? spec.data.map((/** @type {unknown} */ d) => path.resolve(root, String(d))) : [])] : [];
  let i = 0;
  for (; i < 120; i++) {
    if (spawned || proc.exitCode !== null || proc.signalCode) break;
    const up = await new Promise(/** @param {(up: boolean) => void} ok */ (ok) => {
      const req = wire(url).http.get(url + ready, wire(url).trust, (/** @type {import("http").IncomingMessage} */ res) => { res.resume(); tried = `${ready} answered ${res.statusCode}`; ok((res.statusCode || 0) < 500); });
      req.on("error", (/** @type {NodeJS.ErrnoException} */ e) => { tried = `nothing answered at ${url}${ready} (${e.code || e.message})`; ok(false); });
      req.setTimeout(10000, () => req.destroy(Object.assign(new Error("no answer in 10 seconds"), { code: "no answer in 10 seconds" })));
    });
    if (up) return { url, stop, name, spec, tmp: data, kept, door, dirs, table: tableOf(spec, root, name), said: () => all };
    await new Promise((ok) => setTimeout(ok, 500));
  }
  stop();
  const lines = printed.split(/\r?\n/).map((l) => l.trim()).filter(Boolean).slice(-6).join(" | ").slice(-700);
  const what = spawned ? `couldn't be run: ${spawned}`
    : i < 120 ? `stopped as it started (${proc.signalCode ? `ended by ${proc.signalCode}` : `exit code ${proc.exitCode}`})`
      : `didn't start within a minute (still running ${Math.round((Date.now() - began) / 1000)} seconds after it was started, not answering): ${tried}`;
  // (the command as it was run, its port and the plan's env with it, to be run by hand as it was here)
  const again = [...Object.entries(spec.env || {}).map(([k, v]) => `${k}=${v}`), ...cmd].join(" ");
  throw new Error(`the ${name} server ${what}${lines ? `; it printed: ${lines}` : "; it printed nothing, on stdout or stderr"} (to see why: ${again})`);
}

// How each page behaves for the person using it, drawn in Chromium by Playwright as axe-core's are (the same "a11y":
// its servers, pages, wait_for and settle), each check on a fresh copy of the page. Every check runs but the job's "skip"
// (and only its "probes", where it names some). "a11y" may also say "live_wait" (ms: how long the page's own updates are waited for; 4000),
// "nav_wait" (ms: the longest a page is given to load, or to be drawn again after a reload; NAV_MOST) and
// "settings" ({"row", "info", "revert"}: selectors for a setting's row and its buttons where the page's own don't match
// the usual words; "default_ok": texts a setting's row may say "default" in).
//
//   steady_clicks       a control that opens or closes something (aria-expanded, a <summary>) stays where it was on the
//                       screen when clicked: what's above it closing doesn't move it
//   stays_open          what's opened stays open while the page updates itself
//   survives_reload     what's open (not a bubble or menu that opens for a moment), the tab picked and the place
//                       scrolled to come back after a reload
//   keeps_typing        what's typed in a field is still there after the page updates itself, and after a reload
//   text_stays_text     text from outside the page's own code is shown as text, never drawn as HTML: a marker with
//                       tags in it (INJECT) is typed in each field, put in the page's address, and handed to each
//                       server as PAGECHECKS_INJECT (for its sample's own data: a name, a title, a message), and no
//                       element of the marker's is in the page then, or after a reload; and, of a server with a table
//                       of routes, each field of each reading route that takes words is sent the marker, and an
//                       address that's no route is asked with it, whether a page calls them or not: no answer that
//                       is a page (HTML) has the marker's tags in it as they were sent
//   search_holds        a search box keeps its text, its cursor and the focus while the page updates as it's typed in
//   focus_holds         the field in use keeps the focus while the page updates itself
//   no_surprise_scroll  what's on screen doesn't move while the page updates itself and nobody's touching it
//   keeps_selection     text selected (to copy it) stays selected while the page updates itself
//   keyboard_reach      every control shown that can take the focus is reached by pressing Tab from the top of the page
//                       (a radio button's group by one of them; one with tabindex=-1, which arrow keys reach, aside)
//   focus_visible       each control Tab reaches looks different while it has the focus: an outline, a shadow, a border,
//                       its background, colour or underline (WCAG 2.2's 2.4.7)
//   narrow_fits         drawn 320px wide, the page doesn't scroll sideways: nothing runs past its right edge but inside a
//                       box that scrolls or clips sideways (WCAG 2.2's reflow, 1.4.10)
//   motion_reduced      drawn as for a person who asked for less motion (prefers-reduced-motion: reduce), nothing shown
//                       animates for more than MOTION_MOST ms or over and over, as drawn and as its first few controls
//                       open and close (WCAG 2.2's 2.3.3)
//   all_pages           every page the project's own menu reaches (a link in a <nav> to the same server) is one the
//                       checks draw: named in pagechecks.json, so none goes unchecked (a tool page added later too)
//   info_buttons        each setting has a button that tells what it is (info, help, ?)
//   info_popovers       an info button opens a popover of the browser's own (the popover attribute: the top layer, so
//                       nothing covers or clips it; older browsers get it from a polyfill, or the page's own bubble)
//   info_paragraphs     an info button's bubble says each of its parts in a paragraph of its own (a <p>), led by its
//                       label in bold with a colon after it (Content: …, Warning: …, Saved as: …): no words outside a
//                       paragraph (a list right under one is its own), none that runs a second label on after its
//                       own words, and a sentence starts with a capital
//   revert_buttons      each setting has a button that puts it back (revert, reset, ↺)
//   no_default_words    a setting's own words don't say what its default is: its revert button does
//
// And what the page's server sends, held to the secure-headers standard (MyStandards' templates/secureheaders, whose
// library builds them: the same checks, by the same names), on every response from the page's own server while the
// other checks use the page (the page, each file it loads, each answer it asks for, and an address that isn't there):
//
//   frame_refused, no_sniffing, no_referrer, same_origin_only, no_plugin_policies, no_shared_cache
//                       each a header of its own: X-Frame-Options DENY, X-Content-Type-Options nosniff,
//                       Referrer-Policy no-referrer, Cross-Origin-Resource-Policy same-origin,
//                       X-Permitted-Cross-Domain-Policies none, a Cache-Control no shared cache keeps
//   opener_isolated, embedder_isolated, own_agent_cluster
//                       Cross-Origin-Opener-Policy same-origin, Cross-Origin-Embedder-Policy require-corp,
//                       Origin-Agent-Cluster ?1
//   no_dns_prefetch     X-DNS-Prefetch-Control off (Chromium and Firefox read it; Safari doesn't)
//   permissions_policy  every browser feature off, but for the page itself: each the standard names, and each the
//                       browser drawing the page knows (document.featurePolicy.features(), its client hints ch-…
//                       aside), so a feature a browser adds is found. Chromium alone reads the header
//   integrity_policy    Integrity-Policy blocked-destinations=(script): a script without its integrity hash is
//                       refused (Chromium 138, Firefox 145, Safari 26 partly; no engine enforces it for styles yet:
//                       MDN's browser-compat-data, read 2026-12-05)
//   headers_retired     no header, or part of one, that NOT_SENT names: deprecated or removed (X-XSS-Protection,
//                       Expect-CT, Public-Key-Pins, Feature-Policy, Pragma …: MDN's browser-compat-data, read
//                       2026-12-05), or left out for trouble with no gain (Document-Policy force-load-at-top, webrtc,
//                       the ad features Chromium doesn't know); report-uri without report-to over HTTPS
//   csp_one             one Content-Security-Policy: the others about the policy have nothing to read without it
//   csp_no_eval, csp_no_wildcard, csp_no_inline, csp_no_scheme, csp_no_other_host, csp_no_self
//                       its sources are only nonces and hashes for scripts and styles, and 'self' for the rest (data:
//                       for images and fonts), each thing else a check of its own: eval, a wildcard, a keyword
//                       (inline), a scheme, another host, and 'self' for scripts or styles (any file the server serves)
//   csp_sandbox         a response that isn't a page (not text/html: JSON, a file, an error's line) is sandboxed (a
//                       bare sandbox), so opened on its own it runs nothing; a page never is
//   csp_default_none, csp_base_uri, csp_frame_ancestors, csp_form_action
//                       it starts from default-src 'none' with no directive but those that fetch, base-uri and
//                       frame-ancestors 'none', form-action 'none' or 'self'
//   csp_reports         and says where its browser reports a rule broken: to the server itself (report-uri
//                       /csp-report), nowhere else; over HTTPS by the Reporting API too (report-to csp, with
//                       Reporting-Endpoints: csp="/csp-report"), over plain HTTP never (a browser takes report-to
//                       from an HTTPS page only, and it silences report-uri)
//   trusted_types_required, trusted_types_named
//                       the policy asks for Trusted Types, and names the policies a script may make (or none)
//   nothing_blocked     nothing the page does is blocked by its own policy while it's used (an inline style, a script
//                       handing it HTML outside a Trusted Types policy, a script loaded without its integrity hash or
//                       with one that isn't the file's): what's blocked is something that stopped working
//   deprecated_unused   nothing the page does is a feature its browser calls deprecated, or one it stepped in to
//                       stop (an intervention): what a ReportingObserver hears (deprecation and intervention reports,
//                       the buffered ones too) and Chromium's own [Deprecation] warnings on the console, each said
//                       with the page. Deprecation reports: Chromium 69, Firefox 149; interventions: Chromium
//                       alone; Safari neither (MDN's browser-compat-data, read 2026-12-05)
//   reports_arrive      and what is blocked is heard of: a page of each server is made to break a rule (a picture
//                       asked of another address, which the policy stops), and its browser's report of it, sent to
//                       the server's /csp-report, is taken (answered 200 or 204)
//
// What the project says it lets in, held to what its pages use (the project's tests/secureheaders.json, beside
// pagechecks.json: "allow", each source, Trusted Types policy and browser feature the server's headers let in, with
// why; a project with none: these two aren't run):
//
//   sources_declared, policies_declared, features_declared
//                       nothing the server's headers let in goes unsaid: each source, each Trusted Types policy and
//                       each browser feature is declared there
//   policies_refuse     each Trusted Types policy a page makes that hands it HTML (createHTML) refuses HTML that could
//                       run a script or restyle the page: as it's made it's handed a <script> tag, an on… attribute, a
//                       javascript: address, a frame, a <style> tag, a stylesheet <link> and a style attribute, and one
//                       it hands back is found (what it hands back is never put in the page)
//   nothing_spare       nothing declared goes unused: each was used by some page while the checks ran (a file loaded
//                       from that source, a policy made by that name, a feature a script of the page's calls), or says
//                       where it's used ("used": a place the checks don't reach). Said once, for the pages together
//
// And how the server answers what a page of another site could send (the pages' own requests, heard as above):
//
//   cookies_httponly    every cookie the server sets is HttpOnly (no script reads it)
//   cookies_samesite    and SameSite=Strict or Lax (no other site's request carries it)
//   cookies_secure      and, set over HTTPS, Secure and named __Host-… (never sent over plain HTTP, and no other host
//                       or plain page can set one over it); over plain HTTP there's nothing to hold
//   foreign_routes_refused  every address the server has (its "routes_from" and "routes"), sent a POST as another
//                       site's page would send it, refuses it or isn't there: the ones no check's clicking reaches too
//   neighbour_refused   each request of the page's that changes something, sent again as a page of another program on
//                       the same computer would (its Origin another port: the same site to a browser, so SameSite
//                       cookies go with it), is refused
//   wrong_host_refused  the page, and each request of its that changes something, asked by a name that isn't the
//                       server's (Host and Origin a site's that points its name at this computer: DNS rebinding), is
//                       refused: the server answers only by its own names
//   get_never_writes    no request that only reads (GET, HEAD, OPTIONS) writes anything while it's answered: the
//                       server's own guard says (MyStandards' safewrites, run strict: SAFEWRITES_STRICT, with what it
//                       found kept in SAFEWRITES_LOG) — every request the page makes, and every GET the server could
//                       answer (its "routes_from" and "routes")
//   secrets_owner_only  a secret the server keeps (a file under its temp folder that holds one, by its name or by
//                       what's in it) is its own user's alone: not its group's to read, nor every user's
//   nothing_changed_on_read  what the server keeps (its temp folder, its "data") is as it was after the page is only
//                       read, and after each of those GETs: no file added, written or removed — but what it writes by
//                       itself with nobody asking, and what a read is let write (a log, a cache: safewrites says)
//   undeclared_refused  what a server's table of routes (its "table": MyStandards' routes) doesn't declare is refused
//                       when it's really asked: an address that's no route of it, each route that reads asked with
//                       a field it doesn't declare, each route that changes something sent a body with one (a
//                       server with no table has nothing declared to hold it to)
//   limits_held         and a value past what its route declares is refused: each field of a route that reads sent
//                       past its limit (longer than its text may be, over its range, a word that's none of its
//                       words), each route that takes a body sent one bigger than it takes
//   malformed_no_fault  and what can't be read at all never makes the server fail: each field of a route that reads
//                       sent a value of the wrong kind (words for a number, a number with no end, bytes that are no
//                       text, a NUL, an escape that's none, the field twice), each route that needs a field of its body
//                       sent one that isn't JSON, isn't text, or is nested without end, and a Content-Length that's
//                       no number — sent as the page sends its own requests (its cookies, its own headers), so it
//                       reaches the code that reads it. None is answered with a fault of the server's (5xx), a trace
//                       of its code, or no answer at all
//   outside_files_kept  no route that reads hands out a file from outside what the server serves: a file made here,
//                       outside the server's own folders, is named to each field of each reading route that takes
//                       words (by its whole path, by ../ steps up to it, as a file:// address) and under each
//                       address that serves everything below it (../ steps, plain and as %2e%2e and ..%2f, sent as
//                       they're written: never tidied on the way), and nothing answered has what's in the file
//   no_fetch_on_read    and no route that reads calls an address it's handed: each of those fields is given the
//                       address of a listener made here, and the listener hears nothing from the server
//   no_open_redirect    and none sends the browser on to an address it's handed: each of those fields is given
//                       another site's address (whole, as //host and as /\\host) and no answer is a redirect there
//                       (a 3xx Location or a Refresh header naming that site)
//   no_command_on_read  and none hands what it's sent to a shell: each of those fields is sent the words of a command
//                       in each way that would end a command line and start another (after a ;, in $( ) and
//                       backticks, after a quote and a |, on a line of its own, after && and ||), each to make a file
//                       of its own here, and no such file is made
//   asks_as_declared    the page itself asks only what the table declares: nothing its own requests sent was refused
//                       at the door, or reported by a door that only reports (the door's own file says: ROUTES_LOG)
//   signin_said         each server of the plan says how it's signed in to ("sign_in": {…}), or why there's no sign-in
//                       to try ("sign_in": "<why>": no password, a code made for one browser, nothing to sign in
//                       to): one that says neither is said, a warning, so no sign-in goes untried without a word
//   signin_needed       of a server that says how it's signed in to (its "sign_in": {"path", "body", "wrong", "out",
//                       "behind"}: where the sign-in is sent, what's sent, what's sent that's wrong, where signing
//                       out is sent, an address only one signed in is given): what's behind the sign-in is refused to
//                       one who hasn't signed in, and given to one who has
//   session_renewed     signing in makes a session of its own: a cookie the browser already held under the
//                       session's name isn't kept, and two sign-ins never get the same one (no session fixed
//                       beforehand by somebody else)
//   session_ends        the session's cookie says when it ends, 90 days on at most, or ends with the browser
//   signed_out_ends     once signed out, the session's cookie is refused: taken back by the server, not only
//                       forgotten by the browser
//   signout_clears      and signing out tells the browser to drop what it kept of the site (Clear-Site-Data, with
//                       "cookies" in it)
//   wrong_passwords_held  wrong sign-ins over and over are slowed (a second each, or more) or refused (429) before
//                       twenty have been tried
//   secrets_unsaid      and nothing of it is given away: the password sent (right and wrong) is in no answer, and
//                       neither it nor a session's cookie is in what the server printed or in the logs it kept of
//                       its requests
//   software_unnamed    no answer of a server's says what software serves it or which version: no Server header but
//                       a bare name (no number, no "/", none of the names of what serves — Python, BaseHTTP, Go,
//                       nginx…), and no X-Powered-By. Asked as a page asks, and as a page never does: an address
//                       that's no route, a method there's none of, an address that can't be read, a first line that
//                       isn't HTTP
//   errors_stay_plain   and what's answered to each of those is the app's own word, never a trace of where the code
//                       failed (a traceback, a panic's stack) nor the serving software's stock error page
//   tls_modern          a server drawn over HTTPS (its plan's "https") takes TLS 1.2 and up only (TLS 1.0 and 1.1
//                       offered alone are refused), no key exchange without forward secrecy (only RSA's offered:
//                       refused), and its certificate is a sound one: an RSA key of 2048 bits or an elliptic curve of
//                       P-256 at least, not signed with SHA-1 or MD5, lasting 398 days at most and not ended, and
//                       naming the address it was asked by. A server over plain HTTP has none to hold
//   tls_only            each server is reached over HTTPS and never falls back to plain HTTP: asked in plain HTTP at
//                       its address, it answers nothing, or only a redirect to HTTPS (asked by a loopback name, this
//                       computer asking itself, a page is allowed; it's asked again by a name that isn't one, and that
//                       is held to the rule, unless the plan says why it draws a page there: "plain_page": "<why>",
//                       such as one that helps a device trust the certificate). A server over plain HTTP alone
//                       says why in its plan ("plain_http": "<why>": answers this computer only, a LAN behind its own
//                       router), or is said
//   slow_senders_dropped  no sender holds a server by sending nothing: a connection that says nothing, a request whose
//                       head comes a byte at a time and one whose body stops arriving are each closed (or answered)
//                       within the server's patience (its "patience" in the plan, seconds: 10 unless said), and five
//                       seconds' grace
//   connections_capped  and a server holds no more connections at once than its most (its "connections": 256 unless
//                       said): twenty more than that are opened, the ones past its most are closed as they're made,
//                       and the server answers again once they've gone
//   foreign_refused     each request of the page's that changes something (not a GET), sent again as another site's
//                       page would send it (its cookies, that site's Origin, Sec-Fetch-Site: cross-site, a form's
//                       content type, none of the page's own headers), is refused
//   type_said           every answer says what it is (Content-Type)
//   data_not_stored     an answer of data (JSON, not a file by its name: /x.json) says Cache-Control: no-store: no
//                       browser keeps it on its disk
//   json_not_page       and JSON is never sent as a page (text/html)
//   cors_closed         and no answer lets another site's page read it: none says Access-Control-Allow-Origin but for
//                       the server's own address; and asked as another site's page would ask (its Origin), the page,
//                       each GET it made and a preflight (OPTIONS) for each request of its that changes something are
//                       answered with no Access-Control-Allow-Origin naming that site, * or null
//   no_script_urls      no link, form, frame, embed or button on a page points at a javascript: or vbscript: address,
//                       nor one at a data: address but a picture's: as it's drawn and after it's updated itself
//   no_clobbering       no element's name or id on a page stands in for a property of the page's document (a form or
//                       picture named "cookie", "domain", "forms"), and no field of a form's for one of its form's
//                       ("action", "submit", "method"): a script that reads it then reads the element (DOM clobbering)
//   storage_holds_no_secrets  what a page keeps in the browser (localStorage, sessionStorage, IndexedDB), as it's drawn
//                       and after it's updated itself, holds no password of a server's sign-in, no cookie's value, no
//                       signed token (JWT), and no long value under a name that says it's a secret
//   source_not_served   no server hands out what it's made from: a version control folder's files (.git, .svn, .hg),
//                       a .env, .DS_Store or .htpasswd, or one of the project's own code and settings files (its .py,
//                       .go, .toml, .yaml, .sh and the like, kept by git), asked by its path from the project's folder
//                       and by its name alone — found where what's answered is the file itself
//   no_listings         no server lists a folder's files: each folder a page loaded a file from, asked for by itself,
//                       is answered with no listing of it (an "Index of", "Directory listing for", Go's <pre> of links)
//   no_dev_endpoints    no server answers the addresses of docs, debug and monitoring that frameworks leave open
//                       (/docs, /swagger…, /openapi.json, /metrics, /debug/pprof/, /actuator, /server-status and the
//                       like) with anything but what it answers to an address that's no route; one in the server's
//                       table or its routes is declared, and one the plan says is meant ("exposed": {address: why})
//                       is let be
//   calls_limited       a server holds how often one client asks one route (anti-automation): the page's own address,
//                       asked over and over (4 at a time), is answered 429 before it's been asked 1500 times and 60
//                       more for each second it's taken (a burst of 1500 at most, and 60 a second after: a busy
//                       machine that can't ask as fast is given the time it takes, not judged on a count alone).
//                       Asked last of the page's server, once for each server, as it leaves that address slowed
//   no_jsonp            no JSON a page asked for is sent as script when it's asked with ?callback= (JSONP: any site
//                       could load it as a script and read it)
//   scripts_same_signed_out  of a server that says how it's signed in to: each script its page loads is the same, byte
//                       for byte, asked with the session and without (a script that holds what's behind the sign-in
//                       can be loaded by another site's page with the person's cookies: XSSI)
//   session_unguessable and its session can't be guessed or made up: each cookie the sign-in sets anew holds 128 bits
//                       at least, by its length and the characters it's made of, and the session with one character
//                       of each changed is refused what's behind the sign-in
//   no_default_accounts and no account a product ships with lets anyone in: signing in as admin/admin, admin/password,
//                       root/root and the like (each password alone, where the sign-in asks no name) is refused; the
//                       plan's own sign-in aside
//   repeats_refused     of a server with a table of routes: a field sent twice (twice in a reading route's address,
//                       and in a changing route's address as well as its body) is refused at the door, so no handler
//                       picks one of the two (HTTP parameter pollution)
/** @type {Record<string, string>} */
const PROBE_SAYS = {
  steady_clicks: "moved on the screen when clicked", stays_open: "closed by itself while the page updated",
  survives_reload: "was lost on a reload", keeps_typing: "lost what was typed", search_holds: "was cut off while typing",
  focus_holds: "lost the focus while the page updated", no_surprise_scroll: "moved while nobody touched the page",
  keeps_selection: "lost the selection while the page updated",
  keyboard_reach: "can't be reached with Tab", focus_visible: "doesn't show it has the focus when Tab reaches it",
  narrow_fits: "runs past the side of a 320px-wide screen, so the page scrolls sideways",
  motion_reduced: "moves where the person asked for less motion (prefers-reduced-motion: reduce)",
  all_pages: "is reached from the menu but isn't in pagechecks.json, so no check draws it", info_buttons: "has no info button",
  info_popovers: "has an info button that doesn't open a browser popover (the popover attribute)",
  info_paragraphs: "has an info bubble that doesn't say each part in a paragraph of its own, led by its label and a colon",
  revert_buttons: "has no revert button", no_default_words: "says its default in its own words",
  frame_refused: "was sent, where every response says X-Frame-Options: DENY", no_sniffing: "was sent, where every response says X-Content-Type-Options: nosniff",
  no_referrer: "was sent, where every response says Referrer-Policy: no-referrer", same_origin_only: "was sent, where every response says Cross-Origin-Resource-Policy: same-origin",
  no_plugin_policies: "was sent, where every response says X-Permitted-Cross-Domain-Policies: none", no_shared_cache: "was sent, where every response's Cache-Control is no-store, no-cache or private",
  opener_isolated: "was sent, where every response says Cross-Origin-Opener-Policy: same-origin", embedder_isolated: "was sent, where every response says Cross-Origin-Embedder-Policy: require-corp",
  own_agent_cluster: "was sent, where every response says Origin-Agent-Cluster: ?1",
  permissions_policy: "was sent, where every response turns every browser feature off (each the standard names, and each the browser knows), but for the page itself",
  no_dns_prefetch: "was sent, where every response says X-DNS-Prefetch-Control: off",
  integrity_policy: "was sent, where every response says Integrity-Policy: blocked-destinations=(script)",
  headers_retired: "was sent, where no response sends a header, or a part of one, that browsers dropped or that's left out for the trouble it causes (secureheaders' NOT_SENT)",
  csp_one: "was sent, where every response has one Content-Security-Policy", csp_no_eval: "was sent, where no response's policy lets code be made from text (eval)",
  csp_no_wildcard: "was sent, where no response's policy has a wildcard", csp_no_inline: "was sent, where every response's policy names only 'self', nonces and hashes: nothing inline",
  csp_no_self: "was sent, where no response's policy lets scripts or styles in by 'self' (only by nonce or hash)",
  csp_no_scheme: "was sent, where no response's policy lets a whole scheme in (but data: for images and fonts)", csp_no_other_host: "was sent, where no response's policy names another host",
  csp_default_none: "was sent, where every response's policy starts from default-src 'none' and has no directive but those that fetch",
  csp_base_uri: "was sent, where every response's policy says base-uri 'none'", csp_frame_ancestors: "was sent, where every response's policy says frame-ancestors 'none'",
  csp_form_action: "was sent, where every response's policy says form-action 'none' or 'self'",
  csp_sandbox: "was sent, where a response that isn't a page has a bare sandbox in its policy, and a page has none",
  csp_reports: "was sent, where every response's policy says its browser reports a rule broken to the server itself (report-uri /csp-report; over HTTPS report-to csp as well, with Reporting-Endpoints saying the same address; over plain HTTP no report-to)",
  trusted_types_required: "was sent, where every response's policy asks for Trusted Types (require-trusted-types-for 'script')",
  trusted_types_named: "was sent, where every response's policy names the policies a script may make (trusted-types), or none",
  nothing_blocked: "was blocked by the page's own Content-Security-Policy while it was used",
  deprecated_unused: "was used by the page, where its browser calls it deprecated or stepped in to stop it (a ReportingObserver's deprecation and intervention reports, and Chromium's [Deprecation] warnings)",
  reports_arrive: "where a server takes its pages' reports of what their policy stopped (a POST of the browser's to /csp-report, answered 200 or 204)",
  sources_declared: "is a source the server's headers let in that isn't declared (tests/secureheaders.json's \"allow\")",
  policies_declared: "is a Trusted Types policy the server's headers let in that isn't declared (tests/secureheaders.json's \"allow\")",
  policies_refuse: "where a policy refuses HTML that could run a script or restyle the page (the shared standard's createHTML: secureheaders.STRICT_HTML)",
  features_declared: "is a browser feature the server's headers let in that isn't declared (tests/secureheaders.json's \"allow\")",
  nothing_spare: "is declared (tests/secureheaders.json's \"allow\") and nothing used it while the pages were checked: take it out, or say where it's used (its \"used\")",
  cookies_httponly: "is a cookie set without HttpOnly, where every cookie is", cookies_samesite: "is a cookie set without it, where every cookie is SameSite=Strict or Lax",
  cookies_secure: "is a cookie set over HTTPS, where every one of those is Secure and named __Host-…",
  foreign_refused: "was answered when sent as another site's page would send it, where a request that changes something is refused",
  type_said: "was sent, where every answer says what it is (Content-Type)", json_not_page: "was sent, where JSON is never sent as a page", cors_closed: "where no answer lets another site's page read it (Access-Control-Allow-Origin names the server's own address at most)",
  data_not_stored: "was sent, where an answer of data (JSON that isn't a file by its name) says Cache-Control: no-store, so no browser keeps it on its disk",
  foreign_routes_refused: "was answered when sent as another site's page would send it, where every address the server has refuses that (or isn't there)",
  neighbour_refused: "was answered when sent as a page of another program on the same computer would send it (another port: the same site to a browser), where a request that changes something is refused",
  wrong_host_refused: "was answered when asked by a name that isn't the server's (as a site that points its own name at this computer would: DNS rebinding), where the server answers only by its own names",
  get_never_writes: "wrote while it was answered, where a request that only reads (GET, HEAD, OPTIONS) changes nothing",
  nothing_changed_on_read: "while it was only read, where reading leaves what the server keeps as it was",
  secrets_owner_only: "is kept by the server, where a secret a server keeps is its own user's alone (a file of mode 600, or a folder of mode 700 around it)",
  text_stays_text: "was drawn as HTML, where text that isn't the page's own code is only ever shown as text",
  signin_said: "doesn't say how it's signed in to, where each server of the plan says it (\"sign_in\": {\"path\", \"body\", \"wrong\", \"out\", \"behind\"}) or why there's no sign-in to try (\"sign_in\": \"<why>\")",
  signin_needed: "where what's behind the sign-in is given only to one who has signed in",
  session_renewed: "where signing in always makes a session of its own",
  session_ends: "where a session's cookie ends within 90 days, or with the browser",
  signed_out_ends: "where a session that's been signed out of is refused from then on",
  signout_clears: "where signing out tells the browser to drop what it kept of the site (Clear-Site-Data, with \"cookies\")",
  wrong_passwords_held: "where wrong sign-ins over and over are slowed or refused",
  secrets_unsaid: "where a password and a session are never said back, printed or logged",
  software_unnamed: "names the software that serves it, where no answer says what serves it or which version (a Server header that's a bare name at most, no X-Powered-By)",
  errors_stay_plain: "was answered with more than the app's own word, where an answer to what can't be served holds no trace of the code and no stock error page of the serving software",
  tls_only: "where each server is reached over HTTPS, and plain HTTP is answered with nothing but a redirect to HTTPS (or the plan says why a server is plain HTTP: \"plain_http\", or why it draws a page over plain HTTP by a network name: \"plain_page\")",
  tls_modern: "where a server reached over HTTPS takes TLS 1.2 and up only, with forward secrecy, and its certificate is a sound one (an RSA key of 2048 bits or a curve of P-256 at least, not signed with SHA-1 or MD5, lasting 398 days at most, naming the address it's asked by)",
  slow_senders_dropped: "where a server drops a sender that sends nothing, or a byte at a time, within its patience",
  connections_capped: "where a server holds no more connections at once than its most, and answers again when they've gone",
  undeclared_refused: "wasn't refused, where what the server's table of routes doesn't declare is refused at its door",
  limits_held: "wasn't refused, where a value past what its route declares is refused at the door",
  malformed_no_fault: "where input that can't be read is answered as the sender's mistake (4xx), never with a fault of the server's, a trace of its code, or no answer",
  outside_files_kept: "handed out a file from outside what the server serves, where no request reads a file but the server's own",
  no_fetch_on_read: "made the server call an address it was handed, where a request that only reads never calls an address it's given",
  no_open_redirect: "sent the browser on to another site's address it was handed, where a request that only reads never redirects to an address it's given",
  no_command_on_read: "where no request that only reads hands what it's sent to a shell",
  calls_limited: "answered every one, where a server answers a client that asks one route over and over with 429 before long",
  asks_as_declared: "was asked by the page, where a page asks only what its server's table of routes declares",
  no_script_urls: "points at it, where no link, form, frame or button points at a javascript: or vbscript: address, nor at a data: one but a picture's",
  no_clobbering: "stands in for it, where no element's name or id stands in for a property of the page's document, or of its form",
  storage_holds_no_secrets: "is kept in the browser, where what a page keeps in the browser holds no password, cookie, signed token or secret",
  source_not_served: "was handed out, where no server hands out what it's made from (version control, settings, its code)",
  no_listings: "was answered with a list of its files, where no server lists a folder's files",
  no_dev_endpoints: "was answered, where no server answers the addresses of docs, debug and monitoring that frameworks leave open, but where the plan says it's meant (\"exposed\")",
  no_jsonp: "was sent as script, where JSON is never sent as script when asked with ?callback= (JSONP)",
  scripts_same_signed_out: "where each script a page loads is the same with the session and without (no data behind the sign-in in a script)",
  session_unguessable: "where a session's cookie holds 128 bits at least and one changed is refused",
  no_default_accounts: "where no account a product ships with (admin/admin and the like) lets anyone in",
  repeats_refused: "wasn't refused, where a field sent twice is refused at the door",
};
// The marker of text_stays_text: text with tags in it that do nothing (no address to fetch, no script), each with an
// attribute of its own, so one that's in the page as an element was drawn as HTML. ``from``: where it was put.
const INJECT_ATTR = "data-cbinj";
const INJECT = (/** @type {string} */ from) => `cb-${from}<b ${INJECT_ATTR}="${from}">b</b><img ${INJECT_ATTR}="${from}" alt="">`;
// (what the project declares, held to what's sent and used; and how the server answers the pages' own requests)
// What every Trusted Types policy that makes HTML must refuse, each handed to it as it's made (policies_refuse)
const REFUSED_HTML = [["a <script> tag", "<script>cb()</script>"], ["an on… attribute", "<img src=x onerror=cb()>"], ["a javascript: address", "<a href=\"javascript:cb()\">x</a>"], ["a frame", "<iframe src=about:blank></iframe>"], ["a <style> tag", "<style>b{color:red}</style>"], ["a stylesheet <link>", "<link rel=stylesheet href=/cb.css>"], ["a style attribute", "<b style=\"position:fixed\">x</b>"]];
const DECLARED_CHECKS = ["sources_declared", "policies_declared", "features_declared", "nothing_spare"];
const REQUEST_CHECKS = ["cookies_httponly", "cookies_samesite", "cookies_secure", "foreign_refused", "type_said", "json_not_page", "data_not_stored", "foreign_routes_refused", "neighbour_refused", "wrong_host_refused", "cors_closed"];
const READ_CHECKS = ["get_never_writes", "nothing_changed_on_read"];   // (what a read changes: the server's own data looked at, not the page)
const DOOR_CHECKS = ["undeclared_refused", "limits_held", "malformed_no_fault", "outside_files_kept", "no_fetch_on_read", "no_command_on_read", "no_open_redirect", "asks_as_declared", "repeats_refused"];   // (the server's table of routes, held at its door)
const QUIET_CHECKS = ["software_unnamed", "errors_stay_plain"];   // (what a server's answers give away of what serves it)
const LIMIT_CHECKS = ["slow_senders_dropped", "connections_capped"];   // (how long a sender is waited for, how many connections are held)
const SIGNIN_CHECKS = ["signin_said", "signin_needed", "session_renewed", "session_ends", "signed_out_ends", "signout_clears", "wrong_passwords_held", "secrets_unsaid", "scripts_same_signed_out", "session_unguessable", "no_default_accounts"];   // (a server's sign-in, tried)
const EXPOSED_CHECKS = ["source_not_served", "no_listings", "no_dev_endpoints", "no_jsonp"];   // (what a server answers that it never should, asked of it)
const TOGETHER = "the pages together";   // (what's found of every page at once is said of this)
// (what the server sends, heard on every copy of the page the other checks draw: no check of their own to run)
const SENT_CHECKS = ["frame_refused", "no_sniffing", "no_referrer", "same_origin_only", "no_plugin_policies", "no_shared_cache", "opener_isolated", "embedder_isolated",
  "own_agent_cluster", "no_dns_prefetch", "permissions_policy", "integrity_policy", "headers_retired", "csp_one", "csp_no_eval", "csp_no_wildcard", "csp_no_inline", "csp_no_scheme", "csp_no_other_host",
  "csp_no_self", "csp_default_none", "csp_base_uri", "csp_frame_ancestors", "csp_form_action", "csp_reports", "csp_sandbox", "trusted_types_required", "trusted_types_named"];
// Where a browser reports a rule broken (the standard's: secureheaders' REPORTS), and what reports_arrive asks for to break one
const REPORTS = "/csp-report", REPORT_MARK = "cb-reports-arrive";

// The secure-headers standard (MyStandards' templates/secureheaders: secureheaders.py's problems, the same checks by the
// same names), on one response's headers as sent ([{name, value}]): each thing wrong as [check, what]
// (secureheaders' FEATURES, word for word: every feature on Chromium's own list but its client hints, and web-share)
const FEATURES = ["accelerometer", "aria-notify", "autoplay", "bluetooth", "camera", "captured-surface-control", "clipboard-read",
  "clipboard-write", "compute-pressure", "cross-origin-isolated", "deferred-fetch", "deferred-fetch-minimal",
  "digital-credentials-create", "digital-credentials-get", "display-capture", "encrypted-media",
  "focus-without-user-activation", "fullscreen", "gamepad", "geolocation", "gyroscope", "hid",
  "identity-credentials-get", "idle-detection", "keyboard-map", "language-detector", "language-model", "local-fonts",
  "local-network", "local-network-access", "loopback-network", "magnetometer", "media-playback-while-not-visible",
  "microphone", "midi", "on-device-speech-recognition", "otp-credentials", "payment", "picture-in-picture",
  "private-state-token-issuance", "private-state-token-redemption", "publickey-credentials-create",
  "publickey-credentials-get", "screen-wake-lock", "serial", "speaker-selection", "storage-access", "summarizer",
  "sync-xhr", "translator", "unload", "usb", "web-app-installation", "web-share", "window-management",
  "xr-spatial-tracking"];
// (each header that's sent whole, as [its check, its name, what the standard says])
/** @type {Array<[string, string, string]>} */
const PLAIN = [["no_sniffing", "X-Content-Type-Options", "nosniff"], ["frame_refused", "X-Frame-Options", "DENY"], ["no_referrer", "Referrer-Policy", "no-referrer"],
  ["same_origin_only", "Cross-Origin-Resource-Policy", "same-origin"], ["no_plugin_policies", "X-Permitted-Cross-Domain-Policies", "none"], ["own_agent_cluster", "Origin-Agent-Cluster", "?1"],
  ["opener_isolated", "Cross-Origin-Opener-Policy", "same-origin"], ["embedder_isolated", "Cross-Origin-Embedder-Policy", "require-corp"], ["no_dns_prefetch", "X-DNS-Prefetch-Control", "off"]];
const FETCH = ["script-src", "style-src", "img-src", "font-src", "connect-src", "media-src", "manifest-src", "worker-src"];
// The features a Permissions-Policy (its value, as sent) doesn't say of those the browser knows (``known``: its own
// document.featurePolicy.features()), its client hints (ch-…) aside
/** @param {unknown} value @param {Iterable<string> | null | undefined} known */
function featuresUnsaid(value, known) {
  const said = new Set(String(value || "").split(",").map((part) => part.slice(0, Math.max(0, part.indexOf("="))).trim().toLowerCase()).filter(Boolean));
  return [...new Set(known || [])].filter((name) => !name.startsWith("ch-") && !said.has(name)).sort();
}
// What no response sends (secureheaders' NOT_SENT, word for word: headers_retired), as [header, part (null: all of
// it; else a Content-Security-Policy directive, a Permissions-Policy or Document-Policy feature, an Accept-CH hint),
// why, use instead]. Deprecated or removed by MDN's browser-compat-data (http.headers, 8.1.12, read 2026-12-05), or left
// out because they cause trouble for no gain. report-uri alone is held over HTTPS only.
const NOT_SENT = /** @type {[string, string|null, string, string][]} */ ([
  ["X-XSS-Protection", null, "the XSS auditor it switched on is gone from every browser (Chromium 78), and its filter could be used to cut a page's own scripts out", "Content-Security-Policy, scripts by nonce or hash"],
  ["Expect-CT", null, "Certificate Transparency is required of every certificate now, and Chromium dropped the header (107)", "nothing: browsers check Certificate Transparency themselves"],
  ["Public-Key-Pins", null, "removed from Chromium and Firefox (72): one wrong pin locked a site's visitors out for months", "nothing: Certificate Transparency does the job"],
  ["Public-Key-Pins-Report-Only", null, "removed with Public-Key-Pins (Chromium and Firefox 72)", "nothing: Certificate Transparency does the job"],
  ["Feature-Policy", null, "replaced by Permissions-Policy, which has another syntax; a browser that reads both lets Permissions-Policy win", "Permissions-Policy"],
  ["X-Content-Security-Policy", null, "a prefixed policy from before the standard: browsers ignore it, or an old one applies an old rule set", "Content-Security-Policy"],
  ["X-WebKit-CSP", null, "a prefixed policy from before the standard: browsers ignore it, or an old one applies an old rule set", "Content-Security-Policy"],
  ["P3P", null, "a privacy policy in code that only Internet Explorer ever read", "nothing"],
  ["Access-Control-Allow-Private-Network", null, "Private Network Access's preflight answer: Chromium dropped Private Network Access for Local Network Access, a permission the user grants", "nothing: Local Network Access asks the user (Permissions-Policy local-network-access)"],
  ["Report-To", null, "the first Reporting API header, deprecated", "Reporting-Endpoints"],
  ["Warning", null, "deprecated by HTTP caching (RFC 9111): nothing reads it", "nothing"],
  ["Pragma", null, "HTTP/1.0's no-cache, deprecated by HTTP caching (RFC 9111)", "Cache-Control"],
  ["Content-DPR", null, "an image's density as a response header: deprecated and gone from Chromium", "srcset or image-set()"],
  ["Attribution-Reporting-Register-Source", null, "the Attribution Reporting API: deprecated, and Chromium took it out (152)", "nothing"],
  ["Attribution-Reporting-Register-Trigger", null, "the Attribution Reporting API: deprecated, and Chromium took it out (152)", "nothing"],
  ["Observe-Browsing-Topics", null, "the Topics API: deprecated", "nothing"],
  ["Accept-CH", "dpr", "a client hint deprecated for its Sec-CH- name", "Sec-CH-DPR"],
  ["Accept-CH", "width", "a client hint deprecated for its Sec-CH- name", "Sec-CH-Width"],
  ["Accept-CH", "viewport-width", "a client hint deprecated for its Sec-CH- name", "Sec-CH-Viewport-Width"],
  ["Accept-CH", "device-memory", "a client hint deprecated for its Sec-CH- name", "Sec-CH-Device-Memory"],
  ["Accept-CH", "content-dpr", "a client hint deprecated, and gone from Chromium", "srcset or image-set()"],
  ["Content-Security-Policy", "block-all-mixed-content", "deprecated: browsers upgrade or block mixed content on their own", "nothing: the standard loads nothing from elsewhere"],
  ["Content-Security-Policy", "prefetch-src", "never standard, and taken out of the spec", "default-src 'none' covers it"],
  ["Content-Security-Policy", "plugin-types", "plugins are gone from every browser, and the directive with them", "object-src 'none', or default-src 'none'"],
  ["Content-Security-Policy", "report-uri", "deprecated for report-to: held over HTTPS only, as over plain HTTP a browser takes no report-to and one named silences report-uri", "report-to csp, with Reporting-Endpoints, beside report-uri"],
  ["Content-Security-Policy", "webrtc", "no engine enforces it (MDN, read 2026-12-05), and Chromium says so on every page: Unrecognized Content-Security-Policy directive", "nothing: connect-src and Permissions-Policy hold what a page reaches"],
  ["Document-Policy", "force-load-at-top", "it starts every reload at the top and stops #fragment links scrolling, so a reload loses its place (the page checks' survives_reload)", "nothing"],
  ["Permissions-Policy", "browsing-topics", "Chromium doesn't know it, and says so on every page (Unrecognized feature); MDN marks it deprecated", "nothing: the feature is gone"],
  ["Permissions-Policy", "attribution-reporting", "Chromium took the API out (152) and says Unrecognized feature on every page; MDN marks it deprecated", "nothing: the feature is gone"],
  ["Permissions-Policy", "shared-storage", "Chromium says Unrecognized feature on every page", "nothing"],
  ["Permissions-Policy", "shared-storage-select-url", "Chromium says Unrecognized feature on every page", "nothing"],
  ["Permissions-Policy", "join-ad-interest-group", "Chromium says Unrecognized feature on every page", "nothing"],
  ["Permissions-Policy", "run-ad-auction", "Chromium says Unrecognized feature on every page", "nothing"],
  ["Permissions-Policy", "interest-cohort", "FLoC, long gone: Chromium says Unrecognized feature on every page", "nothing"]
]);
// What a response sends that NOT_SENT names, as [check, what] ("headers_retired")
/** @param {Map<string, string[]>} got @param {boolean} https */
function retiredSent(got, https) {
  /** @type {Array<[string, string]>} */
  const out = [];
  for (const [header, part, why, instead] of NOT_SENT) {
    const values = got.get(header.toLowerCase());
    if (!values) continue;
    if (part === null) { out.push(["headers_retired", `${header} sent (${why}; instead: ${instead})`]); continue; }
    /** @type {Set<string>} */
    const parts = new Set();
    for (const v of values) for (const piece of v.split(header === "Content-Security-Policy" ? ";" : ",")) {
      const w = (piece.trim().split(header === "Content-Security-Policy" ? /\s+/ : "=")[0] || "").trim().toLowerCase();
      if (w) parts.add(w);
    }
    if (!parts.has(part) || (part === "report-uri" && (!https || parts.has("report-to")))) continue;
    out.push(["headers_retired", `${header}: ${part}${part === "report-uri" ? " without report-to" : ""} (${why}; instead: ${instead})`]);
  }
  return out;
}
/** @param {Header[]} sent @param {boolean} [https] @returns {Array<[string, string]>} */
function headerProblems(sent, https = false) {
  /** @type {Map<string, string[]>} */
  const got = new Map();
  for (const { name, value } of sent) { const k = name.toLowerCase(); got.set(k, [...(got.get(k) || []), String(value).trim()]); }
  const one = (/** @type {string} */ name) => { const v = got.get(name.toLowerCase()); return v ? v.join(", ") : null; };
  /** @type {Array<[string, string]>} */
  const out = [];
  /** @param {string} check @param {string} name @param {(have: string) => boolean} ok */
  const plain = (check, name, ok) => { const have = one(name); if (have === null) out.push([check, `no ${name}`]); else if (!ok(have.toLowerCase())) out.push([check, `${name}: ${have}`]); };
  for (const [check, name, want] of PLAIN) plain(check, name, (have) => have === want.toLowerCase());
  plain("no_shared_cache", "Cache-Control", (have) => have.split(/[,\s]+/).some((w) => ["no-store", "no-cache", "private"].includes(w)));
  const policies = got.get("content-security-policy");
  if (!policies) out.push(["csp_one", "no Content-Security-Policy"]);   // (the rest about the policy need one to read: template.toml's [needs])
  else {
    if (policies.length > 1) out.push(["csp_one", "a second Content-Security-Policy"]);
    /** @type {Map<string, string[]>} */
    const d = new Map();
    for (const part of (policies[0] || "").split(";")) { const [w0, ...rest] = part.trim().split(/\s+/).filter(Boolean); if (w0 && !d.has(w0.toLowerCase())) d.set(w0.toLowerCase(), rest); }
    const is = (/** @type {string} */ name, /** @type {string} */ want) => { const v = d.get(name); return !!v && v.length === 1 && v[0] === want; };
    const said = (/** @type {string} */ name) => { const v = d.get(name); return v ? `${name} ${v.join(" ")}` : `no ${name}`; };
    const scripted = (/** @type {string} */ name) => name === "script-src" || name === "style-src";
    // (scripts and styles by a nonce or a hash alone; the rest 'self', and data: for pictures and fonts)
    const source = (/** @type {string} */ name, /** @type {string} */ t) => (scripted(name) ? /^'nonce-[A-Za-z0-9+/_-]{16,}={0,2}'$/.test(t) || /^'sha(256|384|512)-[A-Za-z0-9+/_-]{43,}={0,2}'$/.test(t)
      : t === "'self'" || ((name === "img-src" || name === "font-src") && t === "data:"));
    for (const [check, name] of /** @type {Array<[string, string]>} */ ([["csp_default_none", "default-src"], ["csp_base_uri", "base-uri"], ["csp_frame_ancestors", "frame-ancestors"]])) if (!is(name, "'none'")) out.push([check, `a Content-Security-Policy with ${said(name)}`]);
    if (!is("form-action", "'none'") && !is("form-action", "'self'")) out.push(["csp_form_action", `a Content-Security-Policy with ${said("form-action")}`]);
    if (!is("report-uri", REPORTS)) out.push(["csp_reports", `a Content-Security-Policy with ${said("report-uri")}`]);
    // (HTTPS's: the Reporting API told too, at the same address; over plain HTTP it's never said)
    const where = one("Reporting-Endpoints");
    if (https ? !is("report-to", "csp") || where !== `csp="${REPORTS}"` : d.has("report-to") || where !== null)
      out.push(["csp_reports", `a Content-Security-Policy with ${said("report-to")} and ${where === null ? "no Reporting-Endpoints" : `Reporting-Endpoints: ${where}`}, over ${https ? "HTTPS" : "plain HTTP"}`]);
    for (const [name, sources] of d) {
      if (["default-src", "base-uri", "frame-ancestors", "form-action", "require-trusted-types-for", "trusted-types", "report-uri", "report-to", "sandbox"].includes(name) || is(name, "'none'")) continue;
      if (!FETCH.includes(name)) { out.push(["csp_default_none", `a Content-Security-Policy with ${said(name)}`]); continue; }
      // (a source that isn't the standard's, by what it is: eval, a wildcard, a whole scheme, 'self' for scripts or
      // styles, any other keyword — inline, or a nonce or hash too short to be one — and what's left, another host)
      for (const t of sources) if (!source(name, t)) out.push([/^'(wasm-)?unsafe-eval'$/.test(t) ? "csp_no_eval" : t.includes("*") ? "csp_no_wildcard" : /^[a-z][a-z0-9+.-]*:$/i.test(t) ? "csp_no_scheme"
        : t === "'self'" ? "csp_no_self" : t.startsWith("'") ? "csp_no_inline" : "csp_no_other_host", `a Content-Security-Policy with ${name} ${t}`]);
    }
    // (a page's own script runs, so it's never sandboxed; what isn't a page is, bare: opened on its own it runs nothing)
    const page = /^\s*text\/html\s*(;|$)/i.test(one("Content-Type") || "");
    if (page && d.has("sandbox")) out.push(["csp_sandbox", `a page's Content-Security-Policy with ${said("sandbox")}`]);
    else if (!page && !(d.has("sandbox") && !(d.get("sandbox") || []).length)) out.push(["csp_sandbox", `a Content-Security-Policy with ${d.has("sandbox") ? said("sandbox") : "no sandbox"} on what isn't a page`]);
    if (!is("require-trusted-types-for", "'script'")) out.push(["trusted_types_required", "a Content-Security-Policy with no require-trusted-types-for 'script'"]);
    const names = d.get("trusted-types") || [];
    if (!names.length) out.push(["trusted_types_named", "a Content-Security-Policy with no trusted-types"]);
    else if (!is("trusted-types", "'none'")) for (const t of names) if (!/^[A-Za-z0-9#=_/@.%-]+$/.test(t) || t === "default" || t === "allow-duplicates") out.push(["trusted_types_named", `a Content-Security-Policy with trusted-types ${t}`]);
  }
  const integrity = one("Integrity-Policy"), blocking = /^\s*blocked-destinations=\(([a-z ]*)\)/.exec(integrity || "");
  if (!blocking || !(blocking[1] || "").split(/\s+/).includes("script")) out.push(["integrity_policy", integrity === null ? "no Integrity-Policy" : `Integrity-Policy: ${integrity}`]);
  const features = one("Permissions-Policy");
  if (features === null) out.push(["permissions_policy", "no Permissions-Policy"]);
  else {
    /** @type {Map<string, string>} */
    const f = new Map();
    for (const part of features.split(",")) { const i = part.indexOf("="); if (i > 0) f.set(part.slice(0, i).trim().toLowerCase(), part.slice(i + 1).trim()); }
    const lacks = FEATURES.filter((name) => !f.has(name));
    if (lacks.length) out.push(["permissions_policy", `a Permissions-Policy without ${lacks.slice(0, 3).map((n) => n + "=()").join(", ")}${lacks.length > 3 ? ` and ${lacks.length - 3} more` : ""}`]);
    for (const [name, value] of f) if (!["()", "(self)", "self"].includes(value)) out.push(["permissions_policy", `a Permissions-Policy with ${name}=${value}`]);
  }
  return out.concat(retiredSent(got, https));
}
// What a response's headers let in, each as "<kind> <what>" ("img data:", "policies app", "features clipboard-write"):
// the kinds tests/secureheaders.json's "allow" declares them by. A nonce is the response's own, never declared.
/** @param {Header[]} sent */
function allowances(sent) {
  /** @type {Set<string>} */
  const out = new Set();
  const get = (/** @type {string} */ name) => sent.filter((h) => h.name.toLowerCase() === name).map((h) => String(h.value));
  for (const part of (get("content-security-policy")[0] || "").split(";")) {
    const w = part.trim().split(/\s+/).filter(Boolean);
    if (!w.length) continue;
    const name = (w[0] || "").toLowerCase();
    const kind = name === "form-action" ? "form" : name === "trusted-types" ? "policies" : name.endsWith("-src") && name !== "default-src" ? name.slice(0, -4) : null;
    if (kind) for (const t of w.slice(1)) if (t !== "'none'" && !/^'nonce-/.test(t)) out.add(`${kind} ${t}`);
  }
  for (const part of get("permissions-policy").join(",").split(",")) {
    const i = part.indexOf("=");
    if (i > 0 && !/^\(\s*\)$/.test(part.slice(i + 1).trim())) out.add(`features ${part.slice(0, i).trim().toLowerCase()}`);
  }
  return out;
}
// What the project declares it lets in ("allow": {kind: {what: why, or {"why", "used"}}}), as {"<kind> <what>": {why, used}}
/** @param {unknown} allow @returns {Map<string, { why: string, used: string }>} */
function declaredAllow(allow) {
  /** @type {Map<string, { why: string, used: string }>} */
  const out = new Map();
  for (const [kind, said] of Object.entries(allow && typeof allow === "object" ? allow : {})) {
    for (const [what, v] of Object.entries(said && typeof said === "object" ? said : {})) {
      const o = v && typeof v === "object" ? v : { why: v };
      out.set(`${kind} ${what}`, { why: typeof o.why === "string" ? o.why.trim() : "", used: typeof o.used === "string" ? o.used.trim() : "" });
    }
  }
  return out;
}
// A browser feature a script of the page's calls, found in the scripts the page loads (a feature isn't used till a
// person does something: a copy button's click), by what calling it looks like. One with no pattern here can't be seen.
/** @type {Record<string, RegExp>} */
const FEATURE_USE = {
  "clipboard-write": /\bclipboard\s*\.\s*write(Text)?\b|execCommand\(\s*["']copy/, "clipboard-read": /\bclipboard\s*\.\s*read(Text)?\b/,
  geolocation: /\bnavigator\s*\.\s*geolocation\b/, camera: /\bgetUserMedia\b/, microphone: /\bgetUserMedia\b/, "display-capture": /\bgetDisplayMedia\b/,
  fullscreen: /\brequestFullscreen\b/, "screen-wake-lock": /\bwakeLock\b/, "web-share": /\bnavigator\s*\.\s*share\b/, payment: /\bPaymentRequest\b/,
  "picture-in-picture": /\brequestPictureInPicture\b/, midi: /\brequestMIDIAccess\b/, usb: /\bnavigator\s*\.\s*usb\b/, serial: /\bnavigator\s*\.\s*serial\b/,
  hid: /\bnavigator\s*\.\s*hid\b/, bluetooth: /\bnavigator\s*\.\s*bluetooth\b/, "idle-detection": /\bIdleDetector\b/, "local-fonts": /\bqueryLocalFonts\b/,
  "publickey-credentials-get": /\bcredentials\s*\.\s*get\b/, "publickey-credentials-create": /\bcredentials\s*\.\s*create\b/, gamepad: /\bgetGamepads\b/,
  autoplay: /\bautoplay\b/, "encrypted-media": /\brequestMediaKeySystemAccess\b/, "window-management": /\bgetScreenDetails\b/, "xr-spatial-tracking": /\bnavigator\s*\.\s*xr\b/,
  accelerometer: /\bAccelerometer\b|devicemotion/, gyroscope: /\bGyroscope\b|devicemotion/, magnetometer: /\bMagnetometer\b/,
};
// (a file's kind as Playwright names it -> the kind its source is declared by)
/** @type {Record<string, string>} */
const SOURCE_KIND = { script: "script", stylesheet: "style", image: "img", font: "font", fetch: "connect", xhr: "connect", eventsource: "connect", websocket: "connect", media: "media", manifest: "manifest" };
/** @type {Record<string, string>} */
const PROBE_SEVERITY = { info_buttons: "warning", info_popovers: "warning", revert_buttons: "warning", no_default_words: "warning", nothing_spare: "warning", signin_said: "warning" };
const MOVED = 4;   // px: more than this is a move a person sees
// A busy computer (several projects' tests at once) is waited out, never mistaken for a page that's wrong: a page is given
// NAV_MOST to load or reload (half a minute wasn't enough at a load of over a hundred), and what a page keeps is looked at
// once its own requests are answered (settled: none in flight for QUIET_FOR), not at a fixed moment that a slow save hadn't
// reached yet. A page that never keeps what's typed is said as before: settled is waited for, never taken as a pass.
const NAV_MOST = 90000;   // ms
const QUIET_FOR = 500;   // ms
const STREAMS = new Set(["eventsource", "websocket"]);   // (requests that stay open for good: never waited for)
// A page loaded or reloaded is taken as there once its HTML is read (domcontentloaded), then drawn() waits for what it
// draws (wait_for) and for its requests (its images and its first answers) to be answered, SETTLE_MOST at most: a page
// that's slow to finish loading on a busy computer is checked, not left "couldn't be checked" by a load event it waits on.
const SHOWN = { waitUntil: /** @type {"domcontentloaded"} */ ("domcontentloaded") };
const SETTLE_MOST = 10000;   // ms
const NARROW = 320;   // px: the width a page is read at with no sideways scrolling (WCAG 2.2's reflow, 1.4.10: 320 CSS px)
const TAB_ROUNDS = 3;   // times round a page at most with Tab, while a control shown wasn't reached (one drawn late)
const TAB_MOST = 200;   // Tab presses at most to go round a page (four times its controls, where it has more)
const MOTION_MOST = 200;   // ms: the longest an animation or transition runs once where motion is reduced (one that repeats never is)

// In the page: the controls a check works on, each with a fingerprint that finds it again after the page draws it anew
/** @typedef {{ tag: string, w: string, k: string, n?: number }} Print */
/** @param {string[]} [leave] */
function inPage(leave) {
  // (what the project's callboard.toml says the checks pass over, each with why: --leave-out, as if it weren't there)
  const over = (/** @type {Element} */ el) => (leave || []).some((sel) => { try { return !!el.closest(sel); } catch { return false; } });
  // (inside a closed <details> an element still has a size, but isn't drawn: checkVisibility says so)
  const shown = (/** @type {Element} */ el) => { if (over(el)) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden" && (!el.checkVisibility || el.checkVisibility({ visibilityProperty: true })); };
  const words = (/** @type {Element} */ el) => (el.getAttribute("aria-label") || el.getAttribute("title") || el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 60);
  // (what finds it again: its id or its data- attributes, which its own click leaves as they are, else its words, which a
  // click can change: "How it works" turns into "Hide how it works")
  const key = (/** @type {HTMLElement} */ el) => el.id || Object.entries(el.dataset).filter(([, v]) => v !== "true" && v !== "false").map(([k, v]) => `${k}=${v}`).sort().join(" ");
  const same = (/** @type {HTMLElement} */ el, /** @type {Print} */ f) => el.tagName === f.tag && (f.k ? key(el) === f.k : words(el) === f.w);
  const fp = (/** @type {HTMLElement} */ el, /** @type {HTMLElement[]} */ all) => { const f = /** @type {Print} */ ({ tag: el.tagName, w: words(el), k: key(el) }); f.n = all.filter((x) => same(x, f)).indexOf(el); return f; };
  const togglers = () => [...document.querySelectorAll("[aria-expanded], details > summary")].filter(shown);
  const typing = () => [...document.querySelectorAll("input, textarea")].filter((el) => shown(el) && !el.disabled && !el.readOnly
    && (el.tagName === "TEXTAREA" || ["", "text", "search", "email", "url", "tel", "number"].includes((el.getAttribute("type") || "").toLowerCase())));
  const isSearch = (/** @type {Field} */ el) => el.type === "search" || el.getAttribute("role") === "searchbox" || /search|find|filter/i.test((el.placeholder || "") + " " + (el.getAttribute("aria-label") || ""));
  window.__cb = {
    shown, words, key, togglers, typing, isSearch, over,
    // (the pages the menu reaches: each link in a <nav>, as the browser resolves it)
    menu: () => [...document.querySelectorAll("nav a[href], [role=navigation] a[href]")].filter((a) => !over(a)).map((a) => a.href),
    list: (/** @type {string} */ what) => { const all = what === "toggle" ? togglers() : typing(); return all.map((el) => fp(el, all)); },
    find: (/** @type {string} */ what, /** @type {Print} */ f) => { const all = what === "toggle" ? togglers() : typing(); return all.filter((el) => same(el, f))[f.n || 0] || null; },
    // a bubble or menu that opens for a moment (an info button's, a picker's list): what a reload brings back is what's
    // shown open on the page itself (a section, a "How it works"), not one of these
    passing: (/** @type {Element} */ el) => { if (el.hasAttribute("aria-haspopup") || el.hasAttribute("popovertarget")) return true; const c = el.getAttribute("aria-controls"); const t = c && document.getElementById(c); return !!t && (t.getAttribute("role") === "tooltip" || t.hasAttribute("popover")); },
    open: (/** @type {Element} */ el) => el.tagName === "SUMMARY" ? el.parentElement instanceof HTMLDetailsElement && el.parentElement.open : el.getAttribute("aria-expanded") === "true",
  };
}

// A server's data as it stands: each file under its folders, {path: "size:when it was last written"} (the guard's own
// file aside). Not what's in a file: a file written again with the same words was still written.
/** @param {string[]} dirs @returns {Snapshot} */
function snapshot(dirs) {
  /** @type {Snapshot} */
  const out = new Map();
  /** @param {string} dir @param {number} depth */
  const walk = (dir, depth) => {
    /** @type {import("fs").Dirent[]} */
    let names = [];
    try { names = fs.readdirSync(dir, { withFileTypes: true }); } catch { return; }
    for (const d of names) {
      if (out.size >= 20000) return;
      const full = path.join(dir, d.name);
      if (d.isDirectory()) { out.set(full + path.sep, "folder"); if (depth < 12) walk(full, depth + 1); continue; }
      try { const st = fs.lstatSync(full, { bigint: true }); out.set(full, `${st.size}:${st.mtimeNs}`); } catch { /* gone as it was looked at */ }
    }
  };
  for (const dir of dirs) walk(dir, 0);
  return out;
}
// What changed between two of them: [[path, "added" | "changed" | "removed"]]
/** @param {Snapshot} before @param {Snapshot} after */
function changed(before, after) {
  /** @type {Array<[string, string]>} */
  const out = [];
  for (const [file, was] of before) if (!after.has(file)) out.push([file, "removed"]); else if (after.get(file) !== was) out.push([file, "changed"]);
  for (const file of after.keys()) if (!before.has(file)) out.push([file, "added"]);
  return out.sort();
}
// What safewrites kept of a server's reads (its SAFEWRITES_LOG, a line of JSON each), from a line on: [{method, path,
// write, detail} a write a read made, or {allowed, why, path} one it was let make]
/** @param {{ kept: string }} server @param {number} [from] @returns {Record<string, any>[]} */
function keptBy(server, from = 0) {
  let text = "";
  try { text = fs.readFileSync(server.kept, "utf8"); } catch { return []; }
  return text.split("\n").slice(from).filter(Boolean).map((line) => { try { return JSON.parse(line); } catch { return null; } }).filter((e) => e && typeof e === "object");
}
// What a server's door said of what it was asked (its ROUTES_LOG, a line of JSON each), from a line on: [{method, path,
// status, why, refused}] each request its table doesn't allow
/** @param {Server} server @param {number} [from] */
function saidBy(server, from = 0) { return keptBy({ kept: server.door }, from); }
// A server's table of routes (the plan's "table": the file its door is held to, MyStandards' routes), read: [{key,
// method, path, under: it ends in /*, query: [{name, needed, kind}], body: the same, "any" or null, max: bytes}]; null
// where the plan names none
/** @param {Spec} spec @param {string} root @param {string} name @returns {Route[] | null} */
function tableOf(spec, root, name) {
  if (!spec.table) return null;
  let data;
  try { data = JSON.parse(fs.readFileSync(path.resolve(root, String(spec.table)), "utf8")); } catch (e) { throw new Error(`the ${name} server's table of routes (${spec.table}) can't be read: ${e instanceof Error ? e.message : e}`); }
  const said = data && data.routes && typeof data.routes === "object" ? data.routes : data;
  const fields = (/** @type {unknown} */ f) => Object.entries(f && typeof f === "object" ? f : {}).map(([n, k]) => ({ name: n.replace(/!$/, ""), needed: n.endsWith("!"), kind: String(k) }));
  return Object.entries(said && typeof said === "object" ? said : {}).map(([key, /** @type {any} */ e]) => {
    const [method = "", at] = key.split(" ");
    return { key, method, path: at || "", under: (at || "").endsWith("/*"), query: fields(e.query), body: e.body === "any" ? "any" : e.body === undefined || e.body === null ? null : fields(e.body), max: Number(e.max) || 1048576 };
  });
}
// A value of a kind, as the table says kinds (routes): one that fits it, and one past its limit (null: it has none)
/** @param {string} kind @returns {unknown} */
function fitting(kind) {
  let m;
  if ((m = /^(?:int|number) (-?\d+)\.\./.exec(kind))) return Number(m[1]);
  if ((m = /^one of (.+)$/.exec(kind))) return (String(m[1]).split("|")[0] || "").trim();
  if ((m = /^list of (.+)$/.exec(kind))) return [fitting(String(m[1]))];
  return kind === "bool" ? true : kind === "url" ? "http://127.0.0.1/" : kind === "object" ? {} : kind === "json" ? null : "a";
}
/** @param {string} kind @returns {unknown} */
function past(kind) {
  let m;
  if ((m = /^text (\d+)$/.exec(kind))) return Number(m[1]) < 200000 ? "a".repeat(Number(m[1]) + 1) : null;
  if ((m = /^(?:int|number) -?\d+\.\.(-?\d+)$/.exec(kind))) return Number(m[1]) + 1;
  if ((m = /^list of (.+)$/.exec(kind))) { const one = past(String(m[1])); return one === null ? null : [one]; }
  return /^one of /.test(kind) ? "cb-not-one-of-them" : kind === "id" ? "a".repeat(129) : kind === "bool" ? "cb-not-a-bool" : kind === "url" ? "cb-not-an-address" : kind === "path" ? "../cb" : null;
}
// A route's address with its query: the fields it needs, each with a value that fits, and ``more`` ({field: value})
/** @param {Route} route @param {Record<string, unknown>} [more] */
function asking(route, more = {}) {
  const q = new URLSearchParams();
  const put = (/** @type {string} */ n, /** @type {unknown} */ v) => { for (const one of Array.isArray(v) ? v : [v]) q.append(n, String(one)); };
  for (const f of route.query) if (f.needed && !(f.name in more)) put(f.name, fitting(f.kind));
  for (const [n, v] of Object.entries(more)) put(n, v);
  const text = q.toString();
  return route.path + (text ? "?" + text : "");
}
// A path as a finding says it: under the server's temp folder as {tmp}, a folder made there with a name of chance
// (mkdtemp) without it, under the project's folder from there — the same words on every page and every run
/** @param {string} file @param {{ tmp?: string }} server @param {string} root */
function tidy(file, server, root) {
  let said = String(file);
  if (server.tmp && said.startsWith(server.tmp)) {
    const rest = said.slice(server.tmp.length).replace(/^[\\/]+/, "").split(/[\\/]/);
    rest[0] = (rest[0] || "").replace(/([-._])(?:[A-Za-z0-9_]{8}|\d{6,12})$/, "$1…");
    said = ["{tmp}", ...rest].join("/");
  } else if (said.startsWith(root + path.sep)) said = said.slice(root.length + 1);
  return said;
}
// The addresses a server's own code names (the plan's "routes_from": its files, as globs from the project's folder;
// each quoted "/path" in them) and the ones the plan names itself ("routes"): every GET it could answer, to ask
/** @param {Spec} spec @param {string} root */
function routesOf(spec, root) {
  const out = new Set((Array.isArray(spec.routes) ? spec.routes : []).map(String).filter((/** @type {string} */ r) => r.startsWith("/")));
  for (const pattern of Array.isArray(spec.routes_from) ? spec.routes_from : []) {
    /** @type {string[]} */
    let files = [];
    try { files = fs.globSync ? fs.globSync(String(pattern), { cwd: root }) : [String(pattern)]; } catch { files = [String(pattern)]; }
    for (const file of files) {
      let text = "";
      try { text = fs.readFileSync(path.resolve(root, file), "utf8"); } catch { continue; }
      for (const [, at = ""] of text.matchAll(/["'`](\/[A-Za-z0-9_\-./]{0,80})["'`]/g)) if (!at.includes("//") && !at.includes("..")) out.add(at);
    }
  }
  for (const route of tableOf(spec, root, "") || []) if (!route.under) out.add(route.path);   // (and each route of its table)
  const not = new Set(Object.keys(spec.routes_skip && typeof spec.routes_skip === "object" ? spec.routes_skip : {}));
  return [...out].filter((r) => !not.has(r)).sort().slice(0, 400);
}
const SAFE = ["GET", "HEAD", "OPTIONS", "TRACE"];   // (HTTP's own word: the methods that only read)

/**
 * @param {Record<string, any>} plan
 * @param {Record<string, any>} [opts]
 */
async function run(plan, opts = {}) {
  const skip = new Set([...(opts.skip || []), ...(plan.skip || [])]);
  const want = new Set((opts.probes || plan.probes || Object.keys(PROBE_SAYS)).filter((/** @type {string} */ name) => !skip.has(name)));
  const live = Number(plan.live_wait) || 4000;
  const navWait = Number(plan.nav_wait) || NAV_MOST;
  // (each page's own requests in flight, and when one last started or ended: settled() waits for none for QUIET_FOR, at
  // most navWait — a page that keeps a request open for good is looked at then, as it was before)
  /** @type {WeakMap<Pw, { n: number, at: number }>} */
  const flight = new WeakMap();
  const track = (/** @type {Pw} */ p) => {
    if (flight.has(p)) return;
    const f = { n: 0, at: Date.now() };
    flight.set(p, f);
    const end = (/** @type {Pw} */ r) => { if (STREAMS.has(r.resourceType())) return; f.n = Math.max(0, f.n - 1); f.at = Date.now(); };
    p.on("request", (/** @type {Pw} */ r) => { if (STREAMS.has(r.resourceType())) return; f.n++; f.at = Date.now(); });
    p.on("requestfinished", end);
    p.on("requestfailed", end);
  };
  const settled = async (/** @type {Pw} */ p, most = navWait) => {
    const f = flight.get(p);
    if (!f) return;
    const until = Date.now() + most;
    while (Date.now() < until && (f.n > 0 || Date.now() - f.at < QUIET_FOR)) await p.waitForTimeout(100);
  };
  const root = opts.root || process.cwd();
  if (!(plan.pages || []).length) return { pages: 0, findings: [] };   // (no page named: nothing to draw, no browser started)
  const { chromium } = opts.playwright || require("playwright");
  let browser;
  try {
    // (a server drawn over HTTPS has the tests' own certificate: the browser's own sending, the Reporting API's, takes it
    // too, and sends what it has at once rather than in a minute's batch — reports_arrive waits for it)
    const sealed = Object.values(plan.servers || {}).some((s) => s && s.https === true);
    browser = await chromium.launch({ ...(opts.chromium ? { executablePath: opts.chromium } : {}), ...(sealed ? { args: ["--ignore-certificate-errors", "--short-reporting-delay"] } : {}) });
  } catch (e) {
    return { error: `Chromium won't start for Playwright (npx playwright install chromium): ${String(e instanceof Error ? e.message : e).split("\n")[0]}` };
  }
  const named = new Map();   // a running server's origin -> its name in the plan
  // (the pages are checked side by side, so each finding is kept with the page it came from, and they're put together at
  // the end in the order one page after another would have found them: the same findings, said the same way, however
  // they ran)
  const task = new (require("async_hooks").AsyncLocalStorage)();
  /** @type {Array<[number, number, number, string, string, string]>} */
  const heard = [];
  const say = (/** @type {string} */ probe, /** @type {string} */ what, /** @type {string} */ page) => { const [n, k] = task.getStore() || [0, 0]; heard.push([n, k, heard.length, probe, what, page]); };
  const injected = new Map();   // (text_stays_text: the fields the marker was typed in, by page)
  let pages = 0;
  // What the page's server sends and what its policy blocks, heard on every copy of a page the checks draw: kept by
  // page (its job), said once the page's checks are done. Only the page's own server's responses: the origin the page
  // is drawn at (a server of the tests' own that only sends the browser on to it isn't the app's).
  const declared = opts.declared ? declaredAllow(opts.declared) : null;   // (none: a project that declares nothing, and the two checks of it aren't run)
  if (!declared) for (const k of DECLARED_CHECKS) want.delete(k);
  const asks = REQUEST_CHECKS.some((k) => want.has(k)), told = DECLARED_CHECKS.some((k) => want.has(k));
  const reads = READ_CHECKS.some((k) => want.has(k)), signs = [...SIGNIN_CHECKS, "cookies_httponly", "cookies_samesite", "cookies_secure"].some((k) => want.has(k)),   // (a sign-in's cookies are held too)
     quiets = QUIET_CHECKS.some((k) => want.has(k)), doors = DOOR_CHECKS.some((k) => want.has(k)) || want.has("text_stays_text");   // (text_stays_text: a table's routes are sent the marker too)
  const doorOf = new Map();   // (what was tried at the door of the page's server, by page: how many asks, how many refused)
  const sent = SENT_CHECKS.some((k) => want.has(k)) || asks || told, blocked = want.has("nothing_blocked"), dated = want.has("deprecated_unused");
  const usedByAny = new Set(), security = /** @type {Record<string, any>} */ ({});   // (what any page used, for nothing_spare; and what was heard of each page, by its label)
  /** @type {Map<Job, Ear>} */
  const heardOf = new Map();   // job -> what was heard of the page: its responses, what its policy blocked, what it used, what it asked
  const ears = (/** @type {Job} */ job) => { let ear = heardOf.get(job); if (!ear) { ear = { responses: [], origins: new Set(), blocked: new Map(), asked: new Set(), used: new Set(), loose: new Set(), changes: new Map(), foreign: new Map(), neighbour: new Map(), wrong_host: new Map(), cors: new Map(), path: "", scans: [], deprecated: new Map() }; heardOf.set(job, ear); } return ear; };
  const short = (/** @type {string} */ url) => { try { const u = new URL(url); return u.pathname.split("/").pop() || u.pathname; } catch { return String(url); } };
  const fresh = async (/** @type {Job} */ job, /** @type {Record<string, Server>} */ servers) => {
    const ctx = await browser.newContext({ colorScheme: job.scheme === "dark" ? "dark" : "light", viewport: { width: 1280, height: 900 },
      ignoreHTTPSErrors: Object.values(servers || {}).some((s) => /^https:/.test(s.url)) });   // (the tests' own certificate: tls_modern looks at it)
    if (job.storage) await ctx.addInitScript((/** @type {Record<string, string>} */ o) => { try { for (const [k, v] of Object.entries(o)) localStorage.setItem(k, v); } catch { /* none */ } }, job.storage);
    await ctx.addInitScript(inPage, opts.leave || []);
    const ear = ears(job);
    if (blocked) {
      await ctx.exposeBinding("__cbBlocked", (/** @type {unknown} */ _, /** @type {{ directive: string, blocked: string, sample: string, file: string, line: number }} */ v) => {
        if (String(v.blocked).includes(REPORT_MARK)) return;   // (reports_arrive's own: a rule broken on purpose)
        const what = `${v.directive}: ${v.blocked}${v.sample ? ` "${v.sample}"` : ""}${v.file ? ` (${short(v.file)}${v.line ? ":" + v.line : ""})` : ""}`;
        ear.blocked.set(what, true);
      });
      await ctx.addInitScript(() => {
        document.addEventListener("securitypolicyviolation", (e) => {
          try { window.__cbBlocked({ directive: e.effectiveDirective, blocked: e.blockedURI, sample: (e.sample || "").slice(0, 60), file: e.sourceFile || "", line: e.lineNumber || 0 }); } catch { /* the page is going */ }
        });
      });
    }
    if (told || want.has("policies_refuse")) {   // (a Trusted Types policy made by a script of the page's: used, by its name — and, as it's made, handed what it must refuse (policies_refuse): what it hands back is never put in the page)
      await ctx.exposeBinding("__cbUsed", (/** @type {unknown} */ _, /** @type {unknown} */ what) => { ear.used.add(String(what)); });
      await ctx.exposeBinding("__cbLoose", (/** @type {unknown} */ _, /** @type {unknown} */ what) => { ear.loose.add(String(what)); });
      await ctx.addInitScript((/** @type {Array<[string, string]>} */ bad) => {
        const tt = window.trustedTypes;
        if (!tt || !tt.createPolicy) return;
        const make = tt.createPolicy.bind(tt);
        tt.createPolicy = function (name, rules) {
          try { window.__cbUsed("policies " + name); } catch { /* the page is going */ }
          const made = make(name, rules);
          if (rules && typeof rules.createHTML === "function") for (const [what, html] of bad) {
            let through = true;
            try { made.createHTML(html); } catch { through = false; }
            if (through) try { window.__cbLoose(`the Trusted Types policy "${name}" handed back HTML with ${what} in it`); } catch { /* the page is going */ }
          }
          return made;
        };
      }, REFUSED_HTML);
    }
    if (dated) {   // (deprecated_unused: what the browser says the page used that it calls deprecated, or stepped in to stop:
      // kept in the page and read as the copy's looked over (scan), never handed out as it comes — a binding called from
      // the observer's callback can land while another check's script is running in the page, and break it)
      await ctx.addInitScript(() => {
        window.__cbDated = [];
        if (typeof ReportingObserver !== "function") return;
        try {
          const o = new ReportingObserver((reports) => { for (const r of reports) window.__cbDated.push({ type: r.type, id: r.body && /** @type {any} */ (r.body).id, message: r.body && /** @type {any} */ (r.body).message }); },
            { types: ["deprecation", "intervention"], buffered: true });
          o.observe();
          window.__cbDatedObserver = o;
        } catch { /* none */ }
      });
    }
    ctx.setDefaultNavigationTimeout(navWait);   // (every load and reload of the page: a busy computer's, waited for)
    ctx.on("page", track);
    const p = await ctx.newPage();
    track(p);
    p.on("dialog", (/** @type {Pw} */ d) => d.dismiss().catch(() => {}));
    if (dated) p.on("console", (/** @type {Pw} */ m) => { const t = m.text(); if (/^\[Deprecation\]/.test(t)) ear.deprecated.set(`deprecation: ${t.replace(/^\[Deprecation\]\s*/, "").slice(0, 200)}`, true); });
    // (a script refused by the page's Integrity-Policy, or one whose integrity hash isn't its file's: the browser fails the request)
    if (blocked) p.on("requestfailed", (/** @type {Pw} */ req) => { if (/integrity/i.test((req.failure() || {}).errorText || "")) ear.blocked.set(`integrity: ${short(req.url())} (a script loaded without its integrity hash and crossorigin, or with a hash that isn't the file's)`, true); });
    if (sent) {
      p.on("response", (/** @type {Pw} */ res) => {
        const req = res.request(), type = req.resourceType();
        // (a script's or a page's own text, kept where a feature's use is looked for in it; JSON sent as a page, by its text)
        const body = (told && (type === "script" || type === "document")) || (want.has("json_not_page") && (type === "fetch" || type === "xhr") && /text\/html/i.test(res.headers()["content-type"] || ""))
          ? res.text().catch(() => "") : Promise.resolve("");
        ear.responses.push(Promise.all([res.headersArray(), body]).then(([h, text]) => [res.url(), req.method(), h, type, res.status(), text], () => null));
      });
      p.on("request", (/** @type {Pw} */ req) => {
        const type = req.resourceType(), url = req.url();
        if (url.startsWith("data:")) { if (SOURCE_KIND[type]) ear.used.add(`${SOURCE_KIND[type]} data:`); return; }
        if (!WAYS.length || ["GET", "HEAD", "OPTIONS"].includes(req.method())) return;
        try { const u = new URL(url); if (!ear.changes.has(`${req.method()} ${u.pathname}`)) ear.changes.set(`${req.method()} ${u.pathname}`, { method: req.method(), url, data: req.postDataBuffer() }); } catch { /* not an address */ }
      });
    }
    await p.goto(job.url || `${(servers[job.server] || { url: "" }).url}${job.path}`, SHOWN);
    if (sent && /^https?:$/.test(new URL(p.url()).protocol)) {   // (a page that's a file has no server to send anything)
      const origin = new URL(p.url()).origin;
      ear.origins.add(origin);
      ear.path = new URL(p.url()).pathname;
      // (the features this browser knows, by its own word: a page's Permissions-Policy is held to them as well)
      if (want.has("permissions_policy") && !ear.known) ear.known = await p.evaluate(() => (document.featurePolicy ? document.featurePolicy.features() : null)).catch(() => null);
      if (!ear.asked.has(origin)) {   // (and an address that isn't there, once: what's refused or not found sends them too)
        ear.asked.add(origin);
        ear.responses.push(await ctx.request.get(origin + "/pagechecks-nothing-here", { maxRedirects: 0, failOnStatusCode: false }).then((/** @type {Pw} */ res) => [res.url(), "GET", res.headersArray()], () => null));
      }
    }
    await drawn(p);
    ear.scans.push(p);
    return { ctx, p };
  };
  // What a copy of the page shows of what it uses, looked for before it's shut: a picture or a font given as data:, a
  // form sent to the page's own server, a manifest of its own, a <style> by its hash
  const scan = async (/** @type {Pw} */ p, /** @type {Ear} */ ear) => {
    if (dated && !p.isClosed()) {   // (deprecated_unused: what the page's ReportingObserver heard, those not yet handed to it too)
      const reports = await p.evaluate(() => {
        const o = window.__cbDatedObserver;
        const late = o ? o.takeRecords().map((/** @type {Report} */ r) => ({ type: r.type, id: r.body && /** @type {any} */ (r.body).id, message: r.body && /** @type {any} */ (r.body).message })) : [];
        return [...(window.__cbDated || []), ...late];
      }).catch(() => []);
      for (const v of reports) ear.deprecated.set(`${v.type}: ${String(v.id || "").slice(0, 60)}${v.message ? ` (${String(v.message).slice(0, 160)})` : ""}`, true);
    }
    if (!told || p.isClosed()) return;
    const got = await p.evaluate(() => {
      const used = [], styles = [], own = location.origin;
      const data = (/** @type {string} */ v) => /url\(\s*["']?data:/i.test(v || "");
      if (document.querySelector("img[src^='data:'], link[rel~='icon'][href^='data:'], image[href^='data:'], input[type=image][src^='data:']")) used.push("img data:");
      for (const el of document.querySelectorAll("*")) {
        const cs = getComputedStyle(el);
        if (data(cs.backgroundImage) || data(cs.maskImage) || data(cs.webkitMaskImage) || data(cs.listStyleImage) || data(cs.content) || data(cs.borderImageSource)) { used.push("img data:"); break; }
      }
      for (const sheet of document.styleSheets) {
        /** @type {CSSRule[]} */
        let rules = [];
        try { rules = [...sheet.cssRules]; } catch { /* another origin's */ }
        for (const r of rules) if (r.type === 5 && data(r.cssText)) used.push("font data:");
      }
      for (const f of document.forms) { try { if (new URL(f.action || location.href, location.href).origin === own) used.push("form 'self'"); } catch { /* no address */ } }
      const m = document.querySelector("link[rel~='manifest'][href]");
      if (m) { try { if (new URL(m.href, location.href).origin === own) used.push("manifest 'self'"); } catch { /* no address */ } }
      for (const st of document.querySelectorAll("style")) styles.push(st.textContent || "");
      return { used, styles };
    }).catch(() => null);
    if (!got) return;
    for (const what of got.used) ear.used.add(what);
    const crypto = require("crypto");
    for (const text of got.styles) for (const how of ["sha256", "sha384", "sha512"]) ear.used.add(`style '${how}-${crypto.createHash(how).update(text, "utf8").digest("base64")}'`);
  };
  // Each request of the page's that changes something, sent again as another site's page would send it: with the
  // browser's cookies for the server, that site's Origin, and nothing only a page of the server's own could add (its
  // own headers; a content type a form can't send). Answered (2xx, 3xx), it's one another site could make for the person
  // And two more ways it could come that aren't another site's: from a neighbour — another program's page on the same
  // computer, at a port of its own, which a browser calls the same site (so SameSite cookies go with it): its Origin,
  // Sec-Fetch-Site: same-site; and by a name that isn't the server's — a site that points its own name at this
  // computer's address (DNS rebinding), so the browser takes its page for the server's own: that name as the Host and
  // the Origin, which only the server knowing its own names refuses (the page itself asked that way too: reading it)
  const REBOUND = "rebound.another-site.example";
  /** @type {Record<string, (u: URL) => Record<string, string>>} */
  const AS = {
    foreign: () => ({ Origin: "https://another-site.example", Referer: "https://another-site.example/", "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "empty", "Content-Type": "text/plain;charset=UTF-8" }),
    neighbour: (u) => { const o = `${u.protocol}//${u.hostname}:${Number(u.port || 80) === 65535 ? 65534 : Number(u.port || 80) + 1}`; return { Origin: o, Referer: o + "/", "Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "empty", "Content-Type": "text/plain;charset=UTF-8" }; },
    wrong_host: (u) => { const h = REBOUND + (u.port ? ":" + u.port : ""); return { Host: h, Origin: `${u.protocol}//${h}`, Referer: `${u.protocol}//${h}/`, "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty", "Content-Type": "application/json" }; },
  };
  const WAYS = /** @type {Array<["foreign" | "neighbour" | "wrong_host", string]>} */ ([["foreign", "foreign_refused"], ["neighbour", "neighbour_refused"], ["wrong_host", "wrong_host_refused"]]).filter(([, check]) => want.has(check));
  const resent = new Set();   // (each request sent again as another would send it: "METHOD /path")
  /** @param {Pw} ctx @param {string} way @param {string} method @param {string} url @param {Buffer | string | null} [data] @returns {Promise<number | null>} */
  const sendAs = (ctx, way, method, url, data) => resent.add(`${method} ${new URL(url).pathname}`) && ctx.request.fetch(url, { method, data: data || undefined, maxRedirects: 0, failOnStatusCode: false, timeout: 15000, headers: (AS[way] || AS.foreign || (() => ({})))(new URL(url)) }).then((/** @type {Pw} */ res) => res.status(), () => null);
  // (cors_closed: what another site's page may read of an answer — the Access-Control-Allow-Origin it's given, asked
  // with that site's Origin: the site's own address, * or null each let it read; the server's own address doesn't)
  const ELSEWHERE = "https://another-site.example";
  /** @param {Pw} ctx @param {string} method @param {string} url @param {Record<string, string>} extra @returns {Promise<string>} */
  const corsAsk = (ctx, method, url, extra) => ctx.request.fetch(url, { method, maxRedirects: 0, failOnStatusCode: false, timeout: 15000, headers: { Origin: ELSEWHERE, "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors", ...extra } })
    .then((/** @type {Pw} */ res) => { const v = String(res.headers()["access-control-allow-origin"] || "").trim(); return [ELSEWHERE, "*", "null"].includes(v) ? v : ""; }, () => "");
  const corsCheck = async (/** @type {Pw} */ ctx, /** @type {Ear} */ ear) => {
    const gets = new Set(ear.origins.size ? [...ear.origins].map((o) => o + (ear.path || "/")) : []);
    for (const got of await Promise.all(ear.responses)) if (got && got[1] === "GET" && ear.origins.has(new URL(got[0]).origin) && gets.size < 60) gets.add(got[0]);
    for (const url of gets) {
      const key = `GET ${new URL(url).pathname}`;
      if (ear.cors.has(key)) continue;
      ear.cors.set(key, await corsAsk(ctx, "GET", url, {}));
    }
    for (const [, ask] of ear.changes) {
      if (!ear.origins.has(new URL(ask.url).origin)) continue;
      const key = `OPTIONS ${new URL(ask.url).pathname} (a preflight for ${ask.method})`;
      if (ear.cors.has(key)) continue;
      ear.cors.set(key, await corsAsk(ctx, "OPTIONS", ask.url, { "Access-Control-Request-Method": ask.method, "Access-Control-Request-Headers": "content-type" }));
    }
  };
  const foreign = async (/** @type {Pw} */ ctx, /** @type {Ear} */ ear) => {
    if (want.has("cors_closed")) await corsCheck(ctx, ear);
    for (const [key, ask] of ear.changes) {
      if (!ear.origins.has(new URL(ask.url).origin)) continue;
      for (const [way] of WAYS) {
        if (ear[way].has(key)) continue;
        ear[way].set(key, null);
        const status = await sendAs(ctx, way, ask.method, ask.url, ask.data);
        if (status !== null) ear[way].set(key, status);
      }
    }
    if (want.has("wrong_host_refused")) for (const origin of ear.origins) {   // (the page itself, read by that name)
      const key = `GET ${ear.path || "/"}`;
      if (ear.wrong_host.has(key)) continue;
      ear.wrong_host.set(key, null);
      const status = await sendAs(ctx, "wrong_host", "GET", origin + (ear.path || "/"));
      if (status !== null) ear.wrong_host.set(key, status);
    }
  };
  // What was heard of a page, said: each response of its own server's held to the standard, and what its policy blocked
  const sayHeard = async (/** @type {Job} */ job, /** @type {string} */ label) => {
    const ear = heardOf.get(job);
    if (!ear) return;
    // (each thing wrong said once, with the responses that sent it: "every response", where every one did)
    const found = new Map(), wrong = new Map(), all = new Set();
    const note = (/** @type {string} */ check, /** @type {string} */ what, /** @type {string} */ who) => {
      if (!want.has(check)) return;
      if (!wrong.has(`${check}\t${what}`)) wrong.set(`${check}\t${what}`, new Set());
      wrong.get(`${check}\t${what}`).add(who);
    };
    const let_in = new Set(), cookies = new Map(), policies = new Set();
    let texts = "";
    for (const got of await Promise.all(ear.responses)) {
      if (!got) continue;   // (a response of a page already shut)
      const [url, method, headers, type, status = 0, text = ""] = /** @type {[string, string, Header[], string?, number?, string?]} */ (got);   // (the address that isn't there: no type, status or text kept)
      const u = new URL(url), who = `${method} ${u.pathname}`;
      if (!ear.origins.has(u.origin)) continue;
      all.add(who);
      for (const [check, what] of headerProblems(headers, u.protocol === "https:")) note(check, what, who);
      if (type === "document" && ear.known) {   // (a feature the browser knows that the page's own header doesn't say: one added since)
        const policy = headers.filter((h) => h.name.toLowerCase() === "permissions-policy").map((h) => h.value).join(",");
        const unsaid = featuresUnsaid(policy, ear.known);
        if (policy && unsaid.length) note("permissions_policy", `a Permissions-Policy that doesn't say ${unsaid.map((n) => n + "=()").join(", ")}: ${unsaid.length === 1 ? "a feature" : "features"} this browser knows (add ${unsaid.length === 1 ? "it" : "them"} to secureheaders' FEATURES, or say why ${unsaid.length === 1 ? "it" : "they"} can't be)`, who);
      }
      for (const what of allowances(headers)) {
        let_in.add(what);
        if (declared && !declared.has(what)) note(what.startsWith("policies ") ? "policies_declared" : what.startsWith("features ") ? "features_declared" : "sources_declared", what, who);
      }
      for (const h of headers) {
        const name = h.name.toLowerCase();
        if (name === "content-security-policy") policies.add(String(h.value).replace(/'nonce-[^']+'/g, "'nonce-…'"));
        if (name !== "set-cookie") continue;
        const parts = String(h.value).split(";").map((x) => x.trim()), cookie = (parts[0] || "").split("=")[0] || "";
        const http = parts.slice(1).some((x) => /^httponly$/i.test(x)), same = (parts.slice(1).find((x) => /^samesite=/i.test(x)) || "").split("=")[1] || "";
        // (and which requests set it: one set by a request that only reads is a change a read made in the browser — a
        // sign-in by a link is one — shown, never found against)
        const had = cookies.get(cookie) || { set_by: [] };
        cookies.set(cookie, { name: cookie, http_only: http, same_site: same, set_by: [...new Set([...had.set_by, who])].sort() });
        if (!http) note("cookies_httponly", `"${cookie}"`, who);
        if (!/^(strict|lax)$/i.test(same)) note("cookies_samesite", `"${cookie}" (${same ? `it says SameSite=${same}` : "no SameSite"})`, who);
        if (u.protocol === "https:" && !(parts.slice(1).some((x) => /^secure$/i.test(x)) && cookie.startsWith("__Host-"))) note("cookies_secure", `"${cookie}"`, who);
      }
      const acao = String((headers.find((h) => h.name.toLowerCase() === "access-control-allow-origin") || {}).value || "").trim();
      if (acao && acao !== u.origin) note("cors_closed", `Access-Control-Allow-Origin: ${acao}`, who);
      const kind = SOURCE_KIND[type || ""];
      if (kind && status < 400) ear.used.add(`${kind} 'self'`);
      if (type !== undefined && (want.has("type_said") || want.has("json_not_page") || want.has("data_not_stored")) && ![204, 205, 304].includes(status) && !(status >= 300 && status < 400)) {
        const ctype = (headers.find((h) => h.name.toLowerCase() === "content-type") || {}).value || "";
        if (!ctype.trim()) note("type_said", "no Content-Type", who);
        const cache = (headers.find((h) => h.name.toLowerCase() === "cache-control") || {}).value || "";
        if (/(?:^|[/+])json\b/i.test(ctype) && !/\.[a-z0-9]{2,12}$/i.test(u.pathname) && !/(?:^|[,\s])no-store(?:$|[,\s])/i.test(cache)) note("data_not_stored", cache.trim() ? `Cache-Control: ${cache.trim()} on JSON` : "no Cache-Control on JSON", who);
        else if (/text\/html/i.test(ctype) && /^\s*[[{]/.test(text || "") && (() => { try { JSON.parse(text); return true; } catch { return false; } })()) note("json_not_page", "JSON as text/html", who);
      }
      if (type === "script" || type === "document") texts += "\n" + (text || "");
    }
    for (const [what] of declared || []) {   // (a feature some script of the page's calls: used)
      const m = /^features (.+)$/.exec(what), use = m ? FEATURE_USE[m[1] || ""] : undefined;
      if (m && use && use.test(texts)) ear.used.add(what);
      if (m && !use) ear.used.add(what);   // (one that can't be seen: never called spare)
    }
    for (const [way, check] of WAYS) for (const [key, status] of ear[way]) if (status !== null && status < 400) note(check, `${key} (answered ${status})`, key);
    for (const [key, v] of ear.cors) if (v) note("cors_closed", `${key}, asked as another site's page would ask, said Access-Control-Allow-Origin: ${v}`, key);
    for (const what of ear.used) usedByAny.add(what);
    security[label] = { responses: all.size, policies: [...policies].sort(), lets_in: [...let_in].sort(), used: [...ear.used].filter((x) => let_in.has(x)).sort(),
      blocked: [...ear.blocked.keys()].sort(), cookies: [...cookies.values()], foreign: [...ear.foreign].filter(([, st]) => st !== null).map(([ask, st]) => ({ ask, status: st })),
      neighbour: [...ear.neighbour].filter(([, st]) => st !== null).map(([ask, st]) => ({ ask, status: st })),
      wrong_host: [...ear.wrong_host].filter(([, st]) => st !== null).map(([ask, st]) => ({ ask, status: st })),
      ...(injected.has(label) ? { injected: injected.get(label) } : {}), ...(doorOf.has(label) ? { door: doorOf.get(label) } : {}) };
    for (const [key, by] of wrong) {
      const [check, what] = key.split("\t"), who = [...by].sort();
      const said = by.size === all.size && all.size > 1 ? "every response" : who.slice(0, 3).join(", ") + (who.length > 3 ? ` and ${who.length - 3} more` : "");
      found.set(key, [check, /_refused$/.test(check) ? what : `${what} (${said})`]);
    }
    for (const what of ear.blocked.keys()) found.set(`nothing_blocked\t${what}`, ["nothing_blocked", what]);
    if (dated) for (const what of ear.deprecated.keys()) found.set(`deprecated_unused\t${what}`, ["deprecated_unused", what]);
    if (want.has("policies_refuse")) for (const what of ear.loose) found.set(`policies_refuse\t${what}`, ["policies_refuse", what]);
    for (const key of [...found.keys()].sort()) say(found.get(key)[0], found.get(key)[1], label);
    heardOf.delete(job);
  };
  const drawn = async (/** @type {Pw} */ p) => {
    if (plan.wait_for) await p.waitForSelector(plan.wait_for, { timeout: navWait }).catch(() => {});
    await settled(p, SETTLE_MOST);
    await p.waitForTimeout(plan.settle || 300);
  };
  const top = (/** @type {Pw} */ p, /** @type {string} */ what, /** @type {Print} */ f) => p.evaluate((/** @type {[string, Print]} */ [w, x]) => { const el = window.__cb.find(w, x); return el ? el.getBoundingClientRect().top : null; }, [what, f]);
  const name = (/** @type {Print} */ f) => f.w ? `"${f.w}"` : `a ${f.tag.toLowerCase()}`;
  // (a page as the checks know it: its server's origin, its path and its #place; a ?query is the same page)
  // (a page of the plan's own servers by that server's name, as each page has servers of its own, on ports of their own)
  const where = (/** @type {string} */ url) => { const u = new URL(url); return (named.has(u.origin) ? `{${named.get(u.origin)}}` : u.origin) + u.pathname + u.hash; };
  const listed = new Set();

  // Tab pressed from the top of the page till its end, or till the focus comes round again (TAB_MOST at most): what
  // was reached, and of each control shown that can take the focus, whether it was (keyboard_reach: a radio button
  // stands for its group, as Tab reaches one of them; one a composite widget moves its focus to by arrow keys, tabindex=-1,
  // isn't one Tab reaches); and of each reached, whether it looked any different with the focus than without it
  // (focus_visible: its outline, shadow, border, background, colour or underline)
  /** @param {Pw} p @param {string} label @param {string} which */
  async function tabbed(p, label, which) {
    // (each control known by what it is, its id or data- attributes and its words, not by the element: a page that draws
    // itself anew as it updates has the same control again, as a new element)
    await p.evaluate(() => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      // (Tab goes on from where the focus was last, which a page that focuses its main part as it's drawn has put part
      // way down: started from the top, as a person opening the page with the keyboard does)
      const start = document.createElement("span");
      start.tabIndex = -1;
      start.id = "cb-tab-start";
      document.body.prepend(start);
      start.focus();
      window.__cbTabbed = new Map();
      window.__cbTabFirst = null;
      window.__cbTabId = (/** @type {HTMLElement} */ el) => `${el.tagName}|${window.__cb.key(el)}|${window.__cb.words(el)}|${el instanceof HTMLInputElement ? el.type + el.name : ""}`;
      window.__cbTabLook = (/** @type {HTMLElement} */ el) => { const c = getComputedStyle(el); return [c.outlineStyle !== "none" && parseFloat(c.outlineWidth) > 0 ? c.outlineStyle + c.outlineWidth + c.outlineColor : "", c.boxShadow, c.borderColor, c.backgroundColor, c.color, c.textDecorationLine].join("|"); };
    });
    // (where the focus is: the control's name, null where it's on no control — before the first Tab, or lost)
    const at = () => p.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body || !(el instanceof HTMLElement)) return null;
      const id = window.__cbTabId(el);
      window.__cbTabEl = el;
      if (window.__cbTabFirst === el) return "\u0000round";   // (the first control reached, reached again: gone round)
      if (!window.__cbTabFirst) window.__cbTabFirst = el;
      if (!window.__cbTabbed.has(id)) window.__cbTabbed.set(id, window.__cbTabLook(el));
      return id;
    });
    // (as many presses as there are controls that could take the focus, four times over — a page that loses the focus
    // part way is gone round again — and TAB_MOST at least; gone round once the focus is back on the first control reached,
    // that element itself: two controls alike, one in the menu and one on the page, are two)
    const lost = new Set();
    // (the controls shown that can take the focus and weren't reached yet: what another time round is for)
    const unreached = () => p.evaluate(() => {
      const C = window.__cb, seen = window.__cbTabbed;
      const all = /** @type {HTMLElement[]} */ ([...document.querySelectorAll("a[href], button, input, select, textarea, summary, [tabindex], [contenteditable=true]")]).filter((el) => C.shown(el));
      const groups = new Set(all.filter((el) => el instanceof HTMLInputElement && el.type === "radio" && seen.has(window.__cbTabId(el))).map((el) => /** @type {HTMLInputElement} */ (el).name));
      return all.filter((el) => !seen.has(window.__cbTabId(el)) && el.tabIndex >= 0 && !el.closest("[inert]") && !(/** @type {any} */ (el).disabled) &&
        !(el instanceof HTMLInputElement && el.type === "hidden") && !(el instanceof HTMLInputElement && el.type === "radio" && el.name && groups.has(el.name))).length;
    }).catch(() => 0);
    // Round the page from the top, and again while a control shown wasn't reached: a page still drawing as it's gone
    // round (its lists in late on a busy computer, or drawn anew as it updates itself) has controls Tab went past
    // before they were there. TAB_ROUNDS at most: one Tab never reaches is said all the same, every time round.
    for (let round = 0; round < TAB_ROUNDS; round++) {
      if (round) {
        await settled(p, SETTLE_MOST);
        await p.waitForTimeout(plan.settle || 300);
        await p.evaluate(() => {
          if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
          const start = document.getElementById("cb-tab-start");
          if (start) start.focus();
          window.__cbTabFirst = null;
        }).catch(() => {});
      }
      const most = Math.max(TAB_MOST, 4 * await p.evaluate(() => document.querySelectorAll("a[href], button, input, select, textarea, summary, [tabindex], [contenteditable=true]").length));
      let last = /** @type {string | null} */ (null), again = false;
      for (let i = 0; i < most; i++) {
        await p.keyboard.press("Tab");
        const id = await at().catch(() => null);
        // (past the page's last control the focus leaves the page, that control still in it: the way round, not a loss)
        if (id === null && last !== null && !(await p.evaluate(() => !!window.__cbTabEl && !window.__cbTabEl.isConnected).catch(() => false))) continue;
        if (id === null && last !== null) {
          // (the focus gone from the control it was on, with nobody touching the page but to press Tab, and the control
          // gone from the page: the page drew itself anew and dropped it, and a person using the keyboard is sent back to the start — said, and the focus
          // put back where it was to go on from there)
          let back = false;
          for (let tries = 0; tries < 3 && !back; tries++) {   // (a page part way through drawing itself has it again a moment later)
            if (tries) await p.waitForTimeout(300);
            back = await p.evaluate((/** @type {string} */ was) => {
              const el = /** @type {HTMLElement[]} */ ([...document.querySelectorAll("*")]).find((x) => window.__cbTabId(x) === was);
              if (!el) return false;
              el.focus();
              return document.activeElement === el;
            }, last).catch(() => false);
          }
          const [tag = "", , words = ""] = last.split("|");
          lost.add(words || tag.toLowerCase());
          if (!back) again = true;   // (gone for good: on from the top, past the first control again)
          continue;
        }
        if (id === "\u0000round" && again) { again = false; continue; }
        if (id === "\u0000round") break;
        if (id !== null) last = id;
      }
      if (!(await unreached())) break;
    }
    const out = await p.evaluate(() => {
      const C = window.__cb, seen = window.__cbTabbed;
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      const idOf = window.__cbTabId, look = window.__cbTabLook;
      const name = (/** @type {Element} */ el) => C.words(el) ? `"${C.words(el).slice(0, 40)}"` : `a ${el.tagName.toLowerCase()}${el.getAttribute("type") ? ` (${el.getAttribute("type")})` : ""}`;
      const all = /** @type {HTMLElement[]} */ ([...document.querySelectorAll("a[href], button, input, select, textarea, summary, [tabindex], [contenteditable=true]")]).filter((el) => C.shown(el));
      const unmarked = all.filter((el) => seen.has(idOf(el)) && seen.get(idOf(el)) === look(el)).map(name);
      const groups = new Set(all.filter((el) => el instanceof HTMLInputElement && el.type === "radio" && seen.has(idOf(el))).map((el) => /** @type {HTMLInputElement} */ (el).name));
      const missed = all.filter((el) => {
        if (seen.has(idOf(el)) || el.tabIndex < 0 || el.closest("[inert]")) return false;
        if (/** @type {any} */ (el).disabled || (el instanceof HTMLInputElement && el.type === "hidden")) return false;
        if (el instanceof HTMLInputElement && el.type === "radio" && el.name && groups.has(el.name)) return false;
        return true;
      }).map(name);
      const start = document.getElementById("cb-tab-start");
      if (start) start.remove();
      return { unmarked, missed, reached: seen.size };
    });
    // (a control reached by Tab and then lost as the page updated itself: the focus not held, said as focus_holds says it)
    if (which === "keyboard_reach" && want.has("focus_holds")) for (const what of lost) say("focus_holds", `"${what.slice(0, 40)}", reached by Tab,`, label);
    const said = which === "keyboard_reach" ? out.missed : out.unmarked;
    for (const what of [...new Set(said)].slice(0, 10)) say(which, what, label);
    if (new Set(said).size > 10) say(which, `and ${new Set(said).size - 10} more`, label);
  }

  const CHECKS = {
    async all_pages(/** @type {Pw} */ p, /** @type {string} */ label) {
      const here = new URL(p.url()).origin;
      for (const href of await p.evaluate(() => window.__cb.menu())) {
        if (!/^https?:/.test(href) || new URL(href).origin !== here || listed.has(where(href))) continue;
        const u = new URL(href);
        say("all_pages", `"${u.pathname + u.hash}"`, label);
      }
    },
    async steady_clicks(/** @type {Pw} */ p, /** @type {string} */ label) {
      for (const f of (await p.evaluate(() => window.__cb.list("toggle"))).slice(0, 10)) {
        const url = p.url();
        await p.evaluate((/** @type {[Print]} */ [x]) => { const el = window.__cb.find("toggle", x); if (el) el.scrollIntoView({ block: "center" }); }, [f]);
        const was = await top(p, "toggle", f);
        if (was === null) continue;
        const y0 = await p.evaluate(() => scrollY);
        await p.evaluate((/** @type {[Print]} */ [x]) => window.__cb.find("toggle", x).click(), [f]);
        await p.waitForTimeout(400);
        if (p.url() !== url) { await p.goBack().catch(() => {}); await drawn(p); continue; }
        const now = await top(p, "toggle", f);
        // (which it was, so the finding says where to look: the page scrolled under it, or what's above it changed height)
        const scrolled = Math.round((await p.evaluate(() => scrollY)) - y0);
        if (now !== null && Math.abs(now - was) > MOVED) say("steady_clicks", `${name(f)} (${Math.round(now - was)}px: ${scrolled ? `the page scrolled ${scrolled}px` : "what's above it changed height"})`, label);
      }
    },
    async stays_open(/** @type {Pw} */ p, /** @type {string} */ label, /** @type {Pw} */ again) {
      const isOpen = (/** @type {Print} */ f) => p.evaluate((/** @type {[Print]} */ [x]) => { const el = window.__cb.find("toggle", x); return !!el && window.__cb.open(el); }, [f]);
      // (opened by the click: open as soon as it's clicked, or a moment after where the page opens it itself; one the page
      // shuts again before that moment is opened all the same, and is what this check is for)
      const open = (/** @type {Print} */ f) => p.evaluate((/** @type {[Print]} */ [x]) => { const el = window.__cb.find("toggle", x); if (!el) return false; if (!window.__cb.open(el)) el.click(); return window.__cb.open(el); }, [f]);
      const opened = [];
      for (const f of (await p.evaluate(() => window.__cb.list("toggle"))).slice(0, 5)) {
        if (await open(f)) opened.push(f);
        else { await p.waitForTimeout(200); if (await isOpen(f)) opened.push(f); }
      }
      await p.waitForTimeout(live);
      // (one a later one shut, as boxes that open one at a time, is no fault: each one found shut is opened again on its
      // own and watched while the page updates, nothing else clicked)
      // (each on a copy of the page of its own, side by side: the same as one after another, in a quarter of the time)
      const shut = [];
      for (const f of opened) if (!(await isOpen(f))) shut.push(f);
      const lost = await Promise.all(shut.map(async (f) => {
        const { ctx, p: q } = await again();
        try {
          const isOpen = (/** @type {Print} */ f) => q.evaluate((/** @type {[Print]} */ [x]) => { const el = window.__cb.find("toggle", x); return !!el && window.__cb.open(el); }, [f]);
          const opened = await q.evaluate((/** @type {[Print]} */ [x]) => { const el = window.__cb.find("toggle", x); if (!el) return false; if (!window.__cb.open(el)) el.click(); return window.__cb.open(el); }, [f]);
          if (!opened) { await q.waitForTimeout(200); if (!(await isOpen(f))) return false; }
          await q.waitForTimeout(live);
          return !(await isOpen(f));
        } finally { await ctx.close(); }
      }));
      shut.forEach((f, k) => { if (lost[k]) say("stays_open", name(f), label); });
    },
    async survives_reload(/** @type {Pw} */ p, /** @type {string} */ label) {
      // a tab first, then something opened on what it shows (opened first, a tab could hide it); a tab that's a link to
      // another page isn't one to pick here
      const url = p.url();
      let tab = await p.evaluate(() => { const tabs = [...document.querySelectorAll('[role="tab"]')].filter(window.__cb.shown); const t = tabs.find((x) => x.getAttribute("aria-selected") !== "true" && !x.hasAttribute("href")); if (!t) return null; t.click(); return { w: window.__cb.words(t), k: window.__cb.key(t) }; });
      await p.waitForTimeout(300);
      if (p.url() !== url) { await p.goto(url, SHOWN); await drawn(p); tab = null; }
      const f = (await p.evaluate(() => window.__cb.list("toggle").filter((/** @type {Print} */ x) => { const el = window.__cb.find("toggle", x); return !window.__cb.open(el) && !window.__cb.passing(el); })))[0];
      if (f) await p.evaluate((/** @type {[Print]} */ [x]) => window.__cb.find("toggle", x).click(), [f]);
      await p.waitForTimeout(300);
      const y = await p.evaluate(() => { const y = Math.floor(((document.scrollingElement || document.documentElement).scrollHeight - innerHeight) / 2); scrollTo(0, y); return scrollY; });
      await p.waitForTimeout(300);
      await settled(p);   // (a tab picked that the server keeps: kept before the reload asks for the page again)
      await p.reload(SHOWN);
      await drawn(p);
      if (f && !(await p.evaluate((/** @type {[Print]} */ [x]) => { const el = window.__cb.find("toggle", x); return !!el && window.__cb.open(el); }, [f]))) say("survives_reload", `${name(f)}, opened`, label);
      // (found again by its data- attributes, else its words: a count beside its name can change meanwhile)
      if (tab && !(await p.evaluate((/** @type {[Print]} */ [x]) => [...document.querySelectorAll('[role="tab"]')].some((t) => (x.k ? window.__cb.key(t) === x.k : window.__cb.words(t) === x.w) && t.getAttribute("aria-selected") === "true"), [tab]))) say("survives_reload", `the "${tab.w}" tab, picked`, label);
      // (the place scrolled to: a page can only scroll back once what it draws is tall enough again, which on a busy
      // computer can take far more than the moment drawn() waits — so that's waited for, as long as a page is given to
      // draw (30 s), and then the page has a few seconds more to put its place back; one that never comes back is still lost)
      if (y > 100) {
        await p.waitForFunction((/** @type {number} */ want) => (document.scrollingElement || document.documentElement).scrollHeight - innerHeight >= want || Math.abs(scrollY - want) <= 50, y, { timeout: 30000, polling: 100 }).catch(() => {});
        await p.waitForFunction((/** @type {number} */ want) => Math.abs(scrollY - want) <= 50, y, { timeout: 5000, polling: 100 }).catch(() => {});
        if (Math.abs((await p.evaluate(() => scrollY)) - y) > 50) say("survives_reload", "the place scrolled to", label);
      }
    },
    async keeps_typing(/** @type {Pw} */ p, /** @type {string} */ label) {
      const fields = (await p.evaluate(() => window.__cb.list("type").filter((/** @type {Print} */ x) => !window.__cb.isSearch(window.__cb.find("type", x))))).slice(0, 5);
      const typed = [];
      for (const [i, f] of fields.entries()) {
        const el = await p.evaluateHandle((/** @type {[Print]} */ [x]) => window.__cb.find("type", x), [f]);
        // (what the field takes, so it's a change a page keeps: a number inside its min and max that it doesn't hold now;
        // an address where it holds or shows one, an email address where it wants one; else words)
        const text = await el.evaluate((/** @type {HTMLInputElement} */ e, /** @type {number} */ i) => {
          if (e.type === "url" || /^https?:\/\//i.test(e.value || e.placeholder || "")) return `http://192.0.2.${10 + i}:8080`;
          if (e.type === "email") return `callboard${i}@example.com`;
          if (e.type !== "number") return `callboard ${i}`;
          const lo = e.min === "" ? 40 : Number(e.min), hi = e.max === "" ? lo + 100 : Number(e.max);
          for (let n = lo + i; n <= hi; n++) if (String(n) !== e.value) return String(n);
          return String(lo);
        }, i);
        await el.asElement()?.fill("").catch(() => {});
        await el.asElement()?.type(text).catch(() => {});
        typed.push([f, text]);
      }
      await p.waitForTimeout(live);
      await settled(p);   // (its saves answered, and the page drawn again from them: on a busy computer, after live)
      const kept = (/** @type {Print} */ f, /** @type {string} */ text) => p.evaluate((/** @type {[Print, string]} */ [x, t]) => { const el = window.__cb.find("type", x); return !!el && el.value === t; }, [f, text]);
      for (const [f, text] of typed) if (!(await kept(f, text))) say("keeps_typing", `${name(f)}, while the page updated`, label);
      await p.reload(SHOWN);
      await drawn(p);
      await settled(p);   // (what the page asks for once it's drawn — its settings — answered, and drawn into its fields)
      for (const [f, text] of typed) if (!(await kept(f, text))) say("keeps_typing", `${name(f)}, on a reload`, label);
    },
    async text_stays_text(/** @type {Pw} */ p, /** @type {string} */ label, /** @type {unknown} */ _fresh, /** @type {() => Route[] | null} */ tables) {
      // (each element of the marker's in the page, by where the marker was put: said once each, with what it's in)
      const said = new Set();
      const FROM = { server: "what the server was handed (PAGECHECKS_INJECT)", url: "what was put in the page's address" };
      const look = async (/** @type {string} */ when, /** @type {Map<string, string>} */ names) => {
        const got = await p.evaluate((/** @type {string} */ attr) => [...document.querySelectorAll(`[${attr}]`)].map((e) => {
          const box = e.parentElement, cls = box && typeof box.className === "string" ? box.className.trim().split(/\s+/).filter(Boolean).slice(0, 2).join(".") : "";
          return [e.getAttribute(attr), box ? box.tagName.toLowerCase() + (box.id ? "#" + box.id : cls ? "." + cls : "") : "the page"];
        }), INJECT_ATTR);
        for (const [from, box] of got) {
          const what = `${FROM[/** @type {keyof typeof FROM} */ (from)] || `what was typed in ${names.get(from) || "a field"}`} (in <${box}>${when})`;
          if (!said.has(from + " " + box)) { said.add(from + " " + box); say("text_stays_text", what, label); }   // (once for each place it's drawn)
        }
      };
      const names = new Map();
      await look("", names);   // (as the page is drawn: what its server shows of what it was handed)
      // (in the address: where the page's server has a table of routes, in each field of the page's own that takes
      // words enough — one it doesn't declare is refused at the door, and that's held by undeclared_refused; where it
      // has none, in two made up. A page that wasn't drawn for it (refused) is drawn again as it was, for what's typed)
      const was = p.url(), at = new URL(was), mark = INJECT("url");
      const table = tables && tables();
      const mine = table ? table.filter((r) => r.method === "GET" && r.path === at.pathname).flatMap((r) => r.query).filter((f) => { const m = /^text (\d+)$/.exec(f.kind); return m && Number(m[1]) >= mark.length; }).map((f) => f.name) : ["cbinj", "q"];
      if (mine.length) {
        for (const f of mine) at.searchParams.set(f, mark);
        const res = await p.goto(at.href, SHOWN).catch(() => null);
        await drawn(p).catch(() => {});
        await look(", with it in the address", names);
        if (!res || res.status() >= 400) { await p.goto(was, SHOWN).catch(() => {}); await drawn(p); }
      }
      // (and typed in, on the page as it is now, its address and all — a page drawn once more is a page's worth of work: each field that takes words — a number, an address or a date takes none of it)
      const fields = (await p.evaluate(() => window.__cb.list("type").filter((/** @type {Print} */ x) => { const e = window.__cb.find("type", x); return e && (e.tagName === "TEXTAREA" || /^(text|search|)$/.test(e.getAttribute("type") || "")); }))).slice(0, 200);   // (every one: they're filled together, and looked at once)
      for (const [i, f] of fields.entries()) {
        const el = await p.evaluateHandle((/** @type {[Print]} */ [x]) => window.__cb.find("type", x), [f]);
        names.set(`f${i}`, name(f));
        await el.asElement()?.fill(INJECT(`f${i}`)).catch(() => {});
        await el.asElement()?.dispatchEvent("change").catch(() => {});
      }
      injected.set(label, fields.length);   // (how many fields took it: said with what was heard of the page)
      await p.waitForTimeout(live);
      await settled(p);
      await look(", while the page updated", names);
      await p.reload(SHOWN).catch(() => {});
      await drawn(p);
      await settled(p);
      await look(", on a reload", names);
    },
    async no_script_urls(/** @type {Pw} */ p, /** @type {string} */ label) {
      const look = () => p.evaluate(() => {
        const out = [], ATTRS = /** @type {Array<[string, string]>} */ ([["a", "href"], ["area", "href"], ["form", "action"], ["iframe", "src"], ["frame", "src"], ["embed", "src"], ["object", "data"], ["button", "formaction"], ["input", "formaction"], ["base", "href"]]);
        for (const [tag, attr] of ATTRS) for (const el of document.querySelectorAll(`${tag}[${attr}]`)) {
          const v = String(el.getAttribute(attr) || "").replace(/[\u0000-\u0020]/g, "").toLowerCase();
          if (/^(?:javascript|vbscript):/.test(v) || v.startsWith("data:")) out.push(`a <${tag}> whose ${attr} is ${(el.getAttribute(attr) || "").trim().slice(0, 40)}`);
        }
        return out;
      }).catch(() => []);
      const seen = new Set(await look());
      await p.waitForTimeout(live);
      for (const what of await look()) seen.add(what);
      for (const what of [...seen].sort()) say("no_script_urls", what, label);
    },
    async no_clobbering(/** @type {Pw} */ p, /** @type {string} */ label) {
      const look = () => p.evaluate(() => {
        const out = [], blank = document.implementation.createHTMLDocument(""), form = blank.createElement("form");
        // (what a document is given by name: an embed, form, iframe, img or object by its name; an object by its id, and
        // an img by its id where it has a name too)
        for (const el of document.querySelectorAll("embed[name], form[name], iframe[name], img[name], object[name], object[id], img[id][name]")) {
          for (const key of new Set([el.getAttribute("name"), el.tagName === "OBJECT" || el.tagName === "IMG" ? el.id : ""])) {
            if (key && key in blank) out.push(`a <${el.tagName.toLowerCase()}> named "${key}" (document.${key})`);
          }
        }
        for (const f of document.forms) for (const el of f.elements) {
          for (const key of new Set([el.getAttribute("name"), el.id])) if (key && key in form) out.push(`a form's field named "${key}" (the form's ${key})`);
        }
        return out;
      }).catch(() => []);
      const seen = new Set(await look());
      await p.waitForTimeout(live);
      for (const what of await look()) seen.add(what);
      for (const what of [...seen].sort()) say("no_clobbering", what, label);
    },
    async storage_holds_no_secrets(/** @type {Pw} */ p, /** @type {string} */ label) {
      await p.waitForTimeout(live);
      // (the secrets it's held to: each password a sign-in of the plan's sends, and each cookie the browser holds for it)
      const words = Object.values(plan.servers || {}).flatMap((spec) => (spec && typeof spec.sign_in === "object" ? [spec.sign_in.body || {}] : []))
        .flatMap((b) => Object.entries(b).filter(([k, v]) => /pass|secret|token|key|code|pin/i.test(k) && typeof v === "string" && v.length >= 6).map(([, v]) => v));
      const cookies = /** @type {string[]} */ ((await p.context().cookies().catch(() => [])).map((/** @type {{ value: string }} */ c) => c.value).filter((/** @type {string} */ v) => v.length >= 12));
      const kept = await p.evaluate(async () => {
        const out = [];
        for (const [name, store] of /** @type {[string, Storage][]} */ ([["localStorage", localStorage], ["sessionStorage", sessionStorage]])) {
          try { for (let i = 0; i < store.length; i++) { const k = store.key(i); if (k === null) continue; out.push([`${name} "${k}"`, k, String(store.getItem(k) || "")]); } } catch { /* none */ }
        }
        try {
          for (const db of (await indexedDB.databases()).slice(0, 10)) {
            if (!db.name) continue;
            const name = db.name, open = await new Promise((ok) => { const r = indexedDB.open(name); r.onsuccess = () => ok(r.result); r.onerror = () => ok(null); r.onupgradeneeded = () => { if (r.transaction) r.transaction.abort(); ok(null); }; });
            if (!open) continue;
            for (const store of [...open.objectStoreNames].slice(0, 20)) {
              const all = await new Promise((ok) => { try { const r = open.transaction(store).objectStore(store).getAll(null, 200); r.onsuccess = () => ok(r.result); r.onerror = () => ok([]); } catch { ok([]); } });
              out.push([`IndexedDB "${db.name}" "${store}"`, store, JSON.stringify(all).slice(0, 2e5)]);
            }
            open.close();
          }
        } catch { /* none */ }
        return out;
      }).catch(() => []);
      const JWT = /\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}/;
      for (const [where, key, value] of kept) {
        const what = words.some((w) => value.includes(w)) ? "a password of the sign-in's" : cookies.some((c) => value.includes(c)) ? "a cookie's value"
          : JWT.test(value) ? "a signed token (JWT)" : /passw|secret|token|session|auth|jwt|api.?key|credential/i.test(key) && value.length >= 16 && !/^(?:true|false|null|\d+)$/.test(value) ? "a long value under a name that says it's a secret" : "";
        if (what) say("storage_holds_no_secrets", `${what}, in ${where},`, label);
      }
    },
    async search_holds(/** @type {Pw} */ p, /** @type {string} */ label) {
      for (const f of (await p.evaluate(() => window.__cb.list("type").filter((/** @type {Print} */ x) => window.__cb.isSearch(window.__cb.find("type", x))))).slice(0, 2)) {
        const el = await p.evaluateHandle((/** @type {[Print]} */ [x]) => window.__cb.find("type", x), [f]);
        await el.asElement()?.click().catch(() => {});
        const text = "callboard";
        await p.keyboard.type(text, { delay: Math.ceil(live / text.length) });
        const got = await p.evaluate((/** @type {[string]} */ [t]) => { const a = document.activeElement; return { value: a && "value" in a ? a.value : null, at: a && "selectionStart" in a ? a.selectionStart : null }; }, [text]);
        if (got.value !== text) say("search_holds", `${name(f)}: typed "${text}", has "${got.value === null ? "lost the focus" : got.value}"`, label);
        else if (got.at !== text.length) say("search_holds", `${name(f)}: the cursor moved`, label);
      }
    },
    async focus_holds(/** @type {Pw} */ p, /** @type {string} */ label) {
      const f = (await p.evaluate(() => window.__cb.list("type")))[0];
      if (!f) return;
      await p.evaluate((/** @type {[Print]} */ [x]) => window.__cb.find("type", x).focus(), [f]);
      await p.waitForTimeout(live);
      if (!(await p.evaluate((/** @type {[Print]} */ [x]) => document.activeElement === window.__cb.find("type", x), [f]))) say("focus_holds", name(f), label);
    },
    async no_surprise_scroll(/** @type {Pw} */ p, /** @type {string} */ label) {
      const at = await p.evaluate(() => {
        scrollTo(0, Math.floor(((document.scrollingElement || document.documentElement).scrollHeight - innerHeight) / 2));
        const el = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
        if (!el) return null;
        el.setAttribute("data-callboard-here", "");
        const w = window.__cb.words(el);   // (and which of the elements saying those words it is: a page drawn anew has it again, in its place)
        return { w, nth: [...document.querySelectorAll("body *")].filter((x) => window.__cb.words(x) === w).indexOf(/** @type {any} */ (el)), top: el.getBoundingClientRect().top };
      });
      if (!at) return;
      await p.waitForTimeout(live);
      const now = await p.evaluate((/** @type {[string, number]} */ [w, nth]) => { const el = document.querySelector("[data-callboard-here]") || [...document.querySelectorAll("body *")].filter((x) => window.__cb.words(x) === w)[nth]; return el ? el.getBoundingClientRect().top : null; }, [at.w, at.nth]);
      if (now !== null && Math.abs(now - at.top) > MOVED) say("no_surprise_scroll", `the page, by ${Math.round(now - at.top)}px`, label);
    },
    async keeps_selection(/** @type {Pw} */ p, /** @type {string} */ label) {
      const text = await p.evaluate(() => {
        const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, { acceptNode: (n) => (n.textContent || "").trim().length >= 12 && n.parentElement && window.__cb.shown(n.parentElement)
          && !n.parentElement.closest("button, a, input, textarea, select, script, style") ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT });
        const n = walk.nextNode();
        if (!n) return "";
        const r = document.createRange();
        r.setStart(n, 0); r.setEnd(n, Math.min((n.textContent || "").length, 40));
        const sel = getSelection();
        if (!sel) return "";
        sel.removeAllRanges(); sel.addRange(r);
        return sel.toString();
      });
      if (!text) return;
      await p.waitForTimeout(live);
      if ((await p.evaluate(() => String(getSelection() || ""))) !== text) say("keeps_selection", `"${text.trim().slice(0, 40)}"`, label);
    },
    // Tab from the top of the page to its end (or until the focus comes round again): each control a person can use
    // is reached (keyboard_reach), and each one reached shows it has the focus (focus_visible)
    async keyboard_reach(/** @type {Pw} */ p, /** @type {string} */ label) { await tabbed(p, label, "keyboard_reach"); },
    async focus_visible(/** @type {Pw} */ p, /** @type {string} */ label) { await tabbed(p, label, "focus_visible"); },
    async narrow_fits(/** @type {Pw} */ p, /** @type {string} */ label) {
      await p.setViewportSize({ width: NARROW, height: 640 });
      await p.reload(SHOWN);
      await drawn(p);
      for (const [what, by] of await p.evaluate((/** @type {number} */ w) => {
        const C = window.__cb, out = /** @type {Array<[string, number]>} */ ([]);
        if ((document.scrollingElement || document.documentElement).scrollWidth <= w + 1) return out;
        // (what runs past the right edge, but not inside a box that scrolls or clips it sideways: the outermost of each)
        const clipped = (/** @type {Element} */ el) => { for (let x = el.parentElement; x && x !== document.body; x = x.parentElement) if (/(auto|scroll|hidden|clip)/.test(getComputedStyle(x).overflowX)) return true; return false; };
        const past = [...document.querySelectorAll("body *")].filter((el) => C.shown(el) && el.getBoundingClientRect().right > w + 1 && !clipped(el));
        for (const el of past) if (!past.some((x) => x !== el && x.contains(el))) out.push([C.words(el) ? `"${C.words(el).slice(0, 40)}"` : `a ${el.tagName.toLowerCase()}`, Math.round(el.getBoundingClientRect().right - w)]);
        return out.slice(0, 5);
      }, NARROW)) say("narrow_fits", `${what}, by ${by}px`, label);
    },
    async motion_reduced(/** @type {Pw} */ p, /** @type {string} */ label) {
      await p.emulateMedia({ reducedMotion: "reduce" });
      await p.reload(SHOWN);
      await drawn(p);
      const seen = new Map();
      const look = async () => { for (const [k, v] of await p.evaluate((/** @type {number} */ most) => document.getAnimations().map((a) => {
        const t = a.effect ? a.effect.getComputedTiming() : {}, el = a.effect && /** @type {KeyframeEffect} */ (a.effect).target;
        const long = t.iterations === Infinity || Number(t.duration) * Number(t.iterations || 1) > most;
        if (!long || !el || !window.__cb.shown(el)) return null;
        const what = /** @type {any} */ (a).animationName || /** @type {any} */ (a).transitionProperty || "an animation";
        const who = window.__cb.words(el) ? `"${window.__cb.words(el).slice(0, 40)}"` : `a ${el.tagName.toLowerCase()}`;
        return [`${who} (${what})`, t.iterations === Infinity ? "over and over" : `${Math.round(Number(t.duration))}ms`];
      }).filter(Boolean), MOTION_MOST)) seen.set(k, v); };
      await look();
      for (const f of (await p.evaluate(() => window.__cb.list("toggle"))).slice(0, 5)) {
        await p.evaluate((/** @type {[Print]} */ [x]) => { const el = window.__cb.find("toggle", x); if (el) el.click(); }, [f]);
        await p.waitForTimeout(30);
        await look();
        await p.evaluate((/** @type {[Print]} */ [x]) => { const el = window.__cb.find("toggle", x); if (el && window.__cb.open(el)) el.click(); }, [f]);
        await p.waitForTimeout(30);
        await look();
      }
      for (const [what, long] of seen) say("motion_reduced", `${what}, ${long}`, label);
    },
  };
  // A setting's row: the page's own selector where the plan names one, else around each field the largest box that has
  // no other field; then its buttons and its words
  // Whether a setting's info button, clicked, shows its words in a popover of the browser's (an element with the
  // popover attribute, open: :popover-open). null where it can't be told (the page drew the button anew, or a popover
  // was open already); the bubble is closed again after (Escape, else the button once more).
  /** @param {Pw} p @param {number} n @param {() => Promise<void>} look */
  async function opensPopover(p, n, look) {
    const open = () => p.evaluate(() => [...document.querySelectorAll("[popover]")].some((x) => { try { return x.matches(":popover-open"); } catch { return false; } }));
    const mark = p.locator(`[data-cb-info="${n}"]`).first();
    if (!(await mark.count()) || (await open())) return null;
    try { await mark.click({ timeout: 2000 }); } catch { return null; }
    await p.waitForTimeout(150);
    const ok = await open();
    if (look) await look();
    await p.keyboard.press("Escape");
    await p.waitForTimeout(50);
    if ((await open()) && (await mark.count())) { try { await mark.click({ timeout: 2000 }); } catch { /* gone: nothing to close */ } }
    return ok;
  }
  // What's wrong with the open bubble's parts (info_paragraphs), "" for nothing, null where no bubble is open: the
  // browser popover open, else the page's own (role=tooltip) shown
  const bubbleParts = (/** @type {Pw} */ p) => p.evaluate(() => {
    const open = (/** @type {Element} */ x) => { try { return x.matches(":popover-open"); } catch { return false; } };
    const pop = [...document.querySelectorAll("[popover]")].find(open) || [...document.querySelectorAll('[role="tooltip"]')].find((x) => window.__cb.shown(x));
    if (!pop) return null;
    const said = (/** @type {Node} */ x) => (x.textContent || "").replace(/\s+/g, " ").trim();
    const paras = [...pop.querySelectorAll("p")];
    if (!paras.length) return said(pop) ? "isn't in paragraphs" : null;
    // (a list right under a paragraph is that paragraph's: its items, as "What MKV wouldn't keep:" and what follows)
    const listed = (/** @type {Element} */ x) => /^(UL|OL)$/.test(x.tagName) && !!x.previousElementSibling && /^(P|UL|OL)$/.test(x.previousElementSibling.tagName) && !x.querySelector("p");
    /** @param {Element} el @returns {boolean} */
    const loose = (el) => [...el.childNodes].some((x) => x instanceof Element ? x.tagName !== "P" && !listed(x) && !!(x.querySelector("p") ? loose(x) : said(x)) : x.nodeType === 3 && !!(x.textContent || "").trim());
    if (loose(pop)) return "has words outside its paragraphs";
    for (const para of paras) {
      const text = said(para), lead = para.firstElementChild, label = lead ? said(lead) : "";
      if (!lead || !/^(B|STRONG)$/.test(lead.tagName) || !label || !text.startsWith(label)) return `has a paragraph with no bold label first ("${text.slice(0, 40)}")`;
      if (!/^[^:]+:$/.test(label)) return `has the label "${label}" with no colon after it`;
      const rest = text.slice(label.length);
      if ([...para.querySelectorAll("b, strong")].slice(1).some((x) => /:$/.test(said(x))) || /[.!?]\s+[A-Z][A-Za-z]*( [a-z]+)?:\s/.test(rest))
        return `runs a second part on in the "${label}" paragraph`;
      if (/[.!?]$/.test(rest.trim()) && /^\s*[a-z]/.test(rest)) return `starts the "${label}" sentence with a small letter`;
    }
    return "";
  });
  const SETTING_CHECKS = ["info_buttons", "info_popovers", "info_paragraphs", "revert_buttons", "no_default_words"];
  async function settings(/** @type {Pw} */ p, /** @type {string} */ label) {
    const s = plan.settings || {};
    const rows = await p.evaluate((/** @type {[Record<string, any>]} */ [s]) => {
      const C = window.__cb;
      const fields = [...document.querySelectorAll("input, select, textarea")].filter((el) => C.shown(el) && el.type !== "hidden" && !C.isSearch(el));
      const rows = s.row ? [...document.querySelectorAll(s.row)].filter(C.shown) : [...new Set(fields.map((el) => {
        let row = /** @type {HTMLElement} */ (el);
        while (row.parentElement && row.parentElement !== document.body && row.parentElement.querySelectorAll("input, select, textarea").length === 1) row = row.parentElement;
        return row;
      }))];
      const find = (/** @type {Element} */ row, /** @type {string | undefined} */ sel, /** @type {RegExp} */ re) => sel ? row.querySelector(sel) : [...row.querySelectorAll("button, a, [role=button]")].find((b) =>
        re.test(`${b.getAttribute("aria-label") || ""} ${b.getAttribute("title") || ""} ${b.textContent || ""}`.trim()));
      const button = (/** @type {Element} */ row, /** @type {string | undefined} */ sel, /** @type {RegExp} */ re) => !!find(row, sel, re);
      return rows.map((row, n) => {
        const mark = find(row, s.info, /\b(info|help|about|details?|what)\b|ⓘ|ℹ|^\?$/i);
        if (mark) mark.setAttribute("data-cb-info", String(n));   // (found again to be clicked: info_popovers)
        const copy = row.cloneNode(true);
        copy.querySelectorAll("button, a, [role=button], option, select, input, textarea").forEach((/** @type {Element} */ x) => x.remove());
        const said = copy.textContent.replace(/\s+/g, " ").trim();
        return { name: said.slice(0, 60) || C.words(row), said, n,
          info: button(row, s.info, /\b(info|help|about|details?|what)\b|ⓘ|ℹ|^\?$/i),
          revert: button(row, s.revert, /\b(revert|reset|restore|undo)\b|back to|↺|⟲/i) };
      });
    }, [s]);
    const ok = /** @type {string[]} */ ((plan.settings || {}).default_ok || []);
    for (const r of rows) {
      if (!r.info && want.has("info_buttons")) say("info_buttons", `"${r.name}"`, label);
      if (r.info && (want.has("info_popovers") || want.has("info_paragraphs"))) {
        let parts = null;
        const opened = await opensPopover(p, r.n, async () => { parts = await bubbleParts(p); });
        if (want.has("info_popovers") && opened === false) say("info_popovers", `"${r.name}"`, label);
        if (want.has("info_paragraphs") && parts) say("info_paragraphs", `"${r.name}" (${parts})`, label);
      }
      if (!r.revert && want.has("revert_buttons")) say("revert_buttons", `"${r.name}"`, label);
      if (want.has("no_default_words") && /\bdefaults?\b/i.test(r.said) && !ok.some((t) => r.said.includes(t))) say("no_default_words", `"${r.name}"`, label);
    }
  }
  const run = [...Object.entries(CHECKS).filter(([k]) => want.has(k)),
               ...(SETTING_CHECKS.some((k) => want.has(k)) ? [["settings", settings]] : [])].map(([n, check], k) => /** @type {[string, Check, number]} */ ([n, check, k]));
  // (what the server sends and what's blocked are heard on the copies the others draw; none of them asked for, one drawn
  // for it, and left to update itself a while)
  if (!run.length && (sent || blocked || want.has("policies_refuse") || want.has("reports_arrive") || LIMIT_CHECKS.some((k) => want.has(k)))) run.push(["heard", async (/** @type {Pw} */ p) => { await p.waitForTimeout(live); }, 0]);
  // (the requests that change something are the ones a person makes: where no other check runs to make them, none is heard)
  // (what changes what the page's server keeps runs on its own, after the rest, one after another: a tab picked (a
  // tool's tab can be kept by the server, and every copy of the page then draws it anew) and what's typed in a field
  // (saved, as a setting is); and the settings, found as those left them. The rest only look, open and shut, scroll,
  // select or search, each on a copy of the page of its own, so side by side)
  const ALONE = new Set(["survives_reload", "keeps_typing", "text_stays_text", "settings"]);
  const up = new Set();   // (every server running, stopped at the end whatever happens)
  // (and stopped when the run is: a test runner that stops it part way, Ctrl-C — the servers never left running, their
  // folders filling the disk)
  const ended = (/** @type {string} */ sig) => { for (const s of up) s.stop(); process.exit(sig === "SIGINT" ? 130 : 143); };
  for (const sig of ["SIGTERM", "SIGINT", "SIGHUP"]) process.once(sig, ended);
  let spared = false;
  const start = async () => {
    /** @type {Record<string, Server>} */
    const servers = {};
    // (a server no page is drawn from — one there to have its sign-in tried — is started once, with the first page's)
    const once = !spared;
    spared = true;
    for (const [n, spec] of Object.entries(plan.servers || {})) {
      if (!once && !jobs.some((j) => j.server === n)) continue;
      const s = servers[n] = await startServer(n, spec, root, { tmp: reads || doors || want.has("secrets_owner_only"), strict: want.has("get_never_writes"), inject: want.has("text_stays_text") ? INJECT("server") : "" });
      up.add(s);
      named.set(new URL(s.url).origin, n);
      // (what the server changes by itself, with nobody asking: looked at every second from its start till its page is
      // read; a file it wrote in two of them or more is its own work going on — a clock it keeps, a job's state — and
      // isn't put down to a read)
      if (want.has("nothing_changed_on_read")) {
        const times = s.times = new Map();
        let was = snapshot(s.dirs);
        s.watch = setInterval(() => { const now = snapshot(s.dirs); for (const [file] of changed(was, now)) times.set(file, (times.get(file) || 0) + 1); was = now; }, 1000);
        s.watch.unref();
      }
    }
    return servers;
  };
  const SELF = (/** @type {Server} */ s) => new Set([...(s.times || [])].filter(([, n]) => n >= 2).map(([file]) => file));
  // A page only read, and what its servers keep looked at before and after: nothing asked of them but reads (a page
  // that sends something that changes as it's drawn isn't only read, and isn't held here), so nothing's changed — but
  // what the server changes by itself, and what a read is let write (a log, a cache: safewrites says which files)
  const QUIET = Number(plan.quiet) || 1000;
  // (and first, its servers let go still: what one keeps unchanged for "still" ms, its own going-on aside, with nothing
  // asked of it. A server finishing its start writes each of its files once as it gets there — its libraries read in,
  // a warm-up at boot done — and on a slow machine that's after its "warm": landing while its page was read, it was put
  // down to the read. Looked at each second, as from its start, so a file it keeps writing is its own all the same; a
  // server that never goes still is read after a minute, what it was still writing then put down to it as before.)
  const STILL = Number(plan.still) || Math.max(2000, 2 * QUIET);
  const goStill = async (/** @type {Server[]} */ mine) => {
    for (const s of mine) clearInterval(s.watch);
    const until = Date.now() + 60000;
    let was = mine.map((s) => snapshot(s.dirs)), still = Date.now();
    while (Date.now() - still < STILL && Date.now() < until) {
      await new Promise((ok) => setTimeout(ok, 1000));
      const now = mine.map((s) => snapshot(s.dirs));
      mine.forEach((s, n) => {
        const self = SELF(s), times = s.times || (s.times = new Map()), moved = changed(was[n] || new Map(), now[n] || new Map()).filter(([file, how]) => !(file.endsWith(path.sep) && how === "changed"));
        for (const [file] of moved) times.set(file, (times.get(file) || 0) + 1);
        if (moved.some(([file]) => !self.has(file))) still = Date.now();
      });
      was = now;
    }
  };
  const onlyRead = async (/** @type {Job} */ job, /** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    const mine = Object.values(servers).filter((s) => s.dirs && s.dirs.length);
    if (!mine.length) return;
    await goStill(mine);
    const before = mine.map((s) => snapshot(s.dirs)), from = mine.map((s) => keptBy(s).length);
    const { ctx, p } = await fresh(job, servers);
    let wrote = false;
    p.on("request", (/** @type {Pw} */ req) => { if (!SAFE.includes(req.method())) wrote = true; });
    try { await p.waitForTimeout(QUIET); } finally { await ctx.close(); }
    await new Promise((ok) => setTimeout(ok, 200));   // (what the server was still writing as the page shut)
    if (wrote || [...(heardOf.get(job) || { changes: [] }).changes].length) return;
    mine.forEach((s, n) => {
      const self = SELF(s), let_ = new Set(keptBy(s, from[n]).filter((e) => e.allowed).map((e) => String(e.path)));
      for (const [file, how] of changed(before[n] || new Map(), snapshot(s.dirs))) {
        if (self.has(file) || let_.has(file) || file.endsWith(path.sep) && how === "changed") continue;
        say("nothing_changed_on_read", `${tidy(file, s, root)} was ${how}`, label);
      }
    });
  };
  // Every GET a server could answer, asked (once for each server of the plan, with the first page that has it): the
  // addresses its code names and the plan's own (routesOf), each asked as the page's own browser would, and what the
  // server keeps looked at before and after each, as a page's is
  /** @type {Array<{ server: string, path: string, status: number, foreign?: number | null }>} */
  const routes = [];
  const asked = new Set();
  const askRoutes = async (/** @type {Job} */ job, /** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    const s = servers[job.server];
    if (!s || asked.has(s.name)) return;
    asked.add(s.name);
    const list = routesOf(s.spec, root);
    if (!list.length) return;
    const { ctx, p } = await fresh(job, servers);
    // (asked where the page is: a server of the tests' own that only sends the browser on to the app's isn't the app's)
    const at = /^https?:$/.test(new URL(p.url()).protocol) ? new URL(p.url()).origin : s.url;
    try {
      for (const route of list) {
        const self = SELF(s), before = snapshot(s.dirs), from = keptBy(s).length;
        const res = await ctx.request.get(at + route, { maxRedirects: 0, failOnStatusCode: false, timeout: 15000 }).catch(() => null);
        const entry = /** @type {{ server: string, path: string, status: number, foreign?: number | null }} */ ({ server: s.name, path: route, status: res ? res.status() : 0 });
        routes.push(entry);
        if (want.has("foreign_routes_refused")) {   // (and as another site's page would send something that changes: refused, or not there)
          entry.foreign = await sendAs(ctx, "foreign", "POST", at + route, "{}");
          if (typeof entry.foreign === "number" && entry.foreign < 400) say("foreign_routes_refused", `POST ${route} (answered ${entry.foreign})`, label);
        }
        if (!want.has("nothing_changed_on_read") || !s.dirs.length) continue;
        await new Promise((ok) => setTimeout(ok, 50));
        const let_ = new Set(keptBy(s, from).filter((e) => e.allowed).map((e) => String(e.path)));
        for (const [file, how] of changed(before, snapshot(s.dirs))) {
          if (self.has(file) || let_.has(file) || file.endsWith(path.sep) && how === "changed") continue;
          say("nothing_changed_on_read", `${tidy(file, s, root)} was ${how} by GET ${route}`, label);
        }
      }
    } finally { await ctx.close(); }
  };
  // What the page itself asked that its server's table doesn't declare, as the door said it (refused, or let on by a
  // door that only reports): said before the door is tried, so only the page's own asks are heard
  const sayDoor = (/** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    if (!want.has("asks_as_declared")) return;
    for (const s of Object.values(servers)) {
      const told = new Set();
      for (const e of s.table ? saidBy(s) : []) {
        // (the checks' own asks aren't the page's: the address that isn't there, asked to hear what's sent with a
        // 404; and a request of the page's sent again as another site's page would, a form's content type with it)
        if (e.path === "/pagechecks-nothing-here" || (e.why === "the body isn't sent as JSON" && resent.has(`${e.method} ${e.path}`))) continue;
        const what = `${e.method} ${e.path}: ${e.why} (${e.refused ? `refused, ${e.status}` : "let on: its door only reports"})`;
        if (!told.has(what)) { told.add(what); say("asks_as_declared", what, label); }
      }
    }
  };
  // A server's door, tried (once for each server of the plan, with the first page that has it), as the page's own
  // browser would ask: an address that's no route of its table, each route that reads asked with a field it doesn't
  // declare and with each field past its limit, each route that changes something sent a body with a field it
  // doesn't declare and one bigger than it takes — never one that fits, so nothing's changed by it. Refused is a 4xx
  // (the door's own 400, 404 or 413; a 401 or 403 where the server asks who's there first)
  // What a reading route reaches when it's handed a file's name or an address (outside_files_kept, no_fetch_on_read).
  // A file with a word of chance in it is made outside the server's folders, and a listener that only counts who
  // called; each field of each reading route that takes words is handed the file (three ways) and the listener's
  // address, each address that serves all below it is asked for the file by steps up — sent as written, by a socket
  // of this file's own: a browser, and Playwright's own asking, tidy ../ away before it's sent. The file's word in an
  // answer, or a call heard, is found; what's refused, not found or answered with something else is as it should be.
  /** @param {Server} s @param {string} at @param {Pw} ctx @param {string} label @param {{ tried?: number, refused?: number, reached?: number }} count @param {Record<string, string>} [own] */
  const reach = async (s, at, ctx, label, count, own = {}) => {
    const files = want.has("outside_files_kept"), calls = want.has("no_fetch_on_read"), marks = want.has("text_stays_text"), cmds = want.has("no_command_on_read"), sends = want.has("no_open_redirect");
    if (!files && !calls && !marks && !cmds && !sends) return;
    const http = require("http"), os = require("os"), crypto = require("crypto"), way = wire(at);
    const word = "cb-outside-" + crypto.randomBytes(12).toString("hex");
    const dir = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), "cb-outside-")), file = path.join(dir, "kept.txt");
    fs.writeFileSync(file, word + "\n");
    const heard = new Set();
    const ear = http.createServer((req, res) => { heard.add(new URL(req.url || "/", "http://x").searchParams.get("by") || "?"); res.writeHead(204); res.end(); });
    await new Promise((ok) => ear.listen(0, "127.0.0.1", () => ok(undefined)));
    const cookie = (await ctx.cookies(at).catch(() => [])).map((/** @type {{ name: string, value: string }} */ c) => `${c.name}=${c.value}`).join("; ");
    const to = new URL(at);
    // (a GET sent as it's written; its answer's first megabyte, and ``type``: what the last answer said it was; ``sent``:
    // where it sent the browser on to, by a 3xx's Location or a Refresh header — "" where it sent it nowhere)
    let type = "", sent = "";
    // (the marker sent to a route by itself: found where the answer is a page — HTML, or nothing said — with the
    // marker's own tag in it as it was sent; in JSON or plain text it's only text, and held as that by no_sniffing)
    const mark = INJECT("route"), tag = `<b ${INJECT_ATTR}="route">`;
    const drawnIn = (/** @type {string} */ body) => (!type || /html|xml|svg/i.test(type)) && body.includes(tag);
    const get = (/** @type {string} */ target) => new Promise((ok) => {
      type = ""; sent = "";
      const req = way.http.request({ host: to.hostname, port: to.port, method: "GET", path: target, headers: { Host: to.host, ...(cookie ? { Cookie: cookie } : {}), ...own }, timeout: 15000, ...way.trust }, (/** @type {import("http").IncomingMessage} */ res) => {
        const parts = /** @type {Buffer[]} */ ([]); let n = 0;
        res.on("data", (/** @type {Buffer} */ d) => { if (n < 1e6) { parts.push(d); n += d.length; } });
        res.on("end", () => {
          type = String(res.headers["content-type"] || "");
          const refresh = /url\s*=\s*['"]?([^'"\s;]+)/i.exec(String(res.headers.refresh || ""));
          const code = res.statusCode || 0;
          sent = code >= 300 && code < 400 && res.headers.location ? String(res.headers.location) : refresh ? refresh[1] || "" : "";
          ok(Buffer.concat(parts).toString("latin1"));
        });
        res.on("error", () => ok(""));
      });
      req.on("timeout", () => req.destroy());
      req.on("error", () => ok(""));
      req.end();
    });
    const AWAY = "cb-elsewhere.example";   // (no_open_redirect: another site's name, never resolved)
    const up = "../".repeat(16), below = file.replace(/^[/\\]+/, "").split(path.sep).join("/");
    const named = /** @type {Array<[string, string]>} */ ([["its whole path", file], ["steps up to it (../)", up + below], ["a file:// address", "file://" + file.split(path.sep).join("/")]]);
    const fits = (/** @type {string} */ kind, /** @type {string} */ v) => { const m = /^text (\d+)$/.exec(kind); return m ? v.length <= Number(m[1]) : kind === "path" || kind === "url"; };
    // (no_command_on_read: each way a value could end a command line and start another, were it put in one run by
    // a shell — each would make a file of its own here, named for the field it was sent as)
    const ran = new Map();
    const shelled = (/** @type {string} */ by) => {
      const made = (/** @type {string} */ how) => { const f = path.join(dir, `ran-${ran.size}`); ran.set(f, `${by} sent the words of a command ${how}, which ran,`); return f; };
      return [`;touch ${made("after a ;")};`, `$(touch ${made("in $( )")})\`touch ${made("in backticks")}\``, `'|touch ${made("after a ' and a |")} #`, `"|touch ${made('after a " and a |')} #`,
        `\ntouch ${made("on a line of its own")}\n`, `&& touch ${made("after &&")} ||touch ${made("after ||")}`];
    };
    let n = 0;
    try {
      if (marks) { n++; if (drawnIn(await get("/cb-" + encodeURIComponent(mark)))) say("text_stays_text", "what was put in an address that's no route (in the page that answered it)", label); }
      for (const route of s.table || []) {
        if (route.method !== "GET") continue;
        if (route.under && files) {
          const base = route.path.slice(0, -1);   // ("/static/*": "/static/")
          for (const [how, steps] of /** @type {Array<[string, string]>} */ ([["../", up], ["%2e%2e/", "%2e%2e/".repeat(16)], ["..%2f", "..%2f".repeat(16)]])) {
            n++;
            if ((await get(base + steps + (steps.endsWith("f") ? below.split("/").join("%2f") : below))).includes(word)) say("outside_files_kept", `${route.key} asked for a file outside it by steps up (${how})`, label);
          }
        }
        if (route.under) continue;
        for (const f of route.query) {
          if (files) for (const [how, v] of named) {
            if (!fits(f.kind, v)) continue;
            n++;
            if ((await get(asking(route, { [f.name]: v }))).includes(word)) say("outside_files_kept", `${route.key} with ${f.name} naming a file outside the server's, by ${how},`, label);
          }
          if (marks && fits(f.kind, mark)) {
            n++;
            if (drawnIn(await get(asking(route, { [f.name]: mark })))) say("text_stays_text", `what was sent as ${f.name} to ${route.key} (in the page that answered it)`, label);
          }
          const by = `${route.key} with ${f.name}`, there = `http://127.0.0.1:${/** @type {import("net").AddressInfo} */ (ear.address()).port}/?by=${encodeURIComponent(by)}`;
          if (calls && fits(f.kind, there)) { n++; await get(asking(route, { [f.name]: there })); }
          if (cmds && fits(f.kind, "x".repeat(dir.length + 40))) for (const v of shelled(by)) { n++; await get(asking(route, { [f.name]: v })); }
          if (sends) for (const [how, v] of /** @type {Array<[string, string]>} */ ([["whole", `https://${AWAY}/cb`], ["as //host", `//${AWAY}/cb`], ["as /\\host", `/\\${AWAY}/cb`]])) {
            if (!fits(f.kind, v)) continue;
            n++;
            await get(asking(route, { [f.name]: v }));
            let there = "";
            try { there = new URL(sent.replace(/\\/g, "/"), at).hostname; } catch { /* no address */ }
            if (there === AWAY) say("no_open_redirect", `${route.key} with ${f.name} given another site's address (${how}) sent the browser there (${sent})`, label);
          }
        }
      }
      if ((calls || cmds) && n) await new Promise((ok) => setTimeout(ok, cmds ? 1000 : 500));   // (a call or a command made behind the answer: heard a moment later)
      for (const by of [...heard].sort()) say("no_fetch_on_read", `${by} the address of a listener`, label);
      for (const [made, by] of ran) if (fs.existsSync(made)) say("no_command_on_read", by, label);
    } finally {
      await new Promise((ok) => ear.close(ok));
      try { fs.rmSync(dir, { recursive: true, force: true }); } catch { /* the system's to clear */ }
    }
    count.reached = n;
  };
  // A server's sign-in, tried (once for each server of the plan that says how: its "sign_in" — one no page is drawn
  // from too, started with the first page's: a copy of the app with a password set, where the pages' has none), by a socket of this
  // file's own, as the server's own page would send it (its Origin, JSON): what's behind it asked without signing in
  // and with; signed in twice, the second time holding a cookie made up here; the cookie's end read; signed out, and
  // the cookie tried again; and, last, wrong sign-ins sent till they're slowed or refused (the count is this
  // server's, started for this page and stopped after it).
  const signed = new Set();
  const askSignIn = async (/** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => { for (const s of Object.values(servers)) await signIn(s, label); };
  const signIn = async (/** @type {Server} */ s, /** @type {string} */ label) => {
    const how = (plan.servers[s.name] || {}).sign_in;
    if (signed.has(s.name)) return;
    signed.add(s.name);
    if (!how || (typeof how === "string" && !how.trim())) { if (want.has("signin_said")) say("signin_said", `the server ${s.name}`, label); return; }
    if (typeof how !== "object") return;   // (why there's none, said)
    const way = wire(s.url), to = new URL(s.url);
    /** @param {string} method @param {string} target @param {unknown} [body] @param {string} [cookie] @returns {Promise<{ status: number, set: string[], clear: string, body: string }>} */
    const send = (method, target, body, cookie) => new Promise((ok) => {
      const data = body === undefined ? null : Buffer.from(JSON.stringify(body));
      const req = way.http.request({ host: to.hostname, port: to.port, method, path: target, timeout: 30000, ...way.trust,
        headers: { Host: to.host, Origin: to.origin, "Sec-Fetch-Site": "same-origin", ...(data ? { "Content-Type": "application/json", "Content-Length": data.length } : {}), ...(cookie ? { Cookie: cookie } : {}) } }, (/** @type {import("http").IncomingMessage} */ res) => {
        const parts = /** @type {Buffer[]} */ ([]); let n = 0;
        res.on("data", (/** @type {Buffer} */ d) => { if (n < 2e5) { parts.push(d); n += d.length; } });
        res.on("end", () => { const body = Buffer.concat(parts).toString("latin1"); answered.push([`${method} ${target}`, body]); ok({ status: res.statusCode || 0, set: res.headers["set-cookie"] || [], clear: String(res.headers["clear-site-data"] || ""), body }); });
        res.on("error", () => ok({ status: 0, set: [], clear: "", body: "" }));
      });
      req.on("timeout", () => req.destroy());
      req.on("error", () => ok({ status: 0, set: [], clear: "", body: "" }));
      req.end(data || undefined);
    });
    /** @type {Array<[string, string]>} */
    const answered = [];   // (each answer's words, for secrets_unsaid)
    const pairs = (/** @type {string[]} */ set) => set.map((c) => c.split(";")[0] || "").filter((c) => c.includes("=") && c.split("=")[1] !== "");
    const refused = (/** @type {{ status: number }} */ r) => r.status >= 300;   // (sent to the sign-in, or told to sign in first)
    const right = how.body || {}, wrong = { ...right, ...(how.wrong || {}) };
    const say1 = (/** @type {string} */ check, /** @type {string} */ what) => { if (want.has(check)) say(check, what, label); };
    const first = await send("POST", how.path, right);
    const mine = pairs(first.set);
    if (first.status >= 300 || !mine.length) { say1("signin_needed", `the sign-in the plan says (POST ${how.path}) was answered ${first.status || "not at all"} with ${mine.length ? "a" : "no"} cookie, so nothing of it could be tried,`); return; }
    const cookie = mine.join("; ");
    if (how.behind) {
      const out = await send("GET", how.behind), inn = await send("GET", how.behind, undefined, cookie);
      if (!refused(out)) say1("signin_needed", `GET ${how.behind} was answered ${out.status} to one who hadn't signed in,`);
      if (refused(inn)) say1("signin_needed", `GET ${how.behind} was answered ${inn.status} to one who had signed in,`);
    }
    // (signed in again, holding a cookie made up here under each of the session's names)
    const made = mine.map((c) => c.split("=")[0] + "=cb-made-up-" + "a".repeat(32));
    const second = await send("POST", how.path, right, made.join("; ")), theirs = pairs(second.set);
    if (second.status < 300 && made.some((c) => !theirs.some((t) => t.split("=")[0] === c.split("=")[0]) || theirs.includes(c))) say1("session_renewed", "a cookie held before signing in was kept as the session's,");
    if (theirs.some((c) => mine.includes(c))) say1("session_renewed", "two sign-ins were given the same session,");
    // (the session's cookies, held as every cookie a page is sent is: no page is drawn from a server that has a sign-in to
    // try, so these are the ones its pages would be given)
    const said = new Set();
    for (const c of [...first.set, ...second.set]) {
      const parts = String(c).split(";").map((x) => x.trim()), cookie = (parts[0] || "").split("=")[0] || "", same = (parts.slice(1).find((x) => /^samesite=/i.test(x)) || "").split("=")[1] || "";
      const what = (more = "") => `"${cookie}"${more}, set by the sign-in (POST ${how.path}),`;
      if (said.has(cookie)) continue;
      said.add(cookie);
      if (!parts.slice(1).some((x) => /^httponly$/i.test(x))) say1("cookies_httponly", what());
      if (!/^(strict|lax)$/i.test(same)) say1("cookies_samesite", what(` (${same ? `it says SameSite=${same}` : "no SameSite"})`));
      if (to.protocol === "https:" && !(parts.slice(1).some((x) => /^secure$/i.test(x)) && cookie.startsWith("__Host-"))) say1("cookies_secure", what());
    }
    for (const c of first.set) {
      if (!pairs([c]).length) continue;
      const age = /;\s*max-age=(\d+)/i.exec(c), until = /;\s*expires=([^;]+)/i.exec(c);
      const days = age ? Number(age[1]) / 86400 : until ? (Date.parse(until[1] || "") - Date.now()) / 86400000 : 0;
      if (days > 90) say1("session_ends", `the cookie ${c.split("=")[0]} lasts ${Math.round(days)} days,`);
    }
    if (how.out) {
      const bye = await send("POST", how.out, {}, cookie);
      if (!/"cookies"|"\*"/.test(bye.clear)) say1("signout_clears", `signing out (POST ${how.out}) said ${bye.clear ? `Clear-Site-Data: ${bye.clear}` : "no Clear-Site-Data"},`);
      if (how.behind && !refused(await send("GET", how.behind, undefined, cookie))) say1("signed_out_ends", `GET ${how.behind} was still answered to the session after it was signed out of,`);
    }
    if (want.has("scripts_same_signed_out")) {   // (each script of its page, asked with the session and without)
      const scripts = new Set();
      for (const at of new Set(["/", (plan.servers[s.name] || {}).ready || "/"])) {
        for (const page of [await send("GET", at, undefined, cookie), await send("GET", at)]) {
          for (const m of String(page.body).matchAll(/<script\b[^>]*\bsrc\s*=\s*["']?([^"'\s>]+)/gi)) {
            try { const u = new URL(m[1] || "", s.url); if (u.origin === to.origin) scripts.add(u.pathname + u.search); } catch { /* not an address */ }
          }
        }
      }
      for (const src of [...scripts].sort().slice(0, 40)) {
        const inn = await send("GET", src, undefined, cookie), out = await send("GET", src);
        if (inn.status === 200 && inn.body !== out.body) say1("scripts_same_signed_out", `GET ${src} was ${out.status === 200 ? "another script" : `answered ${out.status}`} without the session,`);
      }
    }
    if (want.has("session_unguessable")) {
      // (the cookies the sign-in sets anew: each one's value at the second sign-in isn't its value at the first)
      const fresh = mine.filter((c) => { const n = c.split("=")[0]; return !theirs.includes(c) && theirs.some((t) => t.split("=")[0] === n); });
      for (const c of fresh) {
        const name = c.split("=")[0] || "", value = c.slice(name.length + 1);
        const kinds = (/[0-9]/.test(value) ? 10 : 0) + (/[a-z]/.test(value) ? 26 : 0) + (/[A-Z]/.test(value) ? 26 : 0) + (/[^0-9A-Za-z]/.test(value) ? 2 : 0);
        const each = /^[0-9a-f]+$/i.test(value) ? 16 : Math.max(2, kinds), bits = Math.floor(value.length * Math.log2(each));
        if (bits < 128) say1("session_unguessable", `the cookie ${name} holds ${bits} bits at most (${value.length} characters of ${each} kinds),`);
      }
      if (how.behind && fresh.length) {
        const turn = (/** @type {string} */ c) => { const n = c.split("=")[0] || "", v = c.slice(n.length + 1), last = v.slice(-1); return `${n}=${v.slice(0, -1)}${last === "a" ? "b" : "a"}`; };
        const changed = [...mine.filter((c) => !fresh.includes(c)), ...fresh.map(turn)].join("; ");
        const got = await send("GET", how.behind, undefined, changed);
        if (!refused(got)) say1("session_unguessable", `GET ${how.behind} was answered ${got.status} to a session with a character of it changed,`);
      }
    }
    if (want.has("wrong_passwords_held")) {
      let held = false;
      const began = Date.now();
      for (let n = 1; n <= 20 && !held; n++) {
        const r = await send("POST", how.path, wrong);
        if (r.status < 300) { say("wrong_passwords_held", "a wrong sign-in was let in,", label); held = true; }
        else if (r.status === 429 || r.status === 423 || (n >= 3 && (Date.now() - began) / n >= 900)) held = true;
      }
      if (!held) say("wrong_passwords_held", "20 wrong sign-ins one after another were each answered at once,", label);
    }
    if (want.has("no_default_accounts")) {
      // (the sign-in's fields: the one that names who, the one that's the password; tried after the rest, so wrong
      // sign-ins being held back answers these as refused too)
      const keys = Object.keys(right), who = keys.find((k) => /user|name|login|email|account/i.test(k) && !/pass/i.test(k)), word = keys.find((k) => /pass|secret|pin|code/i.test(k));
      const PAIRS = [["admin", "admin"], ["admin", "password"], ["admin", "1234"], ["admin", "12345678"], ["admin", "changeme"], ["admin", ""], ["root", "root"], ["root", "toor"], ["administrator", "administrator"], ["user", "user"], ["guest", "guest"], ["test", "test"]];
      const tries = word ? (who ? PAIRS : [...new Set(PAIRS.map(([, w]) => w))].map((w) => [null, w])) : [];
      for (const [name, pass] of tries) {
        // (word: there, as tries is empty without one)
        const body = { ...right, [/** @type {string} */ (word)]: pass, ...(who ? { [who]: name } : {}) };
        if (JSON.stringify(body) === JSON.stringify(right)) continue;   // (the plan's own: its test account)
        const r = await send("POST", how.path, body);
        if (r.status < 300 && pairs(r.set).length) say1("no_default_accounts", `signing in as ${who ? `${name}/` : "the password "}${pass || "(none)"} was let in,`);
      }
    }
    // (what was sent as a secret — each field of the sign-in's whose name says so, right and wrong — and the sessions
    // made: looked for in each answer, in what the server printed, and in the logs it kept of its requests)
    if (want.has("secrets_unsaid")) {
      const typed = [...new Set([right, wrong].flatMap((b) => Object.entries(b).filter(([k, v]) => /pass|secret|token|key|code|pin/i.test(k) && typeof v === "string" && v.length >= 6).map(([, v]) => v)))];
      const sessions = [...new Set([...mine, ...theirs].map((c) => c.slice(c.indexOf("=") + 1)).filter((v) => v.length >= 12))];
      await new Promise((ok) => setTimeout(ok, 300));   // (what's printed behind an answer: a moment later)
      const places = /** @type {Array<[string, string]>} */ ([["what the server printed", s.said ? s.said() : ""]]);
      for (const [what, file] of /** @type {Array<[string, string | undefined]>} */ ([["the log of its writes", s.kept], ["the log of its door", s.door]])) { try { if (file) places.push([what, fs.readFileSync(file, "latin1")]); } catch { /* none kept */ } }
      const found = new Set();
      for (const [what, body] of answered) if (typed.some((v) => body.includes(v))) found.add(`the password sent to the sign-in was said back in the answer to ${what},`);
      for (const [where, text] of places) {
        if (typed.some((v) => text.includes(v))) found.add(`the password sent to the sign-in is in ${where},`);
        if (sessions.some((v) => text.includes(v))) found.add(`a session's cookie is in ${where},`);
      }
      for (const f of [...found].sort()) say("secrets_unsaid", f, label);
    }
  };
  // How a server drawn over HTTPS takes a connection (once for each such server of the plan, with the first page's):
  // asked by TLS sockets of this file's own, which offer what a browser no longer does (TLS 1.0 and 1.1, RSA's key
  // exchange) to see it refused, then look at the certificate the server hands a browser. A version this computer's
  // OpenSSL can't offer at all is refused by it before it's sent: nothing found, as nothing could be.
  const sealed = new Set();
  const WEAK_SIGNED = /** @type {Array<[string, string]>} */ ([["MD5", "2a864886f70d010104"], ["SHA-1", "2a864886f70d010105"], ["SHA-1", "2a8648ce3d0401"], ["SHA-1", "2a8648ce380403"], ["MD2", "2a864886f70d010102"]]);
  const askTls = async (/** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    for (const s of Object.values(servers)) {
      const to = new URL(s.url);
      if (to.protocol !== "https:" || sealed.has(s.name)) continue;
      sealed.add(s.name);
      /** @param {import("tls").ConnectionOptions} o @returns {Promise<{ version?: string | null, cipher?: string, cert?: import("crypto").X509Certificate, error?: string }>} */
      const hello = (o) => new Promise((ok) => {
        let over = false;
        const done = (/** @type {{ version?: string | null, cipher?: string, cert?: import("crypto").X509Certificate, error?: string }} */ got) => { if (!over) { over = true; sock.destroy(); ok(got); } };
        const sock = require("tls").connect({ host: to.hostname, port: Number(to.port), rejectUnauthorized: false, ALPNProtocols: ["http/1.1"], ...o },
          () => done({ version: sock.getProtocol(), cipher: (sock.getCipher() || {}).name || "", cert: sock.getPeerX509Certificate() }));
        sock.setTimeout(10000, () => done({ error: "no answer in 10 seconds" }));
        sock.on("error", (/** @type {NodeJS.ErrnoException} */ e) => done({ error: e.code || e.message }));
      });
      const bad = (/** @type {string} */ what) => say("tls_modern", `the server ${s.name}, which ${what},`, label);
      for (const v of /** @type {import("tls").SecureVersion[]} */ (["TLSv1", "TLSv1.1"])) {
        const got = await hello({ minVersion: v, maxVersion: v, ciphers: "DEFAULT@SECLEVEL=0" });
        if (got.version) bad(`took a connection over ${v === "TLSv1" ? "TLS 1.0" : "TLS 1.1"}`);
      }
      const rsa = await hello({ maxVersion: "TLSv1.2", ciphers: "AES128-GCM-SHA256:AES256-GCM-SHA384:AES128-SHA256:AES256-SHA256:AES128-SHA:AES256-SHA:DES-CBC3-SHA@SECLEVEL=0" });
      if (rsa.version) bad(`took ${rsa.cipher}, a key exchange without forward secrecy`);
      const got = await hello({});
      if (!got.version) { bad(`couldn't be reached over TLS 1.2 or 1.3 (${got.error})`); continue; }
      const c = got.cert;
      if (!c) { bad("handed over no certificate"); continue; }
      const key = c.publicKey.asymmetricKeyDetails || {}, type = c.publicKey.asymmetricKeyType || "";
      if (/^rsa/.test(type) && (key.modulusLength || 0) < 2048) bad(`has a certificate with an RSA key of ${key.modulusLength} bits (2048 at least)`);
      else if (type === "ec" && !["prime256v1", "secp384r1", "secp521r1"].includes(key.namedCurve || "")) bad(`has a certificate on the curve ${key.namedCurve} (P-256, P-384 or P-521)`);
      else if (!/^rsa/.test(type) && !["ec", "ed25519", "ed448"].includes(type)) bad(`has a certificate with a ${type} key`);
      const raw = c.raw.toString("hex");
      for (const [hash, oid] of WEAK_SIGNED) if (raw.includes("06" + (oid.length / 2).toString(16).padStart(2, "0") + oid)) { bad(`has a certificate signed with ${hash}`); break; }
      const from = Date.parse(c.validFrom), until = Date.parse(c.validTo);
      if ((until - from) / 86400000 > 398) bad(`has a certificate that lasts ${Math.round((until - from) / 86400000)} days (398 at most)`);
      if (until < Date.now()) bad(`has a certificate that ended ${c.validTo}`);
      const host = to.hostname.replace(/^\[|\]$/g, "");
      if (!(require("net").isIP(host) ? c.checkIP(host) : c.checkHost(host))) bad(`has a certificate that doesn't name ${host}, the address it was asked by`);
    }
  };
  // Whether a server falls back to plain HTTP (once for each server of the plan): one over HTTPS is asked in plain HTTP
  // at its own address, by a socket of this file's own, and may answer nothing (the handshake fails) or a redirect to
  // HTTPS, never a page; one over plain HTTP alone says why in its plan ("plain_http"). Asked by a loopback name (this
  // computer asking itself: nothing crosses the network) a page is allowed, and the server is asked again by a name
  // that isn't one (PLAIN_NAME, at the same address), which is held to the rule.
  const plainAsked = new Set(), PLAIN_NAME = "cb-lan-name.local";
  const loopbackName = (/** @type {string} */ host) => host === "localhost" || /^127\./.test(host) || host === "::1" || host === "[::1]";
  const askPlainOnce = (/** @type {URL} */ to, /** @type {string} */ host) => new Promise((ok) => {
    const parts = /** @type {Buffer[]} */ ([]); let n = 0;
    const sock = require("net").connect({ host: to.hostname, port: Number(to.port) }, () => sock.write(`GET / HTTP/1.1\r\nHost: ${host}\r\nConnection: close\r\n\r\n`));
    const done = () => { sock.destroy(); ok(Buffer.concat(parts).toString("latin1")); };
    sock.setTimeout(10000, done);
    sock.on("data", (/** @type {Buffer} */ d) => { if (n < 65536) { parts.push(d); n += d.length; } });
    sock.on("end", done); sock.on("close", done); sock.on("error", done);
  });
  // (what a plain HTTP answer is: null where there's none in HTTP — the connection is TLS's alone —, else its status,
  // where it sends the browser and whether that's a redirect to HTTPS)
  const plainAnswer = (/** @type {string} */ got) => {
    const m = /^HTTP\/\d(?:\.\d)? (\d{3})/.exec(got);
    const status = m && m[1];
    if (!status) return null;
    const head = got.slice(0, got.indexOf("\r\n\r\n") < 0 ? got.length : got.indexOf("\r\n\r\n"));
    const where = (/\r\nlocation:\s*(\S+)/i.exec(head) || [])[1] || "";
    return { status, where, sent_on: /^30[1278]$/.test(status) && /^https:\/\//i.test(where) };
  };
  const askPlain = async (/** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    for (const s of Object.values(servers)) {
      if (plainAsked.has(s.name)) continue;
      plainAsked.add(s.name);
      const to = new URL(s.url), why = (plan.servers[s.name] || {}).plain_http;
      if (to.protocol !== "https:") {
        if (typeof why !== "string" || !why.trim()) say("tls_only", `the server ${s.name}, which answers over plain HTTP alone and doesn't say why,`, label);
        continue;
      }
      let host = to.host, got = plainAnswer(await askPlainOnce(to, host));
      if (got && !got.sent_on && loopbackName(to.hostname)) {   // (this computer asking itself: asked again by another name)
        host = `${PLAIN_NAME}${to.port ? ":" + to.port : ""}`;
        got = plainAnswer(await askPlainOnce(to, host));
      }
      // (a page over plain HTTP by a network name, where the plan says why: "plain_page" — such as one that helps a
      // device trust the server's certificate, which it can't be asked over HTTPS for until it does)
      const page = (plan.servers[s.name] || {}).plain_page;
      if (got && !got.sent_on && host !== to.host && typeof page === "string" && page.trim()) continue;
      if (got && !got.sent_on) say("tls_only", `the server ${s.name}, which answered plain HTTP${host === to.host ? "" : ` by the name ${host}`} with ${got.status}${got.where ? ` (to ${got.where})` : ""} rather than a redirect to HTTPS,`, label);
    }
  };
  // What a server's answers give away of what serves it (once for each server of the plan, with the first page's):
  // asked by a socket of this file's own, since two of the asks are ones no browser sends. An answer not given at all
  // (the socket closed) gives nothing away.
  const quieted = new Set();
  const SOFTWARE = /\b(python|basehttp|simplehttp|cpython|werkzeug|gunicorn|uvicorn|waitress|tornado|aiohttp|flask|django|go-http|golang|nginx|apache|caddy|express|node\.?js|php|iis|jetty|tomcat)\b/i;
  const TRACES = /** @type {[RegExp, string][]} */ ([[/Traceback \(most recent call last\)/, "a Python traceback"], [/File "[^"\n]+", line \d+/, "a Python traceback's line"], [/goroutine \d+ \[/, "a Go stack"], [/\bpanic: /, "a Go panic"],
    [/\n\s+at .+\(?[^\s()]+:\d+:\d+\)?/, "a JavaScript stack"], [/Error code explanation/, "Python's stock error page"], [/<address>[^<]*(Apache|nginx)/i, "the web server's stock error page"]]);
  const askQuiet = async (/** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    for (const s of Object.values(servers)) {
      if (quieted.has(s.name)) continue;
      quieted.add(s.name);
      const way = wire(s.url), to = new URL(s.url), nope = "/cb-no-such-" + require("crypto").randomBytes(6).toString("hex");
      const raw = (/** @type {string} */ text) => new Promise((ok) => {
        const parts = /** @type {Buffer[]} */ ([]); let n = 0;
        const sock = way.connect({ host: to.hostname, port: Number(to.port) }, () => sock.write(text));
        const done = () => { sock.destroy(); ok(Buffer.concat(parts).toString("latin1")); };
        sock.setTimeout(10000, done);
        sock.on("data", (/** @type {Buffer} */ d) => { if (n < 1e6) { parts.push(d); n += d.length; } });
        sock.on("end", done); sock.on("close", done); sock.on("error", done);
      });
      const ask = (/** @type {string} */ line, body = "") => raw(`${line}\r\nHost: ${to.host}\r\nConnection: close\r\n${body ? `Content-Type: application/json\r\nContent-Length: ${body.length}\r\n` : ""}\r\n${body}`);
      const asks = /** @type {[string, () => Promise<string>][]} */ ([["the server's first page", () => ask("GET / HTTP/1.1")], ["an address that's no route", () => ask(`GET ${nope} HTTP/1.1`)], ["a method there's none of (BREW)", () => ask("BREW / HTTP/1.1")],
        ["a body that isn't JSON, sent to no route", () => ask(`POST ${nope} HTTP/1.1`, "{bad")], ["an address that can't be read (%zz)", () => ask("GET /%zz HTTP/1.1")], ["a first line that isn't HTTP", () => raw("CB-NOT-HTTP\r\n\r\n")]]);
      const named = new Set(), plain = new Set();
      for (const [what, send] of asks) {
        const got = await send(), cut = got.indexOf("\r\n\r\n"), head = cut < 0 ? got : got.slice(0, cut), body = cut < 0 ? "" : got.slice(cut + 4);
        if (want.has("software_unnamed")) for (const line of head.split("\r\n").slice(1)) {
          const m = /^([^:]+):\s*(.*)$/.exec(line);
          if (!m) continue;
          const name = (m[1] || "").toLowerCase(), value = (m[2] || "").trim();
          if (name === "server" && value && (/[\d/]/.test(value) || SOFTWARE.test(value))) named.add(`Server: ${value}`);
          if (name === "x-powered-by" || name === "x-aspnet-version" || name === "x-runtime") named.add(`${m[1]}: ${value}`);
        }
        if (want.has("errors_stay_plain") && !what.startsWith("the server's first")) for (const [re, trace] of TRACES) if (re.test(body)) { plain.add(`${what} (${trace})`); break; }
      }
      for (const n of [...named].sort()) say("software_unnamed", `the server ${s.name}, whose answers say ${n},`, label);
      for (const n of [...plain].sort()) say("errors_stay_plain", `${s.name} asked for ${n}`, label);
    }
  };
  // What a server answers that it never should (once for each server of the plan, with the first page that has it): what
  // it's made from, a folder's list of files, the addresses of docs, debug and monitoring that frameworks leave open,
  // and JSON as script. Asked as the page's own browser would, where the page is; an address the plan says is meant
  // ("exposed": {address: why}) is let be.
  const exposedOf = new Set();
  const PLACES = /** @type {[string, RegExp][]} */ ([["/.git/HEAD", /^(?:ref: |[0-9a-f]{40}\s*$)/], ["/.git/config", /\[core\]/], ["/.svn/entries", /^(?:\d+|dir)\s*$/m], ["/.svn/wc.db", /^SQLite format/],
    ["/.hg/requires", /\b(?:revlogv1|store|fncache)\b/], ["/.env", /^\s*[A-Z_][A-Z0-9_]*\s*=/m], ["/.DS_Store", /^\u0000\u0000\u0000\u0001Bud1/], ["/.htpasswd", /^[^:\s]+:\$/m]]);
  const KEPT = /\.(?:py|go|rb|php|sh|toml|ya?ml|cfg|ini|conf|env|lock|mod|sum|sql|pem|key|properties)$|(?:^|\/)(?:Dockerfile|Makefile|requirements[^/]*\.txt|package(?:-lock)?\.json|composer\.json)$/;
  const DEV = ["/docs", "/redoc", "/swagger", "/swagger-ui", "/swagger-ui.html", "/swagger.json", "/openapi.json", "/api-docs", "/graphiql", "/metrics", "/debug", "/debug/pprof/", "/debug/vars",
    "/_debug", "/__debug__/", "/actuator", "/actuator/env", "/server-status", "/server-info", "/phpinfo.php", "/console", "/_profiler", "/trace.axd", "/elmah.axd"];
  const LISTING = [/<title>\s*Index of /i, /<h1>\s*Index of /i, /Directory listing for /i, /^<pre>\s*<a href=/m, /<ul id="files">/i];
  const askExposed = async (/** @type {Job} */ job, /** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    const s = servers[job.server];
    if (!s || exposedOf.has(s.name)) return;
    exposedOf.add(s.name);
    const meant = new Set(Object.keys(s.spec.exposed && typeof s.spec.exposed === "object" ? s.spec.exposed : {}));
    const own = new Set([...routesOf(s.spec, root), ...jobs.filter((j) => j.server === s.name).map((j) => new URL(j.path || "/", "http://x").pathname)]);
    const { ctx, p } = await fresh(job, servers);
    const at = /^https?:$/.test(new URL(p.url()).protocol) ? new URL(p.url()).origin : s.url;
    const get = (/** @type {string} */ target) => ctx.request.get(at + target, { maxRedirects: 0, failOnStatusCode: false, timeout: 15000 })
      .then(async (/** @type {Pw} */ res) => ({ status: res.status(), type: String(res.headers()["content-type"] || ""), body: (await res.body().catch(() => Buffer.alloc(0))).toString("latin1") }), () => ({ status: 0, type: "", body: "" }));
    const plain = (/** @type {string} */ text) => text.replace(/\b(?:nonce|integrity)="[^"]*"/g, "");
    try {
      await p.waitForTimeout(Math.min(live, 3000));
      const loaded = /** @type {Array<[string, string]>} */ (await p.evaluate(() => performance.getEntriesByType("resource").map((e) => [e.name, /** @type {PerformanceResourceTiming} */ (e).initiatorType])).catch(() => []));
      const mine = loaded.filter(([u]) => { try { return new URL(u).origin === at; } catch { return false; } }).map(([u, kind]) => /** @type {[URL, string]} */ ([new URL(u), kind]));
      if (want.has("source_not_served")) {
        for (const [where, shape] of PLACES) {
          if (meant.has(where)) continue;
          const got = await get(where);
          if (got.status === 200 && shape.test(got.body) && !/^\s*<(?:!doctype|html)/i.test(got.body)) say("source_not_served", `GET ${where}`, label);
        }
        /** @type {string[]} */
        let files = [];
        try { files = require("child_process").execFileSync("git", ["ls-files"], { cwd: root, encoding: "utf8", timeout: 30000 }).split("\n"); } catch { /* not a checkout */ }
        const picked = files.filter((f) => KEPT.test(f)).sort((a, b) => a.split("/").length - b.split("/").length || a.localeCompare(b)).slice(0, 40);
        const asked = new Set();
        for (const file of picked) {
          let head = "";
          try { head = fs.readFileSync(path.join(root, file), "latin1").replace(/\s+/g, " ").trim().slice(0, 64); } catch { continue; }
          if (head.length < 20) continue;
          for (const where of ["/" + file, "/" + path.basename(file)]) {
            if (asked.has(where) || meant.has(where) || own.has(where)) continue;
            asked.add(where);
            const got = await get(where);
            if (got.status === 200 && got.body.replace(/\s+/g, " ").includes(head)) say("source_not_served", `GET ${where} (the project's ${file})`, label);
          }
        }
      }
      if (want.has("no_listings")) {
        const folders = new Set();
        for (const [u] of mine) { const parts = u.pathname.split("/").slice(1, -1); for (let n = 1; n <= parts.length; n++) folders.add("/" + parts.slice(0, n).join("/") + "/"); }
        for (const folder of [...folders].sort().slice(0, 20)) {
          if (meant.has(folder)) continue;
          for (const where of [folder, folder.slice(0, -1)]) {
            const got = await get(where);
            if (got.status === 200 && LISTING.some((re) => re.test(got.body))) { say("no_listings", `GET ${where}`, label); break; }
          }
        }
      }
      if (want.has("no_dev_endpoints")) {
        const none = await get("/cb-no-such-" + require("crypto").randomBytes(6).toString("hex"));
        for (const where of DEV) {
          if (meant.has(where) || own.has(where)) continue;
          const got = await get(where);
          if (got.status === 200 && !(none.status === 200 && plain(none.body) === plain(got.body))) say("no_dev_endpoints", `GET ${where}${got.type ? ` (${got.type.split(";")[0]})` : ""}`, label);
        }
      }
      if (want.has("no_jsonp")) {
        for (const [u] of mine.filter(([, kind]) => kind === "fetch" || kind === "xmlhttprequest").slice(0, 30)) {
          const where = u.pathname + u.search, first = await get(where);
          if (first.status !== 200 || !/json/i.test(first.type)) continue;
          const join = u.search ? "&" : "?", got = await get(`${where}${join}callback=cbjsonp&jsonp=cbjsonp`);
          if (got.status === 200 && (/javascript|ecmascript/i.test(got.type) || /^\s*(?:\/\*\*\/\s*)?cbjsonp\s*\(/.test(got.body))) say("no_jsonp", `GET ${where}${join}callback=cbjsonp`, label);
        }
      }
    } finally { await ctx.close(); }
  };
  // Whether a server holds how often one client asks (once for each server, the last ask of its page: it leaves that
  // address slowed for a while): the page's own address asked over and over by this file's own requests, AT_ONCE at a
  // time (a few: more than a server's waiting connections would only be left unanswered), until one is answered 429.
  // A server's limit is a burst and so many more a second after, so what it lets through grows with the time the asking
  // takes: it's said only once it has answered more than FLOOD and PACE for each second since the first ask — more than
  // a burst of FLOOD and PACE a second could let by, however fast or slow this machine asks. (A count alone, on a busy
  // machine asking slowly, gave a sound limit the time to let every one by.) Never longer than SPAN seconds: a machine
  // that can't ask faster than PACE a second for that long can't tell, and that's said as the page not being checked,
  // never as a pass or a finding.
  const flooded = new Set(), FLOOD = 1500, PACE = 60, SPAN = 90, AT_ONCE = 4;
  const askFlood = async (/** @type {Job} */ job, /** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    const s = servers[job.server];
    if (!s || flooded.has(s.name)) return;
    flooded.add(s.name);
    const way = wire(s.url), where = new URL(job.path || "/", "http://x").pathname;
    const agent = new way.http.Agent({ keepAlive: true, maxSockets: AT_ONCE, ...way.trust });
    const ask = () => new Promise((ok) => {
      const req = way.http.get(s.url + where, { agent, timeout: 15000 }, (/** @type {import("http").IncomingMessage} */ res) => { res.resume(); res.on("end", () => ok(res.statusCode)); res.on("error", () => ok(0)); });
      req.on("timeout", () => { req.destroy(); ok(0); });
      req.on("error", () => ok(0));
    });
    try {
      const began = Date.now(), took = () => (Date.now() - began) / 1000;
      let sent = 0, slowed = false;
      while (!slowed && sent <= FLOOD + PACE * took() && took() < SPAN) {
        const got = await Promise.all(Array.from({ length: AT_ONCE }, ask));
        sent += got.length;
        slowed = got.includes(429);
      }
      const secs = took();
      if (!slowed && sent > FLOOD + PACE * secs) say("calls_limited", `the server ${s.name}, asked GET ${where} ${sent} times over in ${Math.ceil(secs)} seconds,`, label);
      else if (!slowed) throw new Error(`calls_limited couldn't tell: the server ${s.name} was asked GET ${where} only ${(sent / secs).toFixed(0)} times a second (${sent} in ${Math.round(secs)} seconds), no faster than a server may let one client ask (${FLOOD} at once and ${PACE} a second after): the machine was too busy to ask faster`);
    } finally { agent.destroy(); }
  };
  // Whether a server takes its pages' reports (once for each server, with its first page's): a copy of the page is
  // made to break a rule its policy stops (a picture asked of another address), and its browser's own report of it
  // is heard going to the server and answered. (A page with no policy sends none: said here too, as csp_one says why)
  const reportedTo = new Set();
  const askReports = async (/** @type {Job} */ job, /** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    const s = servers[job.server];
    if (!s || reportedTo.has(s.name)) return;
    reportedTo.add(s.name);
    const { ctx, p } = await fresh(job, servers);
    try {
      if (!/^https?:$/.test(new URL(p.url()).protocol)) return;
      const to = new URL(p.url()).origin + REPORTS;
      // (over HTTPS the browser reports by the Reporting API alone, report-uri silenced: sent by the browser itself, not
      // the page, so it's heard of from Chromium's own account of its reports — delivered is the server's 2xx)
      const api = new URL(p.url()).protocol === "https:" ? await ctx.newCDPSession(p).catch(() => null) : null;
      // (over HTTPS the browser reports by the Reporting API alone, report-uri silenced, and sends what it's queued when
      // it chooses: a headless shell may hold it past any wait. So it's heard of from Chromium's own account of its
      // reports — queued for the server, or sent — and the server is then sent that report as the browser would send
      // it, to the address its Reporting-Endpoints names, to see it taken)
      const answer = api ? new Promise((ok) => {
        const late = setTimeout(() => ok(null), 20000);
        const heard = (/** @type {Record<string, any>} */ e) => {
          const r = e.report || {};
          if (r.type !== "csp-violation" || !String(JSON.stringify(r.body || {})).includes(REPORT_MARK)) return;
          clearTimeout(late);
          ok(r.status === "Success" ? 204 : { queued: r });
        };
        api.on("Network.reportingApiReportAdded", heard);
        api.on("Network.reportingApiReportUpdated", heard);
      }) : p.waitForResponse((/** @type {Pw} */ r) => r.request().method() === "POST" && r.url().split("?")[0] === to, { timeout: 8000 }).then((/** @type {Pw} */ r) => r.status(), () => null);
      if (api) await api.send("Network.enableReportingApi", { enable: true }).catch(() => {});   // (before the rule's broken: its first word isn't missed)
      await p.evaluate((/** @type {string} */ mark) => { new Image().src = `http://127.0.0.1:9/${mark}.png`; }, REPORT_MARK);
      let status = await answer;
      if (status && typeof status === "object") {
        const r = status.queued, at = new URL(p.url()).origin;
        const where = await ctx.request.get(p.url(), { maxRedirects: 0, failOnStatusCode: false, timeout: 15000 }).then((/** @type {Pw} */ res) => res.headers()["reporting-endpoints"] || "", () => "");
        const named = (/csp="([^"]+)"/.exec(where) || [])[1] || "";
        const sent = named ? new URL(named, at).href : to;
        status = await ctx.request.post(sent, { headers: { "Content-Type": "application/reports+json", Origin: at }, maxRedirects: 0, failOnStatusCode: false, timeout: 15000,
          data: JSON.stringify([{ type: r.type, age: 0, url: r.initiatorUrl || p.url(), user_agent: "", body: r.body || {} }]) }).then((/** @type {Pw} */ res) => res.status(), () => null);
        if (status === null) { say("reports_arrive", `the server ${s.name}, whose page broke a rule (a picture asked of another address) and whose browser queued its report for ${sent}, where nothing answered it,`, label); return; }
      }
      if (status === null) say("reports_arrive", `the server ${s.name}, whose page broke a rule (a picture asked of another address) and no report of it was sent to ${REPORTS} and answered,`, label);
      else if (status !== 200 && status !== 204) say("reports_arrive", `the server ${s.name}, which answered its browser's report of a rule broken (${REPORTS}) with ${status},`, label);
    } finally { await ctx.close(); }
  };
  // What a server does with input it can't read (once for each server with a table, with its first page's): sent
  // by a socket of this file's own, as it's written (a browser would tidy some of it), with the page's cookies and
  // the headers of the page's own requests that are its own (x-…: its token), so it's the code behind the door and
  // the sign-in that reads it. Only what can't be acted on is sent to a route that changes something: a body that
  // can't be read at all (never one of the wrong fields, which a route could take for an order), only where the
  // route needs a field of its body (one that needs none could act with no body read), and never to a route whose
  // body is its handler's own bytes ("any": an upload would be made of it).
  const malformed = new Set();
  const askMalformed = async (/** @type {Job} */ job, /** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    const s = servers[job.server];
    if (!s || malformed.has(s.name) || !want.has("malformed_no_fault")) return;
    malformed.add(s.name);
    if (!s.table) return;
    const { ctx, p } = await fresh(job, servers);
    try {
      if (!/^https?:$/.test(new URL(p.url()).protocol)) return;
      const at = new URL(p.url()), own = /** @type {Record<string, string>} */ ({});
      p.on("request", (/** @type {Pw} */ r) => { if (new URL(r.url()).origin === at.origin) for (const [k, v] of Object.entries(r.headers())) if (/^x-/i.test(k)) own[k] = v; });
      await p.reload(SHOWN).catch(() => {});
      await p.waitForTimeout(Math.min(live, 3000));
      const cookie = (await ctx.cookies(at.origin).catch(() => [])).map((/** @type {{ name: string, value: string }} */ c) => `${c.name}=${c.value}`).join("; ");
      const way = wire(at);
      /** @param {string} method @param {string} target @param {string | Buffer} [body] @param {string} [length] @returns {Promise<{ status: number, body: string }>} */
      const send = (method, target, body, length) => new Promise((ok) => {
        const parts = /** @type {Buffer[]} */ ([]); let n = 0, over = false;
        const head = [`${method} ${target} HTTP/1.1`, `Host: ${at.host}`, `Origin: ${at.origin}`, "Sec-Fetch-Site: same-origin", "Connection: close", ...(cookie ? [`Cookie: ${cookie}`] : []), ...Object.entries(own).map(([k, v]) => `${k}: ${v}`),
          ...(body === undefined ? [] : ["Content-Type: application/json", `Content-Length: ${length === undefined ? body.length : length}`])].join("\r\n") + "\r\n\r\n";
        const sock = way.connect({ host: at.hostname, port: Number(at.port) }, () => { sock.write(head, "latin1"); if (body !== undefined) sock.write(body); });
        const done = () => { if (over) return; over = true; sock.destroy(); const got = Buffer.concat(parts).toString("latin1"), m = /^HTTP\/1\.[01] (\d{3})/.exec(got); ok({ status: m ? Number(m[1]) : 0, body: got }); };
        sock.setTimeout(15000, done);
        sock.on("data", (/** @type {Buffer} */ d) => { if (n < 1e6) { parts.push(d); n += d.length; } });
        sock.on("end", done); sock.on("close", done); sock.on("error", done);
      });
      let asked = 0;
      /** @param {string} what @param {string} method @param {string} target @param {string | Buffer} [body] @param {string} [length] */
      const ask = async (what, method, target, body, length) => {
        const got = await send(method, target, body, length);
        asked++;
        const trace = TRACES.find(([re]) => re.test(got.body));
        if (!got.status) say("malformed_no_fault", `${what} (no answer)`, label);
        else if (got.status >= 500) say("malformed_no_fault", `${what} (answered ${got.status})`, label);
        else if (trace) say("malformed_no_fault", `${what} (answered ${got.status}, with ${trace[1]})`, label);
      };
      const WORDS = [["words", "cb-words"], ["a number with no end", "1e999"], ["a number 400 digits long", "9".repeat(400)], ["bytes that are no text", "%ff%fe"], ["a NUL", "a%00b"], ["an escape that's none", "%zz"]];
      const BODIES = [["a body that isn't JSON", Buffer.from("{bad")], ["a body that isn't text", Buffer.from([0xff, 0xfe, 0x7b, 0x7d])], ["a body nested 20000 deep", Buffer.from("[".repeat(20000))], ["a body that's a word, not fields", Buffer.from("\"cb\"")]];
      let lengths = false;
      for (const route of s.table) {
        if (route.under) continue;
        const needed = route.query.filter((f) => f.needed).map((f) => `${encodeURIComponent(f.name)}=1`);
        const target = (/** @type {string} */ extra = "") => route.path + (needed.length || extra ? "?" + [...needed, ...(extra ? [extra] : [])].join("&") : "");
        if (SAFE.includes(route.method)) {
          for (const f of route.query) {
            const rest = route.query.filter((g) => g.needed && g.name !== f.name).map((g) => `${encodeURIComponent(g.name)}=1`), name = encodeURIComponent(f.name);
            const to = (/** @type {string} */ v) => route.path + "?" + [...rest, v].join("&");
            for (const [how, v] of WORDS) await ask(`${route.key} sent ${how} for ${f.name}`, route.method, to(`${name}=${v}`));
            await ask(`${route.key} sent ${f.name} twice`, route.method, to(`${name}=1&${name}=2`));
          }
        } else if (Array.isArray(route.body) && route.body.some((f) => f.needed) && route.max >= 20000) {   // (a route that needs a field of its body: with none it can read, it has nothing to act on)
          for (const [how, body] of BODIES) await ask(`${route.key} sent ${how}`, route.method, target(), body);
          if (!lengths) {   // (once: it's the server's own reading of a request, the same for every route)
            lengths = true;
            await ask(`${route.key} sent a Content-Length that's no number`, route.method, target(), Buffer.from("{}"), "cb");
            await ask(`${route.key} sent a Content-Length below nothing`, route.method, target(), Buffer.from("{}"), "-1");
          }
        }
      }
      doorOf.set(label, { ...(doorOf.get(label) || {}), malformed: asked });
    } finally { await ctx.close(); }
  };
  // Whether a server can be held by senders that send nothing (once for each server of the plan, with the first
  // page's): sockets of this file's own, each sending less than a request, and more connections than the server
  // says it holds. All at once, so it takes as long as the server's patience and no longer.
  const limited = new Set();
  const askLimits = async (/** @type {Job} */ job, /** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    {
      const s = servers[job.server];
      if (!s || limited.has(s.name)) return;
      limited.add(s.name);
      // (where the server's page really is: a server may hand its first address on to another, as one that redirects does)
      let to = new URL(s.url);
      const { ctx, p } = await fresh(job, servers);
      try { if (/^https?:$/.test(new URL(p.url()).protocol)) to = new URL(p.url()); } finally { await ctx.close(); }
      const net = require("net"), way = wire(to);
      const patience = Number(s.spec.patience) > 0 ? Number(s.spec.patience) : 10, most = Number(s.spec.connections) > 0 ? Number(s.spec.connections) : 256;
      // (a connection of its own: what it's sent first, a byte more each second where ``drip``; how long till the server ended it or answered — null: neither, in the time)
      const held = (/** @type {string | Buffer} */ first, /** @type {boolean} */ drip, /** @type {number} */ within) => new Promise((ok) => {
        const start = Date.now(); let over = false, timer = /** @type {ReturnType<typeof setInterval>|undefined} */ (undefined);
        const sock = way.connect({ host: to.hostname, port: Number(to.port) }, () => { if (first) sock.write(first); if (drip) timer = setInterval(() => { if (!sock.destroyed) sock.write("a"); }, 1000); });
        const done = (/** @type {number | null} */ took) => { if (over) return; over = true; clearInterval(timer); clearTimeout(late); sock.destroy(); ok(took); };
        const late = setTimeout(() => done(null), within * 1000);   // (its whole time, not time since it last sent: a byte each second would never run out)
        sock.on("data", () => done((Date.now() - start) / 1000)); sock.on("end", () => done((Date.now() - start) / 1000)); sock.on("close", () => done((Date.now() - start) / 1000)); sock.on("error", () => done((Date.now() - start) / 1000));
      });
      const slow = async () => {
        if (!want.has("slow_senders_dropped")) return;
        const within = patience + 5;
        const tries = [["that sent nothing", held("", false, within)], ["whose request's head came a byte at a time", held(`GET / HTTP/1.1\r\nHost: ${to.host}\r\nX-Slow: `, true, within)],
          ["whose request's body stopped arriving", held(`POST / HTTP/1.1\r\nHost: ${to.host}\r\nContent-Type: application/json\r\nContent-Length: 1000\r\n\r\n{"a":`, false, within)]];
        for (const [what, took] of tries) if (await took === null) say("slow_senders_dropped", `the server ${s.name}, which still held a connection ${what} after ${within} seconds,`, label);
      };
      const capped = async () => {
        if (!want.has("connections_capped")) return;
        /** @type {import("net").Socket[]} */
        const socks = [];
        const open = new Set();
        await Promise.all(Array.from({ length: most + 20 }, () => new Promise((ok) => {
          const sock = net.connect({ host: to.hostname, port: Number(to.port) }, () => { open.add(sock); ok(undefined); });
          socks.push(sock); setTimeout(ok, 5000);   // (one that neither connects nor fails: not waited for)
          sock.on("data", () => {}); sock.on("end", () => open.delete(sock)); sock.on("close", () => { open.delete(sock); ok(undefined); }); sock.on("error", () => { open.delete(sock); ok(undefined); });
        })));
        // (the ones past its most: closed as the server gets to them — waited for a moment, well inside its patience)
        for (let waited = 0; open.size > most && waited < Math.min(5000, patience * 500); waited += 250) await new Promise((ok) => setTimeout(ok, 250));
        const n = open.size;
        for (const sock of socks) sock.destroy();
        if (n > most) say("connections_capped", `the server ${s.name}, which held ${n} connections at once (its most: ${most}),`, label);
        const back = await new Promise((ok) => {
          const end = Date.now() + 8000;
          const again = () => { const req = way.http.get({ host: to.hostname, port: to.port, path: "/", headers: { Host: to.host }, timeout: 3000, ...way.trust }, (/** @type {import("http").IncomingMessage} */ res) => { res.resume(); ok(true); }); req.on("timeout", () => req.destroy()); req.on("error", () => (Date.now() < end ? setTimeout(again, 300) : ok(false))); };
          again();
        });
        if (!back) say("connections_capped", `the server ${s.name}, which stopped answering after ${most + 20} connections were opened and closed,`, label);
      };
      await slow();   // (one after the other: the connections of the second would be counted against the first's)
      await capped();
    }
  };
  // Whether a secret a server keeps is its own user's alone (after each page of it, each file said once): every
  // file under its temp folder that holds a secret — by its name (token, secret, password, a key) or by what's in
  // it (a private key, a long value given to a name that says it's one) — and that another user of the computer
  // could read: by its own mode, through folders that let them in. (The folder a server makes itself at the top of
  // its temp folder stands for wherever it keeps things in real use, so that folder's own mode isn't counted.) One
  // that's meant is declared with why: the plan's "readable_secrets": {"<the end of its path>": "<why>"}. Not on
  // Windows, where a file's mode says nothing of it.
  const exposed = new Set();
  const SECRET_NAME = /(?:^|[-_.])(?:tokens?|secrets?|passwords?|passwd|credentials?|private)(?:$|[-_.])|\.(?:key|pem)$|(?:^|[-_.])key(?:s)?\.json$/i;
  const SECRET_IN = [/-----BEGIN [A-Z ]*PRIVATE KEY-----/, /["']?[\w-]*(?:password|passwd|secret|token|api[_-]?key|private[_-]?key)[\w-]*["']?\s*[:=]\s*["']?(?![/.~])[A-Za-z0-9+/=_-]{24,}/i];
  const holdsSecret = (/** @type {string} */ full, /** @type {string} */ name, /** @type {number} */ size) => {
    if (!size || size > 1 << 20) return "";
    let text = "";
    try { text = fs.readFileSync(full, "latin1"); } catch { return ""; }
    if (text.slice(0, 4000).includes("\0")) return "";
    if (SECRET_IN.some((shape) => shape.test(text))) return "by what's in it";
    return SECRET_NAME.test(name) && /\S{16,}/.test(text) ? "by its name" : "";
  };
  const askKept = (/** @type {Job} */ job, /** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    const s = servers[job.server];
    if (!s || !s.tmp || !want.has("secrets_owner_only") || process.platform === "win32") return;
    const meant = Object.keys(plan.readable_secrets && typeof plan.readable_secrets === "object" ? plan.readable_secrets : {});
    const walk = (/** @type {string} */ dir, /** @type {boolean} */ group, /** @type {boolean} */ other, /** @type {number} */ depth) => {
      let names = [];
      try { names = fs.readdirSync(dir, { withFileTypes: true }); } catch { return; }
      for (const d of names) {
        const full = path.join(dir, d.name);
        let st;
        try { st = fs.lstatSync(full); } catch { continue; }
        if (st.isSymbolicLink() || d.name === ".git" || d.name === "node_modules") continue;
        if (st.isDirectory()) { if (depth < 12 && (group || other)) walk(full, group && (!depth || !!(st.mode & 0o010)), other && (!depth || !!(st.mode & 0o001)), depth + 1); continue; }
        const who = [group && st.mode & 0o040 ? "its group" : "", other && st.mode & 0o004 ? "every user of the computer" : ""].filter(Boolean);
        if (!who.length || exposed.has(full) || exposed.size >= 200) continue;
        const how = holdsSecret(full, d.name, st.size);
        if (!how) continue;
        exposed.add(full);
        const said = tidy(full, s, root);
        if (meant.some((end) => said === end || said.endsWith("/" + String(end).replace(/^\/+/, "")))) continue;
        say("secrets_owner_only", `${said}, which holds a secret (${how}) and ${who.join(" and ")} can read (its mode: ${(st.mode & 0o777).toString(8).padStart(3, "0")}),`, label);
      }
    };
    walk(s.tmp, true, true, 0);
  };
  const tried = new Set();
  const askTable = async (/** @type {Job} */ job, /** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    const s = servers[job.server];
    if (!s || tried.has(s.name) || !["undeclared_refused", "limits_held", "repeats_refused", "outside_files_kept", "no_fetch_on_read", "no_command_on_read", "no_open_redirect", "text_stays_text"].some((c) => want.has(c))) return;
    tried.add(s.name);
    if (!s.table) return;   // (a server with no table: nothing declared to hold it to — the routes' own checks say where a table's door goes untried)
    const { ctx, p } = await fresh(job, servers);
    const at = /^https?:$/.test(new URL(p.url()).protocol) ? new URL(p.url()).origin : s.url;
    const count = { tried: 0, refused: 0 };
    /** @param {string} check @param {string} what @param {string} method @param {string} target @param {string} [body] */
    const ask = async (check, what, method, target, body) => {
      if (!want.has(check)) return;
      const res = await ctx.request.fetch(at + target, { method, ...(body === undefined ? {} : { data: body, headers: { "Content-Type": "application/json" } }), maxRedirects: 0, failOnStatusCode: false, timeout: 15000 }).catch(() => null);
      const status = res ? res.status() : 0;
      count.tried++;
      if (status >= 400 && status < 500) count.refused++;
      else say(check, `${what} (${status ? `answered ${status}` : "no answer"})`, label);
    };
    try {
      // (sent as the page sends its own requests: with the headers of its own that it puts on them — x-…, its
      // token — so what's sent reaches the code behind them, not only the refusal in front)
      const own = /** @type {Record<string, string>} */ ({});
      if (["outside_files_kept", "no_fetch_on_read", "no_command_on_read", "no_open_redirect", "text_stays_text"].some((c) => want.has(c)) && /^https?:$/.test(new URL(p.url()).protocol)) {
        p.on("request", (/** @type {Pw} */ r) => { if (new URL(r.url()).origin === at) for (const [k, v] of Object.entries(r.headers())) if (/^x-/i.test(k)) own[k] = v; });
        await p.reload(SHOWN).catch(() => {});
        await p.waitForTimeout(Math.min(live, 3000));
      }
      await reach(s, at, ctx, label, count, own);
      await ask("undeclared_refused", "GET /cb-not-a-route", "GET", "/cb-not-a-route");
      for (const route of s.table) {
        if (route.under) continue;   // (everything under an address: what's a file of it is the server's to say)
        if (want.has("repeats_refused")) {   // (a field sent twice, each time a value that fits: refused, so no handler picks one)
          const f = SAFE.includes(route.method) ? route.query[0] : Array.isArray(route.body) ? route.body[0] : null;
          if (f && !/^list of /.test(f.kind)) {
            const v = fitting(f.kind), q = asking(route, { [f.name]: v });
            if (SAFE.includes(route.method)) await ask("repeats_refused", `${route.key} with ${f.name} twice`, route.method, `${q}&${encodeURIComponent(f.name)}=${encodeURIComponent(String(v))}`);
            else await ask("repeats_refused", `${route.key} with ${f.name} in its address and its body`, route.method, q, JSON.stringify({ [f.name]: v }));
          }
        }
        if (SAFE.includes(route.method)) {
          await ask("undeclared_refused", `${route.key} with a field it doesn't declare`, route.method, asking(route, { cbundeclared: 1 }));
          for (const f of route.query) {
            const over = past(f.kind);
            if (over !== null) await ask("limits_held", `${route.key} with ${f.name} past its limit (${f.kind})`, route.method, asking(route, { [f.name]: over }));
          }
        } else {
          // (a body that's the handler's own to read, "any", has no fields to hold it to: the field goes in its address)
          if (route.body === "any") await ask("undeclared_refused", `${route.key} with a field it doesn't declare`, route.method, asking(route, { cbundeclared: 1 }), "{}");
          else await ask("undeclared_refused", `${route.key} with a field it doesn't declare`, route.method, asking(route), JSON.stringify({ cbundeclared: 1 }));
          if (route.body !== null && route.max < 16e6) await ask("limits_held", `${route.key} with a body past its limit (${route.max} bytes)`, route.method, asking(route), JSON.stringify({ cbundeclared: "a".repeat(route.max) }));
        }
      }
    } finally { await ctx.close(); }
    doorOf.set(label, { routes: s.table.length, ...count });
  };
  // What safewrites kept of the page's servers, said: each write a read made, by the request that made it
  const sayKept = (/** @type {Record<string, Server>} */ servers, /** @type {string} */ label) => {
    for (const s of Object.values(servers)) {
      for (const e of keptBy(s)) {
        if (!e.write) continue;
        say("get_never_writes", `${e.method} ${e.path}: ${e.write}${e.detail ? ` (${tidy(e.detail, s, root)})` : ""}`, label);
      }
    }
  };
  const stop = (/** @type {Record<string, Server>} */ servers) => { for (const s of Object.values(servers)) { named.delete(new URL(s.url).origin); s.stop(); up.delete(s); } };
  // Each page is checked with servers of its own, started for it and stopped after: what one page's checks change (a
  // setting typed in and saved) is never what another page starts from, so the pages can be checked side by side, and a
  // page's findings don't hang on which pages were checked before it. On its own page its checks run one after another,
  // each on a fresh copy of the page, as a person would use it. Most of a check's time is waiting (the page's settle, its
  // own updates), so several pages are checked at once in the one browser: PAGECHECKS_WORKERS, else the plan's
  // "workers", else as many as the machine has cores not already busy (its load), from 1 to 6 (1: one page after another). Not too many: each page
  // draws and updates itself the while, and the machine may be running the rest of the tests at the same time.
  // A page that can't be checked (an error, a page that never loads in time on a machine that's busy) fails that page
  // alone: said with its page, as its findings would be, and the pages after it are checked all the same; the run as a
  // whole fails at the end, naming every page it couldn't check.
  const jobs = /** @type {Job[]} */ (plan.pages || []);
  // (by default, the cores not already busy: a computer running other projects' tests too checks fewer pages at once,
  // so each page's loads and saves aren't starved for half a minute)
  const cores = require("os").cpus().length, free = cores - Math.round(require("os").loadavg()[0] || 0);
  const workers = Math.max(1, Math.floor(Number(process.env.PAGECHECKS_WORKERS || plan.workers) || Math.min(6, Math.max(2, cores), Math.max(1, free))));
  // How many of them now: what runs it may say so as it goes, in the file PAGECHECKS_PAGES_FILE (the copy's tests: the
  // pages borrowed of the computer's workers — more as the rest of the run's workers are done, fewer as the pages run
  // out), read as each page is started and every second: a page is started while there are fewer at work than it says,
  // and one done when there are more isn't followed by another. Never more than ``workers``, never fewer than one; the
  // last it said, where the file can't be read.
  let said = workers;
  const atOnce = () => {
    const file = process.env.PAGECHECKS_PAGES_FILE;
    if (!file) return workers;
    try {
      const n = Math.floor(Number(fs.readFileSync(file, "utf8")));
      if (n >= 1) said = Math.min(n, workers);
    } catch { /* (not written yet, or gone as its run ends: the last it said) */ }
    return said;
  };
  // A page's servers are started ahead, while the pages before it are checked, and each has run for its "warm" (ms) before
  // its page is: a demo that does things of its own in its first moments (a warm-up at boot, a playback it pretends)
  // has done them, and the page doesn't change under a check for that. The longest of the servers' is waited for.
  const warm = Math.max(0, ...Object.values(plan.servers || {}).map((spec) => Number(spec.warm) || 0));
  // (one page's servers started at a time: a machine running the rest of the tests too, a dozen demos starting at once
  // didn't, each within its minute)
  const ahead = new Map();   // page's index -> its servers, starting: {started: Promise<servers>, at}
  let starting = Promise.resolve();
  const startFor = (/** @type {number} */ i) => {
    if (i >= jobs.length || !(jobs[i] || {}).server || ahead.has(i)) return;
    const got = { at: 0, started: /** @type {Promise<any>|null} */ (null) };
    got.started = starting.then(() => start()).then((servers) => { got.at = Date.now(); return servers; });
    starting = got.started.catch(() => {});   // (said where the page waits on it)
    ahead.set(i, got);
  };
  let next = 0;
  const lost = new Map();   // page's index -> why it couldn't be checked (the first line of its error)
  const why = (/** @type {unknown} */ e) => String(e instanceof Error ? e.message : e).split("\n")[0];
  try {
    for (const job of jobs) listed.add(job.url ? where(job.url) : `{${job.server}}` + new URL(job.path, "http://page.invalid").pathname + new URL(job.path, "http://page.invalid").hash);
    await new Promise((done) => {
      let running = 0, tick = /** @type {ReturnType<typeof setInterval>|undefined} */ (undefined);
      const over = () => { if (next >= jobs.length && running === 0) { clearInterval(tick); done(undefined); } };
      // (as many pages at work as it may have now: more started as it may have more, every second and as each is done)
      const more = () => { while (next < jobs.length && running < atOnce()) worker(); };
      const worker = async () => {
        running++;
        try {
          while (next < jobs.length && running <= atOnce()) {
            const i = next++, job = /** @type {Job} */ (jobs[i]), label = job.label || job.url || job.path;
            let servers = /** @type {Record<string, Server>} */ ({}), failed = /** @type {unknown} */ (null);   // (this page's: the first of its checks to fail; the rest of it not started)
            try {
              await (async () => {
                for (let k = i; k <= i + atOnce(); k++) startFor(k);   // (this page's, and the next ones', ahead)
                if (job.server) {   // (a page at its own url needs none of the plan's servers)
                  const got = ahead.get(i);
                  servers = await got.started;
                  if (Date.now() - got.at < warm) await new Promise((ok) => setTimeout(ok, warm - (Date.now() - got.at)));
                }
                // (the checks that only watch, side by side, each on a page of its own; then the ones that change what the
                // page's server keeps, one after another: what one types in and saves is never what another is watching)
                // (first of all, the page only read: nothing has been asked of its servers yet but to start)
                if (want.has("nothing_changed_on_read") && job.server) await task.run([i + 1, -1], () => onlyRead(job, servers, label));
                const one = async (/** @type {[string, Check, number]} */ [, check, k]) => {
                  if (failed) return;
                  try {
                    const { ctx, p } = await fresh(job, servers);
                    try {
                      await task.run([i + 1, k], () => check(p, label, () => fresh(job, servers), () => (servers[job.server] || {}).table || null));
                      const ear = heardOf.get(job);
                      if (ear) {   // (what this copy of the page used and asked, looked at before it's shut)
                        for (const copy of ear.scans.splice(0)) await scan(copy, ear);
                        if (WAYS.length || want.has("cors_closed")) await foreign(ctx, ear);
                      }
                    } finally { await ctx.close(); }
                  } catch (e) { failed = failed || e; }   // (the page's other checks at work finish, so none is left on its servers as they stop)
                };
                await Promise.all(run.filter(([n]) => !ALONE.has(n)).map(one));
                for (const r of run.filter(([n]) => ALONE.has(n))) await one(r);
                if (failed) throw failed;
                if (job.server) askKept(job, servers, label);
                if (doors && job.server) await task.run([i + 1, run.length], async () => { sayDoor(servers, label); await askTable(job, servers, label); await askMalformed(job, servers, label); });
                if (signs && job.server) await task.run([i + 1, run.length], () => askSignIn(servers, label));
                if (quiets && job.server) await task.run([i + 1, run.length], () => askQuiet(servers, label));
                if (EXPOSED_CHECKS.some((k) => want.has(k)) && job.server) await task.run([i + 1, run.length], () => askExposed(job, servers, label));
                if (want.has("tls_modern") && job.server) await task.run([i + 1, run.length], () => askTls(servers, label));
                if (want.has("tls_only") && job.server) await task.run([i + 1, run.length], () => askPlain(servers, label));
                if (LIMIT_CHECKS.some((k) => want.has(k)) && job.server) await task.run([i + 1, run.length], () => askLimits(job, servers, label));
                if (want.has("reports_arrive") && job.server) await task.run([i + 1, run.length], () => askReports(job, servers, label));
                if ((reads || want.has("foreign_routes_refused")) && job.server) await task.run([i + 1, run.length], async () => { await askRoutes(job, servers, label); sayKept(servers, label); });
                if (want.has("calls_limited") && job.server) await task.run([i + 1, run.length], () => askFlood(job, servers, label));
                await task.run([i + 1, run.length], () => sayHeard(job, label));
              })();
              // (a page's own findings said as soon as it's done, where they're asked for: --stream, a test a page)
              if (opts.onPage) opts.onPage({ page: i, label, findings: fold(heard.filter((h) => h[0] === i + 1)), security: security[label] || null });
            } catch (e) {   // (this page alone: said with what was found of it before, and the next page checked)
              lost.set(i, `${label}: ${why(e)}`);
              if (opts.onPage) opts.onPage({ page: i, label, findings: fold(heard.filter((h) => h[0] === i + 1)), security: security[label] || null, error: why(e) });
            } finally { for (const s of Object.values(servers)) clearInterval(s.watch); stop(servers); ahead.delete(i); }
            more();   // (others started beside the next, where it may have more now: the pages started in their order as ever)
          }
        } finally { running--; more(); over(); }
      };
      tick = setInterval(more, 1000);
      more();
      over();   // (no page to check)
    });
    pages = jobs.length;
    const unchecked = [...lost.keys()].sort((a, b) => a - b).map((i) => lost.get(i));
    // What's declared and no page used, said once for the pages together (a page alone uses only some of it; and with
    // a page not checked, what it uses isn't known: not said, the pages together left unchecked with it)
    if (declared && want.has("nothing_spare") && !unchecked.length) {
      task.run([jobs.length + 1, 0], () => { for (const [what, said] of declared) if (!usedByAny.has(what) && !said.used) say("nothing_spare", what, TOGETHER); });
    }
    const short = unchecked.length ? `${unchecked.length} of ${jobs.length} page${jobs.length === 1 ? "" : "s"} couldn't be checked` : "";
    // (each page not checked named, with why: a test of the pages together run without those pages' own tests says which)
    if (opts.onPage) opts.onPage({ page: jobs.length, label: TOGETHER, findings: fold(heard.filter((h) => h[0] === jobs.length + 1)), security: null, ...(short ? { error: `not checked: ${short}: ${unchecked.join("; ")}` } : {}) });
    if (unchecked.length) throw new Error(`${short}: ${unchecked.join("; ")}`);
  } finally {
    await browser.close();
    await Promise.allSettled([...ahead.values()].map((got) => got.started));   // (one still starting: stopped with the rest)
    for (const s of up) s.stop();
  }
  return { pages, findings: fold(heard), security: { pages: security, declared: declared ? Object.fromEntries(declared) : null, used: [...usedByAny].filter((x) => !declared || declared.has(x)).sort(), routes } };
}

// What was heard, as findings: in the order one page after another would have found them, each said once with the
// pages it was found on
function fold(/** @type {Array<[number, number, number, string, string, string]>} */ heard) {
  /** @type {Map<string, { probe: string, what: string, where: string[] }>} */
  const found = new Map();   // probe + what -> { probe, what, where: [] }
  for (const [, , , probe, what, page] of [...heard].sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2])) {
    const key = `${probe}\t${what}`;
    const f = found.get(key) || { probe, what, where: [] };
    found.set(key, f);
    if (!f.where.includes(page)) f.where.push(page);
  }
  return [...found.values()].map((f) => {
    const shown = f.where.slice(0, 3).join(", ") + (f.where.length > 3 ? ` and ${f.where.length - 3} more` : "");
    return { path: "", line: 0, col: 0, severity: PROBE_SEVERITY[f.probe] || "error", message: `${f.what} ${PROBE_SAYS[f.probe]}, on ${shown}`, code: f.probe };
  });
}


// What every command line answers before anything else (the Command line checks: templates/clichecks): its help and
// its version on stdout (0), an option it doesn't have refused on stderr (2); null where there's a run to make.
function front(/** @type {string[]} */ argv) {
  const own = fs.readFileSync(__filename, "utf8");
  if (argv.includes("-h") || argv.includes("--help")) {
    process.stdout.write("Page checks: how each page of the project behaves for the person using it, drawn in Chromium by Playwright.\n\n"
      + "  node pagechecks.js [pagechecks.json] [--json | --stream] [--skip=check,check] [--leave-out=<CSS selector>]...\n"
      + "  (--stream: a JSON line for each page as it's done, {page, label, findings, security}, and error\n"
      + "   where it couldn't be checked; one more for the pages together, then the --json one for them all;\n"
      + "   secureheaders.json beside pagechecks.json: what the project declares)\n"
      + "  node pagechecks.js -h, --help      # this help\n  node pagechecks.js --version       # the template's version\n");
    return 0;
  }
  if (argv.includes("--version")) {
    process.stdout.write("pagechecks " + ((/^\/\/ callboard-template: pagechecks (\S+)/m.exec(own) || [])[1] || "unknown") + "\n");
    return 0;
  }
  const bad = argv.find((a) => a.startsWith("-") && a !== "--json" && a !== "--stream" && !a.startsWith("--skip=") && !a.startsWith("--leave-out="));
  if (bad) {
    process.stderr.write(`pagechecks.js: unknown option: ${bad} (see node pagechecks.js --help)\n`);
    return 2;
  }
  return null;
}

async function main(/** @type {string[]} */ argv) {
  const answered = front(argv);
  if (answered !== null) return answered;
  const stream = argv.includes("--stream"), json = stream || argv.includes("--json");
  const file = argv.find((a) => !a.startsWith("-")) || path.join(__dirname, "pagechecks.json");   // (--leave-out=… starts with "-" too)
  let plan;
  try {
    plan = JSON.parse(fs.readFileSync(file, "utf8"));
  } catch (e) {
    const got = { error: `${file}: ${e instanceof Error ? e.message : e}` };
    process.stdout.write(json ? JSON.stringify(got) + (stream ? "\n" : "") : got.error + "\n");
    return 2;
  }
  let got;
  try {
    const skip = argv.filter((a) => a.startsWith("--skip=")).flatMap((a) => a.slice(7).split(",")).filter(Boolean);
    const leave = argv.filter((a) => a.startsWith("--leave-out=")).map((a) => a.slice(12)).filter(Boolean);
    // (what the project declares it lets in: tests/secureheaders.json's "allow", beside the plan; none there, none held to)
    let declared = null;
    try { declared = JSON.parse(fs.readFileSync(path.join(path.dirname(path.resolve(file)), "secureheaders.json"), "utf8")).allow || null; } catch { /* a project that declares nothing */ }
    got = await run(plan, { root: process.env.PAGECHECKS_ROOT || process.cwd(), chromium: process.env.CALLBOARD_CHROMIUM || "", skip, leave, declared,
      onPage: stream ? (/** @type {unknown} */ done) => process.stdout.write(JSON.stringify(done) + "\n") : null });
  } catch (e) {
    got = { error: String(e instanceof Error ? e.message : e).split("\n")[0] };
  }
  if (json) process.stdout.write(JSON.stringify(got) + (stream ? "\n" : ""));   // (--stream: a line of its own, read as soon as it's said)
  else if (got.error || !got.findings) process.stdout.write(`page checks couldn't run: ${got.error}\n`);
  else {
    for (const f of got.findings) process.stdout.write(`${f.severity}: ${f.message} (${f.code})\n`);
    process.stdout.write(`${got.pages} page${got.pages === 1 ? "" : "s"} checked, ${got.findings.length} found\n`);
  }
  return got.error || !got.findings ? 2 : got.findings.some((f) => f.severity === "error") ? 1 : 0;
}

module.exports = { run, startServer, inPage, PROBE_SAYS, NOT_SENT, headerProblems, featuresUnsaid, allowances, declaredAllow };
if (require.main === module) main(process.argv.slice(2)).then((code) => { process.exitCode = code; }, (e) => { console.error(e.message || e); process.exitCode = 2; });

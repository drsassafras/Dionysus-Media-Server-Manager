// Renders a page of the web UI in node, from a state given on stdin — for the tests (test_dionysus.py,
// PageStructureTests): the page as the browser would draw it from one /api/state answer, with no
// browser. The app's own page (dionysus/web/index.html) on the shared stand-in page every page test uses
// (tests/dom.js), with i18n.js and app.js run in it. Usage: node tests/render.js <page> < state.json  → {"html", "text", "title", "info" (what's behind every ⓘ),
// "blocks" (what every red chip that stops a row says), "menu" (the count beside Tools, and "sub": the tools under it while a tool page is open)} on stdout,
// where the state is the server's /api/state (settings included) and <page> a path such as "system" — or "login", the
// sign-in page (login.html, with i18n.js, bubble.js and login.js: what's drawn is its body). With state._bubbles, the answer also
// has "bubbles": every control that opens help clicked in turn, and what it showed — each ⓘ (.info) its bubble (an
// .infopop), each link or button with aria-controls what it names — {"opener", "shown" (drawn, saying something), "text"}.
// "page" is the whole document as drawn: the page's own head, its body as the scripts left it (the bubbles they add
// included) and its scripts, for the checks that read a page whole (callboard's html-validate:document, tests/webplan.py).
"use strict";
require("../dev/cli.js").front(process.argv.slice(2), "node tests/render.js", "A page of the web UI drawn in node, from the /api/state answer given on stdin (for the tests: PageStructureTests).",
  ["node tests/render.js [<page>] < state.json     # the page (health, with none given) as JSON on stdout",
   "node tests/render.js --batch < jobs.json        # many at once, in the one node: [{\"page\", \"state\", \"web\"}] in, a list of the same answers out"],
  { options: ["--batch"] });
const fs = require("fs"), path = require("path");
const { page } = require("./dom.js");

process.on("unhandledRejection", (e) => { console.error("render.js: " + (e && e.stack || e)); process.exit(1); });
process.on("uncaughtException", (e) => { console.error("render.js: " + (e && e.stack || e)); process.exit(1); });
const read = new Map();   // (each file read once: a batch draws many pages from the same few)
const file = (f) => { if (!read.has(f)) read.set(f, fs.readFileSync(f, "utf-8")); return read.get(f); };

// One page drawn from one state, on a stand-in page of its own (tests/dom.js: nothing shared with another drawn beside
// it): the answer, or an Error where the page's scripts threw. ``web``: the scripts as built (WebBuildTests), else the source.
function draw(state, pageName, web) {
  web = web || path.join(__dirname, "..", "dionysus", "web");
  // one answer: the state given (and settings.toml's catalog, the state's _catalog); every other request stays pending (nothing else is read for a first draw)
  const never = new Promise(() => {});
  const answer = (got) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(got) });
  function fetch(url) {
    const u = new URL(url).pathname;
    if (process.env.RENDER_DEBUG) console.error("render.js: fetch " + url);
    if (u.startsWith("/api/state")) return answer(state);
    if (u.startsWith("/api/settings/catalog") && state._catalog) return answer(state._catalog);
    if (u.startsWith("/api/processes") && state._proc) return answer(state._proc);
    if (u.startsWith("/api/library/health") && state._health) return answer(state._health);
    if (u.startsWith("/api/optimizer/files") && state._optfiles) return answer(state._optfiles);
    if (u.startsWith("/api/tools/readiness") && state._ready) return answer(state._ready);
    if (u.startsWith("/trust/seen")) return answer({ seen: false, fingerprint: (state.https && state.https.fingerprint) || "" });   // (the authority's, as the trust page's probe answers)
    return never;
  }
  const login = pageName === "login";
  const html = file(path.join(web, login ? "login.html" : "index.html"));
  const body = /<body[^>]*>([\s\S]*?)<script\b/i.exec(html)[1];
  // (with the instructions for other software the server puts in the page's head, state._howto: howto.page_block)
  // (state._location: where the page is, in place of http://localhost — {protocol, host, hostname, port}, as a page
  // over HTTPS at the NAS's address; where it's sent to is answered, "sent": location.replace's)
  const sent = [];
  const at = Object.assign({ protocol: "http:", host: "localhost", hostname: "localhost", port: "" }, state._location || {});
  // (state._signin: the sign-in page's signin block, as the server puts it in the page's head: server.signin_block)
  const signin = state._signin ? '<script type="application/json" id="signin">' + JSON.stringify(state._signin) + "</script>" : "";
  // (state._webauthn: the browser has WebAuthn — PublicKeyCredential and navigator.credentials, whose box never answers here)
  const webauthn = state._webauthn ? { credentials: { create: () => never, get: () => never } } : {};
  const p = page((state._howto || "") + signin + body, {
    fetch, base: "http://localhost/" + pageName,
    globals: { location: Object.assign({ pathname: "/" + pageName, hash: "", search: "", origin: at.protocol + "//" + at.host, href: at.protocol + "//" + at.host + "/" + pageName,
      reload() {}, replace(u) { sent.push(String(u)); } }, at),
      // (state._worker: what registering a service worker does here — "registers", or the message it's refused with;
      // with none, the browser has no service workers: trustsThisPage's null)
      ...(state._webauthn ? { PublicKeyCredential: function PublicKeyCredential() {} } : {}),
      navigator: Object.assign({ language: "en-CA", languages: ["en-CA"], clipboard: { writeText: () => Promise.resolve() } }, webauthn,
        state._worker === undefined ? {} : { serviceWorker: { register: () => (state._worker === "registers"
          ? Promise.resolve({ unregister: () => Promise.resolve(true) }) : Promise.reject(Object.assign(new Error(state._worker), { name: "TypeError" }))) } }) },
  });
  for (const [k, v] of Object.entries(state._storage || {})) p.window.localStorage.setItem(k, v);   // (what this browser kept)
  p.run(file(path.join(web, "i18n.js")));
  p.run(file(path.join(web, "bubble.js")));   // (the ⓘ's bubble: the app's and the sign-in page's)
  p.run(file(path.join(web, "prove.js")));    // (proving who you are: the sign-in page's and Access's steps)
  if (login) p.run(file(path.join(web, "login.js")));
  else {
    p.run(file(path.join(__dirname, "..", "dionysus", "settingslib", "settings.js")));   // (the settings' drawer: served from there, /static/settings.js)
    p.run(file(path.join(web, "app.js")));
  }
  if (p.errors.length) { p.close(); return Promise.reject(p.errors[0]); }
  // the first draw comes after PCI18N.ready and the state's promise: a few turns of the event loop
  return new Promise((ok, no) => setTimeout(() => {
    if (p.errors.length) { p.close(); return no(p.errors[0]); }
    const w = p.window, $ = (id) => p.document.getElementById(id);
    if (process.env.RENDER_DEBUG) console.error("render.js: locale " + (w.PCI18N && w.PCI18N.locale) + ", main drawn: " + !!($("main") && $("main").innerHTML));
    const bubbles = state._bubbles ? openBubbles(p) : undefined;
    const main = login ? p.document.body.innerHTML : $("main") ? $("main").innerHTML : "";
    const open = /<body[^>]*>/i.exec(html), scripts = html.slice(html.indexOf("<script", open.index));
    const whole = html.slice(0, open.index + open[0].length) + "\n" + p.document.body.innerHTML + "\n" + scripts;
    const text = main.replace(/<style[\s\S]*?<\/style>/g, " ").replace(/<[^>]+>/g, " ").replace(/&nbsp;/g, " ").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/\s+/g, " ").trim();
    const mc = $("count-tools"), ts = $("toolsub");  // (the count beside Tools in the menu, and the tools under it)
    const menu = mc ? { html: mc.innerHTML, hidden: !!mc.hidden, cls: mc.className.split(/\s+/).filter(Boolean), title: mc.getAttribute("title"), sub: ts && !ts.hidden ? ts.innerHTML : "" } : null;
    p.close();
    if (bubbles && p.errors.length) return no(p.errors[0]);   // (a click that threw)
    ok({ html: main, page: whole, text, title: p.document.title, info: w.PCINFO || {}, blocks: w.PCBLOCKS || {}, menu, bubbles, sent });
  }, 300));
}

// Every control on the page that opens help, clicked in turn as a person would: what each showed. An ⓘ shows a bubble:
// an .infopop that's drawn (neither it nor anything it's in hidden) and says something; a link or button with
// aria-controls shows what it names, drawn and saying something. Each is shut again (Escape, or a second click where
// Escape leaves it open) before the next is clicked, so one left open never stands in for another's.
function openBubbles(p) {
  const d = p.document, out = [];
  const drawn = (el) => { for (let n = el; n && n.nodeType === 1; n = n.parentNode) if (n.hidden) return false; return el.isConnected; };
  const escape = () => d.dispatchEvent({ type: "keydown", key: "Escape", bubbles: true, target: d.body, defaultPrevented: false,
    preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this._stopped = true; } });
  // (.info.gap: an empty place kept in a row, no ⓘ)
  const openers = d.querySelectorAll(".info, [aria-controls]").filter((el) => !el.classList.contains("gap"));
  for (const el of openers) {
    const opener = el.outerHTML.replace(/>[\s\S]*$/, ">");
    if (!drawn(el)) continue;   // (one the page hasn't drawn can't be clicked)
    p.click(el);
    const shows = () => (el.classList.contains("info") ? d.querySelectorAll(".infopop") : [d.getElementById(el.getAttribute("aria-controls"))])
      .find((b) => b && drawn(b) && p.text(b));
    const got = shows();
    out.push({ opener, shown: !!got, text: got ? p.text(got) : "" });
    escape();
    if (shows() && !el.classList.contains("info")) p.click(el);
  }
  return out;
}

// (all of it out before node stops: a long page is more than a pipe takes at once)
const out = (got) => process.stdout.write(JSON.stringify(got), () => process.exit(0));
const failed = (e) => "render.js: " + (e && e.stack || e);
const given = JSON.parse(fs.readFileSync(0, "utf-8"));
if (process.argv[2] === "--batch") {
  // many pages, each drawn as one alone is and none waiting on another — a few at a time, so a long list is never all in
  // memory at once; one that threw says so in its place ({"error"}), the rest drawn all the same
  const answers = new Array(given.length);
  let next = 0;
  const worker = async () => {
    while (next < given.length) {
      const i = next++, job = given[i];
      try { answers[i] = await draw(job.state, job.page || "health", job.web); } catch (e) { answers[i] = { error: failed(e) }; }
    }
  };
  Promise.all(Array.from({ length: Math.min(16, given.length) }, worker)).then(() => out(answers));
} else {
  draw(given, process.argv[2] || "health", process.env.PC_WEB).then(out, (e) => { console.error(failed(e)); process.exit(1); });
}

/* Dionysus web UI — plain JS, no build step. Text goes through i18n.js (T, H, P...). */
// The plex.tv sign-in window comes back here once it's done (the PIN's forwardUrl: dionysus/server.py _back), to close
// itself: the page that opened it can't, as it lets go of a window that's gone to another site (the pages'
// Cross-Origin-Opener-Policy: same-origin). Anywhere else the address is the app's own page, and is drawn.
if (location.search === "?plexauth=done") window.close();
void PCI18N.ready.then(function () {
  "use strict";

  const T = PCI18N.T, H = PCI18N.H, P = PCI18N.P, PH = PCI18N.PH, N = PCI18N.N, msg = PCI18N.msg, howto = PCI18N.howto, howtoH = PCI18N.howtoH;
  const LOCALE = PCI18N.locale;
  // (ST and S: null until the first /api/state answers; no page is drawn before it, and what runs sooner asks "if (ST)")
  let ST = /** @type {State} */ (/** @type {unknown} */ (null));            // last /api/state
  let S = /** @type {Settings} */ (/** @type {unknown} */ (null));          // settings (local copy, updated optimistically)
  let page = "health";
  /** @type {Record<string, boolean>} */
  const guides = { nowplaying: false, leadin: false, wholefile: false, lasts: false };
  // System → Media Servers: whether the kinds to add are shown, and whether the first Plex's card is (asked for there,
  // before it has an address); the kinds of media server there are (mediaserver.py KINDS), as a page names them
  let addOpen = false, addPlex = false;
  const SERVER_KINDS = { plex: "Plex", jellyfin: "Jellyfin", emby: "Emby", audiobookshelf: "Audiobookshelf" };
  /** @type {Row} */
  const openDetails = {};  // which <details> boxes are open, so re-renders keep them open
  /** @type {Row} */
  const mapPending = {};   // a server's library folder (mapKey) -> time its mapping was saved (shows "Checking…")
  /** @type {Row} */
  const otherOpen = {};    // servers' library folders (mapKey) where "Other path…" was chosen
  const main = sole("#main");
  // an element the page always has (index.html's, or one just drawn): found, or an error that names it
  /** @param {string} sel @param {ParentNode} [root] @returns {Field} */
  function sole(sel, root) { const el = (root || document).querySelector(sel); if (!el) throw new Error("the page has no " + sel); return el; }
  const GB = 1e9;
  /** @type {Row} */
  const KIND_NAME = { movie: T("Movies"), tv: T("TV"), audio: T("Audio") };
  // ------------------------------------------------------------ caching mode
  // L2ARC or RAM only (see dionysus/cachemode.py). Three marks, explained in the legend:
  //   ram-def  (green RAM chip)  the default without an L2ARC — and, beside a setting, "works on RAM"
  //   ssd-def  (blue SSD)        the default with an L2ARC
  //   ssd-only (grey SSD)        needs an L2ARC; without one the RAM default is used instead
  /** @param {string} m */
  function modeIs(m) { return ((ST && ST.cache) || {}).mode === m; }
  /** @type {Record<string, string>} */
  const MODE_ICONS = {
    ssd: '<path d="M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v11a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 17.5zM7 8v3h10V8zm0 6v2h4v-2z"/>',
    ram: '<path d="M2 7h20v9H2zm3 2v5h2V9zm4 0v5h2V9zm4 0v5h2V9zm4 0v5h2V9zM4 17h2v2H4zm5 0h2v2H9zm5 0h2v2h-2zm5 0h2v2h-2z"/>'
  };
  /** @type {Row} */
  const MARKS = {
    "ram-def": { icon: "ram", text: N("RAM default: used when there’s no L2ARC") },
    "ssd-def": { icon: "ssd", text: N("L2ARC default: used when the media pool has an L2ARC") },
    "ssd-only": { icon: "ssd", text: N("L2ARC option: without an L2ARC, the RAM default is used instead") },
    "ram-only": { icon: "ram", text: N("RAM option: ignored when there’s an L2ARC") }
  };
  /** @param {string} kind */
  function mark(kind) {
    const m = MARKS[kind];
    if (!m) return "";
    return '<span class="mode-ic mk-' + kind + '" role="img" title="' + esc(T(m.text)) + '" aria-label="' + esc(T(m.text)) + '">' +
      '<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" fill="currentColor">' + MODE_ICONS[m.icon] + "</svg></span>";
  }
  // A setting that's wholly one kind gets its mark on its row (the drawer's tag). Settings that apply with or without an
  // L2ARC get none.
  /** @type {Record<string, string>} */
  const SETTING_ICON = {
    warmup_reserve_gb: "ssd-only", warmup_pacing_percent: "ssd-only",
    general_l2arc_cooldown_lead_in_minutes: "ssd-only", general_l2arc_cooldown_whole_minutes: "ssd-only",
    general_ram_cooldown_lead_in_minutes: "ram-only", general_ram_cooldown_whole_minutes: "ram-only"
  };
  function modeLegend() {
    const c = ST.cache || {}; let now;
    if (c.no_l2arc) now = H("<strong>RAM only</strong> — you chose not to use an L2ARC.");
    else if (c.mode === "l2arc") now = H("<strong>L2ARC</strong> — the media pool has an SSD cache, so L2ARC defaults are used.");
    else if (c.l2arc === "absent") now = H("<strong>RAM only</strong> — no L2ARC was found, so RAM defaults are used.");
    else if (ST.pending || ST.checking) now = H("<strong>Checking</strong> whether the media pool has an L2ARC…");
    else now = H("<strong>RAM only</strong> for now — couldn’t check for an L2ARC.");
    return '<div class="legendbar"><div>' + H("Caching mode:") + " " + now + "</div>" +
      '<div class="legend-ics">' + mark("ram-def") + H("RAM default") + mark("ssd-def") + H("L2ARC default") + mark("ssd-only") + H("L2ARC option (uses RAM default without L2ARC)") +
        mark("ram-only") + H("RAM option (ignored with L2ARC)") + "</div></div>";
  }

  // ---- A dropdown whose choices can carry marks (a native <select> can only show text).
  // opts: [{value, label, marks: [...], note}]. on: what a choice does (see PICK_ACTIONS).
  let pickSeq = 0;
  // The ↺ for a choice list, beside its name: back to its "Default — …" choice (or the one marked isDefault)
  /** @param {string} on @param {Row} current @param {Row[]} opts */
  function pickRevert(on, current, opts) {
    const dflt = opts.filter(function (/** @type {Row} */ o) { return o.value === "default" || o.isDefault; })[0];
    if (!dflt || String(current) === String(dflt.value)) return "";
    return '<button type="button" class="revert" data-pick-revert="' + esc(on) + '" data-pick-default="' + esc(dflt.value) + '" title="' + H("Back to {value}", { value: dflt.label }) +
      '" aria-label="' + H("Reset to {value}", { value: dflt.label }) + '">↺</button>';
  }
  /** @param {string} on @param {Row} current @param {Row[]} opts @param {string} aria */
  function pickHtml(on, current, opts, aria) {
    const id = "pk" + (++pickSeq), cur = opts.filter(function (/** @type {Row} */ o) { return String(o.value) === String(current); })[0] || opts[0] || {};
    /** @param {Row} o */
    function face(o) { return '<span class="pick-txt">' + esc(o.label) + "</span>" + (o.marks || []).map(mark).join(""); }
    return '<div class="pick" data-on="' + esc(on) + '">' +
      '<button type="button" class="pick-btn" id="' + id + '" aria-haspopup="listbox" aria-expanded="false" aria-label="' + esc(aria) + ": " + esc(cur.label) + '">' +
      face(cur) + '<svg class="pick-caret" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="currentColor" d="M7 10l5 5 5-5z"/></svg></button>' +
      '<ul class="pick-list" role="listbox" aria-label="' + esc(aria) + '" hidden>' +
      opts.map(function (/** @type {Row} */ o) {
        const sel = o === cur;
        return '<li role="option" tabindex="-1" data-value="' + esc(o.value) + '" aria-selected="' + sel + '"' + (sel ? ' class="sel"' : "") + ">" + face(o) +
          (o.note ? '<span class="pick-note">' + esc(o.note) + "</span>" : "") + "</li>";
      }).join("") + "</ul></div>";
  }
  // A mode-dependent setting (cachemode.DYNAMIC): "Default — <what it means now>" first, then
  // every choice with its marks. names: value -> label.
  /** @param {string} sid @param {string[]} order @param {Row} names @param {Row | null} [notes] @param {Row | null} [own] */
  function dynOptions(sid, order, names, notes, own) {
    let meta = ((ST.cache || {}).settings || {})[sid] || { l2arc: null, ram: null, l2arc_only: [] };
    if (own) meta = Object.assign({}, meta, own);  // this kind's own Default in a mode ({ram: ...} and/or {l2arc: ...})
    const inL2 = modeIs("l2arc"), now = inL2 ? meta.l2arc : meta.ram;
    const opts = [{ value: "default", label: T("Default — {value}", { value: names[now] || now }), marks: [inL2 ? "ssd-def" : "ram-def"],
      note: inL2 ? T("Follows the caching mode: this is the L2ARC default") : T("Follows the caching mode: this is the RAM default") }];
    order.forEach(function (/** @type {string} */ v) {
      const m = [];
      if (v === meta.ram) m.push("ram-def");
      if (v === meta.l2arc) m.push("ssd-def");
      if (meta.l2arc_only.indexOf(v) >= 0) m.push("ssd-only");
      opts.push({ value: v, label: names[v], marks: m, note: (notes || {})[v] });
    });
    return opts;
  }
  // The note under a mode-dependent field when its choice can't be used right now.
  /** @param {string} sid @param {string} value @param {Row} names @param {Row} [own] */
  function fallbackNote(sid, value, names, own) {
    const meta = ((ST.cache || {}).settings || {})[sid];
    if (!meta || modeIs("l2arc") || meta.l2arc_only.indexOf(value) < 0) return "";
    return '<div class="fallback">' + mark("ssd-only") + H("Needs an L2ARC. Using “{value}” (the RAM default) until one is added.", { value: names[(own && own.ram) || meta.ram] }) + "</div>";
  }

  // ------------------------------------------------------------------ utils
  // ---- Info buttons: longer explanations sit behind a small "i" next to what they explain.
  // Hover or focus shows them; a click (or tap) pins them open until you click elsewhere.
  // (the bubble itself, and what's behind every ⓘ: bubble.js, shared with the sign-in page)
  const INFO = PCBubble.INFO, INLINE_MAX = 70;
  // what a bubble says, kept in INFO under a name made from it (the same words, the same name): the name
  /** @param {string} html */
  function infoId(html) {
    let h = 0;
    for (let i = 0; i < html.length; i++) h = (h * 31 + html.charCodeAt(i)) | 0;
    const id = "i" + (h >>> 0).toString(36);
    INFO[id] = html;
    return id;
  }
  /** @param {string} html @param {string} about */
  function info(html, about) {
    if (!html) return "";
    const id = infoId(html);
    return '<button type="button" class="info" data-info="' + id + '" aria-label="' + esc(about ? T("About {what}", { what: about }) : T("About this")) +
      '" aria-expanded="false" aria-controls="infopop"><span aria-hidden="true">i</span></button>';
  }
  /** @param {unknown} h */
  function plainLen(h) { return String(h).replace(/<[^>]*>/g, "").length; }
  // Field help is either a string (short stays under the field, long goes behind an info button)
  // or {s: "shown under the field", more: "behind the info button"}.
  /** @param {string | {s?: string, more?: string} | null | undefined} help */
  function splitHelp(help) {
    if (!help) return { s: "", more: "" };
    if (typeof help === "object") return { s: help.s || "", more: help.more || "" };
    return plainLen(help) <= INLINE_MAX ? { s: help, more: "" } : { s: "", more: help };
  }
  /** @param {Row} h */
  function helpDiv(h) { return h.s ? '<div class="help">' + h.s + "</div>" : ""; }
  // A card heading with its explanation behind an info button (short ones stay as a line under it).
  /** @param {string} title @param {string} hint @param {string} [extra] */
  function heading(title, hint, extra) {
    const long = hint && plainLen(hint) > 90;
    return "<h2>" + title + (long ? info(hint, title.replace(/<[^>]*>/g, "").replace(/&amp;/g, "&")) : "") + "</h2>" + (extra || "") + (hint && !long ? '<p class="hint">' + hint + "</p>" : "");
  }

  // The page takes no style="…" (the CSP has no 'unsafe-inline', F-1-2026-058): fixed looks are app.css classes, and what's
  // worked out as the page is drawn (a bar's width, a chart's colour, a drawing's lengths) is written data-css="…" and set
  // here through the CSSOM — only these properties, and only numbers (with a unit), colours (#hex) or var(--name), so no
  // markup can bring a style of its own. Every bit of HTML the page puts in goes through setHtml, which sets them, and
  // hands it over through the one Trusted Types policy the page's Content-Security-Policy names (PCI18N.html: i18n.js).
  const CSS_PROPS = /^(width|height|left|top|flex|color|background|stroke|fill|stroke-width|stroke-dasharray|opacity|--[A-Za-z][\w-]*)$/;
  const CSS_VALUE = /^(-?\d+(\.\d+)?(px|%|s)?( -?\d+(\.\d+)?(px|%|s)?){0,2}|#[0-9a-fA-F]{3,8}|var\(--[\w-]+\))$/;
  /** @param {ParentNode | null} root */
  function cssSet(root) {
    if (!root || !root.querySelectorAll) return;
    const els = Array.prototype.slice.call(root.querySelectorAll("[data-css]"));
    if (root instanceof Element && root.hasAttribute("data-css")) els.push(root);
    els.forEach(function (el) {
      String(el.getAttribute("data-css") || "").split(";").forEach(function (d) {
        const i = d.indexOf(":"), prop = d.slice(0, i).trim(), val = d.slice(i + 1).trim();
        if (i > 0 && CSS_PROPS.test(prop) && CSS_VALUE.test(val)) el.style.setProperty(prop, val);
      });
      el.removeAttribute("data-css");
    });
  }
  // how: "inner" (el's content, the default), "outer" (el itself) or "beforeend" (added at its end)
  /** @param {Element | null} el @param {string} html @param {string} [how] */
  function setHtml(el, html, how) {
    if (!el) return;
    if (how === "outer") {
      const parent = el.parentNode;
      el.outerHTML = PCI18N.html(html);
      cssSet(parent);
    } else if (how === "beforeend") {
      el.insertAdjacentHTML("beforeend", PCI18N.html(html));
      cssSet(el);
    } else {
      el.innerHTML = PCI18N.html(html);
      cssSet(el);
    }
  }

  // Server text arrives either as a string or as a message to translate ({_t, _p}).
  /** @param {unknown} [v] */
  function esc(v) {
    return String(v == null ? "" : (typeof v === "object" ? msg(v) : v)).replace(/[&<>"']/g, function (c) {
      return /** @type {Record<string, string>} */ ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] || c;
    });
  }
  // a list's item that is there by how the list was made (an index in range): checked, never taken on trust
  /** @template T @param {ArrayLike<T>} list @param {number} i @returns {T} */
  function nthOf(list, i) { const v = list[i]; if (v === undefined) throw new RangeError("no item " + i + " of " + list.length); return v; }
  // A number with exactly `d` decimals, written the reader's way (1.5 / 1,5).
  /** @param {number} x @param {number} d */
  function dec(x, d) { return Number(x).toLocaleString(LOCALE, { minimumFractionDigits: d, maximumFractionDigits: d }); }
  /** @param {number | null} n */
  function fmtBytes(n) {
    if (n == null) return T("unknown");
    /** @type {Array<[number, string]>} */
    const u = [[1e12, N("{n} TB")], [1e9, N("{n} GB")], [1e6, N("{n} MB")], [1e3, N("{n} KB")]];
    for (const [size, words] of u) if (n >= size) return T(words, { n: dec(n / size, n < 10 * size ? 1 : 0) });
    return T("{n} B", { n: Math.round(n) });
  }
  /** @param {number} n */
  function fmtNum(n) { return (n || 0).toLocaleString(LOCALE); }
  /** @param {number} ts */
  function fmtTime(ts) {
    if (!ts) return "";
    const d = new Date(ts * 1000), now = new Date();
    const t = d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
    if (d.toDateString() === now.toDateString()) return T("Today {time}", { time: t });
    const y = new Date(now); y.setDate(now.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return T("Yesterday {time}", { time: t });
    return T("{date}, {time}", { date: d.toLocaleDateString(LOCALE, { month: "short", day: "numeric" }), time: t });
  }
  /** @param {string} iso */
  function fmtIso(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    return fmtTime(d.getTime() / 1000);
  }
  /** @param {number} sec */
  function fmtDur(sec) {
    sec = Math.max(0, Math.round(sec));
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return h ? T("{h} h {m} min", { h: h, m: m }) : (m ? T("{m} min {s} s", { m: m, s: s }) : T("{s} s", { s: s }));
  }
  const RTF = window.Intl && Intl.RelativeTimeFormat ? new Intl.RelativeTimeFormat(LOCALE, { numeric: "auto" }) : null;
  /** @param {number} ts */
  function ago(ts) {
    if (!ts) return T("never");
    const s = Date.now() / 1000 - ts;
    if (s < 90) return T("just now");
    const v = /** @type {[number, Intl.RelativeTimeFormatUnit]} */ (s < 3600 ? [Math.round(s / 60), "minute"] : s < 86400 ? [Math.round(s / 3600), "hour"] : [Math.round(s / 86400), "day"]);
    if (RTF) return RTF.format(-v[0], v[1]);
    return v[1] === "minute" ? P(v[0], "{n} minute ago", "{n} minutes ago") : v[1] === "hour" ? P(v[0], "{n} hour ago", "{n} hours ago") : P(v[0], "{n} day ago", "{n} days ago");
  }
  // `long`: an error — shown long enough to read, and kept while the pointer is over it
  let toastTimer = 0;  // (the toast showing: its time to go)
  /** @param {string} text @param {boolean} [long] */
  function toast(text, long) {
    const t = sole("#toast");
    // a place it names is a link there ([System → Plex](/system#plex): links()), so the toast is kept as an error's is, to be pressed
    const html = links(text);
    if (html.indexOf(" data-nav>") >= 0) long = true;
    setHtml(t, html); t.classList.add("show"); t.classList.toggle("err", !!long);
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { t.classList.remove("show"); }, long ? 12000 : 2600);
  }
  /** @param {string} path @param {unknown} [body] */
  function api(path, body) {
    const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    return fetch(path, opts).then(function (r) {
      if (r.status === 401) { location.reload(); return new Promise(function () {}); }  // signed out: show the sign-in page
      return r.json().then(function (j) {
        // (again: a new recovery key's first four characters wrong too often — it's to be shown again)
        if (!r.ok) throw Object.assign(new Error(j.error ? msg(j.error) : "HTTP " + r.status), { again: j.again === true });
        return j;
      });
    });
  }
  // act: a button for what the check found (its HTML), beside it — left out while it's being checked; more: what follows
  // the detail (lightEach's addresses), its HTML
  /** @param {string} status @param {string} title @param {string} detail @param {boolean} [testing] @param {string} [act] @param {string} [more] */
  function light(status, title, detail, testing, act, more) {
    const st = testing ? "testing" : status;
    return '<div class="lightrow"><span class="light l-' + esc(st) + '" aria-hidden="true"></span><div class="grow"><div class="what">' +
      esc(testing ? T("Checking…") : title) + '</div>' + (detail && !testing ? '<div class="det">' + links(detail) + "</div>" : "") + (more && !testing ? more : "") + "</div>" + (act && !testing ? act : "") + "</div>";
  }
  // The addresses a light tried (its "each", reachvia.py), one under another: each its own light, the service it goes
  // through — its logo (BRANDS, or the app's own picture for the home network and the open internet) and its name — the
  // address, what happened there, and, where there's something to check for that service, that, open while it isn't green.
  // (an address's light is marked data-each: the light above says for the check, and a folded card goes by that — foldCard)
  /** @type {Record<string, string>} */
  const VIA_ICONS = { lan: "home", internet: "globe" };
  /** @param {Row | null | undefined} r */
  function lightEach(r) {
    return r && r.each && r.each.length ? r.each.map(function (/** @type {Row} */ x) {
      const st = x.status || "warn", advice = x.advice || [];
      return '<div class="lightrow"><span class="light l-' + esc(st) + '" data-each aria-hidden="true"></span><div class="grow"><div class="det">' + (BRANDS[x.via] ? brand(x.via) : icon(VIA_ICONS[x.via] || "globe")) + "<strong>" + esc(x.service) + "</strong> · <code>" + esc(x.url) + "</code> — " + links(msg(x.why)) +
        (advice.length ? details("reach-" + x.url, H("What to Check"), '<ul class="s-m8-0-0-pl20">' + advice.map(function (/** @type {Row} */ a) { return "<li>" + links(msg(a)) + "</li>"; }).join("") + "</ul>", st !== "ok") : "") + "</div></div></div>";
    }).join("") : "";
  }
  /** @param {Row} sum @param {boolean} [testing] */
  function banner(sum, testing) {
    if (testing) return '<div class="banner bn-testing" role="status"><span class="light l-testing" aria-hidden="true"></span>' + H("Checking your settings…") + "</div>";
    if (!sum) return "";
    return '<div class="banner bn-' + esc(sum.status) + '" role="status"><span class="light l-' + esc(sum.status) + '" aria-hidden="true"></span>' + esc(sum.text) + "</div>";
  }
  // openByDefault: shown open until you close it (e.g. the API-key steps while there's no working key).
  /** @param {string} key @param {string} summary @param {string} body @param {boolean} [openByDefault] */
  function details(key, summary, body, openByDefault) {
    const open = key in openDetails ? openDetails[key] : !!openByDefault;
    return '<details data-key="' + esc(key) + '" data-def="' + (openByDefault ? 1 : 0) + '"' + (open ? " open" : "") + "><summary>" + summary + "</summary>" + body + "</details>";
  }
  // A card folded to its heading (System's connections): a card drawn whole — <section class="card…" id="…">, its
  // identity mark, its <h2>, the rest — put in a <details> kept by its id (details), its heading the summary with one
  // light for the card: the worst of its own (red, then orange, then one being checked, then green; none lit: off) and
  // that light's word. A card that isn't green opens by itself until it's folded. While its light is being checked it
  // stays as its last result had it (FOLD_DEF, by its id, kept over a reload: KEPT), so a check — or a reload while one
  // runs — doesn't fold it and open it again a moment later, moving what's below it.
  const FOLD_RANK = ["fail", "warn", "testing", "ok", "off"];
  /** @type {Record<string, boolean>} */
  const FOLD_DEF = {};
  /** @param {string} st */
  function foldWord(st) {
    return st === "fail" ? T("Not working") : st === "warn" ? T("Needs a look") : st === "testing" ? T("Checking…") : st === "ok" ? T("All good") : T("Off");
  }
  /** @param {string} html */
  function foldCard(html) {
    const m = /^<section class="card([^"]*)" id="([^"]+)">([\s\S]*?)<h2>([\s\S]*?)<\/h2>([\s\S]*)<\/section>$/.exec(html);
    if (!m) return html;
    const seen = ((m[5] || "").match(/class="light l-[a-z]+"(?! data-each)/g) || []).map(function (x) { return x.slice(15, -1); });
    const st = FOLD_RANK.filter(function (r) { return seen.indexOf(r) >= 0; })[0] || "off";
    const head = '<span class="chev" aria-hidden="true"></span><h2>' + m[4] + '</h2><span class="foldstat"><span class="light l-' + st + '" aria-hidden="true"></span>' + esc(foldWord(st)) + "</span>";
    const id = m[2] || "";
    if (st !== "testing") FOLD_DEF[id] = st === "fail" || st === "warn";
    return '<section class="card fold' + m[1] + '" id="' + id + '">' + details("card-" + id, head, '<div class="foldbody">' + m[3] + m[5] + "</div>", !!FOLD_DEF[id]) + "</section>";
  }
  // a link to a folded card (/system#syncthing), or to something in one, opens it first
  /** @param {Field} el */
  function unfold(el) {
    const box = el.matches && el.matches(".card.fold") ? el.querySelector("details") : null;
    for (let d = /** @type {Field | null} */ (box || el); d; d = /** @type {Field | null} */ (d.parentElement)) if (d.tagName === "DETAILS" && !d.open) { d.open = true; if (d.dataset.key) openDetails[d.dataset.key] = true; }
  }
  // Something being worked out (.spinning: a count still to come, a badge for a step completing by itself, a button whose
  // check runs) has a comet run along its edge: drawn here after every render, an SVG measured to the element (app.css
  // .comet) — its path the element's outline, half over it and half outside, a drop-shaped head and a tail half the
  // path long thinning and fading to nothing. One pace for every element (COMET_SPEED, in pixels along the edge), and the
  // clock sets the phase, so a redraw — the page drawn again every few seconds — leaves it where it was.
  const COMET_SPEED = 60, COMET_LAYERS = 40, COMET_HEAD = 2.56;  // px per second along the edge; strokes in the tail (enough that it reads as one gradient); the head's width
  const COMET_FADE = 0.85, COMET_CURVE = 1.7;  // how solid the tail is where it leaves the head, and how fast it fades to nothing (1: evenly; more: sooner)
  function comets() {
    if (typeof document === "undefined" || !document.querySelectorAll) return;
    const els = document.querySelectorAll(".spinning");
    for (const el of els) {
      if (el.querySelector("svg.comet")) continue;
      const w = el.offsetWidth, h = el.offsetHeight;
      if (!w || !h) continue;
      const r = Math.min(parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0, h / 2, w / 2);
      const edge = 2 * (w + h) - 8 * r + 2 * Math.PI * r, tail = edge / 2, period = edge / COMET_SPEED;
      let svg = '<svg class="comet" aria-hidden="true" width="' + w + '" height="' + h + '" data-css="--path-len:' + edge.toFixed(2) + 'px;--period:' + period.toFixed(3) + 's">';
      // the head: a round dot (the shortest dash, its round caps). The tail begins at the back of the dot, a radius behind
      // the head's front, narrower than the dot so the dot reads as a ball; each dash longer than the last and a little
      // thinner, the last nothing. --front is how far behind the comet's front a dash begins. The strokes lie on one
      // another, so what shows at a point of the tail is every stroke that reaches it: each one's opacity is what takes
      // the pile from the solidness wanted at the end of the one before (solid) to the one wanted at its own end.
      const lens = [0], solid = function (/** @type {number} */ d) { return COMET_FADE * Math.pow(Math.max(0, 1 - d / tail), COMET_CURVE); };
      for (let k = 1; k < COMET_LAYERS; k++) lens.push(tail * Math.pow(k / (COMET_LAYERS - 1), 1.6));
      for (let k = 0; k < COMET_LAYERS; k++) {
        const head = k === 0, f = k / (COMET_LAYERS - 1), len = head ? 0.1 : nthOf(lens, k), front = head ? 0 : COMET_HEAD / 2, width = head ? COMET_HEAD : COMET_HEAD * (0.75 - 0.65 * f),
          here = head ? 1 : solid(nthOf(lens, k - 1)), after = head || k === COMET_LAYERS - 1 ? 0 : solid(nthOf(lens, k)), alpha = head ? 1 : (here - after) / (1 - after);
        svg += '<rect x="0" y="0" width="' + w + '" height="' + h + '" rx="' + r.toFixed(2) + '" data-css="--front:' + (len + front).toFixed(2) + 'px;stroke-width:' + width.toFixed(2) + ';opacity:' + alpha.toFixed(3) +
          ';stroke-dasharray:' + len.toFixed(2) + ' ' + (edge - len).toFixed(2) + '"/>';
      }
      setHtml(el, svg + "</svg>", "beforeend");
      // every comet's animation started at the document's time zero: its place on the edge is the clock's, so one drawn
      // again (or drawn later, on another element) is where the last one was
      const drawn = el.lastElementChild, anims = drawn && drawn.getAnimations ? drawn.getAnimations({ subtree: true }) : [];
      for (const anim of anims) anim.startTime = 0;
    }
  }
  // spinning: the badge's border turns — something being worked out (a step completing by itself; always for "running")
  /** @param {string} status @param {string} text @param {boolean} [spinning] */
  function badge(status, text, spinning) { return '<span class="badge b-' + esc(status) + (spinning || status === "running" ? " spinning" : "") + '">' + esc(text) + "</span>"; }
  // Event log categories (the server sends the English key).
  /** @type {Row} */
  const EVENT_KINDS = { settings: N("settings"), "warm-up": N("warm-up"), "record size": N("record size"), benchmark: N("benchmark"), mqtt: N("mqtt"),
    playback: N("playback"), "now-playing": N("now-playing"), "next-episode": N("prefetch"), nowplaying: N("now-playing"), nextepisode: N("prefetch"), update: N("update"),
    optimizer: N("optimizer"), "library health": N("library health") };
  /** @type {Record<string, string>} */
  const EVENT_ICONS = { optimizer: "optimizer", sync: "sync", tools: "tools", update: "updates", settings: "prefs", "library health": "library", benchmark: "speed" };
  /** @type {Row} */
  const STATUS_TEXT = { pass: T("Pass"), warn: T("Warning"), fail: T("Fail"), info: T("Info") };

  // --------------------------------------------------------------- saving
  let pending = /** @type {Row} */ ({}), saveTimer = /** @type {number|undefined} */ (undefined);
  /** @param {string} sec @param {string} key @param {unknown} val */
  function setLocal(sec, key, val) { S[sec][key] = val; }
  /** @param {string} sec @param {string} key @param {unknown} val @param {boolean} now */
  function queueSave(sec, key, val, now) {
    setLocal(sec, key, val);
    pending[sec] = pending[sec] || {};
    pending[sec][key] = val;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(flush, now ? 0 : 400);
  }
  function flush() {
    const body = pending; pending = {};
    if (!Object.keys(body).length) return Promise.resolve();
    return api("/api/settings", body).then(function (r) {
      S = r.settings; if (ST) ST.settings = S; saved();
      if (r.moved && r.moved.length) toast(T("Saved. {services}: the saved sign-in only went to the old address, so sign in or enter the key again for the new one", { services: r.moved.join(", ") }), true);
      else toast(T("Saved"));
      return load();
    }).catch(function (e) { toast(T("Not saved: {why}", { why: e.message })); return load(); });
  }

  // ------------------------------------------------------------- planning
  // The L2ARC plan (dionysus/warmup.py plan()) comes from the server with every state; a change
  // saves and reloads straight away, so it's always current.

  // ---------------------------------------------------------------- pages
  // a Health group's heading: TrueNAS and ZFS each behind its mark, Media Datasets behind TrueNAS's dataset icon
  /** @param {Row} g */
  function groupTitle(g) {
    const t = esc(g.title);
    if (g.id === "zfs") return t.replace("TrueNAS", brand("truenas") + "TrueNAS").replace("ZFS", brand("openzfs") + "ZFS");
    if (g.id === "datasets") return icon("dataset") + t;
    return t;
  }
  function pageHealth() {
    const h = ST.health;
    if (!h) return top(T("Health"), H("Running the first checks…"), "") + '<p class="muted">' + H("Checking {server}, your media mounts and ZFS. This takes a few seconds.") + "</p>";
    const c = h.counts;
    let out = top(T("Health"),
      H("Checks run on startup, every 6 hours, and whenever settings change. Last run {when}.", { when: ago(h.at) }),
      '<button type="button" class="btn pri' + (ST.checking ? " spinning" : "") + '" data-act="recheck"' + (ST.checking ? " disabled" : "") + ">" + (ST.checking ? H("Checking…") : H("Re-run All Checks")) + "</button>");
    out += banner(h.summary, false);
    const hj = ST.job;
    if (hj && hj.running) {
      out += '<div class="note">' + jobIcon(hj) + "<strong>" + esc(jobTitle(hj)) + "</strong>" + jobProgress(hj) +
        '<div><a href="/optimizer" data-nav>' + H("Open the Optimizer page") + '</a> · <button class="link" type="button" data-act="job" data-job="cancel">' + H("Cancel") + "</button></div></div>";
    }
    out += '<div class="tiles">' +
      tile(c.pass, P(c.pass, "check passed", "checks passed"), "var(--ok)") +
      tile(c.warn, P(c.warn, "warning — features still run", "warnings — features still run"), "var(--warn)") +
      tile(c.fail, P(c.fail, "failure", "failures"), c.fail ? "var(--bad)" : "var(--muted)") + "</div>";
    out += '<div class="stack">';
    h.groups.forEach(function (/** @type {Row} */ g) {
      out += '<section class="card" id="' + esc(g.id) + '">' + heading(groupTitle(g), esc(g.hint));
      if (g.table && g.table.length) {
        out += '<div class="tbl-wrap"><table class="tbl"><thead><tr><th scope="col">' + H("Library") + '</th><th scope="col">' + H("Folders ({server} → here)") +
          '</th><th scope="col">' + H("Items") + '</th><th scope="col">' + H("Readable here") + '</th><th scope="col">' + H("Record size") + info(RS_HELP, T("Record size")) + "</th></tr></thead><tbody>";
        g.table.forEach(function (/** @type {Row} */ r) {
          const folders = r.folders.length ? r.folders.map(function (/** @type {Row} */ f) {
            return '<div class="mono">' + esc(f.plex_path) + (f.local_path !== f.plex_path ? ' <span class="muted">→ ' + esc(f.local_path) + "</span>" : "") + "</div>";
          }).join("") : '<span class="muted">' + links(r.detail || "") + "</span>";
          out += "<tr><td>" + libIcon(r.library) + esc(r.library) + "</td><td>" + folders + '</td><td class="nw">' + (r.status === "info" ? "—" : fmtNum(r.count)) +
            "</td><td>" + badge(r.status, r.badge || STATUS_TEXT[r.status] || r.status) +
            (r.status !== "pass" && r.status !== "info" ? '<div class="det">' + links(r.detail) + "</div>" : "") + "</td><td>" + recordCell(r.record) + "</td></tr>";
        });
        out += "</tbody></table></div>";
        g.table.forEach(function (/** @type {Row} */ r) {
          if (r.fix) out += '<div class="fix">' + navLinks(H("<strong>{library}:</strong> {fix}", { library: r.library, fix: r.fix })) +
            // (the folder its files were found in, mapped in one click: the same mapping Media Mappings' list saves)
            (r.fix_map ? ' <button class="btn sm" type="button" data-map-use="' + esc(r.fix_map.plex) + '" data-map-server="' + esc(r.fix_map.server || "plex") + '" data-map-local="' + esc(r.fix_map.local) + '">' + H("Use {path}", { path: r.fix_map.local }) + "</button>" : "") + "</div>";
        });
      }
      if (g.datasets && g.datasets.length) {
        out += '<div class="tbl-wrap"><table class="tbl"><thead><tr><th scope="col">' + H("Dataset") + "</th>" +
          DS_COLUMNS.map(function (col) { return '<th scope="col">' + col[0] + info(col[1], col[0]) + "</th>"; }).join("") + "</tr></thead><tbody>";
        g.datasets.forEach(function (/** @type {Row} */ r) {
          /** @param {Row} x */
          const cell = function (x) { return x ? badge(x.status, x.badge || STATUS_TEXT[x.status] || x.status) + (x.text ? '<div class="det">' + esc(x.text) + "</div>" : "") : '<span class="muted">—</span>'; };
          out += '<tr><td class="mono nw">' + esc(r.dataset) + (r.mountpoint !== r.dataset ? '<div class="det">' + H("at {path}", { path: r.mountpoint }) + "</div>" : "") + "</td><td>" + cell(r.in_use) + "</td><td>" + cell(r.cache) + "</td><td>" + dsRecordCell(r) + "</td><td>" + cell(r.file_rs) + "</td><td>" + cell(r.compression) + "</td><td>" + cell(r.atime) + "</td><td>" + cell(r.l2arc) + "</td></tr>";
        });
        out += "</tbody></table></div>";
        g.datasets.forEach(function (/** @type {Row} */ r) { r.fixes.forEach(function (/** @type {Row} */ it) { out += itemRow(it); }); });
      }
      g.items.forEach(function (/** @type {Row} */ it) { out += itemRow(it); });
      out += "</section>";
    });
    out += "</div>";
    return out;
  }

  // Health → Libraries: each library's record size, with the one recommended for its media.
  const RS_HELP = H("The block size ZFS uses for new files, read from the library’s dataset, and the one recommended for the library from its average bitrate:" +
    "<ul><li><strong>512K</strong>: under 1 Mbps (music, audiobooks)</li><li><strong>1M</strong>: up to 15 Mbps (FLAC, SD to 1080p encodes)</li>" +
    "<li><strong>2M</strong>: up to 40 Mbps (4K encodes, 1080p remuxes)</li><li><strong>4M</strong>: above 40 Mbps (4K remuxes)</li>" +
    "<li><strong>128K</strong>: files under 1 MB, which fit in a block or two anyway</li></ul>" +
    "<strong>Second best</strong>: the neighbour on the side the bitrate leans to. <strong>Ideal</strong>: the dataset uses the recommended size. <strong>Pass</strong>: it uses the second best — " +
    "fine too, so a library near the line between two doesn’t flip back and forth. <strong>Warning</strong>: neither.<br><br>" +
    "<strong>To fix a warning</strong>:") + " " + howtoH("truenas.record_size_library") + " " + H(
    "It only applies to files written afterwards; on <a href=\"/optimizer\" data-nav>the Optimizer page</a>, <strong>TrueNAS compression &amp; record size</strong> writes the existing ones again. " +
    "If other libraries on the same dataset need a different size, see Media Datasets below.");
  const DS_RS_HELP = H("<strong>What it checks</strong>: that the dataset’s record size — the largest block ZFS writes a file in — suits every library on it. " +
    "Each library’s recommended size and second best come from its average bitrate (see Libraries above); one of them is <strong>Pass</strong>.<br><br>" +
    "<strong>Why it matters</strong>: ZFS reads, caches and compresses whole records. Too small, and big video files take many more reads and use more RAM to track in the cache; " +
    "too large, and small files (music, audiobooks) waste cache space on data nobody asked for.<br><br>" +
    "<strong>To fix a warning</strong>:") + " " + howtoH("truenas.record_size") + " " + howtoH("truenas.own_dataset");
  const FILE_RS_HELP = H("<strong>What it checks</strong>: that every file on the dataset is written in blocks of the dataset’s record size. Each health check looks at every file " +
    "(their details, not their contents — a fraction of a second). Files smaller than one record don’t count: they’re a single block of their own size.<br><br>" +
    "<strong>Why it matters</strong>: ZFS uses a record size only for files written after it’s set. Files written before keep their old block size — and with it the slower reads " +
    "and cache use the dataset’s setting was chosen to avoid — until they’re written again.<br><br>" +
    "<strong>To fix a warning</strong>: on <a href=\"/optimizer\" data-nav>the Optimizer page</a>, <strong>TrueNAS compression &amp; record size</strong> writes those files again, one at a time.");
  const COMP_HELP = H("<strong>What it checks</strong>: the dataset’s compression. Video barely compresses, but fonts, the index, tags and the padding at the end of each file do — and the index is cached with the start of every file, so the smaller it is, the more fits in the cache.<br><br>" +
    "<strong>Pass</strong>: ZSTD at levels 3 to 19. <strong>ZSTD-3</strong> (plain “ZSTD” in TrueNAS) is recommended. From level 3, ZFS gives up early on what won’t compress, so video costs almost nothing to try. " +
    "Higher levels make marginally smaller files but use more CPU when writing (imports, the optimizer); reading is no slower at any level. On a mostly idle NAS, a higher level is fine — your choice.<br><br>" +
    "<strong>Warning</strong>: ZSTD-1 and 2 (slightly less compression, and no faster in practice), LZ4 and ZSTD-FAST (less compression), and anything else (off, GZIP — also slower to read —, ZLE, LZJB).<br><br>" +
    "<strong>To fix a warning</strong>:") + " " + howtoH("truenas.compression") + " " + H(
    "Files keep the compression they were written with; on <a href=\"/optimizer\" data-nav>the Optimizer page</a>, <strong>TrueNAS compression &amp; record size</strong> writes them again. Files already written with ZSTD 3 to 19 are never written again just because the level changed.");
  const ATIME_HELP = H("<strong>What it checks</strong>: whether ZFS notes when each file was last read (atime). With it on, every read of a film or an episode " +
    "also writes to the disks, only to note the time. Neither Plex nor Dionysus uses it, and TrueNAS turns it on for new datasets, so it’s taken to be on by mistake.<br><br>" +
    "<strong>Pass</strong>: off. <strong>Warning</strong>: on — unless <strong>Keep access times</strong> is ticked in <a href=\"/system#truenas\" data-nav>System → TrueNAS</a>, for when something else needs it.<br><br>" +
    "<strong>To fix a warning</strong>:") + " " + howtoH("truenas.atime_dataset") + " " + H(
    "Nothing is rewritten: the files stay as they are, and only when each was last read stops being noted.");
  /** @param {Row} record */
  function recordCell(record) {
    if (!record || !record.best) return '<span class="muted">—</span>';
    /** @type {Record<string, string>} */
    const badges = { ideal: badge("pass", T("Ideal")), pass: badge("pass", T("Pass")), warn: badge("warn", T("Warning")), info: badge("info", T("Not checked")) };
    /** @param {string} label @param {number} v */
    const line = function (label, v) { return '<div class="det">' + esc(label) + ' <span class="mono">' + (v ? esc(fmtRs(v)) : "—") + "</span></div>"; };
    return badges[record.status] + line(T("Dataset"), record.rs) + line(T("Recommended"), record.best) + line(T("Second best"), record.alt);
  }
  // Media Datasets → Record size: the size, how the files compare, and whether it suits every library on it
  /** @param {Row} r */
  function dsRecordCell(r) {
    const x = r.recordsize;
    if (!x) return '<span class="muted">—</span>';
    return badge(x.status, x.badge || STATUS_TEXT[x.status] || x.status) + (x.text ? '<div class="det mono">' + esc(x.text) + "</div>" : "") +
      (x.lines || []).map(function (/** @type {Row} */ l) { return '<div class="det">' + links(msg(l)) + "</div>"; }).join("");
  }


  // Media Datasets table: each column's explanation sits behind an ⓘ in its header.
  /** @type {[string, string][]} */
  const DS_COLUMNS = [
    [H("In use"), H("Which libraries are on the dataset. A dataset mounted in this app with no {server} library on it is flagged, " +
      "in case a mount is pointing at the wrong place. Libraries unticked in <a href=\"/system#mappings\" data-nav>System → Media Mappings</a> show as “caching off”: " +
      "only their record size is checked.")],
    [H("Cache settings"), H("<strong>primarycache=all</strong> is needed for any caching: ZFS only keeps in RAM, and only copies to the SSD, " +
      "data that passed through RAM. With <strong>metadata</strong>, nothing is cached and no feature can help.<br><br>" +
      "<strong>secondarycache=all</strong> lets that data go on to the SSD cache (L2ARC). Only caching that needs an L2ARC (warm-up, and Prefetch’s L2ARC-only choices) needs it.")],
    [H("Dataset record size"), DS_RS_HELP],
    [H("File record size"), FILE_RS_HELP],
    [H("Compression"), COMP_HELP],
    [H("Access times"), ATIME_HELP],
    ["L2ARC", H("The SSD cache devices on the dataset’s pool, and how much they hold. Only warm-up and Prefetch’s L2ARC-only choices need an L2ARC; " +
      "Now Playing Cache and Prefetch work from RAM.")]
  ];

  // A place in the app named in server text is a link to it: "[System → Plex](/system#plex)" (the text escaped first)
  const NAV_LINK = /\[([^\]]+)\]\((\/[a-z0-9-]*(?:#[a-z0-9-]+)?)\)/g;
  /** @param {string} text */
  function links(text) {
    return navLinks(esc(text));
  }
  // The same in HTML already made (an H() text, its values escaped as they were filled in)
  /** @param {string} html */
  function navLinks(html) {
    return html.replace(NAV_LINK, '<a href="$2" data-nav>$1</a>');
  }
  // The same text where a link can't go (a tooltip, a count's note): each place is just its name, "System → Plex"
  /** @param {string} text */
  function unlinked(text) {
    return String(text).replace(NAV_LINK, "$1");
  }
  // Text from the server for an ⓘ (a check's help, an option's): plain text with its [links](/page), and the few marks
  // help is written with kept — <strong>, <em>, <code>, <br>, bare — so they show as marks, not as code. Anything else
  // shows as written (escaped). Every ⓘ is tested for markup shown as text (test_info_boxes_show_no_code).
  /** @param {string} text */
  function richText(text) {
    return links(text).replace(/&lt;(\/?)(strong|em|code)&gt;|&lt;br ?\/?&gt;/g, function (/** @type {string} */ m, /** @type {string} */ close, /** @type {string} */ tag) { return tag ? "<" + close + tag + ">" : "<br>"; });
  }
  /** @param {Row} it @param {string} [extra] */
  function itemRow(it, extra) {
    let out = '<div class="row">' + badge(it.status, STATUS_TEXT[it.status] || it.status) + '<div class="grow"><div class="what">' + esc(it.title) +
      (it.help ? info(it.help, it.title) : "") + '</div><div class="det">' + links(it.detail) + "</div>";
    if (it.fix || it.fix_cmd) {
      // {APP} in a command is this app's own address (e.g. to download a script it serves).
      const cmd = it.fix_cmd ? it.fix_cmd.split("{APP}").join(location.origin) : "";
      out += '<div class="fix">' + links(it.fix);
      if (cmd) out += '<div class="cmd"><code class="s-wspre">' + esc(cmd) + '</code><button type="button" class="btn" data-copy="' + esc(cmd) + '">' + H("Copy") + "</button>" +
        '<button class="btn' + (ST.checking ? " spinning" : "") + '" type="button" data-act="recheck"' + (ST.checking ? " disabled" : "") + ">" + (ST.checking ? H("Checking…") : H("Re-test")) + "</button></div>";
      out += "</div>";
    }
    if (it.link && it.link.job) out += '<div class="det"><button class="link" type="button" data-act="proc-failed" data-job="' + esc(it.link.job) + '">' + esc(it.link.text) + "</button></div>";
    else if (it.link) out += '<div class="det"><a href="' + esc(it.link.href) + '" data-nav>' + esc(it.link.text) + "</a></div>";
    return out + (extra || "") + "</div></div>";
  }

  // A guided process, one step at a time. Every one in the app draws its steps with this (the Child Dataset's, Set Up the
  // Optimizer's: test_guided_processes_draw_their_steps_one_way): a step done (✓, greyed, a line on what it did), the one
  // to do now (boxed: what to do, its commands and buttons — or what's happening by itself, its chip saying so), and those
  // not done yet (faded, saying which step they wait for). steps: [{state: "done" | "now" | "later", title, sum (done:
  // what it did), body (now: what to do), chip (in place of Done or Do this now), why (later)}], each text HTML already
  // made. The box is id="guide-now", for a message to link to ([…](/page#guide-now)).
  /** @param {Row[]} steps */
  function guideSteps(steps) {
    let boxed = false;
    return '<ol class="gsteps">' + steps.map(function (/** @type {Row} */ s, /** @type {number} */ i) {
      const n = i + 1;
      if (s.state === "done") return '<li class="gstep done"><span class="gnum" aria-hidden="true">✓</span><div class="gbody"><div class="what">' + (s.chip || badge("pass", T("Done"))) + " " +
        n + ". " + s.title + "</div>" + (s.sum ? '<div class="det">' + s.sum + "</div>" : "") + "</div></li>";
      // said, stopping nothing, and not done: its number as a step not done has it (no tick), its chip the warning
      if (s.state === "warn") return '<li class="gstep"><span class="gnum" aria-hidden="true">' + n + '</span><div class="gbody"><div class="what">' + (s.chip || badge("warn", T("Warning"))) + " " +
        n + ". " + s.title + "</div>" + (s.sum ? '<div class="det">' + s.sum + "</div>" : "") + "</div></li>";
      if (s.state === "later" || boxed) return '<li class="gstep later"><span class="gnum" aria-hidden="true">' + n + '</span><div class="gbody"><div class="what">' + badge("info", T("Not yet")) + " " +
        n + ". " + s.title + '</div><div class="det">' + (s.why || H("Not yet: after step {n}.", { n: n - 1 })) + "</div></div></li>";
      boxed = true;
      return '<li class="gstep now" id="guide-now"><span class="gnum" aria-hidden="true">' + n + '</span><div class="note"><div class="what">' + (s.chip || badge("warn", T("Do this now"))) + " <strong>" +
        n + ". " + s.title + "</strong></div>" + (s.body ? '<div class="s-mt6">' + s.body + "</div>" : "") + "</div></li>";
    }).join("") + "</ol>";
  }
  // The last step of a guided process, its button: to do now once every step before it is done, else not yet
  /** @param {Row[]} steps @param {string} title @param {string} body */
  function guideLast(steps, title, body) {
    const open = !steps.some(function (/** @type {Row} */ s) { return s.state !== "done" && s.state !== "warn"; });
    return { state: open ? "now" : "later", title: title, body: body, why: H("Not yet: after step {n}.", { n: steps.length }) };
  }

  /** @param {number} n @param {string} label @param {string} color */
  function tile(n, label, color) {
    return '<div class="card tile"><div class="big" data-css="color:' + color + '">' + esc(n || 0) + '</div><div class="det s-m0">' + esc(label) + "</div></div>";
  }
  // A page's title, what it's about and its buttons — with, on a page under another (a tool's, under Tools: pageParent), a
  // back arrow beside the title to that page, hanging in the margin so the title keeps its line
  /** @param {string} title @param {string} sub @param {string} actions */
  function top(title, sub, actions) {
    const up = pageParent(page), name = up && T(up.name);
    const back = up ? '<a class="backto" href="/' + up.page + '" data-nav title="' + H("Back to {page}", { page: name }) + '" aria-label="' + H("Back to {page}", { page: name }) + '">' +
      '<svg class="ico" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg></a>' : "";
    return '<div class="top"><div>' + (back ? '<div class="titlerow">' + back + "<h1>" + esc(title) + "</h1></div>" : "<h1>" + esc(title) + "</h1>") +
      '<div class="sub">' + sub + "</div></div>" + (actions || "") + "</div>" + pairAsks();
  }
  // the page a page is under, its back arrow's (top): a tool's is Tools; the menu's own pages are under none
  /** @param {string} p */
  function pageParent(p) { return TOOL_PAGES[p] ? { page: "tools", name: N("Tools") } : null; }
  // Pair Now pressed on the Dionysus at a mirror's site (peerlink.py asks): said at the top of every page here, with where
  // to press it — or that no library here is mirrored by that server yet, so the Mirror page comes first
  function pairAsks() {
    const asked = (ST && ST.peer && ST.peer.asked) || {};
    return Object.keys(asked).map(function (sid) {
      const a = asked[sid], n = Math.max(1, Math.ceil((a.left || 0) / 60));
      // its picture and code first — what its own pages show as its own, so the two can be compared before anything is trusted
      const who = (a.id ? identicon(a.id, "sm") : "") + "<strong>" + esc(T("{name} Wants to Pair with You", { name: a.name })) + "</strong>" +
        (a.fingerprint ? ' <span class="muted">' + esc(a.fingerprint) + "</span>" : "");
      return '<div class="note">' + who + "<br>" + links(a.wanted
        ? T("Check that the picture matches what that Dionysus shows as its own, then press Pair Now on [System → Mirror Dionysus](/system#peer) within {n} minutes — entering the code it shows there proves the pairing.", { n: n })
        : T("No library here is mirrored by {server} yet: choose one on the [Mirror page](/mirrors), then press Pair Now on [System → Mirror Dionysus](/system#peer).", { server: a.server })) + "</div>";
    }).join("");
  }
  /** @param {string} feature */
  function rec(feature) {
    const r = ST.health && ST.health.recommendations.filter(function (/** @type {Row} */ x) { return x.feature === feature; })[0];
    if (!r) return "";
    let text = /** @type {Row} */ ({ use: T("Recommended"), maybe: T("Check first"), avoid: T("Unavailable") })[r.verdict];
    // Warm-up blocked by a missing SSD cache says so; anything else needs a setting changed.
    if (r.verdict === "avoid") text = feature === "warmup" && ST.l2arc === "absent" ? T("L2ARC required") : T("Configuration required");
    return badge(r.verdict, text);
  }
  /** @param {string} feature */
  function unavailable(feature) {
    const r = ST.health && ST.health.recommendations.filter(function (/** @type {Row} */ x) { return x.feature === feature; })[0];
    return r && r.verdict === "avoid" ? r.reason : "";
  }
  // Why a feature can't run on this NAS right now ("" if it can).
  /** @param {string} sec */
  function blocked(sec) {
    if (sec === "warmup" && ST.l2arc === "absent") return T("Needs an L2ARC (SSD cache) on the media pool");
    return unavailable(sec);
  }
  // On means switched on AND able to run. An unavailable feature shows as off and can't be
  // switched on; its saved choice is kept, so it comes back by itself once the problem is fixed.
  /** @param {string} sec */
  function isOn(sec) {
    if (sec === "warmup") return warmActive();
    return !!S[sec].enabled && !blocked(sec);
  }
  // Warm-up has no switch: it's on when a library has a schedule (and it can run here).
  function warmActive() {
    const sc = (ST.warmup && ST.warmup.schedules) || {};
    return !blocked("warmup") && Object.keys(sc).some(function (k) { return sc[k] !== "none"; });
  }
  /** @param {string} sec @param {string} label */
  function toggle(sec, label) {
    const why = blocked(sec);
    return '<button class="sw" type="button" aria-pressed="' + (isOn(sec) ? "true" : "false") + '" aria-label="' + esc(label) + '" data-toggle="' + sec + '"' +
      (why ? ' disabled title="' + esc(why) + '"' : "") + "><span></span></button>";
  }
  /** @param {string} sec @param {string} html */
  function unavailableNote(sec, html) {
    return '<div class="note">' + H("<strong>Not available:</strong>") + " " + html +
      (S[sec].enabled ? " " + H("It switches back on by itself once that’s fixed.") : "") + "</div>";
  }
  /** @param {string} sec @param {string} [show] @param {string} [hide] */
  function guideBtn(sec, show, hide) {
    return '<button class="link" type="button" data-guide="' + sec + '" aria-expanded="' + !!guides[sec] + '">' + (guides[sec] ? hide || H("Hide how it works") : show || H("How it works")) + "</button>";
  }
  /** @param {string} sec @param {string[][]} cols */
  function guide(sec, cols) {
    if (!guides[sec]) return "";
    return '<div class="guide">' + cols.map(function (/** @type {string[]} */ c) { return "<div><h3>" + c[0] + "</h3><p>" + c[1] + "</p></div>"; }).join("") + "</div>";
  }
  // ---- The settings (dionysus/settings.toml), each drawn by the shared drawer (/static/settings.js, MyStandards'
  // settingslib) by its id: its row — the ⓘ and its info (what it does, when to use it, its configuration), its label
  // and summary, its field, the ↺ — the same wherever it's put. A page puts setRow(id) where a setting goes, and render()
  // fills each in (fillRows); a change is saved at once (saveSetting), to where settings.toml says it's kept.
  // (null until the catalog is fetched, before any page draws a setting)
  let CATALOG = /** @type {SettingsCatalog} */ (/** @type {unknown} */ (null)), DRAW = /** @type {SettingsDrawer} */ (/** @type {unknown} */ (null));
  /** @type {Record<string, string>} */
  const SWITCHES = { nowplaying: "nowplaying_enabled" };   // (the switches drawn in a card's heading, by their card)

  // a setting's definition, by an id the catalog gave: checked, never taken on trust
  /** @param {string | null | undefined} id @returns {SettingDef} */
  function settingDef(id) { const def = id ? CATALOG.settings[id] : undefined; if (!def) throw new Error("no setting " + id); return def; }
  // where a setting is saved, its key's parts: a section and a name in it ("plex.url"), or a set's, its member between
  // ("servers.<server>.url")
  /** @param {string | null} [id] @returns {[string, string, ...string[]]} */
  function savedAt(id) {
    const said = settingDef(id).saved_says; if (!said) throw new Error(id + " isn't saved anywhere");
    const [sec, name, ...rest] = said.key.split(".");
    if (sec === undefined || name === undefined) throw new Error(id + " is saved in no section: " + said.key);
    return [sec, name, ...rest];
  }
  // a setting that's one for each member of a set (an added media server's: settings.toml's servers set): the member it's
  // drawn for ("" for a setting in no set), and what's saved for that member — S.servers[member]
  /** @param {unknown} member */
  function memberOf(member) { return Array.isArray(member) ? String(member[0] || "") : member ? String(member) : ""; }
  /** @param {string | null | undefined} id @param {unknown} member */
  function memberSaved(id, member) { const p = savedAt(id); return ((S && S[p[0]]) || {})[memberOf(member)] || {}; }
  /** @param {string | null | undefined} id @param {unknown} member */
  function settingValue(id, member) {
    const p = savedAt(id), sec = S && S[p[0]];
    if (memberOf(member)) return settingDef(id).kind === "secret" ? undefined : memberSaved(id, member)[nthOf(p, p.length - 1)];
    return !sec || settingDef(id).kind === "secret" ? undefined : sec[p[1]];   // (a secret: never on the page, only whether one is set)
  }
  /** @param {string} id @param {string | null} [member] @param {unknown} [value] */
  function saveSetting(id, member, value) {
    const p = savedAt(id), m = memberOf(member), body = /** @type {Row} */ ({});
    if (m) {   // (one server's setting: sent under its id, the rest of it kept)
      const k = nthOf(p, p.length - 1), mv = value === undefined ? (settingDef(id).default === undefined ? "" : settingDef(id).default) : value;
      body[p[0]] = {}; body[p[0]][m] = {}; body[p[0]][m][k] = mv;
      if (S[p[0]][m] && settingDef(id).kind !== "secret") S[p[0]][m][k] = mv;
      return api("/api/settings", body).then(function (r) {
        S = r.settings; if (ST) ST.settings = S; saved();
        toast(T("Saved"));
        return Promise.all([load(), loadCatalog()]);
      }).catch(function (e) { void load(); throw e; });
    }
    const v = value === undefined ? ((ST.defaults || {})[p[0]] || {})[p[1]] : value;   // (undefined: back to its default)
    body[p[0]] = {};
    body[p[0]][p[1]] = v === undefined ? "" : v;
    setLocal(p[0], p[1], body[p[0]][p[1]]);
    return api("/api/settings", body).then(function (r) {
      S = r.settings; if (ST) ST.settings = S; saved();
      toast(T("Saved"));
      return Promise.all([load(), loadCatalog()]);
    }).catch(function (e) { void load(); throw e; });
  }
  function loadCatalog() {
    return api("/api/settings/catalog").then(function (c) {
      CATALOG = c;
      DRAW = window.SettingsLib.make({
        catalog: c, t: T, save: saveSetting,
        change: function (id, member, value) {   // (as it's moved: the lines worked out from it follow)
          const p = savedAt(id);
          if (memberOf(member)) return;   // (a server's own setting: nothing on the page is worked out from it)
          if (value === undefined || !S) { setTimeout(function () { markDefaults(main); }, 0); return; }
          setLocal(p[0], p[1], value);
          markDefaults(main);
          refreshRamLines();
          if (p[0] === "warmup") {   // (the sizing table and the estimate follow as you type)
            const siz = main.querySelector(".sizing"), est = main.querySelector(".est");
            if (siz) setHtml(siz, sizingHtml(true), "outer");
            if (est) setHtml(est, estimateHtml(), "outer");
          }
        },
        tag: function (set) {
          if (!SETTING_ICON[set.id]) return null;
          const t = document.createElement("span");
          setHtml(t, mark(SETTING_ICON[set.id] || ""));
          return t;
        },
        extra: function (set) {
          const now = note(set.id).now;
          if (!now) return [];
          const words = document.createElement("span");
          setHtml(words, now);
          return [[T("Here now"), words]];
        },
        classes: { info: "info set-info", revert: "revert set-revert", pop: "infopop set-pop", para: "ipara set-para", saved: "mono set-saved" },   // (the bubble: the app's own)
        value: function (id, member) { return settingValue(id, member); },
        state: function (id, member) {
          const p = savedAt(id);
          if (memberOf(member)) return settingDef(id).kind === "secret" && S ? { set: !!memberSaved(id, member)[nthOf(p, p.length - 1) + "_set"] } : null;
          if (id === "warmup_pacing_percent" && S && ST) return { shown: !S.warmup.pacing_auto || !ST.l2arc_rate };   // (automatic pacing that can't read ZFS's rate falls back to it)
          return settingDef(id).kind === "secret" && S ? { set: !!S[p[0]][p[1] + "_set"] } : null;
        },
      });
      if (ST && !editing()) render();
    });
  }
  // What the page knows now about a setting, beyond its info in settings.toml: s, a line under its row; now, said in
  // its bubble (worked out each time it's drawn or opened).
  /** @type {Row} */
  const NOTES = {
    warmup_pacing_auto: function () {
      const fill = ST.l2arc_fill, rate = ST.l2arc_rate, mbs = function (/** @type {number} */ b) { return T("{n} MB/s", { n: dec(b / 1e6, b < 1e7 ? 1 : 0) }); };
      return { s: !S.warmup.pacing_auto ? "" : rate ? H("Reads from the disks at up to {rate} — just under the {fill} ZFS copies to the SSD.", { rate: mbs(rate), fill: mbs(fill) }) :
        H("Couldn’t read how fast ZFS fills the L2ARC (l2arc_write_max), so the share of disk time below is used until it can.") };
    },
    general_ram_reserve_gb: function () {
      const r = ST.ram;
      return { now: r && r.cache_max ? H("<strong>Total memory available</strong> is what the ZFS cache holds ({size}) plus free RAM; RAM used by apps and services doesn’t count. " +
        "<strong>Available now</strong> is that minus the reserve: what Now Playing Cache and Prefetch share. Both change as apps use more or less RAM.", { size: fmtBytes(r.arc_size || 0) }) : "" };
    },
    nowplaying_ram_percent: function () { return { now: ramNow("nowplaying") }; },
    nextepisode_ram_percent: function () { return { now: ramNow("nextepisode") }; },
    plex_url: function () { return { now: H("Likely {url}", { url: ST.host ? "https://" + ST.host + ":32400" : "https://192.168.1.10:32400" }) }; },
    truenas_url: function () { return { now: H("Likely {url}", { url: ST.host ? "https://" + ST.host : "https://192.168.1.10" }) }; },
  };
  /** @param {string} feature */
  function ramNow(feature) {
    const r = ST.ram;
    if (!r || !r.usable) return r && r.cache_max ? H("No ZFS cache is left after the reserve (<a href=\"/caching#arc\" data-nav>Caching → Cache Settings</a>).") : "";
    return H("{pct}% of the {usable} available now: total memory available {avail} minus {reserve} left for the rest of the NAS (see “Reserve ZFS cache”).",
      { pct: S[feature].ram_percent, usable: fmtBytes(r.usable), avail: fmtBytes(r.available), reserve: fmtBytes(r.reserve) });
  }
  /** @param {string} id */
  function note(id) { return ST && NOTES[id] ? NOTES[id]() : {}; }
  // The media servers set up here, named as a sentence says them — "Plex", "Jellyfin", "Plex and Audiobookshelf" — Plex
  // with none to name: what {server} says in any text that isn't given one (i18n.js standing; the server's own messages
  // say it the same way: App.server_names). So text about what any server does says {server}, never "Plex".
  // @testable: serverNames — pure: the names of ``servers`` (the state's "servers") as a sentence says them, joined by ``say``
  /** @param {Row[]} servers @param {(s: string, vars: Row) => string} say */
  function serverNames(servers, say) {
    const names = (servers || []).map(function (/** @type {Row} */ s) { return s.product; }).filter(function (/** @type {string} */ n, /** @type {number} */ i, /** @type {string[]} */ all) { return n && all.indexOf(n) === i; });   // (each kind once, however many of it)
    return names.length < 2 ? names[0] || "Plex" : say("{list} and {last}", { list: names.slice(0, -1), last: names[names.length - 1] });
  }
  // @end
  PCI18N.standing.server = function () { return serverNames((ST || {}).servers, T); };
  // whether a media server set up here has its address and its secret (Plex's token, another's API key)
  function serverSet() { return (ST.servers || []).some(function (/** @type {Row} */ s) { return s.configured; }); }
  /** @param {string} id @param {string} [member] */
  function setRow(id, member) {
    const s = note(id).s;
    return '<div data-setrow="' + esc(id) + '"' + (member ? ' data-setmember="' + esc(member) + '"' : "") + "></div>" + (s ? '<div class="chkblk"><div class="help">' + s + "</div></div>" : "");
  }
  /** @param {Field} root */
  function fillRows(root) {
    root.querySelectorAll("[data-setrow]").forEach(function (/** @type {Row} */ slot) {
      const m = slot.getAttribute("data-setmember"), known = !m || (CATALOG && (CATALOG.states || {})[slot.getAttribute("data-setrow") + "|" + m]);   // (a server added a moment ago: drawn once the catalog has it)
      const r = DRAW && known && (m ? DRAW.draw(slot.getAttribute("data-setrow"), m) : DRAW.draw(slot.getAttribute("data-setrow")));
      if (r) slot.replaceWith(r); else slot.remove();
    });
    markDefaults(root);
  }
  // A row whose setting (and each sub-setting) is at its default: its ↺ is kept out of sight, as it always was here — shown
  // only once there's something to go back from
  /** @param {Field} root */
  function markDefaults(root) {
    if (!CATALOG || !S) return;
    root.querySelectorAll("[data-setting]").forEach(function (/** @type {Row} */ r) {
      const def = settingDef(r.getAttribute("data-setting"));
      if (!def) return;
      const m = r.getAttribute("data-member") || "";
      const at = [def.id].concat(def.subs || []).every(function (id) {
        const p = savedAt(id), d = m ? settingDef(id).default : ((ST.defaults || {})[p[0]] || {})[p[1]];
        return d !== undefined && String(settingValue(id, m)) === String(d);
      });
      r.classList.toggle("set-at-default", at);
    });
  }

  function estimateHtml() {
    const st = ST.library.stats, p = ST.plan;
    if (!st.scanned_at || !p) return '<div class="est"><div class="muted">' + (ST.library.scanning ? H("Reading your libraries to estimate space…") : H("Connect {server} to see a space estimate.")) + "</div></div>";
    const need = p.need_max + p.reserve, l2 = p.l2_total, used = p.planned_by_kind;
    const total = Math.max(l2 || 0, need, 1);
    /** @param {number} x */
    function pct(x) { return Math.max(0, Math.min(100, x / total * 100)).toFixed(2); }
    let head, cls;
    if (l2 == null) { head = T("Needs about {size} of L2ARC (incl. a {free} GB system buffer)", { size: fmtBytes(need), free: S.warmup.reserve_gb }); cls = ["info", T("L2ARC size unknown")]; }
    else {
      head = T("Needs {size} of your {l2} L2ARC", { size: fmtBytes(need), l2: fmtBytes(l2) });
      cls = /** @type {Row} */ ({ fits: ["pass", T("Fits")], tight: ["warn", T("Tight fit")], reduced: ["warn", T("Too big — seconds reduced automatically")],
        insufficient: ["fail", T("Doesn’t fit even at minimum seconds")], none: ["fail", T("No L2ARC found")] })[p.status];
    }
    let out = '<div class="est"><div class="s-dflex-wrap-jcsb-gap8-aib"><div class="s-fw600">' + esc(head) + "</div>" + badge(cls[0], cls[1]) + "</div>";
    out += '<div class="bar" role="img" aria-label="' + H("L2ARC space estimate") + '">' +
      '<div data-css="width:' + pct(used.movie) + '%;background:var(--c-movie)"></div><div data-css="width:' + pct(used.tv) + '%;background:var(--c-tv)"></div>' +
      '<div data-css="width:' + pct(used.audio) + '%;background:var(--c-audio)"></div>' +
      '<div data-css="width:' + pct(p.reserve) + '%;background:var(--c-res)"></div></div>';
    out += '<div class="legend"><span><i class="s-bgc-movie"></i>' + H("Movies {size}", { size: fmtBytes(used.movie) }) + "</span><span><i class=\"s-bgc-tv\"></i>" + H("TV {size}", { size: fmtBytes(used.tv) }) +
      '</span><span><i class="s-bgc-audio"></i>' + H("Audio {size}", { size: fmtBytes(used.audio) }) + "</span>" +
      '<span><i class="s-bgc-res"></i>' + H("System buffer {n} GB", { n: S.warmup.reserve_gb }) + "</span>" +
      (l2 != null ? "<span>" + H("Unused {size}", { size: fmtBytes(Math.max(0, l2 - need)) }) + "</span>" : "") + "</div>";
    if (p.status === "reduced" || p.status === "insufficient") {
      out += '<div class="help muted s-fs13-mt6">' + H("Will use: {list}", { list: p.libraries.map(function (/** @type {Row} */ r) { return T("{kind} {n} s", { kind: r.name, n: r.sec }); }) }) + "</div>";
    }
    out += "</div>";
    return out;
  }

  // How much cache the Lead-in Cache takes, worked out from your library: titles × average bitrate
  // × seconds of the start, plus a safety margin, counted in whole records as ZFS caches them.
  // Shown even without an L2ARC: the same lead-ins then take RAM instead.
  const SSD_SIZES = [128, 256, 500, 1000, 2000, 4000, 8000];  // GB, as drives are sold

  // What one file takes in the cache at a record size (dionysus/warmup.py cached_bytes()): its start —
  // the lead-in, never less than the metadata in front of the video and 60% of a record of video — in
  // whole records, and the whole records its metadata at the end takes.
  /** @param {number} n @param {number} record */
  function wholeRecords(n, record) { return n > 0 ? Math.ceil(n / record) * record : 0; }
  /** @param {number} lead @param {number} index @param {number} share @param {number} record @param {number} size @param {boolean} first @param {number} [front] */
  function cachedBytes(lead, index, share, record, size, first, front) {
    const head = Math.max(lead, (front || 0) + 0.6 * record) + (first ? index * share : 0);
    if (size && (size <= record || head >= size)) return size;
    const total = (head <= record ? record : head + record / 2) + (first || !index ? 0 : share * wholeRecords(index, record));
    return size ? Math.min(total, size) : total;
  }
  /** @param {number} n */
  function fmtRs(n) { return n >= 1048576 ? T("{n}M", { n: n / 1048576 }) : T("{n}K", { n: n / 1024 }); }
  // The four sizes of one library, in bytes and in L2ARC records (each record costs RAM to track).
  // Target follows the sliders; the others use the library's own seconds.
  /** @param {Row} r */
  function libSizes(r) {
    // (each size in bytes and in records; Your minimum and Yours only where the library's record size is known)
    /** @type {{tmin: {bytes: number, recs?: number}, target: {bytes: number, recs?: number}} & Row} */
    const out = {
      // Target: the files as the optimizer lays them out — next to nothing in front of the video, the metadata at the end
      tmin: { bytes: r.count * cachedBytes(0, r.index_avg, 1, r.rs_best, r.avg_size, false) },
      target: { bytes: r.count * cachedBytes(r.bps * estSec(r), r.index_avg, 1, r.rs_best, r.avg_size, false) }
    };
    out.tmin.recs = out.tmin.bytes / r.rs_best;
    out.target.recs = out.target.bytes / r.rs_best;
    if (r.rs) {
      const ymin = cachedBytes(0, r.index_avg, r.index_share, r.rs, r.avg_size, false, r.front);
      out.ymin = { bytes: r.count * ymin, recs: r.count * ymin / r.rs };
      const lead = r.bps * r.set_sec; let b = 0, n = 0;
      (r.blocks || []).forEach(function (/** @type {[number, number]} */ m) {
        const c = cachedBytes(lead, r.index_avg, r.index_share, m[0], r.avg_size, false, r.front);
        b += m[1] * c; n += m[1] * c / m[0];
      });
      out.your = { bytes: r.count * b, recs: r.count * n };
    }
    return out;
  }
  const SIZE_COLS = ["tmin", "ymin", "target", "your"];
  function sizeTotals() {
    /** @type {Row} */
    const t = {}; let missing = false;
    SIZE_COLS.forEach(function (c) { t[c] = { bytes: 0, recs: 0 }; });
    (ST.plan ? ST.plan.libraries : []).forEach(function (/** @type {Row} */ r) {
      const z = libSizes(r);
      SIZE_COLS.forEach(function (c) { if (z[c]) { t[c].bytes += z[c].bytes; t[c].recs += z[c].recs; } else missing = true; });
    });
    t.missing = missing;
    return t;
  }

  /** @param {boolean} standalone */
  function sizingHtml(standalone) {
    const st = ST.library.stats, p = ST.plan, w = S.warmup;
    if (!st || !st.scanned_at || !p) return standalone ? '<div class="sizing"><p class="muted s-m14-0-0">' +
      (ST.library.scanning ? H("Reading your libraries to work out how big an L2ARC you’d need…") : H("Connect {server} to see how big an L2ARC you’d need.")) + "</p></div>" : "";
    const rows = p.libraries, buffer = p.reserve, tot = sizeTotals();
    /** @param {number} v */
    const kbps = function (v) { return v >= 1000 ? T("{n} Mbps", { n: dec(v / 1000, 1) }) : T("{n} kbps", { n: Math.round(v) }); };
    const notChecked = '<span class="muted">' + H("Not checked") + "</span>";
    const cell = /** @param {Row | null | undefined} z @param {string} [sub] @param {boolean} [est] */ function (z, sub, est) { return '<td class="nw' + (est ? " estc" : "") + '">' + (z ? esc(fmtBytes(z.bytes)) + (sub ? ' <span class="muted">· ' + esc(sub) + "</span>" : "") : notChecked) + "</td>"; };
    /** @type {[string, string][]} */
    const head4 = [[H("Target minimum"), H("Each file optimized, at the record size recommended for the library: its first record (enough for 60% of a record of video), and the whole records its metadata at the end takes — the index, tags, fonts and cover art. The least warm-up could cache, if the files were laid out that way.")],
      [H("Your minimum"), H("Each file as it is, at your dataset’s record size: whole records through the metadata in front of the video and 60% of a record of video, plus the whole records its metadata at the end takes. The least warm-up caches: when the L2ARC is too small, it shortens lead-ins toward this.")],
      [H("Target"), H("Each file optimized, at the recommended record size, at the lead-in lengths on the sliders above. All the way down is the Target minimum.")],
      [H("Your library"), H("As your files are written now — the block sizes found on the dataset, their metadata where it is — at your lead-in lengths.")]];
    const why = H("Each title’s lead-in (its length is set per library on <a href=\"/caching#leadin\" data-nav>the Caching page</a>) × its library’s average bitrate ({video}% extra for video, {audio}% for audio, for bitrate spikes), " +
      "and its metadata ({how}): what’s in front of the video, and at the end the index, tags, fonts and cover art. ZFS caches whole records, so a lead-in rounds up to the record size — never less than 60% of a record of video — and metadata at the end of a file costs the records it touches there as well. " +
      "Optimizing the files (<a href=\"/optimizer\" data-nav>the Optimizer page</a>) and using the recommended record size give the Target columns; <a href=\"/health#media\" data-nav>Health → Libraries</a> shows each library’s record size and the one recommended for it. " +
      "Sizes are for your libraries as they are today: leave room on top for how much they’ll grow.",
      { video: w.padding_video, audio: w.padding_audio, how: ST.index_avg ? T("measured by warm-up") : T("estimated until warm-up has measured yours") });
    // each heading a word to a line, so the columns stay narrow
    /** @param {string} t */
    const wordy = function (t) { return String(t).split(/\s+/).join("<br>"); };
    let table = '<div class="tbl-wrap"><table class="tbl"><thead><tr><th scope="col"><span class="sr-only">' + H("Library") + '</span></th><th scope="col">' + H("Titles") + '</th><th scope="col">' + wordy(H("Avg bitrate")) + "</th>" +
      '<th scope="col">' + wordy(H("Avg file")) + "</th>" + head4.map(function (h, i) { return '<th scope="col"' + (i === 2 ? ' class="estc"' : "") + ">" + wordy(h[0]) + info(h[1], h[0]) + "</th>"; }).join("") + "</tr></thead><tbody>";
    rows.forEach(function (/** @type {Row} */ r) {
      const kind = KIND_NAME[r.kind], z = libSizes(r);
      const mine = r.rs ? fmtRs(r.rs) : "";
      table += "<tr><td>" + libIcon(r.key) + '<a href="/library" data-nav data-libkey="' + esc(r.key) + '" data-libview="caching">' + esc(r.name) + "</a>" + (r.name.toLowerCase().indexOf(kind.toLowerCase()) < 0 ? ' <span class="muted">· ' + esc(kind) + "</span>" : "") + '</td><td class="nw">' + fmtNum(r.count) + '</td><td class="nw">' + (r.count ? kbps(r.kbps) : "—") +
        '</td><td class="nw">' + (r.avg_size ? esc(fmtBytes(r.avg_size)) : "—") + "</td>" +
        cell(z.tmin, fmtRs(r.rs_best)) + cell(z.ymin, mine) +
        '<td class="nw estc" data-estcell="' + esc(r.key) + '">' + estCell(r) + "</td>" +
        cell(z.your, secText(r.set_sec)) + "</tr>";
    });
    const four = /** @param {(x: Row) => number} f @param {string} [cls] */ function (f, cls) {
      return SIZE_COLS.map(function (c) { return '<td class="nw' + (c === "target" ? " estc" : "") + '"' + (cls ? " data-est" + cls + '="' + c + '"' : "") + ">" + esc(fmtBytes(f(tot[c]))) + "</td>"; }).join("");
    };
    const blank = "<td></td><td></td>";  // (the summary rows' heading spans the Titles column too: room for its name)
    table += '<tr class="sum"><th scope="row" colspan="2">' + H("Lead-ins") + info(H("What the lead-ins take: in RAM without an L2ARC, or on the SSD with one."), T("Lead-ins")) + "</th>" + blank + four(function (/** @type {Row} */ x) { return x.bytes; }, "lead") + "</tr>" +
      '<tr><td colspan="2">' + H("System buffer") + info(H("Room on the SSD for everything else ZFS caches. This size decides how quickly the L2ARC is emptied: it reuses its space oldest first, so the larger the buffer, the longer cached files stay cached. Set it with the slider above."), T("System buffer")) + "</td>" + blank +
      four(function () { return buffer; }) + "</tr>" +
      '<tr class="sum"><th scope="row" colspan="2">' + H("L2ARC size") + info(why, T("L2ARC sizing")) + "</th>" + blank + four(function (/** @type {Row} */ x) { return x.bytes + buffer; }, "l2") + "</tr></tbody></table></div>";
    // With an L2ARC, the bar above says whether it fits; without one, this says what to add
    const l2 = ST.zfs.l2_total, need = tot.your.bytes + buffer; let head = "";
    if (ST.l2arc === "absent" || !l2) {
      const ssd = SSD_SIZES.filter(function (g) { return g * GB >= need; })[0];
      const drive = ssd === undefined ? "" : ssd >= 1000 ? T("{n} TB", { n: ssd / 1000 }) : T("{n} GB", { n: ssd });
      head = ssd ? T("For the Lead-in Cache as it is, add an L2ARC of at least {size}: a {drive} SSD.", { size: fmtBytes(need), drive: drive })
        : T("For the Lead-in Cache, add an L2ARC of at least {size}.", { size: fmtBytes(need) });
    }
    const titles = rows.reduce(function (/** @type {Row} */ a, /** @type {Row} */ r) { return a + r.count; }, 0);
    const body = (head ? '<p class="s-fw600-m12-0-8">' + esc(head) + "</p>" : "") + table +
      '<p class="muted s-fs13-m8-0-0">' + PH(titles, "From {n} title.", "From {n} titles.") +
      (tot.missing ? " " + H("Libraries whose dataset’s record size couldn’t be checked aren’t counted in Your minimum or Your library.") : "") + "</p>" +
      '<p class="s-m8-0-0-fw600" data-esthead>' + estHead() + "</p>";
    if (standalone) return '<div class="sizing">' + body + "</div>";
    return '<div class="sizing">' + details("l2-sizing", H("L2ARC sizing"), body) + "</div>";
  }

  // ---- L2ARC Sizing Estimator: what a different lead-in length per library would need (the
  // Target column). Only a what-if — kept in the page, never saved; each starts at the library's
  // default length whenever the page is opened.
  /** @type {Row} */
  let EST = {};
  /** @param {Row} r */
  function estSec(r) { return EST[r.key] != null ? EST[r.key] : ((ST.kind_seconds || {})[r.kind] != null ? ST.kind_seconds[r.kind] : r.set_sec); }
  /** @param {Row} r */
  function estCell(r) {
    return esc(fmtBytes(libSizes(r).target.bytes)) + ' <span class="muted">· ' + esc(secText(estSec(r))) + " · " + esc(fmtRs(r.rs_best)) + "</span>";
  }
  function estTotal() { return ST.plan ? sizeTotals().target.bytes + ST.plan.reserve : 0; }
  function estHead() {
    const t = estTotal(), l2 = ST.zfs.l2_total;
    if (!l2) return esc(T("Target: {size}", { size: fmtBytes(t) }));
    return esc(t <= l2 ? T("Target: {size} — fits your {l2} L2ARC", { size: fmtBytes(t), l2: fmtBytes(l2) })
      : T("Target: {size} — {over} more than your {l2} L2ARC", { size: fmtBytes(t), over: fmtBytes(t - l2), l2: fmtBytes(l2) }));
  }
  function estimatorSliders() {
    const p = ST.plan;
    if (!p || !p.libraries.length) return "";
    return '<div class="estgrid">' + p.libraries.map(function (/** @type {Row} */ r) {
      const lim = /** @type {number[]} */ (SEC_LIMITS[r.kind]), id = "est-" + r.key;
      return '<div class="fld s-m0"><label for="' + id + '">' + libIcon(r.key) + esc(r.name) + ' <span class="val" data-val="' + id + '">' + esc(secText(estSec(r))) + "</span></label>" +
        '<input id="' + id + '" type="range" min="' + lim[0] + '" max="' + lim[1] + '" step="1" value="' + estSec(r) + '" data-est="' + esc(r.key) + '"></div>';
    }).join("") + "</div>";
  }
  document.addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) {
    const a = e.target.closest && e.target.closest("[data-libkey]");
    if (a) { LIB.key = /** @type {string} */ (a.dataset.libkey); LIB.view = a.dataset.libview || "caching"; LIB.data = null; LIB.at = 0; }
  }, true);
  document.addEventListener("input", /** @param {On<Event>} e */ function (e) {
    const el = e.target;
    if (!el.dataset || el.dataset.est === undefined) return;
    EST[el.dataset.est] = Number(el.value);
    const r = ((ST.plan || {}).libraries || []).filter(function (/** @type {Row} */ x) { return x.key === el.dataset.est; })[0];
    const v = document.querySelector('[data-val="' + el.id + '"]');
    if (v) v.textContent = secText(el.value);
    const c = document.querySelector('[data-estcell="' + el.dataset.est + '"]');
    if (c && r) setHtml(c, estCell(r));
    const t = sizeTotals().target, buf = ST.plan.reserve;
    [["lead", t.bytes], ["l2", t.bytes + buf]].forEach(function (x) {
      const td = document.querySelector('[data-est' + x[0] + '="target"]');
      if (td) td.textContent = fmtBytes(x[1]);
    });
    const head = document.querySelector("[data-esthead]");
    if (head) setHtml(head, estHead());
  });

  function sizingControls() {
    return '<div class="grid s-maxw520">' +
      setRow("warmup_reserve_gb") + "</div>";
  }
  function sizingAdvanced() {
    return details("l2-advanced", H("Safety margins"),
      '<p class="help s-m8-0-0">' + H("When the L2ARC is too small for your seconds, warm-up shortens them, but never below each file’s metadata: at its start, whole records through 60% of a record of video, and at its end the index, tags, fonts and cover art.") + "</p>" +
      '<div class="grid s-mt8">' +
      setRow("warmup_padding_video") +
      setRow("warmup_padding_audio") + "</div>");
  }



  // ---- L2ARC Cache Settings (SSD Cache page): how all caching that needs an L2ARC behaves —
  // warm-up, and Prefetch's steps with the grey SSD icon. Caching that works on RAM never waits.
  // L2ARC pacing: automatic (just under how fast ZFS copies to the SSD) or a share of disk time.
  function pacingFields() {
    const w = S.warmup, rate = ST.l2arc_rate;
    const manual = !w.pacing_auto || !rate;
    return '<div class="s-mt12">' + setRow("warmup_pacing_auto") + "</div>" +
      (manual ? '<div class="grid s-maxw520-mt4">' +
        setRow("warmup_pacing_percent") + "</div>" : "");
  }
  function l2arcSettingsCard() {
    const q = ST.l2arc_queue || {};
    const wp = ST.warmup.running && ST.warmup.progress && ST.warmup.progress.paused;
    const queue = q.waiting || q.reading ?
      '<div class="note s-bgguide-bg-bcguide-line-cink">' +
        (q.paused ? badge("warn", T("Paused")) : badge("running", T("Reading"))) + " " +
        H("Prefetch’s L2ARC-only queue: {n} waiting", { n: fmtNum(q.waiting || 0) }) +
        (q.reading ? " · " + H("now: {title}", { title: q.reading }) : "") +
        (q.paused ? '<div class="help s-m4-0-0">' + H("Paused: {why}.", { why: msg(q.paused) }) + "</div>" : "") + "</div>" : "";
    return '<section class="card" id="l2arc-settings"><h2>' + H("L2ARC Cache Settings") + "</h2>" +
      '<p class="help s-m4-0-0">' + H("These apply only when there’s an L2ARC, to all caching that needs one: warm-up, and the Prefetch choices with the grey SSD icon (the whole library’s lead-ins, the rest of a season in full…). " +
        "It reads in the background at this pace and steps aside for anything below, then carries on where it left off. " +
        "Prefetch’s share is one queue for every player: the newest request goes to the front, and everything in it is read in the end, even after its player stops. " +
        "Caching that works on RAM alone — Now Playing Cache, and Prefetch’s smaller steps like the next episode — never waits for these, so the reads that help most are never held up.") + "</p>" +
      inUseNote("l2arc") +
      (wp ? '<div class="note">' + badge("warn", T("Paused")) + " " + esc(T("Warm-up: {why}", { why: msg(wp) })) + "</div>" : "") + queue +
      pacingFields() +
      '<h3 class="subh">' + H("Pause while") + "</h3>" +
      setRow("warmup_pause_buffering") +
      setRow("warmup_pause_preload") +
      setRow("warmup_pause_scrub") +
      '<div class="grid s-mt8-maxw520">' +
      setRow("warmup_pause_disk_busy") +
      "</div>" + cooldownFields("l2arc") + "</section>";
  }

  function warmupStatus() {
    const wu = ST.warmup;
    if (wu.running) {
      const p = wu.progress || { done: 0, total: 0, bytes: 0 };
      const pct = p.total ? Math.round(p.done / p.total * 100) : 0;
      return '<div class="note s-bgguide-bg-bcguide-line-cink"><div class="s-dflex-wrap-gap10-aic-jcsb"><div>' +
        (p.paused ? badge("warn", T("Paused")) : badge("running", wu.phase === "scanning" ? T("Preparing") : T("Running"))) + " " +
        (p.total ? H("{done} of {total} files · {size} read", { done: p.done, total: p.total, size: fmtBytes(p.bytes) }) : H("Reading library list…")) +
        (p.paused ? '<div class="help s-m4-0-0">' + H("Paused: {why}.", { why: p.paused }) + "</div>" : "") +
        '</div><button type="button" class="btn danger" data-act="warmup-stop">' + H("Stop") + '</button></div><div class="meter" role="progressbar" aria-label="' + esc(T("Progress")) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '"><div data-css="width:' + pct + '%"></div></div></div>';
    }
    return "";
  }

  function speedGuess() {
    const sp = S.general.disk_speeds || {}; let best = 0;
    Object.keys(sp).forEach(function (k) { best = Math.max(best, sp[k].mb_s); });
    return best || S.general.hdd_mb_per_sec;
  }

  function pageCaching() {
    let out = top(T("Caching"), H("What gets cached, when, and how much RAM it may use. Changes save automatically; open “How it works” on any card for the details."), "");
    out += modeLegend();
    // Datasets whose settings keep file data out of RAM: their libraries can't be cached.
    const badDs = (ST.zfs.datasets || []).filter(function (/** @type {Row} */ d) { return d.props && d.props.primarycache && d.props.primarycache !== "all"; });
    out += '<div class="stack">' + arcCard();

    // ---- Now Playing Cache
    const n = S.nowplaying;
    out += '<section class="card' + (isOn("nowplaying") ? "" : " off") + '" id="nowplaying"><div class="head">' + toggle("nowplaying", T("Now Playing Cache")) +
      "<h2>" + H("Now Playing Cache") + "</h2>" + rec("nowplaying") + '<span class="s-flex1"></span>' + guideBtn("nowplaying") + "</div>" +
      '<p class="lede">' + H("The file being played, read ahead of whoever is watching, so skipping forward or back comes from cache instead of the hard drives.") + "</p>" +
      guide("nowplaying", [
        [H("When it helps"), H("Skipping intros, scrubbing, jumping back. Works even with no SSDs, as long as file data can stay in RAM.")],
        [H("What it needs"), H("<span class=\"mono\">primarycache=all</span> on the media dataset, so what’s read stays in RAM. With <span class=\"mono\">metadata</span> nothing is cached and this has no effect.")],
        [H("How it reads"), H("Once {server} reports the stream playing and its start-up buffer has had time to fill, it reads from the play position to the end, then the beginning — the whole file if it fits the RAM limit, otherwise as much as fits ahead of the viewer. If they jump past that, it starts again from there. " +
          "A file already in the Whole File Cache (Prefetch read it near the end of the last one) isn’t read again within its cooldown.")],
        [H("Cost"), H("RAM (the ZFS cache), up to its limit in <a href=\"/caching#arc\" data-nav>Cache Settings</a> for all streams together. Older one-off reads are what make room; data other apps use often stays.")]]);
    if (unavailable("nowplaying")) out += unavailableNote("nowplaying", esc(unavailable("nowplaying")));
    if (isOn("nowplaying")) {
      if (badDs.length) {
        out += '<div class="note">' + H("<strong>From Health:</strong> {list} can’t be cached, so they’re skipped.", { list: badDs.map(function (/** @type {Row} */ d) {
          return T("{libraries} (on {dataset}, primarycache={value})", { libraries: d.libraries, dataset: d.dataset, value: d.props.primarycache });
        }) }) + " " + H("<a href=\"/health\" data-nav>See the fix</a>.") + "</div>";
      }
      out += '<div class="grid">' +
        setRow("nowplaying_delay_sec") +
        setRow("nowplaying_max_streams") +
        setRow("nowplaying_pacing_percent") +
        "</div>";
      if (!n.delay_sec) {
        out += details("np-timing", H("Automatic start timing"),
          '<p class="help s-m8-0-12">' + H("The wait is {server}’s buffer read at the disks’ speed.") + info(H("{server} keeps filling its buffer after playback starts. The wait is that buffer — some seconds of playback at the file’s bitrate — read at the measured speed of its dataset (<a href=\"/system#disk-speed\" data-nav>System → Disk Speed</a>). " +
          "For example, 60 s of an 80 Mbps remux is 600 MB: about {s} s at {speed} MB/s.", { s: Math.max(n.min_delay_sec, Math.round(600 / speedGuess())), speed: speedGuess() }), T("automatic timing")) + "</p>" +
          '<div class="grid s-mt0">' +
          setRow("nowplaying_buffer_direct_sec") +
          setRow("nowplaying_buffer_transcode_sec") +
          setRow("nowplaying_min_delay_sec") + "</div>");
      }
    }
    out += "</section>";
    out += leadInCard() + wholeFileCard() + "</div>";
    return out;
  }

  // ---- Cache Settings (with or without an L2ARC: the RAM caching shares) and RAM Only Settings.
  // Cooldowns (see dionysus/cachelog.py): one pair for RAM only, one for an L2ARC (SSD Cache page).
  const AUTO = -1;  // the cooldown worked out from what's been measured (config.AUTO)
  /** @param {number} m */
  function minutesText(m) {
    if (m === AUTO) return T("Automatic — measured on this NAS");
    if (!m) return T("No cooldown");
    if (m < 60) return P(m, "{n} minute", "{n} minutes");
    const h = m / 60;
    return h % 24 === 0 && h >= 48 ? P(h / 24, "{n} day", "{n} days") : P(h, "{n} hour", "{n} hours");
  }
  /** @param {string} kind */
  function cooldownInfo(kind) {
    const how = kind === "l2arc" ?
      H("With an L2ARC, everything read is taken to reach the SSD, where it stays for days — these apply, and the RAM ones on <a href=\"/caching#ram-only\" data-nav>the Caching page</a> don’t. " +
        "Long enough that the whole library’s lead-ins aren’t read again every time something plays.") :
      H("On RAM only, cached data stays in the ZFS cache (ARC) for hours at most — busy NASes push one-off reads out sooner. These apply then; with an L2ARC the ones on <a href=\"/ssd\" data-nav>the SSD Cache page</a> do.");
    return info(H("Everything cached is logged — lead-ins in one log, whole files in another — and isn’t read again until its cooldown has passed, whichever feature asks. " +
        "A whole file counts as a lead-in too.") + "<br><br>" + how + "<br><br>" +
        H("Too long, and something pushed out of the cache isn’t read again in time; too short, and it’s read again needlessly — cheap, since it comes from the cache. When unsure, shorter is safer.") + "<br><br>" +
        H("Every re-read is timed, so the app learns how long cached data really lasts on your NAS (<a href=\"/activity#lasts\" data-nav>Metrics → How Long Cached Data Lasts</a>) and suggests a cooldown from it. A short cooldown, even none, collects that data fastest. “Automatic” uses that suggestion, per library, and keeps adjusting it as new reads are measured.") +
        (kind === "l2arc" ? "<br><br>" + H("Timed warm-ups only skip lead-ins Prefetch cached since the last warm-up, so they always re-check their own: what’s still on the SSD is a quick hit, and what the L2ARC has since overwritten (it reuses its space oldest first) is read again. “Run Now” reads everything.") : ""),
        T("cooldown"));
  }
  // "Measured here: ..." under a pair of cooldowns, from the survival table (see pageActivity).
  /** @param {string} route */
  function suggestLine(route) {
    const r = ((ST.survival || {}).routes || {})[route];
    if (!r) return "";
    return '<p class="help s-mt4">' + (r.suggest ? H("Measured on this NAS over the last 7 days: everything read again up to {age} after it was cached was still there, so a cooldown up to that saves reading it again for nothing.", { age: ageShort(r.suggest) })
      : noSuggestion(r)) + ' <a href="/activity#lasts" data-nav>' + H("Details") + "</a></p>";
  }
  // Why a route has no suggested cooldown: too few re-reads in the last 7 days, or even the soonest
  // had to come from the disks (then Automatic uses its shortest, to measure shorter ages)
  const SUGGEST_MIN = 3;  // re-reads needed (dionysus/cachelog.py SUGGEST_MIN)
  /** @param {Row} r */
  function noSuggestion(r) {
    const fc = r.fully || { n: 0 };
    if (fc.n >= SUGGEST_MIN && !fc.age) return H("No cooldown to suggest: in the last 7 days, even the soonest re-read ({age} after it was cached) had to come from the disks.", { age: ageShort(fc.miss) });
    return H("Not enough re-reads in the last 7 days to suggest a cooldown ({n} so far).", { n: fmtNum(fc.n) });
  }
  /** @param {number} sec */
  function ageText(sec) { return minutesText(Math.round(sec / 60)); }
  /** @param {string} kind */
  function cooldownFields(kind) {
    const sk = kind + "_cooldown_", modeOn = modeIs(kind === "l2arc" ? "l2arc" : "ram");
    const cl = ST.cachelog || { lead_ins: 0, whole_files: 0 };
    const r = ((ST.survival || {}).routes || {})[kind === "l2arc" ? "ssd" : "ram"] || {};
    const autoOn = S.general[sk + "lead_in_minutes"] === AUTO || S.general[sk + "whole_minutes"] === AUTO;
    const autoLine = !autoOn ? "" : '<p class="help s-mt8">' + (r.auto ?
      H("Automatic now: up to {age}, or each library’s own where it’s been measured. It’s worked out again every few hours from recent reads.", { age: ageShort(r.auto) }) :
      H("Automatic: not enough recent reads measured yet, so a typical value is used for now.")) + "</p>";
    return '<h3 class="subh">' + H("Cooldown") + cooldownInfo(kind) + "</h3>" +
      '<div class="grid s-mt0">' +
      setRow(kind === "l2arc" ? "general_l2arc_cooldown_lead_in_minutes" : "general_ram_cooldown_lead_in_minutes") +
      setRow(kind === "l2arc" ? "general_l2arc_cooldown_whole_minutes" : "general_ram_cooldown_whole_minutes") +
      "</div>" + (modeOn ? '<p class="help s-mt8">' + H("Logged now: {lead} and {whole}.", { lead: P(cl.lead_ins, "{n} lead-in", "{n} lead-ins"), whole: P(cl.whole_files, "{n} whole file", "{n} whole files") }) + "</p>" : "") +
      autoLine + suggestLine(kind === "l2arc" ? "ssd" : "ram");
  }
  // Whether a mode's settings are the ones in use right now, as a line under the card's description.
  /** @param {string} kind */
  function inUseNote(kind) {
    const on = modeIs(kind === "l2arc" ? "l2arc" : "ram");
    const text = kind === "l2arc" ? (on ? H("In use now: this NAS has an L2ARC.") : H("Not in use now: no L2ARC is in use, so the RAM Only Settings on <a href=\"/caching#ram-only\" data-nav>the Caching page</a> apply.")) :
      (on ? H("In use now: no L2ARC is in use.") : H("Not in use now: this NAS has an L2ARC, so the L2ARC Cache Settings on the <a href=\"/ssd#l2arc-settings\" data-nav>SSD Cache</a> page apply instead."));
    return '<p class="inuse ' + (on ? "on" : "off") + '">' + text + "</p>";
  }
  // The three RAM sliders of Cache Settings: the value and what it means go under the bar, on
  // lines of their own, worked out again as the slider moves.
  /** @param {string} sec @param {string} key */
  function ramLines(sec, key) {
    const r = ST.ram || {}, reserve = S.general.ram_reserve_gb * 1e9;
    if (!r.available) return '<div class="help">' + (key === "ram_reserve_gb" ? H("Memory reserved: {size}", { size: fmtBytes(reserve) }) : H("{pct}% of what’s available", { pct: S[sec][key] })) + "</div>";
    const usable = Math.max(0, r.available - reserve);
    if (key === "ram_reserve_gb") {
      return '<div class="help">' + H("Memory reserved: {size}", { size: fmtBytes(reserve) }) + "</div>" +
        '<div class="help">' + H("Total memory available: {size}", { size: fmtBytes(r.available) }) + "</div>" +
        '<div class="help">' + H("Available now: {size}", { size: fmtBytes(usable) }) + "</div>";
    }
    const pct = S[sec][key];
    return '<div class="help">' + H("{pct}% of what’s available", { pct: pct }) + "</div>" +
      '<div class="help">' + H("Up to {size} now, shared by all streams", { size: fmtBytes(usable * pct / 100) }) + "</div>";
  }
  /** @param {string} id @param {string} sec @param {string} key */
  function ramRow(id, sec, key) {
    return '<div class="fld">' + setRow(id) + '<div class="ramlines" data-lines="' + sec + "." + key + '">' + ramLines(sec, key) + "</div></div>";
  }
  function refreshRamLines() {
    main.querySelectorAll("[data-lines]").forEach(function (el) { const p = /** @type {string} */ (el.dataset.lines).split("."); setHtml(el, ramLines(p[0] || "", p[1] || "")); });
  }
  function arcCard() {
    return '<section class="card" id="arc"><h2>' + H("Cache Settings") + "</h2>" +
      '<p class="help s-m4-0-0">' + H("These apply whether or not there’s an L2ARC: how much of the RAM cache (the ZFS ARC) Now Playing Cache and Prefetch may use.") + "</p>" +
      '<div class="grid">' +
      ramRow("general_ram_reserve_gb", "general", "ram_reserve_gb") +
      ramRow("nowplaying_ram_percent", "nowplaying", "ram_percent") +
      ramRow("nextepisode_ram_percent", "nextepisode", "ram_percent") + setRow("nextepisode_pacing_percent") +
      "</div></section>" +
      '<section class="card" id="ram-only"><h2>' + H("RAM Only Settings") + "</h2>" +
      '<p class="help s-m4-0-0">' + H("These apply only when there’s no L2ARC.") + "</p>" +
      inUseNote("ram") + cooldownFields("ram") + "</section>";
  }

  // ---- SSD Cache: the L2ARC, whether to use one, and how big it needs to be.
  // ------------------------------------------------------------ optimizer
  // Each library's choices, as optimizing.py reads them (DEFAULTS there: sync on, MKV off, Plex's
  // cover art only for unmatched items).
  // ↺ back to the default for one of a library's optimizer choices (when it isn't the default)
  /** @type {Row} */
  const OPT_NAMES = { images: { unmatched: N("{server} poster, unmatched items only"), remove: N("Strip it"), compress: N("Keep it, compressed"), plex: N("{server} poster, every item") },
    tags: { keep: N("Keep tags"), excessive: N("Strip excessive tags"), strip: N("Strip tags") } };
  /** @param {string} key @param {string} field */
  function optRevert(key, field) {
    const d = ((ST.optimizer_defaults || {}).library || {})[field];
    if (d === undefined || String(/** @type {Row} */ (optChoices(key))[field]) === String(d)) return "";
    const shown = OPT_NAMES[field] ? T(OPT_NAMES[field][d]) : d ? T("on") : T("off");
    return ' <button type="button" class="revert" data-optlib-revert="' + esc(key) + '" data-field="' + field + '" title="' + H("Back to the default ({value})", { value: shown }) +
      '" aria-label="' + H("Reset to the default, {value}", { value: shown }) + '">↺</button>';
  }
  /** @param {string} key */
  function optChoices(key) {
    const lib = ((S.optimizer || {}).libraries || {})[key] || {};
    return { sync: lib.sync !== false, mkv: lib.mkv === true, images: /** @type {Record<string, number>} */ ({ remove: 1, compress: 1, plex: 1 })[lib.images] ? lib.images : "unmatched",
      tags: /** @type {Record<string, number>} */ ({ excessive: 1, strip: 1 })[lib.tags] ? lib.tags : "keep" };
  }
  const AUDIO_COVER_HELP = H("In music and audiobooks, cover art belongs in the file: it’s what music players, phones, car stereos and other libraries (iTunes among them) show, and {server}’s own artwork lookups for music are limited. So for an audio library the optimizer always keeps it, compressed losslessly where that makes it smaller — every pixel the same. {server}’s posters aren’t put into audio files.");
  // The tag choice (optimizer.strips_tags): what tags are, who reads them, and what each choice gives up
  const TAGS_HELP = H("Tags are notes stored inside an MKV file: titles, credits, encoder settings, and the statistics MKVToolNix writes for each track (its duration, bitrate and size). " +
    "<strong>Plex doesn’t read them</strong>: it takes its titles and details from its own agents. They’re cached with the rest of the metadata at the end of the file, so they cost cache room on every file.") +
    "<br><br><strong>" + H("Keep tags") + "</strong><ul>" +
    "<li>" + H("Up: other players and tools keep what they read from them — ffprobe, Jellyfin and MediaInfo show track durations and bitrates from the statistics tags; home videos {server} can’t match keep their titles and notes; anything you noted in a file stays.") + "</li>" +
    "<li>" + H("Down: usually a few KB, but some tools write very large tags (hundreds of KB or more), cached with every file.") + "</li></ul>" +
    "<strong>" + H("Strip excessive tags") + "</strong><ul>" +
    "<li>" + H("Up: only the files whose tags are over 256 KB — the ones Library Health warns of — lose them; the rest keep theirs.") + "</li>" +
    "<li>" + H("Down: those files lose everything their tags held, statistics and notes alike.") + "</li></ul>" +
    "<strong>" + H("Strip tags") + "</strong><ul>" +
    "<li>" + H("Up: the least metadata to cache, on every file.") + "</li>" +
    "<li>" + H("Down: other players show less (durations and bitrates from the statistics tags go; MKVToolNix can add them again); titles and notes in home videos go. {server} is unaffected.") + "</li></ul>" +
    H("Whichever you choose, the optimizer’s own tag (its mark, and the cover art’s source) is always written back: it’s how a file is known to be done. Tags on tracks go with the rest when they’re stripped.");
  const COVER_HELP = H("What happens to the cover art in MKV files — the images some DLNA players and TVs show — when they’re first optimized. Fonts and other attachments are always kept. " +
    "A Plex poster already in a file is kept (unless you choose “Strip it”); <strong>Sync Cover Art</strong> updates optimized files later.<br><br>" +
    "<strong>Plex poster, unmatched items only</strong>: when Plex can’t match something to an online entry — home videos, concerts, rare releases — " +
    "it has nowhere to fetch artwork from again, and the most reliable place to keep it is in the file itself. So those get Plex’s poster (whatever you set in Plex), losslessly compressed; " +
    "matched items have their cover art taken out, since Plex fetches it anyway.<br><br>" +
    "<strong>Strip it</strong> takes it out of every file. <strong>Keep it, compressed</strong> keeps what’s there, losslessly compressed " +
    "(PNG with oxipng, JPEG with jpegtran: every pixel stays the same). <strong>Plex poster, every item</strong> puts Plex’s poster in every file — the movie’s, " +
    "or for an episode its season’s — and writes the file again whenever the poster in Plex changes.");
  const SYNC_COVER_HELP = H("Cover art is set once, when a file is first optimized: a later change of choice, or a new poster in {server}, doesn’t touch optimized files. " +
    "<strong>Sync Cover Art</strong> does, when you ask: files whose Plex poster has changed get the new one, and with <strong>Strip it</strong> chosen, cover art is taken out. " +
    "Each Plex poster in a file is marked with a checksum of the poster as Plex has it, so only the ones that changed are written again.");
  const SORT_HELP = H("The last record of a file is usually only partly filled: with a 1M record size, the end of a file might hold only 500K. " +
    "ZFS keeps a record compressed only when compression saves at least 12.5%, so a record that mixes a little compressible data with a lot that isn’t (video, images) is often stored as it is.<br><br>" +
    "So the optimizer puts the cover art straight after the video — it barely compresses, but it’s large enough to fill out a record — and the fonts, chapters, index and tags after it. " +
    "Those compress very well, and sitting together at the very end of the file, the record that holds them is very likely to be compressed: ZSTD-3 often halves them.<br><br>" +
    "The index is needed before a file can start playing, so it’s cached along with the start of every file. ZFS caches it as it’s stored on disk, compressed — " +
    "so the smaller it is, the more files fit in the same cache and the longer they stay there.");
  // Setting the optimizer up: each thing that has to be true, checked in order (optimizing.py diagnose()), as guided
  // steps (guideSteps): what passes done, the first that doesn't to do now, with what to do about it, and those after it
  // not yet (setup.later: they can't be checked before it)
  /** @param {Row} op */
  function optimizerSetup(op) {
    const su = op.setup || {}, steps = su.steps || [];
    if (su.ready || (op.configured && !su.at)) return "";  // (answering, its steps not checked yet: nothing to set up that's known)
    const out = '<section class="card">' + heading(esc(T("Set Up the Optimizer")),
      H("Optional: a second service in this app, and the only part of Dionysus that can change your media. Until it’s running, the choices below wait."));
    if (!su.at) return out + '<p class="muted">' + H("Checking…") + "</p></section>";
    const check = '<div class="s-mt10"><button class="btn" type="button" data-act="optimizer-check">' + H("Check Again") + "</button> " +
      '<span class="muted">' + H("checked {when}", { when: ago(su.at) }) + "</span></div>";
    const drawn = steps.map(function (/** @type {Row} */ x) {
      if (x.ok) return { state: "done", title: esc(x.title), sum: x.detail ? esc(x.detail) : "" };
      return { state: "now", title: esc(x.title), body: (x.detail ? '<div class="det">' + esc(x.detail) + "</div>" : "") +
        (x.fix || x.cmd ? '<div class="fix">' + esc(x.fix || "") + (x.cmd ? cmdBox(x.cmd) : "") + "</div>" : "") + check };
    });
    const at = drawn.length;
    (su.later || []).forEach(function (/** @type {string} */ t) { drawn.push({ state: "later", title: esc(t), why: H("Not yet: after step {n}.", { n: at }) }); });
    return out + guideSteps(drawn) + (steps.some(function (/** @type {Row} */ x) { return !x.ok; }) ? "" : check) + "</section>";
  }
  /** @type {string | null} */
  let OPT_CONFIRM = null;  // the library whose Optimize Selected is waiting for "Optimize Anyway" (ZFS settings off)
  const ZFS_CFG_HELP = H("Whether the library’s dataset is set up for the best result: its record size (see <a href=\"/health#media\" data-nav>Health → Libraries</a>) and its compression. " +
    "<strong>Ideal</strong>: the recommended record size and ZSTD-3. <strong>Pass</strong>: the second-best record size, or ZSTD at levels 4 to 19. " +
    "<strong>Warning</strong>: either is off.") + "<br><br>" + howtoH("truenas.dataset_settings_first");
  // Is a file activity running (an optimizer job, or a folder being copied to its own dataset)? Only one at a time.
  function fileBusy() {
    const job = ST.job, mig = ((ST.migration || {}).state) || {};
    return !!((job && job.running) || mig.copying);
  }
  // The file job running now (jobs.py: optimizing, syncing cover art, copying a folder), one card for every kind:
  // its progress, Pause and Cancel — on the Optimizer page and on Health
  /** @param {Row} job @param {string} [extra] */
  function jobProgress(job, extra) {
    const checking = job.phase === "checking";
    const n = checking ? job.checked : job.done, total = checking ? job.files : job.total;
    const pct = total ? Math.min(100, Math.round(100 * n / total)) : 0;
    // the count, then the file in hand (with its poster), a pause, and the estimate
    const lines = '<div class="det">' + (checking ? H("Checking which files need it: {n} of {total}", { n: fmtNum(n || 0), total: fmtNum(total || 0) })
        : H("{done} of {total} files · {pct}%", { done: fmtNum(n || 0), total: fmtNum(total || 0), pct: pct })) + "</div>" +
      (!checking && job.current ? '<div class="det">' + fileTitle(job.current_title, job.current) + (job.step ? ' <span class="muted">(' + esc(job.step) + ")</span>" : "") + "</div>" : "") +
      // the file in hand: how far through it is (remuxing, then checking both copies)
      (!checking && job.current && job.file_pct != null ? '<div class="filebar"><div class="meter thin" role="progressbar" aria-label="' + esc(T("Progress")) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' +
        Math.round(job.file_pct) + '" aria-label="' + esc(T("This file")) + '"><div data-css="width:' + Math.min(100, job.file_pct) + '%"></div></div></div>' : "") +
      (job.paused_by ? '<div class="det">' + badge("info", job.paused_by === "resilver" ? T("Paused: {why}", { why: job.paused_why || "" }) : T("Paused")) +
        (job.paused_by === "resilver" ? " " + H("It carries on when the resilver is done.") : "") + "</div>" : "") +
      (!checking ? '<div class="det">' + jobEta(job) + "</div>" : "") + (extra || "");
    // the poster as tall as everything beside it
    const poster = !checking && job.current && job.kind === "optimize";
    return '<div class="meter" role="progressbar" aria-label="' + esc(T("Progress")) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '"><div data-css="width:' + pct + '%"></div></div>' +
      (poster ? '<div class="withposter tall">' + '<div class="posterbig">' + (job.poster ? '<img alt="" src="/api/poster?path=' + encodeURIComponent(job.poster) +
        '" data-hide-broken>' : "") + '</div><div class="grow">' + lines + "</div></div>" : lines);
  }
  // How long is left, from how fast files are really written here (the estimate firms up as it goes)
  /** @param {Row} job */
  function jobEta(job) {
    if (job.eta == null) return H("Working out how long it will take…");
    if (job.eta < 60) return H("Almost done");
    const t = job.eta, d = Math.floor(t / 86400), h = Math.floor((t % 86400) / 3600), m = Math.floor((t % 3600) / 60);
    const left = d ? T("{d} d {h} h", { d: d, h: h }) : h ? T("{h} h {m} min", { h: h, m: m }) : T("{m} min", { m: Math.max(1, m) });
    // the time it'll be done, rounded: estimates aren't that exact (to 5 minutes; 15 past an hour away; 30 past 6 hours)
    const step = (t > 6 * 3600 ? 30 : t > 3600 ? 15 : 5) * 60000;
    const at = new Date(Math.round((Date.now() + t * 1000) / step) * step);
    const when = at.toLocaleString(LOCALE, d >= 6 ? { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" } : { weekday: "short", hour: "2-digit", minute: "2-digit" });
    return H("About {left} left — done around {when}", { left: left, when: when }) + (job.paused_by ? " " + H("(not counting the pause)") : "");
  }
  /** @param {Row} job */
  function jobLibrary(job) {
    return (((ST.library || {}).libraries || []).filter(function (/** @type {Row} */ l) { return String(l.key) === String(job.library); })[0] || {}).title || job.title || job.library;
  }
  /** @param {Row} job */
  function jobTitle(job) {
    const lib = jobLibrary(job); let t;
    if (job.kind === "tool") t = T("{tool} in {library} Library", { tool: toolTitle(job.tool), library: lib });
    else if (job.kind === "fix") t = T("Fixing {check} in {library} Library", { check: fixName(job.mode), library: lib });
    else if (job.kind === "copy") t = T("Converting {library} Folder to a Child Dataset", { library: lib });
    else if (job.kind === "discovered") t = T("Found Optimized Elsewhere in {library} Library", { library: lib });
    else if (job.mode === "covers") t = T("Syncing Cover Art in {library} Library", { library: lib });
    else t = T("Optimizing {library} Library", { library: lib });
    const n = job.resumes || 0;  // restarts it carried on after
    return !n ? t : t + " " + (n === 1 ? T("(resumed)") : n === 2 ? T("(resumed twice)") : T("(resumed {n} times)", { n: n }));
  }
  // How Plex names a file ("Title (year)", "Show · S01E05"); click it for the file's name (and again to hide it)
  /** @type {Row} */
  const SHOWFILE = {};
  /** @param {string} title @param {string} file @param {string} [cls] */
  function fileTitle(title, file, cls) {
    const name = (file || "").split("/").pop();
    if (!title) return '<span class="mono">' + esc(name) + "</span>";
    return '<button class="link ' + (cls || "") + '" type="button" data-act="file-toggle" data-file="' + esc(file) + '" aria-expanded="' + !!SHOWFILE[file] + '">' + esc(title) + "</button>" +
      (SHOWFILE[file] ? '<div class="det mono">' + esc(name) + "</div>" : "");
  }
  // Plex's poster for a file or what plays, small (through this app: /api/poster); all the same size
  /** @param {string} path */
  function posterImg(path) {
    return imgOrNone(path ? "/api/poster?path=" + encodeURIComponent(path) : "", "poster");
  }
  // The files a job couldn't do: how many, and a link to them (and why) in its file history, failed first
  /** @param {Row} job */
  function jobFailures(job) {
    const n = (job.errors || []).length;
    if (!n) return "";
    return '<div class="det s-mt6">' + badge("fail", P(n, "{n} file failed", "{n} files failed", { n: fmtNum(n) })) + " " +
      H("The originals are unchanged.") + ' <button class="link" type="button" data-act="proc-failed" data-job="' + esc(job.id || "") + '">' +
      H("See why") + "</button></div>";
  }
  // The file job's card. ``inlineCopy``: a folder copy isn't drawn here — the Convert Folder card shows
  // it where its steps are (the Optimizer page), so nothing appears above and pushes the page down
  /** @param {Row} job */
  function jobButtons(job) {
    let pauseBtn = job.paused ? '<button class="btn pri" type="button" data-act="job" data-job="resume"' + (job.paused_by === "resilver" ? " disabled" : "") + ">" + H("Resume") + "</button> "
      : '<button class="btn" type="button" data-act="job" data-job="pause">' + H("Pause") + "</button> ";
    if (job.paused_by === "resilver" && !job.paused) pauseBtn = "";  // a resilver pause can't be overridden
    return pauseBtn + (job.stopping ? '<button class="btn" type="button" disabled>' + H("Cancelling…") + "</button> " : '<button class="btn" type="button" data-act="job" data-job="cancel">' + H("Cancel") + "</button> ");
  }
  /** @param {boolean} [inlineCopy] */
  function jobCard(inlineCopy) {
    const job = ST.job;
    if (inlineCopy && job && job.kind === "copy") return "";
    if (job && job.waiting) {
      // after a restart, before it carries on (once the optimizer is ready)
      return '<section class="card">' + heading(jobIcon(job) + esc(jobTitle(Object.assign({}, job, { resumes: (job.resumes || 0) + 1 }))), "") +
        '<div class="det">' + H("Carries on where it was ({done} of {total} files) once the optimizer is ready.", { done: fmtNum(job.done || 0), total: fmtNum(job.total || 0) }) +
        "</div>" + jobFailures(job) + "</section>";
    }
    if (job && !job.running) {
      // the last job that ended: its counts and failures, until dismissed
      return '<section class="card">' + heading(jobIcon(job) + esc(jobTitle(job)), job.cancelled ? H("Cancelled") : H("Finished")) +
        '<div class="det">' + (job.kind === "copy" && job.mirror ? H("The last pass: {total} files checked, {copied} copied (changed since the copy)", { total: fmtNum(job.total || 0), copied: fmtNum(job.copied || 0) })
          : job.kind === "copy" ? H("{done} of {total} files copied", { done: fmtNum(job.done || 0), total: fmtNum(job.total || 0) })
          : H("{optimized} optimized, {rewritten} written again, {skipped} skipped, {failed} failed", job)) + "</div>" + jobFailures(job) +
        '<div class="s-mt10"><button class="btn" type="button" data-act="job" data-job="dismiss">' + H("Dismiss") + "</button></div></section>";
    }
    if (!job || !job.running) return "";
    let pauseBtn = job.paused ? '<button class="btn pri" type="button" data-act="job" data-job="resume"' + (job.paused_by === "resilver" ? " disabled" : "") + ">" + H("Resume") + "</button> "
      : '<button class="btn" type="button" data-act="job" data-job="pause">' + H("Pause") + "</button> ";
    if (job.paused_by === "resilver" && !job.paused) pauseBtn = "";  // a resilver pause can't be overridden
    const sub = job.kind === "copy" ? H("{folder} → {dataset}", { folder: job.folder || "", dataset: job.child || "" }) : "";
    return '<section class="card">' + heading(jobIcon(job) + esc(jobTitle(job)), sub) + jobProgress(job, jobFailures(job)) +
      '<div class="s-mt10">' + pauseBtn + (job.stopping ? '<button class="btn" type="button" disabled>' + H("Cancelling…") + "</button> " : '<button class="btn" type="button" data-act="job" data-job="cancel">' + H("Cancel") + "</button> ") +
      '<span class="muted">' + (job.kind === "copy" ? H("Pausing and cancelling take effect straight away; a copy carries on where it was.")
        : H("Pausing and cancelling take effect after the file in hand.")) + " " + H("File jobs started meanwhile wait in the queue.") + "</span></div></section>";
  }
  // File work waiting its turn (jobs.py queue): each starts when the jobs before it are done; any can be removed
  /** @param {string} kind @param {Row} args */
  function queuedFor(kind, args) {
    return (ST.queue || []).filter(function (/** @type {Row} */ q) {
      return q.kind === kind && Object.keys(args).every(function (k) { return String(q.args[k]) === String(args[k]); });
    })[0];
  }
  function queueCard() {
    const q = ST.queue || [];
    if (!q.length) return "";
    return '<section class="card">' + heading(esc(T("Queue")), H("Each starts when the ones before it are done.")) +
      (ST.queue_hold ? '<div class="note">' + esc(ST.queue_hold) + "</div>" : "") +
      q.map(function (/** @type {Row} */ item, /** @type {number} */ i) {
        const sub = item.kind === "copy" ? H("{folder} → {dataset}", { folder: item.folder || "", dataset: item.child || "" }) : "";
        return '<div class="row">' + badge("info", String(i + 1)) + '<div class="grow"><div class="what">' + jobIcon(item) + esc(jobTitle(item)) + "</div>" +
          '<div class="det">' + (sub ? sub + " · " : "") + H("Added {when}", { when: fmtWhen(item.queued) }) + "</div></div>" +
          '<button class="btn" type="button" data-act="queue-remove" data-id="' + esc(item.id) + '">' + H("Remove") + "</button></div>";
      }).join("") + "</section>";
  }
  // ---- The Optimizer page: a section per library — its choices, its dataset, Sync Cover Art — and under them a
  // comparison card (cmpRow, as every tool's rows) for each file there's something to do to, a page at a time, ticked
  // and optimized as chosen. The direction is fixed: the optimizer doesn't put a file back (the backup taken first is the
  // way back). Left, the file as it is now: what the optimizer changes, in yellow, and what's right already, in green.
  // Right, the file after: each setting at its best (Ideal), or the one that passes; a dataset setting that's off stays
  // grey — it's changed in TrueNAS, not here. Red when Optimize can't run (the service not set up): no card can be ticked.
  /** @type {Row} */
  const OPT_WHY = { new: N("Not optimized yet"), version: N("Optimized by an older version"), layout: N("Metadata not at the end"), tags: N("Tags to strip"),
    compression: N("Not in the dataset’s compression"), blocks: N("Not in the dataset’s record size") };
  /** @type {Row} */
  const OPT_WHY_HELP = { new: N("The optimizer hasn’t written this MKV file yet: its metadata is laid out as the program that made it left it."),
    version: N("Written by an older optimizer: done again, the way this version lays it out."), layout: N("Marked as optimized, but its metadata isn’t where the optimizer puts it any more (a tool wrote to it since): laid out again."),
    tags: N("Tags this library’s choice strips are still in it."), compression: N("Written before the dataset had its compression: ZFS applies it only to files as they’re written, so it’s written again, byte for byte."),
    blocks: N("Written with another record size than the dataset’s: written again, byte for byte, to take it.") };
  function cardsPer() { return (S && S.general && S.general.tool_page_size) || 40; }  // the cards on a page, on every tool's page, each Optimizer library's and the check pages' (System → Preferences)
  /** @type {Row} */
  const OPT = {};  // per library: the page of its files open (offset), as fetched (data: /api/optimizer/files)
  /** @param {string} key */
  function optState(key) { return OPT[key] || (OPT[key] = { offset: 0, asked: null, data: null, at: 0, todo: null, loading: false }); }
  // a page of a library's files to optimize: fetched again when the page changes, the survey's count does, or a minute on
  /** @param {string} key @param {Row} todo */
  function optFiles(key, todo) {
    const o = optState(key);
    if (!o.loading && (o.asked !== o.offset || o.todo !== todo || Date.now() - o.at > 60000)) {
      o.loading = true; o.asked = o.offset; o.todo = todo; o.at = Date.now();
      api("/api/optimizer/files?key=" + encodeURIComponent(key) + "&offset=" + o.offset + "&limit=" + cardsPer()).then(function (d) {
        o.loading = false; o.data = d; o.error = null;
        const sel = toolPicks("optimizer").sel, paths = /** @type {Row} */ ({});  // (a file done since, or no longer to do: no longer ticked)
        (d.paths || []).forEach(function (/** @type {string} */ p) { paths[p] = true; });
        Object.keys(sel).forEach(function (p) { if (sel[p] && (toolPicks("optimizer").libOf[p] === key) && !paths[p]) delete sel[p]; });
        (d.paths || []).forEach(function (/** @type {string} */ p) { toolPicks("optimizer").libOf[p] = key; });
        render();
      }).catch(function (e) { o.loading = false; o.error = e.message || "?"; render(); });  // (said, with Try Again)
    }
    return o.data && o.data.library === String(key) ? o.data : null;
  }
  /** @param {Row} f @param {Row} sm @param {Row} c @param {Row} op */
  function optFileCard(f, sm, c, op) {
    const z = sm.zfs || {}, issues = z.issues || [], probs = f.problems || [], has = function (/** @type {string} */ p) { return probs.indexOf(p) >= 0; };
    /** @type {Row[]} */ const now = [{ id: "file", status: "grey", label: T("File {n}", { n: 1 }), text: H("This is the file as it is now: the optimizer writes it again in its place, at the same path."), lines: ['<span class="mono">' + esc(f.path) + "</span>"] }];
    /** @type {Row[]} */ const after = [{ id: "file", status: "grey", label: T("File {n}", { n: 1 }), text: H("The same file at the same path, written again: {server} sees the same file, and keeps its metadata and watched state.") }];
    if (c.mkv && f.mkv) {
      const lay = ["new", "version", "layout"].filter(has)[0];
      now.push(lay ? { id: "layout", status: "warn", label: T(OPT_WHY[lay]), text: H(OPT_WHY_HELP[lay]) }
        : { id: "layout", status: "pass", label: T("Metadata at the end"), text: H("Laid out by this optimizer already: the cover art, fonts, chapters, index and tags at the end of the file.") });
      if (has("tags")) now.push({ id: "tags", status: "warn", label: T(OPT_WHY.tags), text: H(OPT_WHY_HELP.tags) });
      const cover = /** @type {Row} */ ({ unmatched: T("{server} poster, unmatched items only"), remove: T("Strip it"), compress: T("Keep it, compressed"), plex: T("{server} poster, every item") })[c.images];
      const tags = /** @type {Row} */ ({ keep: T("Keep tags"), excessive: T("Strip excessive tags"), strip: T("Strip tags") })[c.tags];
      after.push({ id: "layout", status: "pass", label: T("Metadata at the end") + " · " + T("Ideal"), text: H("The cover art, fonts, chapters, index and tags moved to the end of the file and sorted, so the start of the file is all content.") });
      after.push({ id: "cover", status: "pass", label: T("Cover art") + ": " + cover, text: H("As chosen for this library above.") });
      after.push({ id: "tags", status: "pass", label: T("Tags") + ": " + tags, text: H("As chosen for this library above.") });
      if (op.version) after.push({ id: "ver", status: "pass", label: T("Optimizer version {version}", { version: op.version }), text: H("Written into the file, so a copy synced elsewhere isn’t done again there.") });
    }
    if (c.sync) {
      const rsIdeal = z.rs_status === "ideal", compIdeal = z.compression_status === "ideal";
      const rsOff = z.rs_status === "warn" ? issues[0] : null, compOff = z.compression_status === "warn" ? issues[issues.length - 1] : null;
      const rsLabel = T("Record size {size}", { size: rsOr(z.rs) }), compLabel = T("Compression {value}", { value: String(z.compression || "?").toUpperCase() });
      if (has("blocks")) now.push({ id: "rs", status: "warn", label: T(OPT_WHY.blocks), text: H(OPT_WHY_HELP.blocks) });
      else if (z.rs) now.push({ id: "rs", status: "pass", label: rsLabel, text: H("Written with the dataset’s record size already.") });
      if (has("compression")) now.push({ id: "comp", status: "warn", label: T(OPT_WHY.compression), text: H(OPT_WHY_HELP.compression) });
      else if (f.compression) now.push({ id: "comp", status: "pass", label: compLabel, text: H("Written with the dataset’s compression already.") });
      if (z.rs) after.push(rsOff ? { id: "rs", status: "info", label: rsLabel, text: esc(msg(rsOff)) + " " + H("The file is written with the dataset’s record size: change it in TrueNAS first to write the file only once, with {best}.", { best: rsOr(z.best) }) }
        : { id: "rs", status: "pass", label: rsLabel + " · " + (rsIdeal ? T("Ideal") : T("Pass")), text: rsIdeal ? H("The record size that suits this library best.") : H("Not the best for this library, but good: it passes.") });
      if (z.compression) after.push(compOff ? { id: "comp", status: "info", label: compLabel, text: esc(msg(compOff)) + " " + H("The file is written with the dataset’s compression: change it to ZSTD-3 in TrueNAS first to write the file only once.") }
        : { id: "comp", status: "pass", label: compLabel + " · " + (compIdeal ? T("Ideal") : T("Pass")), text: compIdeal ? H("ZSTD-3: the compression that suits media best.") : H("Not the best for media, but good: it passes.") });
    }
    now.concat(after).forEach(function (x) { x.pair = x.id; });  // (each setting now opens with the same setting after)
    const notes = [];
    if (!op.configured) notes.push({ status: "fail", html: H("The optimizer service isn’t set up yet: files can be optimized once it is (the steps are at the top of this page).") });
    if (c.sync && z.status === "warn") notes.push({ status: "info", html: H("Optimizing before changing the dataset’s settings means the file is written now and again after the change. Change them in TrueNAS first to write it only once.") });
    return { tool: "optimizer", id: f.path, title: f.title,
      checks: [{ id: "size", status: "grey", label: fmtBytes(f.size), text: H("The file’s size: the optimizer writes all of it again, and a snapshot keeps the old copy’s space until it expires.") }],
      left: [{ kind: "drop", dim: false, label: T("File as it is now"), poster: f.poster, what: esc(f.title), lines: ['<span class="mono">' + esc(f.name) + "</span>"], checks: now }],
      right: [{ kind: "keep", label: T("File after optimizing"), poster: f.poster, what: esc(f.title), lines: ['<span class="mono">' + esc(f.name) + "</span>"], checks: after }],
      notes: notes, files: [f.path] };
  }
  // another Dionysus sharing this library's folders whose optimizer choices aren't these (peers.py): each choice, whose value
  // is whose, and Use … Choices to copy its own here. Orange where both optimize MKV files (Optimize Now is refused); grey where
  // only one does (nothing fights: shown so the two can be made the same all the same)
  /** @param {string} key */
  function optPeers(key) {
    const pe = ST.peers || {}, here = pe.name || T("This server");
    return (((pe.optimizer_differences || {})[key]) || []).map(function (/** @type {Row} */ d) {
      const there = esc(d.name);
      const rows = d.differ.map(function (/** @type {Row} */ x) {
        return "<tr><td>" + esc(msg(x.title)) + "</td><td>" + esc(msg(x.mine_text)) + "</td><td>" + esc(msg(x.theirs_text)) + "</td></tr>";
      }).join("");
      return '<div class="note ' + (d.fights ? "warnbox" : "greybox") + '"><div>' +
        (d.fights ? H("{name} optimizes this library’s MKV files too, with other choices: Optimize Now is refused here until they match.", { name: d.name })
          : H("{name} has other optimizer choices for this library. Nothing fights — only one side optimizes MKV files — but they can be made the same.", { name: d.name })) +
        '</div><table class="tbl compact"><thead><tr><th>' + H("Choice") + "</th><th>" + esc(here) + "</th><th>" + there + "</th></tr></thead><tbody>" + rows + "</tbody></table>" +
        '<div><button class="btn sm" type="button" data-act="opt-adopt" data-key="' + esc(key) + '" data-instance="' + esc(d.instance) + '">' +
        H("Use {name}’s Choices", { name: d.name }) + "</button></div></div>";
    }).join("");
  }
  // a library's choices, drawn as every tool's options are (toolOptions): each with its ⓘ and its ↺ back to the default —
  // what to do, then for MKV files the cover art and tags; under them its dataset, as set up for the best result
  /** @param {Row} l @param {string} key @param {Row} c @param {Row} sm */
  function optOptions(l, key, c, sm) {
    /** @param {string} k @param {string} label @param {string} help @param {string} title @param {number} n */
    const box = function (k, label, help, title, n) {
      return optionRow({ help: help, title: title, label: '<input type="checkbox" data-optlib="' + esc(key) + '" data-optkey="' + k + '"' + (c[k] ? " checked" : "") + "> " + label, revert: optRevert(key, k), count: sm ? n || 0 : null, on: c[k] });
    };
    const pick = /** @param {string} k @param {string} title @param {string} help @param {Array<[string, string]>} choices @param {number | null} [n] */ function (k, title, help, choices, n) {
      return optionRow({ help: help, title: title, label: esc(title) + ' <select class="sel sm" data-optlib="' + esc(key) + '" data-optkey="' + k + '" aria-label="' + esc(title) + '">' +
        choices.map(function (/** @type {string[]} */ o) { return '<option value="' + o[0] + '"' + (c[k] === o[0] ? " selected" : "") + ">" + o[1] + "</option>"; }).join("") + "</select>", revert: optRevert(key, k), count: n, on: true });
    };
    const why = (sm || {}).why || {};
    const rows = [box("sync", H("TrueNAS compression &amp; record size"), OPT_SYNC_HELP, T("TrueNAS compression & record size"), (sm || {}).sync_todo),
      box("mkv", H("Optimize MKV files"), OPT_MKV_HELP, T("Optimize MKV files"), (sm || {}).mkv_todo)];
    if (c.mkv && l.kind === "audio") {
      c.images = "compress";  // (optimizing.options: an audio library's cover art stays in the file)
      rows.push(optionRow({ help: AUDIO_COVER_HELP, title: T("Cover art"), label: H("Cover art") + ': <span class="det">' + H("Kept in the file, compressed") + "</span>" }));
    } else if (c.mkv) {
      rows.push(pick("images", T("Cover art"), COVER_HELP, [["unmatched", H("{server} poster, unmatched items only")], ["remove", H("Strip it")], ["compress", H("Keep it, compressed")], ["plex", H("{server} poster, every item")]], null));
      rows.push(pick("tags", T("Tags"), TAGS_HELP, [["keep", H("Keep tags")], ["excessive", H("Strip excessive tags")], ["strip", H("Strip tags")]], sm ? why.tags || 0 : null));
    }
    let out = optionGrid(rows); const z = (sm || {}).zfs;
    if (c.sync && z) out += '<div class="det optds">' + H("Dataset") + info(ZFS_CFG_HELP, T("Dataset")) + " " +
      badge(z.status === "ideal" || z.status === "pass" ? "pass" : z.status, /** @type {Row} */ ({ ideal: T("Ideal"), pass: T("Pass"), warn: T("Warning"), info: T("Not checked") })[z.status]) +
      (z.issues || []).map(function (/** @type {Row} */ x) { return " " + esc(msg(x)); }).join(" ·") + "</div>";
    return out;
  }
  const OPT_SYNC_HELP = H("<strong>TrueNAS compression &amp; record size</strong>: writes each file again, byte for byte, so it takes its dataset’s current record size and compression — ZFS applies them only to files as they’re written. Any kind of file. A file’s compression can’t be read back, so every file counts until the optimizer has written it once.");
  const OPT_MKV_HELP = H("<strong>Optimize MKV files</strong>:") + "<ul>" +
    "<li>" + H("moves the cover art, fonts, chapters, index and tags to the end of the file") + "</li>" +
    "<li>" + H("sorts them so the parts not needed to play the file can be skipped, and the most compressible sit nearest the end — which maximizes how much TrueNAS can cache, sometimes significantly") + "</li>" +
    "<li>" + H("compresses image subtitles (PGS, VobSub) with zlib, as MKVToolNix does; video, audio and text subtitles are copied as they are") + "</li>" +
    "<li>" + H("handles cover art as you choose: keeps it, compressed losslessly, puts {server}’s poster in, or takes it out") + "</li>" +
    "<li>" + H("handles the file’s own tags as you choose: keeps them, or strips the excessive ones or all of them ({server} doesn’t read them; other players do)") + "</li>" +
    "<li>" + H("marks each file it optimizes with a tag inside the file (the optimizer’s version), so a file copied or synced to another system isn’t done again there") + "</li></ul>";
  // Sync Cover Art: cover art is set when a file is first optimized; this brings optimized files in line with the choice and Plex now
  /** @param {string} key @param {Row} c @param {Row} sm @param {Row} op */
  function optCovers(key, c, sm, op) {
    if (!c.mkv || c.images === "compress") return "";
    const qCov = queuedFor("optimize", { library: key, mode: "covers" }), j = ST.job, runs = !!(j && j.running && j.kind === "optimize" && j.library === key && j.mode === "covers");
    return '<div class="optacts">' + (qCov || runs ? badge("info", qCov ? T("Cover art sync queued") : T("Syncing cover art"))
      : '<button class="btn" type="button" data-act="optimize-covers" data-key="' + esc(key) + '"' + (!op.configured || !sm || !sm.mkv_done ? " disabled" : "") + ">" +
        (fileBusy() ? H("Queue Cover Art Sync") : H("Sync Cover Art")) + "</button>") + info(SYNC_COVER_HELP, T("Sync Cover Art")) + "</div>";
  }
  // the ticks and Optimize Selected, as every tool's Apply: the readiness lights first (room, and the backup plan), what it
  // does, then All — every file of the library to optimize, on every page — and This page
  /** @param {string} key @param {Row} sm @param {Row} c @param {Row} op @param {Row} d @param {Row[]} cards */
  function optApply(key, sm, c, op, d, cards) {
    const u = toolPicks("optimizer"), can = op.configured ? (d.paths || []) : [];
    if (!can.length) return "";
    const n = can.filter(function (/** @type {string} */ p) { return u.sel[p]; }).length, all = n === can.length;
    const pageIds = cards.filter(function (/** @type {Row} */ x) { return x.sev.live && !x.sev.blocked; }).map(function (/** @type {Row} */ x) { return x.id; }), pageAll = pageIds.length && pageIds.every(function (/** @type {string} */ p) { return u.sel[p]; });
    const q = queuedFor("optimize", { library: key, mode: "optimize" }), j = ST.job, runs = !!(j && j.running && j.kind === "optimize" && j.library === key && j.mode === "optimize");
    const gate = q || runs ? { ready: true, html: "" } : readinessPanel(key, "largest", "optimizer", "", 0);
    let out = gate.html + applyBox({ does: H("Each ticked file is written again in its place: its metadata laid out and its tags and cover art as chosen above (MKV files), in the dataset’s record size and compression. {server} sees the same files."),
      changes: H("The ticked files in this library’s folders. Plex records are left as they are.") }, gate);
    out += '<div class="row s-aic-gap12-wrap-mt10">' +
      '<label class="det"><input type="checkbox" data-act="opt-all" data-key="' + esc(key) + '"' + (all ? " checked" : "") + "> " + H("All {n} (every page)", { n: fmtNum(can.length) }) + "</label>" +
      (can.length > pageIds.length ? '<label class="det"><input type="checkbox" data-act="opt-page" data-key="' + esc(key) + '"' + (pageAll ? " checked" : "") + "> " + H("This page") + "</label>" : "");
    if (q || runs) return out + badge("info", q ? T("Queued") : T("Running")) + "</div>";
    if (OPT_CONFIRM === key && n) {
      out += '<span class="det s-maxw420">' + H("Optimizing before changing the ZFS settings means each file is written now and again after the change. Change the settings first to write each file only once.") + "</span>" +
        '<button class="btn pri" type="button" data-act="optimize-sel" data-key="' + esc(key) + '" data-confirmed="1">' + H("Optimize Anyway") + "</button>" +
        '<button class="btn" type="button" data-act="optimize-cancel">' + H("Cancel") + "</button>";
    } else {
      out += '<button class="btn pri" type="button" data-act="optimize-sel" data-key="' + esc(key) + '"' + (!n || !gate.ready ? " disabled" : "") + ">" +
        (fileBusy() ? H("Add {n} Selected to the Queue", { n: fmtNum(n) }) : H("Optimize {n} Selected", { n: fmtNum(n) })) + "</button>" +
        (!gate.ready && n ? ' <span class="det">' + H("Optimize opens once both lights above are green or grey.") + "</span>" : "");
    }
    const lj = ST.job;
    if (lj && lj.kind === "optimize" && !lj.running && lj.library === key && lj.finished)
      out += '<span class="det muted">' + H("Last run: {optimized} optimized, {rewritten} written again, {skipped} skipped, {failed} failed", lj) + "</span>";
    return out + "</div>";
  }
  // the library tabs, as every tool's (toolLibs): each library with its count of files to optimize
  /** @param {Row[]} libs */
  function optLibTabs(libs) {
    const u = toolPicks("optimizer");
    if (!u.key || !libs.some(function (/** @type {Row} */ l) { return String(l.key) === String(u.key); })) u.key = libs.length ? String(/** @type {Row} */ (libs[0]).key) : null;
    return libTabs({ tool: "optimizer", libs: libs, key: u.key, attrs: function (/** @type {Row} */ l) { return 'data-act="tool-lib" data-tool="optimizer" data-key="' + esc(l.key) + '"'; } });
  }
  // Scan / Scan Again, as every tool's: every library's files looked at again now (the optimizer also does it by itself)
  /** @param {Row} op @param {string} more */
  function optScanBar(op, more) {
    return scanButton({ attrs: 'data-act="optimizer-survey"', disabled: op.surveying, scanning: op.surveying, at: op.surveyed_at, more: more }) +
      (op.surveying ? loadingBar(T("Looking at every library’s files…"), op.survey_progress) : "");
  }
  // The Optimizer page, the standard tool page (toolPage's layout): the library tabs; the library's choices on top; Scan
  // Again; what the last scan found; its files' cards a page at a time — those that can be done first — and Optimize Selected
  function pageOptimizer() {
    const op = ST.optimizer || {}, sums = op.libraries || {};
    // The optimizer's version (written into every file it optimizes): the running service's, and this app's if they differ
    const svcV = (op.service || {}).version, appV = op.version;
    const ver = svcV ? H("Optimizer version {version}", { version: svcV }) + (appV && String(svcV) !== String(appV) ? " " + H("(this app expects {version})", { version: appV }) : "")
      : appV ? (op.configured ? H("Optimizer version {version} (not running)", { version: appV }) : H("Optimizer version {version} (service to set up below)", { version: appV })) : "";
    let out = top(T("Optimizer"), toolBlurb("optimizer") + (ver ? '<br><span class="muted">' + ver + "</span>" : ""), "");
    out += '<div class="stack">' + toolsNav("optimizer") + optimizerSetup(op) + '<section class="card">' +
      toolHead("optimizer", T("Optimizer"), OPT_SYNC_HELP + "<br><br>" + OPT_MKV_HELP + H("Sorting the metadata") + ": " + SORT_HELP + "<br><br>" +
        H("Each library has its choices; under them, a card for each file there’s something to do to: the file as it is now, and as optimizing leaves it. Tick the files (All ticks every file of the library, on every page), then Optimize Selected."));
    const libs = ((ST.library || {}).libraries || []).filter(function (/** @type {Row} */ l) { return l.kind && !l.excluded; });
    if (!libs.length) {
      // Right after a start the libraries haven't been read from Plex yet: say so, rather than "no libraries"
      const lib0 = ST.library || {}, plexSet = serverSet();
      const why = lib0.error ? esc(lib0.error) :
        (lib0.scanning || plexSet) ? H("Reading your libraries from {server}…") : H("No libraries yet. Connect {server} in <a href=\"/system\" data-nav>System</a>.");
      return out + '<p class="muted">' + why + "</p></section></div>";
    }
    const tabs = optLibTabs(libs);
    const key = String(toolPicks("optimizer").key), l = libs.filter(function (/** @type {Row} */ x) { return String(x.key) === key; })[0], c = optChoices(key), cnt = countOf("optimizer", key);
    const sm = countDone(cnt) ? sums[key] : null;  // (what the scan found, once the library's count is done: until then the placeholder)
    const some = sm && (c.sync || c.mkv), nf = sm ? sm.files || 0 : null, conf = sm ? (sm.conflicts || []).length : 0;
    out += toolTop({ tabs: tabs, options: optOptions(l, key, c, sm) + optPeers(key), scan: optScanBar(op, optCovers(key, c, sm, op)),
      stats: sm && { last: !!op.surveying, read: nf, readText: P(nf, "{n} file read", "{n} files read", { n: fmtNum(nf) }), issues: some ? sm.todo || 0 : null,
        passNow: some ? nf - (sm.todo || 0) : null, passAll: sm.clean_all,
        extra: conf ? [statChip("grey", P(conf, "{n} Syncthing conflict copy", "{n} Syncthing conflict copies", { n: fmtNum(conf) }), T("Copies the folder sync made when two systems wrote a file at once: optimizing the whole library (All) deletes the ones the optimizer made that are the same as the file."))] : [] } });
    if (!c.sync && !c.mkv) return out + '<p class="muted toolempty">' + badge("info", T("Nothing chosen")) + " " + H("Tick what the optimizer should do for this library above.") + "</p></section>" + jobCard(true) + queueCard() + "</div>";
    if (!sm) return out + (countDone(cnt) ? loadingBar(T("Looking at this library’s files…")) : countBox(cnt, function (k) { return 'data-act="tool-lib" data-tool="optimizer" data-key="' + esc(k) + '"'; })) + "</section>" + jobCard(true) + queueCard() + "</div>";
    if (!sm.todo) return out + '<p class="muted toolempty">' + badge("pass", T("Nothing to optimize")) + " " + H("Every file is optimized as chosen.") + "</p></section>" + jobCard(true) + queueCard() + "</div>";
    const d = optFiles(key, sm.todo);
    if (!d && optState(key).error) return out + '<p class="bad">' + H("The files to optimize couldn’t be read: {why}", { why: esc(optState(key).error) }) +
      ' <button class="btn sm" type="button" data-act="opt-retry" data-key="' + esc(key) + '">' + H("Try Again") + "</button></p></section>" + jobCard(true) + queueCard() + "</div>";
    if (!d) return out + loadingBar(T("Reading the files to optimize…")) + "</section>" + jobCard(true) + queueCard() + "</div>";
    // the cards: those that can be done first, then those stopped (the optimizer not set up: all of them)
    let cards = (d.files || []).map(function (/** @type {Row} */ f) { const x = /** @type {Row} */ (optFileCard(f, sm, c, op)); x.sev = rowSeverity(cmpStatuses(x)); return x; }).filter(function (/** @type {Row} */ x) { return x.sev.shown; });
    cards = cards.filter(function (/** @type {Row} */ x) { return !x.sev.blocked; }).concat(cards.filter(function (/** @type {Row} */ x) { return x.sev.blocked; }));
    const pg = pager(d, d.offset, cardsPer(), 'data-act="opt-page-go" data-key="' + esc(key) + '"');
    out += pg + cards.map(cmpRow).join("") + pg + optApply(key, sm, c, op, d, cards);
    return out + "</section>" + jobCard(true) + queueCard() + "</div>";
  }

  // ------------------------------------------------------------ a folder into its own dataset
  // The steps (migrating.py): Create → Copy → Switch → Verify. Each step's checks come from the
  // server; this shows them, what to do (shell and TrueNAS web UI), and the buttons.
  /** @type {string | null} */
  let MIG_APPLE = null;  // the Apple Music library whose steps by hand are open (its folder; "" none; null: the first not yet done): one at a time, the box to do now being one
  let MIG_CONFIRM_DELETE = false;
  let MIG_CHECKING = false;
  let MIG_BUSY = "";  // a step's button pressed, its answer not in yet: drawn turning and pressed no more, through every redraw till then  // Check Again pressed, its answer not in yet: the badges keep what they last said, their borders turning
  // A word for the shell, quoted so nothing in it (a folder named with $ or quotes) can run as a command
  /** @param {string} v */
  function shq(v) { return "'" + String(v).replace(/'/g, "'\\''") + "'"; }
  /** @param {string} cmd */
  function cmdBox(cmd) {
    return '<div class="cmd"><code class="s-wspre">' + esc(cmd) + '</code><button type="button" class="btn" data-copy="' + esc(cmd) + '">' + H("Copy") + "</button></div>";
  }
  // A check's badge: done; a step to do; one that completes by itself (what it's doing: Waiting, Restarting, Reading…);
  // a warning (said, stopping nothing); an error (something wrong that stops the step: red)
  /** @param {Row} c */
  function migBadge(c) {
    const again = MIG_CHECKING;
    if (c.ok) return badge("pass", T("Done"), again);
    if (c.level === "error") return badge("fail", T("Error"), again);
    if (c.level === "waiting") return badge("info", c.doing || T("Waiting"), true);
    return badge("warn", c.level === "warn" ? T("Warning") : T("To do"), again);
  }
  // done, or only a warning: what lets the step go ahead (migrating.py: blocking)
  /** @param {Row} c */
  function migClear(c) { return c.ok || c.level === "warn"; }
  /** @param {Row} checks */
  function migChecks(checks) {
    return (checks || []).map(function (/** @type {Row} */ c) {
      return '<div class="row">' + migBadge(c) + '<div class="grow"><div class="what">' + esc(c.title) + "</div>" +
        (c.action === "scope" || !migClear(c) ? migFix(c) : (c.detail ? '<div class="det">' + links(c.detail) + "</div>" : "") + (c.cmd ? cmdBox(c.cmd) : "")) + "</div></div>";
    }).join("");
  }
  // What a check not done says to do: its detail, its command, its button, and a change to make in a file (swapBox)
  /** @param {Row} c */
  function migFix(c) {
    return (c.detail ? '<div class="det">' + links(c.detail) + "</div>" : "") + (c.cmd ? cmdBox(c.cmd) : "") + migAction(c) + (c.swap && !c.ok ? swapBox(c.swap) : "");
  }
  // A change to make in a file, one entry of it (a check's swap: the optimizer's media volume in the app's YAML): where it is,
  // step by step, the entry as it is now (Before, as TrueNAS has it, where it could be read) and as it should read (After,
  // to copy). Never the whole file: the app's YAML holds the web UI's password too.
  /** @param {Row} w */
  function swapBox(w) {
    return '<div class="fix"><strong>' + H("Optional: so this is never needed again") + '</strong><ol class="s-m4-0-0-18">' +
      "<li>" + howtoH("truenas.app_edit_step", { app: w.app }) + "</li>" +
      "<li>" + (w.service ? H("Find the optimizer’s service, {service}:, and its volumes: list.", { service: w.service }) : H("Find the optimizer’s service and its volumes: list.")) + "</li>" +
      "<li>" + (w.before ? H("In that list, find the entry under Before, and replace it with the lines under After: the first one starts where its dash was. Leave the other volumes as they are.")
        : H("In that list, find the entry for {target} (it ends in :{target}, or has target: {target}), and replace it with the lines under After: the first one starts where its dash was. Leave the other volumes as they are.", { target: w.target })) + "</li>" +
      "<li>" + H("Save. TrueNAS restarts the app, which does this step too.") + "</li></ol>" +
      (w.before ? "<strong>" + H("Before") + '</strong><div class="cmd"><code class="s-wspre">' + esc(w.before) + "</code></div>" : "") +
      "<strong>" + H("After") + "</strong>" + cmdBox(w.after) + "</div>";
  }
  // A check's chip in the box of the step to do now: one completing by itself (what it's doing), or an error; otherwise
  // the box's own "Do this now"
  /** @param {Row} c */
  function migChip(c) {
    if (c.ok || !c.level || c.level === "warn") return "";
    return c.level === "error" ? badge("fail", T("Error"), MIG_CHECKING) : badge("info", c.doing || T("Waiting"), true);
  }
  // The step's checks as guided steps (guideSteps), in order: those done, the first not done to do now (its detail, command
  // and button; ``own(check)``: the box's text where the page has more to say, its commands), the rest not yet. ``tail``
  // ends the box (when it was looked at, Check Again).
  /** @param {Row[]} checks @param {((c: Row) => string | null) | null} own @param {string} tail @returns {Row[]} */
  function migSteps(checks, own, tail) {
    let now = 0;
    return (checks || []).map(function (/** @type {Row} */ c, /** @type {number} */ i) {
      if (migClear(c)) return { state: c.ok ? "done" : "warn", title: esc(c.title), sum: (c.detail ? links(c.detail) : "") + (c.action === "scope" ? migAction(c) : ""), chip: c.ok ? "" : badge("warn", T("Warning"), MIG_CHECKING) };
      if (now) return { state: "later", title: esc(c.title), why: H("Not yet: after step {n}.", { n: now }) };
      now = i + 1;
      const mine = own ? own(c) : null;
      return { state: "now", title: esc(c.title), chip: migChip(c),
        body: (mine || migFix(c)) + (tail || "") };
    });
  }
  // a check the app can put right itself: its button
  /** @param {Row} c */
  function migAction(c) {
    const b = /** @param {string} mig @param {string} label @param {boolean} pri @param {string} [extra] */ function (mig, label, pri, extra) {
      return '<button class="btn' + (pri ? " pri" : "") + (MIG_BUSY === mig ? " spinning" : "") + '" type="button" data-act="mig" data-mig="' + mig + '"' + (extra || "") +
        (MIG_BUSY === mig ? " disabled" : "") + ">" + label + "</button> ";
    };
    /** @param {string} html */
    const row = function (html) { return '<div class="s-mt6">' + html + "</div>"; };
    if (c.action === "restart") return row(b("restart", H("Restart Now"), true));
    // Plex restarted through TrueNAS, or by you when that doesn't work
    if (c.action === "plex_restart") return row((c.level === "waiting" ? "" : b("plex_restart", H("Restart Plex Now"), true)) + b("plex_restarted", H("I’ve Restarted Plex"), false));
    // the apps that use the folder: stopped through TrueNAS for the switch and started again after, or by you
    if (c.action === "apps_stop") return row((c.level === "waiting" ? "" : b("apps_stop", H("Stop These Apps Now"), true)) + b("apps_stopped", H("I’ve Stopped Them"), false));
    if (c.action === "apps_start") return row((c.level === "waiting" ? "" : b("apps_start", H("Start These Apps Now"), true)) + b("apps_started", H("I’ve Started Them"), false));
    if (c.action === "apps_stopped") return row(b("apps_stopped", H("I’ve Stopped Them"), true));
    if (c.action === "apps_started") return row(b("apps_started", H("I’ve Started Them"), true));
    // what you've done where Dionysus can't see it
    if (c.action === "sync_paused") return row(b("sync_paused", H("I’ve Paused the Folder Sync Here"), true));
    if (c.action === "sync_resumed") return row(b("sync_resumed", H("I’ve Resumed the Folder Sync Here"), true));
    if (c.action === "sync_restarted") return row(b("sync_restarted", H("I’ve Restarted Syncthing"), true));
    if (c.action === "sync_seen") return row(b("sync_seen", H("Syncthing Finds Them"), true));
    if (c.action === "sync_checked") return row(b("sync_checked", H("Nothing Else Carries Them Away"), true));
    if (c.action === "plex_restarted") return row(b("plex_restarted", H("I’ve Restarted Plex"), true));
    if (c.action === "files_checked") return row(b("files_checked", H("They Were Removed on Purpose"), true));
    if (c.action === "mirror_files_checked") return row(b("mirror_files_checked", H("I Compared Them by Hand"), true));
    // through Syncthing's API (System → Syncthing)
    if (c.action === "sync_ignore") return row(b("sync_ignore", H("Add Them in Syncthing"), true));
    if (c.action === "sync_pause") return row(b("sync_pause", H("Pause the Folder in Syncthing"), true));
    if (c.action === "sync_resume") return row(b("sync_resume", H("Resume the Folder in Syncthing"), true));
    // Syncthing's app restarted through TrueNAS (so it sees the dataset), or by you
    if (c.action === "sync_restart") return row(b("sync_restart", H("Restart Syncthing Now"), true) + b("sync_restarted", H("I’ve Restarted Syncthing"), false));
    // both servers, or this one only (chosen before the copy)
    if (c.action === "scope") {
      const both = (((ST.migration || {}).state) || {}).scope === "both";
      return row(both ? b("scope", H("Convert This Server Only"), false, ' data-scope="this"') : b("scope", H("Convert Both Servers"), false, ' data-scope="both"'));
    }
    return "";
  }
  // The mirror's light, at the top (migrating.py mirror_view): grey, none (this server alone); green, its Dionysus
  // talking directly; yellow, heard of only through its marker, or not at all — with how the conversion goes with it
  // — and, while the library's state isn't chosen, Mark as Mirror (a library found that looks like one) or No Mirror, the
  // Mirror page's choice: one or the other is needed before the copy (migrating.py mirror_chosen)
  /** @param {Row} mv */
  function migMirror(mv) {
    if (!mv) return "";
    const acts = !mv.watched && mv.library ? '<div class="acts s-m4-0-0-26">' +
      (mv.how === "suspected" && mv.id ? '<button class="btn sm pri" type="button" data-act="mirror-set" data-key="' + esc(mv.library) + '" data-state="mirror" data-server="' + esc(mv.id) + '" data-their="' + esc(mv.their_key || "") + '">' + H("Mark {name} as the Mirror", { name: mv.name }) + "</button> " : "") +
      '<button class="btn sm" type="button" data-act="mirror-set" data-key="' + esc(mv.library) + '" data-state="none">' + H("No Mirror for This Library") + "</button></div>" : "";
    return '<div class="lights">' + light(mv.status, mv.title, mv.detail) + acts + "</div>";
  }
  // a library's mirror chosen (plex2.choose: its server reached first when it isn't yet — a refusal said in a toast); a
  // conversion under way looks at its checks again at once
  /** @param {string} key @param {string} state @param {string} [server] @param {string} [their] */
  function mirrorChoose(key, state, server, their) {
    return api("/api/plex2/choose", { key: key, state: state, server: server || "", their_key: their || "" }).then(migRecheck).then(load).catch(function (e) { toast(e.message, true); void load(); });
  }
  // a mirror chosen or ignored: a conversion under way looks at its checks again at once, not in 30 seconds
  function migRecheck() {
    return ((ST.migration || {}).state || {}).step ? api("/api/migration", { action: "check" }).catch(function () {}) : null;
  }
  /** @param {number} n */
  function rsOr(n) { return n ? fmtRs(n) : "?"; }
  /** @param {string} step */
  function migStep(step) { return { create: T("Create"), copy: T("Copy"), switch: T("Switch"), verify: T("Verify") }[step] || step || ""; }
  // a folder as it is at the other site (migrating.py folders): a dataset, a folder, a conversion under way or left partway
  /** @param {Row} r */
  function migThere(r) {
    if (!r) return '<span class="muted">' + H("Not known") + "</span>";
    if (r.state === "dataset") return badge("pass", T("Child dataset")) + (r.rs ? ' <span class="muted">' + H("record size {size}", { size: rsOr(r.rs) }) + "</span>" : "");
    if (r.state === "converting" || r.state === "partial") return badge("warn", r.state === "partial" ? T("Partly converted") : T("Converting")) + ' <span class="muted">' + esc(migStep(r.step)) + "</span>";
    if (r.state === "folder") return '<span class="muted">' + H("A folder") + "</span>";
    return '<span class="muted">' + H("Can’t become one") + "</span>";
  }
  // Converting to MKV (tools/convert.py, optimize/convert.py, converting.py): which kinds, and the converted files on their
  // way into Plex. Each kind: [key, name, what it is, what could be lost, how converting handles it] — for its ⓘ
  /** @type {[string, string, string, string[], string][]} */
  const CONVERT_TYPES = [
    ["avi", N("AVI"), N("Old DivX and Xvid files. MKV keeps every frame’s timing better and adds a proper index."),
      [N("DivX subtitles (XSUB): MKVToolNix can’t carry them."), N("The file’s own notes (comments, software) beyond a title.")],
      N("A file with either is left as it is. Video and audio are checked frame for frame (packet counts) after converting: if a count differs — DivX “packed” frames, say — the original is kept.")],
    ["ts", N("MPEG-TS / M2TS"), N("TV recordings (Plex DVR’s too) and Blu-ray rips. MKV adds an index (faster seeking) and drops the 2–5% transport overhead."),
      [N("Teletext subtitles."), N("Data tracks: the programme guide, ad-break markers, timed metadata."), N("Other channels in a recording of a whole multiplex.")],
      N("A file with any of these is left as it is. Kept and checked: every audio track, DVB and PGS subtitles, and closed captions inside the video.")],
    ["ps", N("MPEG-PS (VOB, MPG)"), N("DVD video."),
      [N("DVD subtitles inside a VOB: MKVToolNix doesn’t read them from there."), N("Menus and navigation — they’re in the DVD’s IFO files, not in the video file, and aren’t touched.")],
      N("A file with DVD subtitles is left as it is.")],
    ["flv", N("FLV"), N("Flash video, from old downloads."),
      [N("Its cue points and details (the encoder’s notes): nothing you watch.")],
      N("Technical details are dropped; anything beyond them (a title is kept) leaves the file as it is.")],
    ["ogm", N("OGM / OGV"), N("Ogg video."),
      [N("Its comments beyond a title (artist, description…)."), N("Chapters MKVToolNix doesn’t read.")],
      N("A file with either is left as it is; chapters it reads become MKV chapters.")],
    ["rm", N("RealMedia (RM, RMVB)"), N("Old RealPlayer files."),
      [N("RealText subtitles."), N("Its title, author and copyright details beyond the title.")],
      N("A file with either is left as it is.")],
    ["3gp", N("3GP"), N("Old phone video."),
      [N("The styling of its text subtitles (the text is kept, as SRT)."), N("The phone’s details: where and when it was filmed.")],
      N("Subtitles become SRT; a file with location or date details is left as it is.")],
    ["mp4", N("MP4 / M4V"), N("Apple’s TV app, iTunes and some TVs play MP4 directly — {server} plays MKV everywhere, repackaging it on the fly where needed, at next to no cost."),
      [N("iTunes details: show, season, episode, description, rating, HD flag."), N("Cover art in the file."), N("The styling of text subtitles (the text is kept, as SRT)."),
       N("A separate closed-caption track."), N("Store-bought (DRM) files can’t be read at all."), N("iTunes itself loses track of files in a library it manages.")],
      N("A file with iTunes details, cover art, a caption track or DRM is left as it is. Kept: its title, chapters (as MKV chapters) and every audio track.")],
    ["mov", N("MOV (QuickTime)"), N("Camera and editing files."),
      [N("The timecode track: dropped — nothing you watch."), N("Camera details: where and when it was filmed, make and model."), N("Trims made without re-encoding (edit lists) — kept as far as MKV can; worth a look after.")],
      N("A file with camera details is left as it is; the timecode track is dropped.")]];
  const CONVERT_HELP = H("Each file is inspected first: what MKVToolNix reads of it against everything in it. If anything wouldn’t be kept — a track, chapters, cover art, details like an iTunes show and episode — or it’s protected by DRM, it’s left as it is, with the reason on its row, and isn’t tried again while it stays as it is. Converted, the MKV is checked against the original (every video and audio track with the same number of packets, every subtitle track, captions in the video), then optimized like any MKV.") +
    "<br><br>" + H("<strong>{server} keeps its metadata.</strong> The MKV is written next to the original, and {server} is asked to scan that folder (needed when libraries are scanned by hand). {server} adds it as a second version of the same item; once it has — on the library’s mirror too, where it has one (<a href=\"/mirrors\" data-nav>Mirror</a>) — the original is deleted and the folder scanned again: the item keeps its edits, watch history and collections. If {server} makes the MKV an item of its own instead, nothing is deleted: merge the two in {server}, or keep both.") +
    "<br><br>" + H("<strong>The way back.</strong> The run backs up first, like every tool that changes files; while the backup lasts, Revert on the run removes the MKVs and puts back any original that has gone, and the run is on the <a href=\"/processes\" data-nav>Processes page</a> like any other.");
  // Where each Plex server is with a converted file: this one, and the second one if it's watched
  /** @param {Row} e */
  function serversLine(e) {
    const sv = e.servers || {};
    if (!sv.there) return "";
    /** @type {Row} */
    const words = { same: T("has it"), other: T("an item of its own"), absent: T("doesn’t have this file"), waiting: T("waiting"),
      unpaired: T("paths don’t line up ([Mirror → Mirrored Libraries](/mirrors#mirrorlibs))") };
    return '<div class="det">' + links(T("This server: {here} · {name}: {there}", { here: words[sv.here] || sv.here, name: (ST.plex2 || {}).name || T("the other server"), there: words[sv.there] || sv.there })) + "</div>";
  }
  // Each kind's ⓘ on the Convert to MKV page's options (the standard block draws the tool's options; this is the help it shows)
  const TOOL_OPTION_HELP = { convert: /** @type {Record<string, string>} */ ({}) };
  CONVERT_TYPES.forEach(function (t) {
    TOOL_OPTION_HELP.convert[t[0]] = "<strong>" + H("What it is") + "</strong><br>" + H(t[2]) + "<br><br><strong>" + H("What MKV wouldn’t keep") + "</strong><ul>" + t[3].map(function (x) { return "<li>" + H(x) + "</li>"; }).join("") + "</ul>" +
      "<strong>" + H("How converting handles it") + "</strong><br>" + H(t[4]);
  });
  // The converted files on their way into Plex, under the tool's runs: where Plex is with each, and the originals gone
  /** @param {Row} t */
  function convertWaiting(t) {
    const items = (t || {}).conversions || [];
    if (!items.length) return "";
    /** @param {Row} e */
    const state = function (e) {
      if (e.state === "waiting") return badge("info", T("Waiting for {server}")) + '<div class="det">' + H("Its folder was scanned; {server} hasn’t added the MKV yet.") + "</div>" + serversLine(e);
      if (e.state === "seen") return badge("pass", T("In {server}")) + '<div class="det">' + H("A version of the same item: the original goes next.") + "</div>";
      if (e.state === "separate") return badge("warn", T("A separate item")) + '<div class="det">' + howtoH("plex.merge_items") + "</div>" + serversLine(e);
      if (e.state === "missing") return badge("warn", T("MKV missing")) + '<div class="det">' + H("The MKV isn’t there any more: the original stays.") + "</div>";
      if (e.state === "deleted") return badge("pass", T("Done")) + '<div class="det">' + H("Original deleted {when}.", { when: fmtWhen(e.deleted) }) + "</div>";
      return esc(e.state);
    };
    /** @param {Row} e @param {string} a @param {string} label */
    const act = function (e, a, label) {
      return '<button class="btn sm" type="button" data-act="conv" data-conv="' + a + '" data-orig="' + esc(e.original) + '">' + label + "</button> ";
    };
    return '<section class="card" id="conversions">' + heading(esc(T("Converted Files in {server}")),
      H("Each converted file, and where {server} is with it: the original is deleted only once {server} has the MKV as a version of the same item — on the library’s mirror too, where it has one. <strong>Check Again</strong> asks {server} now; <strong>Keep Both</strong> stops following the file, both staying; <strong>Delete Original Now</strong> is there when {server} has the MKV but the original couldn’t go yet (it was playing, say).")) +
      '<div class="tbl-wrap"><table class="tbl"><thead><tr><th scope="col">' + H("Converted") + '</th><th scope="col">' + H("Now") + '</th><th scope="col"><span class="sr-only">' + H("Actions") + '</span></th></tr></thead><tbody>' +
      items.map(function (/** @type {Row} */ e) {
        return "<tr><td>" + esc(e.title) + '<div class="det mono">' + esc(e.original.split("/").pop()) + " → " + esc(e.new.split("/").pop()) + "</div></td><td>" + state(e) +
          (e.error ? '<div class="det bad">' + esc(e.error) + "</div>" : "") + (e.note ? '<div class="det muted">' + esc(e.note) + "</div>" : "") + "</td><td>" +
          (e.state === "seen" ? act(e, "delete", H("Delete Original Now")) : "") +
          (e.state === "waiting" || e.state === "separate" ? act(e, "check", H("Check Again")) : "") +
          (e.state !== "deleted" ? act(e, "keep", H("Keep Both")) : "") + "</td></tr>";
      }).join("") + "</tbody></table></div></section>";
  }
  // The folder copy (or the last pass) as it runs, inside the Convert Folder card: its progress, Pause, Cancel
  function migProgress() {
    const job = ST.job;
    if (!job || job.kind !== "copy" || !job.running) return '<p class="help">' + H("Starting…") + "</p>";
    return '<div class="migprog"><div class="what">' + (job.mirror ? H("The last pass: copying what changed, then comparing") : H("Copying")) + "</div>" +
      jobProgress(job, jobFailures(job)) + '<div class="s-mt8">' + jobButtons(job) + "</div></div>";
  }
  // Plex's "Empty trash automatically after every scan" (migrating.py, st.trash): read from Plex, turned off by Dionysus as the
  // old folder is set aside and set back at the end to what it was at the start. Where Plex can't be asked: done by you.
  /** @param {Row} st */
  function migTrashFirst(st) {
    const t = st.trash || {};
    if (t.now == null) return howtoH("plex.empty_trash");
    return (t.now ? H("Plex’s <strong>Empty trash automatically after every scan</strong> is on. Dionysus turns it off as the folder is set aside, so files briefly out of sight don’t lose their metadata, and back on at the end.")
      : t.was ? H("Plex’s <strong>Empty trash automatically after every scan</strong> is off now, and was on when you started: Dionysus turns it back on at the end.")
        : H("Plex’s <strong>Empty trash automatically after every scan</strong> is off already, so files briefly out of sight keep their metadata. It stays off.")) +
      " " + H("Pause anything else that writes to this folder: downloads, Sonarr or Readarr.");
  }
  /** @param {Row} st */
  function migTrashLast(st) {
    const t = st.trash || {};
    if (t.now == null || t.was == null) return H("Then turn Plex’s Empty trash automatically after every scan back on, if you use it.");
    return t.was ? (t.now ? H("Plex’s Empty trash automatically after every scan is on, as it was when you started.")
        : H("Plex’s Empty trash automatically after every scan is off for now. Deleting the old copy turns it back on, as it was when you started."))
      : t.now ? H("Plex’s Empty trash automatically after every scan was off when you started. Deleting the old copy turns it off again.")
        : H("Plex’s Empty trash automatically after every scan was off when you started, so it’s left off.");
  }
  /** @param {Row} st */
  function migTrashDone(st) {
    const t = st.trash || {};
    return t.failed ? " " + howtoH("plex.empty_trash_back_failed")
      : t.was && t.now ? " " + H("Plex’s Empty trash automatically after every scan is back on.") : "";
  }
  // An Apple Music library converted by hand (migrating.py _apple_plan): only its media folder is mounted here, so the
  // optimizer can't copy it. The commands for the TrueNAS shell, and where it is from what Dionysus sees: TrueNAS's
  // datasets, and the dataset the folder is mounted from. Nothing is kept, so it's read again each time.
  /** @param {Row} c */
  function migApple(c) {
    const a = c.apple, at = ["create", "copy", "restart", "done"].indexOf(a.step === "api" ? "create" : a.step);
    const made = a.create || [], old = (a.old || [])[0] || [], rename = a.rename || [];
    /** @param {string} cmd */
    const shell = function (cmd) { return '<div class="fix"><strong>' + H("In the TrueNAS shell") + "</strong>" + cmdBox(cmd) + "</div>"; };
    /** @param {string} flags @param {string} from @param {string} to */
    const rsync = function (flags, from, to) { return "sudo rsync -aHAX " + flags + shq(from + "/") + " " + shq(to + "/"); };
    const steps = [
      { title: H("Create the datasets"), sum: H("TrueNAS has them, with their record sizes."),
        body: (a.step === "api" ? '<div class="det">' + H("Dionysus checks them through the TrueNAS API, which isn’t connected: <a href=\"/system#truenas\" data-nav>System → TrueNAS</a>.") + "</div>" : "") +
          H("Create them with these settings. They’re checked here before you copy.") +
          shell(made.map(function (/** @type {Row} */ d) { return "sudo zfs create -o recordsize=" + rsOr(d.rs) + " -o compression=zstd " + shq(d.name); }).join("\n")) +
          made.map(function (/** @type {Row} */ d) {
            return '<div class="det"><span class="mono">' + esc(d.name) + "</span>: " + (!d.there ? H("not there yet")
              : d.ok ? H("record size {size}", { size: rsOr(d.now) }) : H("record size {size}: it should be {best} or {alt}", { size: rsOr(d.now), best: rsOr(d.rs), alt: rsOr(d.alt) })) + "</div>";
          }).join("") },
      { title: H("Copy, then switch"), sum: H("{name} is in its place.", { name: rename[1] || "" }),
        body: howtoH("plex.empty_trash") + '<div class="s-mt6">' + H("First the copy, while everything carries on. Run again, it only copies what changed.") + "</div>" +
          shell(rsync("--info=progress2 ", a.src, a.dst)) + '<div class="s-mt6">' + howtoH("truenas.acl_by_hand") + "</div>" +
          '<div class="s-mt6">' + howtoH("syncthing.pause_folder", { name: c.title }) + " " + howtoH("syncthing.ignore_by_hand", { folder: a.src }) + "</div>" +
          cmdBox("/" + (a.dst || "").split("/").pop() + "\n/" + (old[0] || "").split("/").pop()) +
          '<div class="s-mt6">' + H("Then the last pass, the old folder set aside, and the new dataset given its name:") + "</div>" +
          shell(rsync("--delete ", a.src, a.dst) + "\nsudo mv " + shq(a.src) + " " + shq(old[0] || "") + "\nsudo zfs rename " + shq(rename[0] || "") + " " + shq(rename[1] || "")) },
      { title: H("Restart the apps"), sum: H("Dionysus finds the folder on {name}.", { name: a.child }),
        body: howtoH("truenas.restart_media_apps") + '<div class="det">' + H("Done once Dionysus, restarted, finds the folder on {name}.", { name: a.child }) + "</div>" },
      { title: H("Check, then delete the old copy"),
        body: H("Play something from {library} first. This lists what differs between the old copy and the dataset, changing nothing:", { library: c.title }) +
          shell((a.old || []).map(function (/** @type {[string, string]} */ o) { return rsync("-n --delete --itemize-changes ", o[0], o[1]); }).join("\n")) +
          ((a.old || []).length > 1 ? '<div class="det">' + H("The old copy is at one of these two, by which folder was converted: the other line finds nothing.") + "</div>" : "") +
          '<div class="s-mt6">' + H("Then delete the old copy, which frees its space:") + "</div>" +
          shell((a.old || []).map(function (/** @type {[string, string]} */ o) { return "sudo rm -rf " + shq(o[0]); }).join("\n")) }
    ].map(function (s, i) { return Object.assign(s, { state: i < at ? "done" : i === at ? "now" : "later" }); });
    return '<div class="det"><strong>' + esc(c.title) + "</strong>: " + H("an Apple Music library, converted by hand. Only its media folder is mounted here, so Dionysus can’t copy it: it gives the commands, and checks what it can see, about once a minute.") +
      "</div>" + guideSteps(steps);
  }
  function migrationCard() {
    const mg = ST.migration || {}, st = mg.state, checks = mg.checks || [];
    // (one heading, its explanation behind one ⓘ: an ⓘ inside another can't be opened)
    let out = '<section class="card" id="child-dataset">' + heading(icon("dataset") + esc(T("Convert Folder to Child Dataset")),
      H("A record size suits some media better than others, and a dataset has just one. A library folder that needs a different one than the rest of its dataset can become a dataset of its own — a child dataset, at the same path, with the record size that suits it.") +
      "<br><br>" + H("<strong>Ideal already</strong>: its dataset has the record size recommended for it. <strong>Sufficient</strong>: the second best — fine as it is. <strong>Split dataset</strong>: neither; converting the folder lets it read in the size that suits it.") +
      " " + H("<strong>Change record size</strong>: neither, on a dataset of its own already, so there’s nothing to convert. To change it:") + " " + howtoH("truenas.record_size_library") +
      " " + H("Files written before keep their old size until they’re written again: the optimizer does that.") +
      " " + H("<strong>Apple Music library</strong>: the folder is the media folder of an Apple Music or iTunes library, whose dataset also holds Music’s own database, so no change is advised.") +
      "<br><br>" + H("How: a new dataset is made next to the folder, the files are copied into it (which also gives them its record size and compression), and it takes the folder’s place. {server} keeps every file’s metadata. The apps that use the folder are stopped for the switch and started again once the dataset is in place. You’ll need room for a second copy until the old one is deleted; snapshots keep the old copy’s space until they expire."));
    out += migMirror(mg.mirror);
    const cx = mg.cancelled;  // a conversion just cancelled: what that did, and what's left to do (migrating.py cancel)
    if (!st && cx) out += '<div class="note">' + H("Cancelled: converting {folder} to a dataset. The folder is as it was: nothing in it was changed.", { folder: cx.host_folder || cx.folder }) +
      (cx.copy_stopped ? " " + H("The copy was stopped.") : "") +
      (cx.left ? " " + howtoH("truenas.delete_dataset", { name: cx.temp || (cx.temp_folder || "").split("/").pop() }) : "") +
      ' <button class="link" type="button" data-act="mig" data-mig="dismiss">' + H("Close") + "</button></div>";
    if (!st || st.step === "done") {
      return migList();
    }
    const steps = [["create", T("Create the dataset")], ["copy", T("Copy")], ["switch", T("Switch")], ["verify", T("Verify")]];
    const at = steps.map(function (s) { return s[0]; }).indexOf(st.step);
    // what changes: the folder (as TrueNAS sees it) becomes a dataset of its own — nothing moves to another place
    out += '<div class="det"><strong>' + esc(st.title) + "</strong>: " + H("the folder {folder} becomes the dataset {dataset}. Its path stays the same, so {server} and this app see the same files.",
      { folder: st.host_folder || st.folder, dataset: st.child }) + "</div>";
    out += '<div class="det s-m8-0">' + steps.map(function (s, i) {
      return (i < at ? "✓ " : i === at ? "▶ " : "") + (i === at ? "<strong>" + esc(s[1]) + "</strong>" : esc(s[1]));
    }).join(" &nbsp;→&nbsp; ") + "</div>";
    if (st.corrected) out += '<div class="note">' + esc(st.corrected) + "</div>";
    const optBusy = !!((ST.job || {}).running);  // one file job at a time
    const btn = /** @param {string} act @param {string} label @param {boolean} [pri] @param {boolean} [disabled] @param {boolean} [spinning] */ function (act, label, pri, disabled, spinning) {
      const optBlocked = optBusy && ["copy", "catchup", "pass_then_move", "rename_old", "undo_rename", "delete_old", "ask_delete"].indexOf(act) >= 0;
      const busy = MIG_BUSY === act;
      return '<button class="btn' + (pri ? " pri" : "") + (spinning || busy ? " spinning" : "") + '" type="button" data-act="mig" data-mig="' + act + '"' + (disabled || optBlocked || busy ? " disabled" : "") + ">" + label + "</button> ";
    };
    // Check Again: Checking…, its border turning, until the answer is in
    const checkBtn = function () { return MIG_CHECKING ? btn("check", H("Checking…"), false, true, true) : btn("check", H("Check Again")); };
    const temp = st.temp, rs = rsOr(st.rs), owner = st.owner || {};
    const lookedAt = (ST.migration || {}).checked_at;
    // in the box of the step to do now: when it was last looked at (it moves on by itself), Check Again, and the step's own buttons
    const looked = /** @param {string} [more] */ function (more) {
      return '<div class="det muted s-mt6">' + (MIG_CHECKING ? H("Checking again…") : lookedAt ? H("Looked at {when}: not done yet. Dionysus looks again by itself every 30 seconds, and moves on once it’s done.", { when: ago(lookedAt) })
        : H("Dionysus looks by itself every 30 seconds, and moves on once it’s done.")) + "</div>" + '<div class="s-mt10">' + checkBtn() + (more || "") + "</div>";
    };
    if (st.step === "create") {
      migCreate();
    } else if (st.step === "copy" || (st.step === "switch" && st.copying)) {
      // the copy runs as the file job: its progress, Pause and Cancel are in the card above
      if (st.copying && st.queued) out += '<p class="help">' + H("Waiting in the queue: it starts when the file jobs before it are done.") + "</p>" +
        '<div class="s-mt10"><button class="btn" type="button" data-act="queue-remove" data-id="' + esc((queuedFor("copy", { folder: st.folder }) || {}).id || "") + '">' +
        H("Remove from the Queue") + "</button></div>";
      else if (st.copying) out += migProgress();
      else out += '<div class="det">' + ((st.copy || {}).result === "stopped"
          ? H("Copying stopped. What’s copied so far stays in {name}: Carry On Copying picks up from there; Cancel ends the conversion, the folder as it was.", { name: temp })
          : H("Stopped: {why}", { why: (st.copy || {}).reason || (st.copy || {}).result || "" })) + "</div>" +
        '<div class="s-mt10">' + btn("copy", H("Carry On Copying"), true) + btn("cancel", H("Cancel")) + "</div>";
    } else if (st.step === "switch") {
      migSwitch();
    } else if (st.step === "verify") {
      migVerify();
    }
    return out + "</section>";
    function migList() {   // no conversion running: the folders, and what each would become
      if (st && st.step === "done") {
        const mvd = mg.mirror && mg.mirror.watched ? mg.mirror : null, thereD = mvd && st.scope === "both" ? (mvd.folders || {})[st.folder] : null;
        out += '<div class="note">' + H("{folder} is now the dataset {name}.", { folder: st.host_folder || st.folder, name: st.child }) + migTrashDone(st) +
          (mvd && st.scope === "both" ? " " + (thereD && thereD.state === "dataset" ? H("{name} has converted its copy too: both servers are done.", { name: mvd.name })
            : H("Now it’s {name}’s turn: open its Convert Folder to Child Dataset page and start this library there.", { name: mvd.name }) +
              (mvd.url ? ' <a href="' + esc(mvd.url) + '" target="_blank" rel="noopener">' + H("Open {name}", { name: mvd.name }) + "</a>" : "")) : "") +
          ' <button class="link" type="button" data-act="mig" data-mig="cancel">' + H("Close") + "</button></div>";
      }
      const cands = mg.candidates || [], dc = countOf("dataset");
      const toDo = cands.filter(function (/** @type {Row} */ c) { return c.apple && c.apple.step && c.apple.step !== "done"; })[0];
      const openApple = MIG_APPLE == null ? (toDo ? toDo.folder : "") : MIG_APPLE;
      if (dc.s !== "done") return out + countBox(dc) + "</section>";  // (what each folder would become: once the datasets are looked at — or why it doesn't apply)
      if (!cands.length) return out + '<p class="muted">' + (librariesPending() ? H("Reading your libraries from {server}…") : H("No library folders yet.")) + "</p></section>";
      const mv = mg.mirror && mg.mirror.watched ? mg.mirror : null;  // with a mirror watched: each folder as it is there (migrating.py mirror_view)
      out += '<div class="tbl-wrap"><table class="tbl"><thead><tr><th scope="col">' + H("Library folder") + '</th><th scope="col">' + H("Would become") +
        '</th><th scope="col">' + H("Size") + "</th>" + (mv ? '<th scope="col">' + esc(mv.name) + "</th>" : "") + '<th scope="col"><span class="sr-only">' + H("Actions") + '</span></th></tr></thead><tbody>';
      cands.forEach(function (/** @type {Row} */ c) {
        const advice = /** @type {Record<string, string>} */ ({ ideal: badge("pass", T("Ideal already")), sufficient: badge("pass", T("Sufficient")), split: badge("warn", T("Split dataset")), resize: badge("warn", T("Change record size")), apple: badge("info", T("Apple Music library")) })[c.advice];
        out += "<tr><td>" + libIcon(c.library) + esc(c.title) + '<div class="det mono">' + esc(c.folder) + "</div>" +
          (advice ? '<div class="det">' + advice + (c.now_rs ? ' <span class="muted">' + (c.advice === "resize" && c.rs ? H("record size {size} now, {best} recommended", { size: rsOr(c.now_rs), best: rsOr(c.rs) })
            : c.advice === "apple" ? H("record size {size} now: its dataset also holds Music’s own library files, so it’s left as it is", { size: rsOr(c.now_rs) })
            : H("record size {size} now", { size: rsOr(c.now_rs) })) + "</span>" : "") + "</div>" : "") +
          "</td><td>" + (c.child ? '<span class="mono">' + esc(c.child) + '</span><div class="det">' + H("Record size {size}, ZSTD-3", { size: rsOr(c.rs) }) + "</div>" : '<span class="muted">' + esc(c.why || "") + "</span>") +
          (c.apple && c.apple.media ? '<div class="det">' + H("Suggested: record size {media} for the media folder {folder}, {rest} for the rest of the library (Music’s own database).",
            { media: rsOr(c.apple.media_rs), folder: c.apple.media, rest: rsOr(c.apple.rest_rs) }) + "</div>" : "") +
          (c.apple && c.apple.why ? '<div class="det">' + esc(c.apple.why) + "</div>" : "") +
          (sharedOf(c.library).length ? '<div class="det">' + badge("info", T("Shared Folder")) + " " + H("Also {others}: the apps of both servers are stopped for the switch.", { others: sharedWith(c.library) }) + "</div>" : "") +
          (c.partial ? '<div class="det">' + badge("warn", T("Partly converted")) + " " + H("Left at {step}: picked up where it is.", { step: migStep(c.partial.step) }) + "</div>" : "") +
          (c.leftover ? '<div class="det">' + badge("warn", T("Left over")) + " " + H("The new dataset {name} is still there beside it: delete it in TrueNAS.", { name: c.leftover.split("/").pop() }) + "</div>" : "") +
          '</td><td class="nw">' + esc(fmtGB(c.size)) + "</td>" + (mv ? "<td>" + migThere((mv.folders || {})[c.folder]) + "</td>" : "") +
          "<td>" + (c.child ? '<button class="btn" type="button" data-act="mig" data-mig="plan" data-lib="' + esc(c.library) +
          '" data-folder="' + esc(c.folder) + '">' + (c.partial ? H("Pick Up This Conversion") : H("Start")) + "</button>"
            : c.apple && c.apple.step ? '<button class="btn" type="button" data-act="mig-apple" data-folder="' + esc(openApple === c.folder ? "" : c.folder) + '">' +
              (openApple === c.folder ? H("Hide the Steps") : H("Show the Steps")) + "</button>" : "") + "</td></tr>";
      });
      const byHand = cands.filter(function (/** @type {Row} */ c) { return c.apple && c.apple.step && openApple === c.folder; })[0];
      return out + "</tbody></table></div>" + (byHand ? migApple(byHand) : "") + "</section>";
    }
    function migCreate() {   // the dataset made by you, then Start Copying
      // the checks in order (the new dataset made by you, with the commands for it), then Start Copying
      const made = checks.some(function (/** @type {Row} */ c) { return c.id === "dataset" && c.ok; });
      const ready = checks.length && checks.every(migClear);
      const gateM = made ? readinessPanel(String(st.library), 0, "dataset", T("the old folder itself: set aside once the copy is checked, deleted only when you say"), 0) : { html: "", ready: true };
      const create = H("Create it next to the folder, with these settings. It’s checked before anything is copied.") +
        '<div class="fix"><strong>' + H("In the TrueNAS shell") + "</strong>" + cmdBox("sudo zfs create -o recordsize=" + rs + " -o compression=zstd " + shq(temp) + "\n" +
          "sudo chown " + (owner.uid != null ? Number(owner.uid) + ":" + Number(owner.gid) : "568:568") + " " + shq(st.temp_host)) + "</div>" +
        '<div class="fix"><strong>' + H("Or in the TrueNAS web UI") + "</strong><ol class=\"s-m4-0-0-18\">" +
        "<li>" + howtoH("truenas.add_dataset_step", { parent: st.dataset }) + "</li>" +
        "<li>" + howtoH("truenas.add_dataset_settings", { name: temp.split("/").pop(), size: rs }) + "</li>" +
        "<li>" + howtoH("truenas.dataset_permissions", { uid: owner.uid != null ? owner.uid : 568, gid: owner.gid != null ? owner.gid : 568 }) + "</li></ol></div>";
      const plan = migSteps(checks, function (/** @type {Row} */ c) { return c.id === "dataset" && !c.ok ? create : null; }, looked(btn("cancel", H("Cancel"))));
      plan.push(guideLast(plan, H("Start copying"), gateM.html + '<div class="s-mt10">' + btn("copy", H("Start Copying"), true, !ready || !gateM.ready) + btn("cancel", H("Cancel")) + "</div>"));
      out += guideSteps(plan);
    }
    function migSwitch() {   // the last pass, the old folder set aside, the new dataset renamed
      // three steps: the last pass (ran by itself after the copy), the old folder set aside (its own checks with it), the
      // new dataset renamed (by you, in TrueNAS) — the step's other checks in the box of the one to do now
      const cmp = st.compare, lp = st.last_pass || {}, cat = st.compare_at || (st.copy || {}).finished;
      const aside = "." + (st.folder || "").split("/").pop() + ".plexcache-old", set = !!st.old_path, same = !!(cmp && cmp.same);
      /** @param {string} id */
      const byId = function (id) { return checks.filter(function (/** @type {Row} */ c) { return c.id === id; })[0]; };
      const gates = checks.filter(function (/** @type {Row} */ c) { return c.gate === "aside"; });
      const rest = checks.filter(function (/** @type {Row} */ c) { return ["compare", "renamed", "dataset"].indexOf(c.id) < 0 && c.gate !== "aside"; });
      const renamed = set && !!(byId("dataset") || {}).ok;  // (renamed: what's left, the checks after it, as steps of their own)
      const cur = !same ? 0 : !set ? 1 : !renamed ? 2 : 3, gated = gates.some(function (/** @type {Row} */ c) { return !migClear(c); });
      const compared = same ? H("Both copies the same: {files} files, {size}, compared {when}. {copied} copied by the pass (changed since the copy), {removed} removed.",
          { files: fmtNum(cmp.files || 0), size: fmtGB(cmp.bytes || 0), when: ago(cat), copied: fmtNum(lp.copied || 0), removed: fmtNum(lp.removed || 0) })
        : cmp ? badge("warn", T("Different")) + " " + H("Compared {when}: {list}", { when: ago(cat), list: (cmp.missing || []).concat(cmp.different || [], cmp.extra || []).slice(0, 5).join(", ") }) : "";
      const c0 = byId("compare") || {};
      const plan = [
        { title: H("Copy the last changes, then compare"),
          sum: compared + " " + (set ? H("Not run again: the old folder is set aside, so nothing in it changes now.") : H("Step 2’s button runs it again first, so there’s nothing to press here.")),
          chip: migChip(c0),
          body: H("Copies anything that changed in the folder since the copy, then compares both copies, file by file (names, sizes, modification times). It runs by itself when the copy is done.") +
            (compared ? '<div class="det">' + compared + "</div>" : "") + (c0.detail && !same ? '<div class="det">' + links(c0.detail) + "</div>" : "") +
            ((st.copy || {}).result === "stopped" ? '<div class="det">' + H("The last pass was stopped: Copy Changes &amp; Compare runs it again.") + "</div>" : "") +
            migChecks(rest) + looked(btn("catchup", H("Copy Changes &amp; Compare"), true) + btn("cancel", H("Cancel"))) },
        { title: H("Set the old folder aside"),
          sum: H("Now {name}, in the same place. Nothing is deleted until after Verify. Dionysus’s other file jobs wait until the dataset is renamed.", { name: (st.old_path || aside).split("/").pop() }) +
            ((st.trash || {}).was && (st.trash || {}).now === false ? " " + H("Dionysus turned Plex’s Empty trash automatically after every scan off until the end.") : "") +
            ' <button class="link" type="button" data-act="mig" data-mig="undo_rename">' + H("Undo: Put the Old Folder Back") + "</button>",
          body: H("The new dataset needs the folder’s name, so the folder is renamed to {name}, in the same place. Nothing is deleted (that’s at the very end, after Verify), and Put Back undoes it.", { name: aside }) +
            '<div class="det">' + migTrashFirst(st) + "</div>" +
            '<div class="det">' + H("The button runs the last pass again first: anything changed since is copied and both copies are compared, and only if they’re the same is the folder set aside.") + "</div>" +
            migChecks(gates.concat(rest)) + (st.move_error ? '<div class="det bad">' + esc(st.move_error) + "</div>" : "") +
            '<div class="s-mt10">' + btn("pass_then_move", H("Compare, Then Set the Old Folder Aside"), true, gated) + checkBtn() + btn("cancel", H("Cancel")) + "</div>" +
            (gated ? '<div class="det">' + H("The button turns on once everything in this box says Done.") + "</div>" : "") },
        { title: H("Rename the new dataset to the folder’s name"),
          sum: H("The dataset is now {name}.", { name: st.child }),
          chip: migChip(byId("dataset") || {}),
          body: H("In the TrueNAS shell:") + cmdBox("sudo zfs rename " + shq(temp) + " " + shq(st.child)) +
              '<div class="det">' + howtoH("truenas.rename_dataset", { name: temp.split("/").pop() }) + "</div>" +
              migChecks(rest) + looked(),
          why: H("Not yet: after step 2. Dionysus moves on to Verify by itself once it’s done.") }
      ];
      out += guideSteps(/** @type {Row[]} */ (plan.map(function (s, i) { return Object.assign(s, { state: i < cur ? "done" : i === cur ? "now" : "later", chip: i === cur ? s.chip : "" }); }))
        .concat(renamed ? migSteps(rest, null, looked()).map(function (/** @type {Row} */ s) { return s.state === "later" ? Object.assign(s, { why: H("Not yet: after the step before it.") }) : s; }) : []));
    }
    function migVerify() {   // the checks after, then the old copy deleted
      const ok = checks.length && checks.every(migClear);
      const plan = migSteps(checks, null, looked());
      plan.push(guideLast(plan, H("Delete the old copy"), '<div class="s-mt10">' + (MIG_CONFIRM_DELETE ? '<span class="det">' + H("Delete {path} for good?", { path: (st.old_path || "").split("/").pop() }) + "</span> " +
          btn("delete_old", H("Delete"), true) + '<button class="link" type="button" data-act="mig-nodelete">' + H("Cancel") + "</button>"
        : btn("ask_delete", H("Delete the Old Copy"), true, !ok)) + "</div>" +
        '<p class="help">' + migTrashLast(st) + "</p>"));
      out += guideSteps(plan);
    }
  }
  /** @param {number} n */
  function fmtGB(n) { return ((n || 0) / 1e9).toLocaleString(undefined, { maximumFractionDigits: 1 }) + " GB"; }

  // ------------------------------------------------------------ processes
  // Every file job (jobs.py, joblog.py): the one running now, with its controls, and the log — each
  // job with its resume points and pauses, and its files. The log is fetched on its own.
  let PROC = /** @type {Row|null} */ (null), procAt = 0, procOpen = /** @type {string | null} */ (null); const procFiles = /** @type {Row} */ ({}), procOffset = /** @type {Row} */ ({}), procSort = /** @type {Row} */ ({}), procChart = /** @type {Row} */ ({});  // procChart: "job|file" -> its chart shown
  /** @param {boolean} [force] */
  function procFetch(force) {
    if (!force && PROC && Date.now() - procAt < 10000) return;
    procAt = Date.now();
    api("/api/processes").then(function (d) { PROC = d; if ((page === "processes" || TOOL_PAGES[page]) && !editing()) render(); }).catch(function () { procAt = 0; });
    if (procOpen) procFilesFetch(procOpen, procOffset[procOpen] || 0);  // the open list follows too: files done, retries' results
  }
  // A retry starting or ending: the lists again straight away (not on the next round)
  let retrySig = "";
  /** @param {Row} st */
  function retriesChanged(st) {
    const sig = (st.retries || []).map(function (/** @type {Row} */ r) { return r.file + (r.active ? "*" : ""); }).join("|");
    if (sig !== retrySig && page === "processes") procFetch(true);
    retrySig = sig;
  }
  // A run ending: the runs and the open list again straight away, so its card, its counts and its files all say it ended
  // (not the step it was on when last fetched)
  let runningJob = "";
  /** @param {Row} st */
  function jobEnded(st) {
    const j = st.job, now = j && (j.running || j.waiting) ? j.id : "";
    if (runningJob && runningJob !== now) procFetch(true);
    runningJob = now;
  }
  // The item in hand moving on: the open list of its run fetched again at once, so the one just done says so (not
  // Waiting until the next round) and the one now in hand is the one marked
  let inHandSig = "";
  /** @param {Row} st */
  function itemMoved(st) {
    const j = st.job, sig = j && j.running ? j.id + "|" + (j.current_id != null ? j.current_id : j.current_file || "") : "";
    if (inHandSig && sig !== inHandSig && j && procOpen && procOpen === j.id) procFilesFetch(procOpen, procOffset[procOpen] || 0);
    inHandSig = sig;
  }
  /** @param {string} id @param {number} offset */
  function procFilesFetch(id, offset) {
    void api("/api/processes/files?job=" + encodeURIComponent(id) + "&offset=" + (offset || 0) + "&limit=" + perPage() + (procSort[id] ? "&sort=" + encodeURIComponent(procSort[id]) : "")).then(function (d) {
      procFiles[id] = d; procOffset[id] = offset || 0; if ((page === "processes" || TOOL_PAGES[page]) && !editing()) render();
    });
  }
  // The pages of a long list, each a span of what it holds ("A–Be"): the one open is plain text, the others open on a click.
  // At most PAGER_MAX spans around the open one; past them, Beginning and End reach the rest. Every paged list uses this.
  const PAGER_MAX = 12;
  // the libraries aren't read from Plex yet (the first scan, or one running with nothing listed before): a page
  // waits with "Reading…" rather than saying there are none
  function librariesPending() { const l = (ST || {}).library || {}; return !((l.stats || {}).scanned_at) && !l.error; }
  function perPage() { return (S && S.general && S.general.page_size) || 200; }  // (System → Preferences)
  // @testable: plainTitle — a title without the quote, apostrophe or bracket it opens with: how every list sorts and
  // the page spans read (the server's copy: paging.plain)
  /** @param {unknown} label */
  function plainTitle(label) { return String(label == null ? "" : label).replace(/^[^\p{L}\p{N}_]+/u, ""); }
  // @end
  // @testable: pageRanges — the spans of a list the page holds whole: as the server works them out (dionysus/paging.py)
  /** @param {string[]} labels @param {number} per */
  function pageRanges(labels, per) {
    const MAXP = 3;
    /** @type {Array<{offset: number, from: string, to: string}>} */
    const out = [];
    /** @param {string} a @param {string} b */
    const common = function (a, b) { a = a.toLowerCase(); b = b.toLowerCase(); let n = 0; while (n < a.length && n < b.length && a[n] === b[n]) n++; return n; };
    /** @param {string} l @param {number} n */
    const cut = function (l, n) { const o = l.slice(0, Math.max(1, Math.min(n, MAXP))).replace(/\s+$/, ""); return o || l.slice(0, 1) || "…"; };
    /** @type {Array<{offset: number, first: string, last: string}>} */
    const pages = [];
    for (let off = 0; off < labels.length; off += per) pages.push({ offset: off, first: plainTitle(labels[off]), last: plainTitle(labels[Math.min(off + per, labels.length) - 1]) });
    pages.forEach(function (p, i) {
      const before = pages[i - 1], after = pages[i + 1];
      const kf = before ? common(before.last, p.first) + 1 : 1, kt = after ? common(p.last, after.first) + 1 : 1;
      out.push({ offset: p.offset, from: cut(p.first, kf), to: cut(p.last, kt) });
    });
    return out;
  }
  // @end
  /** @param {Row} d @param {number} offset @param {number} size @param {string} act */
  function pager(d, offset, size, act) {
    const pages = d.pages || [], total = d.total || 0;
    if (!pages.length || total <= size) return "";
    let cur = 0;
    pages.forEach(function (/** @type {Row} */ p, /** @type {number} */ i) { if (p.offset <= offset) cur = i; });
    let lo = Math.max(0, cur - Math.floor(PAGER_MAX / 2)); const hi = Math.min(pages.length, lo + PAGER_MAX);
    lo = Math.max(0, hi - PAGER_MAX);
    /** @param {Row} p @param {number} i */
    const chip = function (p, i) {
      const label = p.from === p.to ? p.from : p.from + "–" + p.to;
      return i === cur ? '<span class="pg cur" aria-current="page">' + esc(label) + "</span>"
        : '<button class="link pg" type="button" ' + act + ' data-offset="' + p.offset + '" title="' + esc(T("Items {from}–{to}", { from: fmtNum(p.offset + 1), to: fmtNum(Math.min(p.offset + size, total)) })) + '">' + esc(label) + "</button>";
    };
    return '<div class="pager det"><span class="pgcount">' + H("{from}–{to} of {total}", { from: fmtNum(offset + 1), to: fmtNum(Math.min(offset + size, total)), total: fmtNum(total) }) + "</span>" +
      (lo > 0 ? '<button class="link pg" type="button" ' + act + ' data-offset="0">' + H("Beginning") + "</button><span class=\"pgdots\">…</span>" : "") +
      pages.slice(lo, hi).map(function (/** @type {Row} */ p, /** @type {number} */ k) { return chip(p, lo + k); }).join("") +
      (hi < pages.length ? '<span class="pgdots">…</span><button class="link pg" type="button" ' + act + ' data-offset="' + pages[pages.length - 1].offset + '">' + H("End") + "</button>" : "") + "</div>";
  }
  /** @param {number} t */
  function fmtWhen(t) { return t ? new Date(t * 1000).toLocaleString(LOCALE, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "—"; }
  /** @param {number | null} n */
  function fmtBytesShort(n) {
    if (n == null) return "—";
    if (n < 1000) return T("{n} B", { n: fmtNum(n) });
    return n >= 1e9 ? dec(n / 1e9, 2) + " GB" : n >= 1e6 ? dec(n / 1e6, 1) + " MB" : fmtNum(Math.round(n / 1e3)) + " KB";
  }
  /** @param {number | null} t */
  function fmtSecs(t) {
    if (t == null) return "—";
    if (t < 60) return T("{n} s", { n: Math.round(t) });
    if (t < 3600) return T("{m} min {s} s", { m: Math.floor(t / 60), s: Math.round(t % 60) });
    return T("{h} h {m} min", { h: Math.floor(t / 3600), m: Math.round((t % 3600) / 60) });
  }
  /** @param {Row} ev */
  function procEvent(ev) {
    const at = fmtWhen(ev.at), where = ev.total ? T("{done} of {total}", { done: fmtNum(ev.done || 0), total: fmtNum(ev.total) }) : "";
    let name = /** @type {Row} */ ({ started: T("Started"), resumed: T("Resumed after a restart, at {where}", { where: where || "0" }), paused: T("Paused: {why}", { why: ev.why || "" }),
      unpaused: T("Carried on"), finished: T("Finished"), cancelled: T("Cancelled"),
      backup: ev.backup && ev.backup.kind === "snapshot" ? T("Snapshot taken first: {names} (kept until {until})", { names: (ev.backup.names || []).join(", "), until: fmtWhen(ev.backup.until) })
        : ev.backup && ev.backup.kind === "copies" ? T("The copies the tool keeps are the backup (kept until {until})", { until: fmtWhen(ev.backup.until) })
        : ev.backup && ev.backup.kind === "records" ? T("Plex records backed up first: {n} (kept until {until})", { n: fmtNum((ev.backup.plex || {}).records || 0), until: fmtWhen(ev.backup.until) }) : T("No backup taken, as chosen in Preferences"),
      backup_failed: T("Stopped before anything changed: the backup couldn’t be made — {why}", { why: msg(ev.why || "") }),
      reverted: T("Reverted: {ok} put back, {failed} not", { ok: (ev.counts || {}).reverted || 0, failed: (ev.counts || {}).failed || 0 }),
      rolled_back: T("Rolled back: the whole dataset as it was at the snapshot"),
      revert_failed: T("Revert failed: nothing put back ({failed} not) — the files say why", { failed: (ev.counts || {}).failed || 0 }) })[ev.event] || ev.event;
    if (ev.event === "backup" && ev.backup && ev.backup.plex && ev.backup.kind !== "records") {  // (a file tool whose rows change Plex's records too)
      name += " · " + T("Plex records backed up first: {n} (kept until {until})", { n: fmtNum(ev.backup.plex.records || 0), until: fmtWhen(ev.backup.until) });
    }
    return "<li>" + esc(at) + " — " + esc(name) + "</li>";
  }
  function pageProcesses() {
    procFetch();
    let out = top(T("Processes"), H("File jobs — optimizing, syncing cover art, converting a folder to a child dataset — one at a time: the one running now, the ones queued after it, and what each did, file by file."), "");
    out += '<div class="stack">';
    const cur = jobCard();
    out += cur || '<section class="card">' + heading(esc(T("Running Now")), "") + '<p class="muted">' + H("No file job is running. Start one on <a href=\"/optimizer\" data-nav>the Optimizer page</a>.") + "</p></section>";
    out += queueCard();
    out += '<section class="card">' + heading(esc(T("History")), H("Kept for good. Open a job to see its files."));
    if (!PROC) return out + '<p class="muted">' + H("Loading…") + "</p></section></div>";
    const jobs = /** @type {Row[]} */ (PROC.jobs || []);
    if (!jobs.length) return out + '<p class="muted">' + H("Nothing yet.") + "</p></section></div>";
    jobs.forEach(function (j) { out += runCard(j); });
    // one export, under the history it's of: every job and file, for a spreadsheet
    return out + '</section><div><a class="btn" href="/api/processes/export?format=csv" download>' + H("Export CSV") + "</a></div>" + plexBackupsCard() + "</div>";
  }
  // The backups of Plex's records (plexbackup.py), newest first: what each was for, its records, how long it's kept — and
  // Revert while it lasts: merges split apart, each record given its own metadata back
  function plexBackupsCard() {
    const bs = (PROC || {}).plex_backups || [];
    if (!bs.length) return "";
    return '<section class="card">' + heading(esc(T("Plex Metadata Backups")), H("Made before any change to Plex’s records — a merge, an edit, a match, a poster — per the Backup preference in <a href=\"/system#prefs\" data-nav>System → Preferences</a>, and kept as long as every backup. Revert puts the records back: merges split apart, each record with its own metadata again.")) +
      bs.map(function (/** @type {Row} */ b) {
        const status = b.reverted ? badge("info", T("Reverted")) : b.revertable ? badge("pass", T("Backup")) : badge("warn", T("Expired"));
        return '<div class="row runcard">' + status + '<div class="grow"><div class="what">' + esc(msg(b.what)) + "</div>" +
          '<div class="det">' + esc(P(b.records, "{n} record on {server}", "{n} records on {server}", { n: fmtNum(b.records), server: b.server_name || "" })) + (b.merges ? " · " + esc(P(b.merges, "{n} merge", "{n} merges", { n: fmtNum(b.merges) })) : "") +
          " · " + esc(fmtWhen(b.at)) + " · " + esc(T("Kept until {until}", { until: fmtWhen(b.until) })) + "</div>" +
          ((b.titles || []).length ? '<div class="det muted">' + esc(b.titles.join(", ")) + (b.records > b.titles.length ? "…" : "") + "</div>" : "") +
          (b.reverted ? '<div class="det">' + esc(T("Put back {when}: {ok} records, {failed} not", { when: fmtWhen(b.reverted_at), ok: (b.result || {}).restored || 0, failed: (b.result || {}).failed || 0 })) + "</div>" +
            (b.left || []).map(function (/** @type {Row} */ l) { return '<div class="det bad">' + esc(msg(l)) + "</div>"; }).join("") : "") +
          (b.revertable ? '<div class="det undo"><button class="btn sm" type="button" data-act="plex-revert" data-id="' + esc(b.id) + '">' + H("Revert Plex Changes") + "</button></div>" : "") +
          "</div></div>";
      }).join("") + "</section>";
  }
  // One run of the history (jobs.py / joblog.py), as a card: its status, when, what it did, its backup and the ways back
  // (undoButtons), its events, and its files on request. The Processes page lists every run so; a tool's page lists its own
  // (toolHistory), the one running first with its progress — the one card everywhere, so the ways back travel with it.
  /** @param {Row} j */
  function runCard(j) {
    const titleJob = { kind: j.kind, mode: j.mode, library: j.library, title: j.title, tool: j.tool, resumes: j.events.filter(function (/** @type {Row} */ e) { return e.event === "resumed"; }).length };
    const live = ST.job && ST.job.id === j.job ? ST.job : null, now = live && (live.running || live.waiting) && j.status === "running";
    const status = runStatus();
    const c = j.counts || {}, bk = j.backup || (live && live.backup) || null;
    const progress = runProgress();
    const backupLine = runBackup();
    const failedWhy = j.status === "failed" ? '<div class="det bad">' + esc(msg((j.events.filter(function (/** @type {Row} */ e) { return e.event === "backup_failed"; })[0] || {}).why || "")) + "</div>" : "";
    return '<div class="row runcard" id="proc-' + esc(j.job) + '">' + status + '<div class="grow"><div class="what">' + jobIcon(titleJob) + esc(jobTitle(titleJob)) + "</div>" +
      '<div class="det">' + (j.planned > j.files ? H("{start} → {end} · {files} of {planned} files tried", { start: fmtWhen(j.started), end: j.ended ? fmtWhen(j.ended) : T("now"), files: fmtNum(j.files), planned: fmtNum(j.planned) })
        : H("{start} → {end} · {files} files logged", { start: fmtWhen(j.started), end: j.ended ? fmtWhen(j.ended) : T("now"), files: fmtNum(j.files) })) +
      (j.status === "running" && !now ? " · " + H("Stopped without finishing (the app was stopped or restarted)") : "") +
      (j.kind === "discovered" ? " · " + H("Brought here optimized differently (by Syncthing from another NAS, say): their history carries on") : "") +
      (j.status !== "running" && changesRun(j) ? " · " + H("{done} done, {failed} failed", { done: fmtNum(Math.max(0, (j.files || 0) - (j.failed || 0))), failed: fmtNum(j.failed || 0) }) : "") +
      (j.status !== "running" && j.kind !== "copy" && j.kind !== "discovered" && !changesRun(j) ? " · " + H("{optimized} optimized, {rewritten} written again, {skipped} skipped, {failed} failed",
        { optimized: c.optimized || 0, rewritten: c.rewritten || 0, skipped: c.skipped || 0, failed: c.failed || 0 }) : "") + "</div>" +
      progress + (changesRun(j) ? backupLine : "") + failedWhy +
      (j.revertable ? undoButtons(j.job, j.backup) : "") +
      procTally(j.tally) +
      (j.events.length > 2 ? '<ul class="help">' + j.events.map(procEvent).join("") + "</ul>" :
        '<ul class="help">' + j.events.filter(function (/** @type {Row} */ e) { return e.event !== "started"; }).map(procEvent).join("") + "</ul>") +
      '<div class="det"><button class="link" type="button" data-act="proc-open" data-job="' + esc(j.job) + '">' + (procOpen === j.job ? H("Hide files") : H("Show files")) + "</button></div>" +
      "</div></div>" + (procOpen === j.job ? '<div class="procfiles">' + procFilesTable(j.job) + "</div>" : "");
    function runProgress() {   // the run under way: its step and progress, on the card
      let prog = "";
      if (now && live.running) {  // the run under way: its step and progress, on the card
        prog = '<div class="migprog"><div class="what">' + (live.stopping ? H("Cancelling… (after the file in hand)") : live.phase === "backup" ? H("Backing up…") : H("Applying…")) + "</div>" +
          (live.step ? '<div class="det">' + esc(live.step) + "</div>" : "") + (live.phase !== "backup" ? '<div class="det">' + H("{done} of {total}", { done: fmtNum(live.done || 0), total: fmtNum(live.total || 0) }) + (live.current ? " · " + esc(live.current) : "") + "</div>" : "") +
          '<div class="meter thin' + (live.phase === "backup" ? " busy" : "") + '" role="progressbar" aria-label="' + esc(T("Progress")) + '"><div' + (live.phase === "backup" ? "" : ' data-css="width:' + (live.total ? Math.round(100 * (live.done || 0) / live.total) : 0) + '%"') + "></div></div></div>";
      }
      return prog;
    }
    function runBackup() {   // its backup: what was kept, and until when
      let bline = !bk ? "" : bk.kind === "snapshot" ? '<div class="det">' + badge("pass", T("Backup created")) + " " + esc(T("Snapshot {names}, kept until {until}.", { names: (bk.names || []).join(", "), until: fmtWhen(bk.until) })) + "</div>"
        : bk.kind === "copies" ? '<div class="det">' + badge("pass", T("Backup")) + " " + esc(T("The copies this tool keeps, until {until}.", { until: fmtWhen(bk.until) })) + "</div>"
        : bk.kind === "records" ? ""
        : '<div class="det">' + badge("info", T("No backup")) + " " + esc(T("As chosen in Preferences: you back up yourself.")) + "</div>";
      if (bk && bk.plex) {  // the Plex records the run changes, backed up before the first row (plexbackup.py)
        bline += '<div class="det">' + badge("pass", T("Backup created")) + " " + esc(P(bk.plex.records || 0, "{n} Plex record as it was before, kept until {until}.", "{n} Plex records as they were before, kept until {until}.",
          { n: fmtNum(bk.plex.records || 0), until: fmtWhen(bk.until) })) + "</div>";
      }
      return bline;
    }
    function runStatus() {   // its badge: running, stopped, finished, reverted…
      const badged = j.status === "running" ? (now ? badge("info", live.waiting ? T("Waiting") : T("Running")) : badge("warn", T("Stopped")))
        : j.reverted ? badge("info", j.undone_how === "rolled_back" ? T("Rolled back") : T("Reverted")) : /** @type {Record<string, string>} */ ({ finished: badge("pass", T("Finished")), cancelled: badge("warn", T("Cancelled")), failed: badge("warn", T("Not run")) })[j.status] || "";
      return badged;
    }
  }
  // The item a run has in hand, said one way everywhere it shows — its run's list (toolFilesTable, the optimizer's),
  // every tool's card (toolCards) and every check page's item: Processing (the optimizer's word: Optimizing), or Paused
  // while the run is, whatever the log or the last scan has for it yet. ``job``: the run (ST.job), running. At work it's
  // yellow (the theme's warn look) so it stands out from the grey of the list around it; Paused stays grey.
  /** @param {Row} job @param {string} [word] */
  function inHandBadge(job, word) { return job.paused || job.paused_by ? badge("info", T("Paused")) : badge("warn", word || T("Processing")); }
  // The run that has row or item ``id`` in hand (the job's current_id: Tool.run_rows', a check's Fix's), when ``mine(job)``
  // says the run is this page's (its tool, its library) — else null
  /** @param {(j: Row) => boolean} mine @param {string} id */
  function runInHand(mine, id) {
    const j = ST.job;
    return j && j.running && j.current_id != null && String(j.current_id) === String(id) && mine(j) ? j : null;
  }
  // A tool's run, file by file: the common columns — poster, the item as Plex names it, when, the result as a badge — then the
  // tool's own (its `history`, sent as the columns), each value as logged (a number, a size, a text)
  /** @param {string} id @param {Row} d */
  function toolFilesTable(id, d) {
    const cols = d.columns || [];
    const res = { done: badge("pass", T("Done")), failed: badge("fail", T("Failed")), reverted: badge("info", T("Reverted")), revert_failed: badge("warn", T("Not reverted")),
      waiting: badge("info", T("Waiting")), "not done": badge("info", T("Not done")), cancelled: badge("warn", T("Cancelled")), pending: badge("info", T("Waiting")) };
    // the general rule for every run: the item in hand says Processing — or Paused while the run is — whatever the log has for it yet
    const live = ST.job && ST.job.id === id && ST.job.running ? ST.job : null;
    const run = ((PROC || {}).jobs || []).filter(function (/** @type {Row} */ j) { return j.job === id; })[0];
    if (!live || (run && run.status !== "running")) res.pending = res.waiting = badge("info", T("Not done"));
    /** @param {Row} f */
    const inHand = function (f) { return live && live.current && (live.current === f.label || live.current === f.title || live.current_file === f.file); };
    /** @param {string} cid @param {string | null} v */
    const cell = function (cid, v) {
      if (v == null || v === "") return "—";
      if (typeof v === "number") return /written|frees|freed|bytes|size/.test(cid) ? fmtBytesShort(v) : fmtNum(v);
      return esc(msg(v));
    };
    let out = '<div class="tbl-wrap"><table class="tbl"><thead><tr><th scope="col"><button class="link hidelist" type="button" data-act="proc-open" data-job="' + esc(id) +
      '" title="' + esc(T("Hide files")) + '">▲ ' + H("Hide") + "</button></th><th scope=\"col\">" + H("Item") + '</th><th scope="col">' + H("Result") + "</th>" +
      cols.map(function (/** @type {Row} */ c) { return '<th scope="col">' + esc(msg(c.name)) + "</th>"; }).join("") + "</tr></thead><tbody>";
    d.files.forEach(function (/** @type {Row} */ f) {
      const h = f.history || {};
      out += "<tr><td>" + posterImg(f.poster) + '</td><td class="s-minw240">' + fileTitle(f.label || f.title, f.file) +
        (f.reason && (f.result === "failed" || f.result === "revert_failed") ? '<div class="det bad">' + esc(sentence(f.reason)) + "</div>" : "") +
        (f.at ? '<div class="det muted">' + esc(fmtWhen(f.reverted_at || f.at)) + "</div>" : "") + "</td><td>" + (inHand(f) ? inHandBadge(live) : /** @type {Record<string, string>} */ (res)[f.result] || esc(f.result || "")) + "</td>" +
        cols.map(function (/** @type {Row} */ c) { return "<td>" + cell(c.id, h[c.id]) + "</td>"; }).join("") + "</tr>";
    });
    return out + "</tbody></table></div>";
  }
  // The process under way, as the Processes page shows it (its progress, Pause and Cancel), on a tool's page while it's this
  // tool's: above its history, so the page reads checks, Apply, process, history
  /** @param {string} name */
  function toolProcess(name) {
    const j = ST.job;
    return j && j.kind === "tool" && j.tool === name && (j.running || j.waiting) ? jobCard() : "";
  }
  // A tool's own runs, at the bottom of its page: the history's cards for this tool, the one under way first. Every tool page
  // has it (toolPage), so the ways back travel with the card.
  /** @param {string} [name] */
  function toolHistory(name) {
    procFetch();
    const u = toolPicks(name);
    const mine = ((PROC || {}).jobs || []).filter(function (/** @type {Row} */ j) { return j.kind === "tool" && j.tool === name; });
    const live = ST.job && ST.job.kind === "tool" && ST.job.tool === name && (ST.job.running || ST.job.waiting) ? ST.job : null;
    const queued = (ST.queue || []).some(function (/** @type {Row} */ q) { return q.kind === "tool" && (q.args || {}).tool === name; });
    if (live && !mine.some(function (/** @type {Row} */ j) { return j.job === live.id; })) {  // (just started: not in the log's listing yet)
      mine.unshift({ job: live.id, kind: "tool", tool: name, library: live.library, title: live.title, started: live.started, ended: null, status: "running", events: [], counts: {}, files: 0, failed: 0, planned: live.total || 0, backup: live.backup || null });
    }
    if (live && u.openLatest) { procOpen = live.id; u.openLatest = false; procFilesFetch(live.id, 0); }  // (a run just started: its files open, every other run's hidden)
    if (!mine.length) return "";
    const open = u.history !== undefined ? u.history : !!(live || queued);  // (shown by itself while a run goes, or is about to; else on request)
    const toggleBtn = '<button class="link" type="button" data-act="tool-history" data-tool="' + name + '">' + (open ? H("Hide history") : esc(P(mine.length, "Show history ({n} run)", "Show history ({n} runs)", { n: fmtNum(mine.length) }))) + "</button>";
    if (!open) return '<section class="card toolhistory"><div class="det">' + toggleBtn + "</div></section>";
    return '<section class="card toolhistory">' + heading(esc(T("History")), H("This tool’s runs: each with its backup and the ways back while it lasts. Every run is on the <a href=\"/processes\" data-nav>Processes page</a> too."), '<div class="det">' + toggleBtn + "</div>") +
      mine.slice(0, 20).map(runCard).join("") + "</section>";
  }
  // A job's running tally, as its files are done: what was put right, the space saved, the posters
  /** @param {Row} t */
  function procTally(t) {
    t = t || {};
    if (!t.written) return "";
    /** @param {number} n */
    const mb = function (n) { return (n < 0 ? "+" : "") + fmtBytesShort(Math.abs(n)); };
    const bits = [P(t.written, "{n} file written", "{n} files written", { n: fmtNum(t.written) })];
    if (t.rs_fixed) bits.push(P(t.rs_fixed, "{n} now at the dataset’s record size", "{n} now at the dataset’s record size", { n: fmtNum(t.rs_fixed) }));
    if (t.compression_set) bits.push(P(t.compression_set, "{n} now with the dataset’s compression", "{n} now with the dataset’s compression", { n: fmtNum(t.compression_set) }));
    if (t.disk_saved) bits.push(T("{size} saved on disk", { size: mb(t.disk_saved) }));
    if (t.size_saved) bits.push(T("files {size} smaller", { size: mb(t.size_saved) }));
    if (t.posters_removed) bits.push(P(t.posters_removed, "{n} poster removed", "{n} posters removed", { n: fmtNum(t.posters_removed) }));
    if (t.posters_added) bits.push(P(t.posters_added, "{n} {server} poster added", "{n} {server} posters added", { n: fmtNum(t.posters_added) }));
    if (t.posters_saved) bits.push(T("posters compressed: {size} saved", { size: fmtBytesShort(t.posters_saved) }));
    return '<div class="det tally">' + esc(bits.join(" · ")) + "</div>";
  }
  // An item's picture (a poster, a match's image), drawn one way everywhere: with no source, or one that couldn't be
  // fetched (Plex unreachable, no such poster: BROKEN_IMG, noted by the listener below), its place is the empty box
  // (noImage) — never a broken image. ``cls``: its class ("poster", "ssposter …"); ``tip``: its title; ``none``: what the
  // empty box says, where the usual words would mislead (a preview of a poster that isn’t there yet: "No preview")
  const BROKEN_IMG = /** @type {Row} */ ({}), BROKEN_FOR = 60000;
  /** @param {string} src @param {string} cls @param {string} [tip] @param {string} [none] */
  function imgOrNone(src, cls, tip, none) {
    if (!src || Date.now() - (BROKEN_IMG[src] || 0) < BROKEN_FOR) return noImage(cls, tip, none);  // (a failure tried again a minute later: a hiccup doesn't stick)
    const img = '<img class="' + cls + '"' + (tip ? ' title="' + esc(tip) + '"' : "") + ' src="' + esc(src) + '" alt="" loading="lazy" data-img' + (none ? ' data-none="' + esc(none) + '"' : "") + ">";
    if (!/^ssposter\b/.test(cls)) return img;
    // a record card's poster (ssposter: the comparison cards, Library Health's items) is a button that shows it large
    // (actPosterZoom): the larger copy the server makes of a Plex poster (size=large), else the same picture
    const big = src.indexOf("/api/poster?") === 0 ? src + "&size=large" : src;
    return '<button type="button" class="sszoom" data-act="poster-zoom" data-src="' + esc(big) + '" aria-label="' + esc(T("Enlarge the poster")) + '">' + img + "</button>";
  }
  /** @param {string} cls @param {string} [tip] @param {string} [none] */
  function noImage(cls, tip, none) {
    const t = tip ? ' title="' + esc(tip) + '"' : "", say = none ? esc(none) : H("No image");
    return cls === "poster" ? '<span class="poster noimg"' + t + ">" + say + "</span>" : '<div class="' + esc(cls.replace(/^ssposter\b/, "ssposter none")) + ' noimg"' + t + ">" + say + "</div>";
  }
  // One listener for the page (its security policy forbids inline handlers, onerror="…"): a picture that fails becomes
  // its empty box at once, and stays so on every redraw; one marked data-hide-broken (the run's big poster) is hidden
  document.addEventListener("error", /** @param {On<Event>} e */ function (e) {
    const t = e.target;
    if (!(t instanceof HTMLImageElement)) return;
    if (t.hasAttribute("data-img")) {
      BROKEN_IMG[t.getAttribute("src") || ""] = Date.now();
      const box = document.createElement(t.classList.contains("poster") ? "span" : "div");
      box.className = (t.classList.contains("poster") ? "poster" : String(t.className).replace(/^ssposter\b/, "ssposter none")) + " noimg";
      if (t.title) box.title = t.title;
      box.textContent = t.getAttribute("data-none") || T("No image");
      const zoom = t.parentElement && t.parentElement.classList.contains("sszoom") ? t.parentElement : null;  // (nothing to enlarge: the box alone)
      (zoom || t).replaceWith(box);
    } else if (t.hasAttribute("data-hide-broken")) t.style.visibility = "hidden";
  }, true);
  // A record card's poster, clicked (its button, imgOrNone): shown large over the page until a click anywhere, Esc, Enter
  // or Space; the focus held on it meanwhile, and back on the poster after. Where the large copy can't be fetched, the
  // card's own picture is shown large instead.
  /** @param {Row} el */
  function actPosterZoom(el) {
    const small = el.querySelector("img");
    if (!small) return;
    const box = document.createElement("button"), img = document.createElement("img");
    box.type = "button"; box.className = "posterzoom"; box.setAttribute("aria-label", T("Close"));
    img.alt = ""; img.addEventListener("error", function () { if (img.src !== small.src) img.src = small.src; });
    img.src = el.dataset.src || small.src;
    box.appendChild(img);
    document.body.appendChild(box);
    box.focus();
    const key = /** @param {KeyboardEvent} e */ function (e) {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); } else if (e.key === "Tab") e.preventDefault();
    };
    function close() {
      document.removeEventListener("keydown", key, true);
      box.remove();
      if (el.isConnected) el.focus();
    }
    box.addEventListener("click", close);
    document.addEventListener("keydown", key, true);
  }
  // A library's icon, like Plex's own (film, TV, music, photos), by its key or its name; nothing if it's not a library
  /** @type {Record<string, string>} */
  const LIB_ICONS = {
    movie: '<path d="M3 2h10v12H3z"/><path d="M5 2v12M11 2v12M3 5h2M3 8h2M3 11h2M11 5h2M11 8h2M11 11h2"/>',
    show: '<path d="M2 3h12v8H2z"/><path d="M5 14h6M8 11v3"/>',
    artist: '<path d="M6 12V3l7-1.5v9"/><circle cx="4.5" cy="12" r="1.8"/><circle cx="11.5" cy="10.5" r="1.8"/><path d="M6 5.5l7-1.5"/>',
    photo: '<path d="M2 4.5h3l1-1.5h4l1 1.5h3v8.5H2z"/><circle cx="8" cy="8.5" r="2.3"/>'
  };
  /** @param {string} k */
  function libIcon(k) {
    const l = ((ST.library || {}).libraries || []).filter(function (/** @type {Row} */ x) { return String(x.key) === String(k) || x.title === k; })[0];
    const svg = l && LIB_ICONS[l.type];
    return svg ? '<svg class="libicon" viewBox="0 0 16 16" aria-hidden="true">' + svg + "</svg>" : "";
  }
  // A message as a sentence: a capital to start, a full stop to end
  /** @param {string} x */
  function sentence(x) {
    x = String(x || "").trim();
    if (!x) return x;
    x = x.charAt(0).toUpperCase() + x.slice(1);
    return /[.!?…)]$/.test(x) ? x : x + ".";
  }
  /** @param {string} id */
  function procFilesTable(id) {
    const d = procFiles[id];
    if (!d) return '<p class="muted">' + H("Loading…") + "</p>";
    if (!d.files.length) return '<p class="muted">' + H("No files logged.") + "</p>";
    if (changesRun(d)) return toolFilesTable(id, d);
    // a header sorts by its column (Result: failed at the top; Size: most smaller first, then the biggest); again, back to the order done
    /** @param {string} key @param {string} label */
    const th = function (key, label) {
      const on = procSort[id] === key || (!procSort[id] && key === "file");
      return '<th scope="col"' + (on ? ' aria-sort="ascending"' : "") + '><button class="link sorter" type="button" data-act="proc-sort" data-job="' + esc(id) + '" data-key="' + key + '">' +
        label + (on ? " ▾" : "") + "</button></th>";
    };
    /** @param {number} n */
    const rs = function (n) { return n ? fmtRs(n) : "—"; };
    /** @param {string} c */
    const comp = function (c) { return !c || c === "unknown" ? "?" : String(c).toUpperCase(); };  // "?" until the optimizer wrote it
    // the header stays at the top while the list scrolls by, with a button to hide the list
    let out = '<div class="tbl-wrap"><table class="tbl"><thead><tr><th scope="col"><button class="link hidelist" type="button" data-act="proc-open" data-job="' + esc(id) +
      '" title="' + esc(T("Hide files")) + '">▲ ' + H("Hide") + "</button></th>" + th("file", H("File")) + th("result", H("Result")) + th("time", H("Time")) +
      th("size", H("Size")) + th("verified", H("Verified")) + th("rs", H("Record size")) + th("compression", H("ZFS compression")) + th("optimized", H("Optimized")) +
      th("cover", H("Cover art")) + "</tr></thead><tbody>";
    // a failed file can be tried again, after the file in hand: waiting for that, or being tried now
    const queuedFiles = /** @type {Row} */ ({}), nowFiles = /** @type {Row} */ ({});
    (ST.retries || []).forEach(function (/** @type {Row} */ r) { (r.active ? nowFiles : queuedFiles)[r.file] = true; });
    // by title (the default): each title's (each edition's) files grouped under one poster and title
    const byTitle = !procSort[id] || procSort[id] === "file", key = function (/** @type {Row} */ x) { return x.label || x.file; };
    const job = ST.job && ST.job.running ? ST.job : null;
    d.files.forEach(function (/** @type {Row} */ f, /** @type {number} */ i) {
      const first = !byTitle || i === 0 || key(d.files[i - 1]) !== key(f);
      let span = 1;
      if (byTitle && first) while (i + span < d.files.length && key(d.files[i + span]) === key(f)) span++;
      let rows = span;  // the poster's cell spans the title's files, and the charts shown under them
      if (first) for (let c = i; c < i + span; c++) if (d.files[c].views && procChart[id + "|" + d.files[c].file]) rows++;
      // the file being optimized now: Optimizing, and how far through it is
      const now = job && job.current_file === f.file;
      let retry = retryButton();
      let res = resultBadge();
      let tried = f.result !== "waiting" && f.result !== "not done" && f.result !== "cancelled";  // not tried yet: just the first line (the file as it is)
      if (now) {
        res = inHandBadge(job, T("Optimizing"));
        tried = false;
        if (job.file_pct != null) retry = '<div class="meter thin" role="progressbar" aria-label="' + esc(T("Progress")) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' +
          Math.round(job.file_pct) + '" aria-label="' + esc(T("This file")) + '"><div data-css="width:' + Math.min(100, job.file_pct) + '%"></div></div>';
      }
      // each column: the file as it was on the first line, as written on the second (and a third: what changed)
      const wrote = !now && wroteIt();
      const ln = /** @param {string | null} x @param {string} [cls] */ function (x, cls) { return '<div class="ln' + (cls ? " " + cls : "") + '">' + (x == null || x === "" ? "&nbsp;" : x) + "</div>"; };
      /** @param {number} b @param {number | null} a */
      const pct = function (b, a) {  // how much smaller (−) or larger (+), to 3 decimals; nothing when that rounds to 0
        if (a == null || !b) return null;
        const v = Math.round((a - b) / b * 100000) / 1000;
        return v ? '<span class="' + (v < 0 ? "good" : "muted") + '">' + esc((v < 0 ? "−" : "+") + dec(Math.abs(v), 3) + "%") + "</span>" : null;
      };
      const thumb = posterImg(f.poster);
      const size = sizeCell();
      const zc = compressionCell();
      const opt = versionCell();
      const cover = coverCell();
      const name = nameCell();
      const more = byTitle && i + 1 < d.files.length && key(d.files[i + 1]) === key(f);  // the title's next file follows
      const chart = f.views && procChart[id + "|" + f.file];
      out += '<tr' + (more || chart ? ' class="ingrp"' : "") + ">" + (first ? "<td" + (rows > 1 ? ' rowspan="' + rows + '"' : "") + ">" + thumb + "</td>" : "") +
        '<td class="s-minw240">' + name + (f.reason && !now && f.result !== "cancelled" ? '<div class="det bad">' + esc(sentence(f.reason)) + "</div>" : "") +
        (f.at ? '<div class="det muted">' + esc(fmtWhen(f.at)) + "</div>" : "") +
        (f.views ? '<div class="det"><button class="link" type="button" data-act="proc-chart" data-key="' + esc(id + "|" + f.file) + '" aria-expanded="' + !!procChart[id + "|" + f.file] + '">' +
          (procChart[id + "|" + f.file] ? H("Hide before and after") : H("Before and after")) + "</button></div>" : "") + "</td><td>" + ln(res) + (retry ? '<div class="ln">' + retry + "</div>" : "") +
        '</td><td class="nw">' + (tried ? ln("") + ln(esc(fmtSecs(f.seconds))) : "") +
        '</td><td class="nw">' + size +
        "</td><td>" + (!tried ? "" : ln("") + ln(esc(/** @type {Row} */ ({ passed: T("Passed"), failed: T("Failed"), skipped: T("Not checked"), "not needed": T("Not needed") })[f.verified] || "—"))) +
        '</td><td class="nw">' + ln(esc(rs(f.rs_before))) + (wrote && f.rs_after ? ln(esc(rs(f.rs_after))) : "") +
        '</td><td class="nw">' + zc + '</td><td class="nw">' + opt + '</td><td class="nw">' + cover + "</td></tr>";
      // what caching keeps of the file just before and just after this (hidden until asked for)
      if (chart) out += '<tr class="procchart' + (more ? " ingrp" : "") + '"><td colspan="9"><div class="lmixsum">' +
        mixChart([[T("Before"), f.views.before], [T("After"), f.views.after]]) + "</div></td></tr>";
      function coverCell() {   // cover art: the images it had, then what happened to them
        const cov1 = f.images_before == null ? "" : f.images_before ? esc(P(f.images_before, "{n} image", "{n} images", { n: f.images_before })) : esc(T("None"));
        const cov2 = f.images_before == null ? (f.cover ? esc(f.cover) : null)
          : f.poster_added ? esc(T("{server} poster added"))
          : (f.images_after || 0) < f.images_before ? esc(f.images_after ? T("{n} removed", { n: f.images_before - f.images_after }) : T("Removed"))
          : f.images_saved ? '<span class="good">' + esc(T("Compressed, −{size}", { size: fmtBytesShort(f.images_saved) })) + "</span>"
          : f.cover ? esc(f.cover) : null;
        const cells = ln(cov1) + (cov2 ? ln(cov2) : "");
        return cells;
      }
      function compressionCell() {   // ZFS compression, before and as written, and what it did on disk
        let zcol = ln(esc(comp(f.compression_before))) + (wrote && f.compression_after ? ln(esc(comp(f.compression_after))) : "");
        const onDisk = wrote && f.disk_before != null && f.disk_after != null && f.disk_after !== f.disk_before ? f.disk_after - f.disk_before : null;
        if (onDisk != null) zcol += ln('<span class="' + (onDisk < 0 ? "good" : "muted") + '">' + esc(T("{size} on disk", { size: (onDisk < 0 ? "−" : "+") + fmtBytesShort(Math.abs(onDisk)) })) + "</span>");
        return zcol;
      }
      function sizeCell() {   // its size, before and as written, and how much it changed
        const sz = ln(esc(fmtBytesShort(f.size_before))) + (wrote ? ln(esc(fmtBytesShort(f.size_after))) + (pct(f.size_before, f.size_after) ? ln(pct(f.size_before, f.size_after)) : "") : "");
        return sz;
      }
      function retryButton() {   // a failed file: Retry, or Retrying while it waits or runs
        const btn = f.result !== "failed" || f.kind !== "optimize" ? "" : (nowFiles[f.file] || queuedFiles[f.file] ? '<button class="btn sm" type="button" disabled>' + H("Retrying") + "</button>"
          : '<button class="btn sm" type="button" data-act="proc-retry" data-job="' + esc(id) + '" data-file="' + esc(f.file) + '">' + H("Retry") + "</button>");
        return btn;
      }
      function resultBadge() {   // what became of it, as a badge
        const said = /** @type {Record<string, string>} */ ({ optimized: badge("pass", T("Optimized")), discovered: badge("info", T("Found optimized")), converted: badge("pass", T("Converted to MKV")), rewritten: badge("pass", T("Written again")), already: badge("info", T("Already done")),
          copied: badge("pass", T("Copied")), skipped: badge("info", T("Skipped")), failed: badge("fail", T("Failed")),
          waiting: badge("info", T("Waiting")), "not done": badge("info", T("Not done")), cancelled: badge("warn", T("Cancelled")) })[f.result] || esc(f.result || "");
        return said;
      }
      function versionCell() {   // the optimizer's version: the one already in the file (grey), and the one that just laid it out (green)
        /** @param {Row} x */
        const v = function (x) { return "v" + String(x).replace(/^v/, ""); };
        const cell = ln(f.version_before ? '<span class="muted">' + esc(v(f.version_before)) + "</span>" : "—") +
          (f.layout ? ln(f.version ? '<span class="good">' + esc(v(f.version)) + "</span>" : esc(T("Yes"))) : "");
        return cell;
      }
      function nameCell() {   // a title with several files: its poster and title once, then each file on its own line
        const named = span > 1 || (byTitle && !first) ? (first ? '<div class="what">' + esc(f.label) + "</div>" : "") + '<div class="det mono">' + esc((f.file || "").split("/").pop()) + "</div>"
          : fileTitle(f.label, f.file);
        return named;
      }
      function wroteIt() { return f.result === "optimized" || f.result === "rewritten" || f.result === "converted" || f.result === "discovered"; }   // (written again: a second line in each column)
    });
    out += "</tbody></table></div>";
    out += pager(d, procOffset[id] || 0, 200, 'data-act="proc-page" data-job="' + esc(id) + '"');
    return out;
  }

  // ------------------------------------------------------------ Library Health
  // Each title's files (the files list's layout: poster and title once, a line per file), each shown
  // as the blocks caching always keeps of it: at its start, through the metadata in front of the
  // video and 60% of a block of video; at its end, every block holding metadata. Every block the
  // same size, filled in proportion with what's in it. Layouts come from Read the Files (filemap.py);
  // a file opened shows its blocks larger: click one for what's in it and how ZFS might store it.
  const LIB = { key: /** @type {string|null} */ (null), data: /** @type {Row|null} */ (null), at: 0, offset: 0, q: "", open: /** @type {string | null} */ (null), detail: /** @type {Row} */ ({}), est: /** @type {Row} */ ({}), block: /** @type {Row} */ ({}), inspecting: false, hold: { inspect: /** @type {Row} */ ({}) }, finishedSeen: /** @type {Row} */ ({}), rev: /** @type {string | null} */ (null), view: "health", health: /** @type {Row} */ ({}), healthOffset: 0 };
  /** @type {Row} */
  const PART_NAMES = { header: N("Matroska header"), segment: N("Segment start"), seekhead: N("Table of contents"), info: N("File info"), tracks: N("Track list"), chapters: N("Chapters"),
    attachments: N("Attachments list"), tags: N("Tags"), index: N("Index"), padding: N("Padding"), checksum: N("Checksum"), video: N("Video"),
    other: N("Other"), image: N("Cover art"), font: N("Fonts"), attachment: N("Attachment"), empty: N("Unused"), head: N("File header"),
    id3: N("ID3 tag header"), flac: N("FLAC header"), streams: N("Video & audio") };
  // The parts every Matroska file starts with, a player reads before anything else: one colour, "File header"
  /** @type {Record<string, number>} */
  const HEAD_PARTS = { header: 1, segment: 1, seekhead: 1, info: 1, tracks: 1, checksum: 1, id3: 1, flac: 1 };
  // What each part is, and whether a file needs it (behind an ⓘ in a block's list)
  /** @type {Row} */
  const PART_HELP = {
    header: N("Says the file is Matroska, and which version. Required: the first thing in every file."),
    segment: N("Where the rest of the file begins: every other part is inside it. Required."),
    seekhead: N("Where each part is in the file, so a player can go straight to it. Optional, but every muxer writes one and players rely on it."),
    info: N("The file’s duration, timing scale and title, and what wrote it. Required."),
    tracks: N("Each track’s codec, language, name and the settings its decoder needs. Required: nothing plays without it."),
    chapters: N("Chapter names and where each starts. Optional."),
    attachments: N("The attachments’ own list: a few bytes saying where they start and how much room they take. MKVToolNix doesn’t show it, as it isn’t a file. Optional, with the attachments."),
    image: N("A picture some players and TVs show for the file. Optional: {server} has its own posters."),
    font: N("A font styled (ASS) subtitles need to look right. Optional, but those subtitles need it."),
    attachment: N("Some other file carried inside this one. Optional."),
    index: N("Where each keyframe is, so a player can seek. Optional, but without it seeking is slow or impossible."),
    tags: N("Extra details — titles, encoder settings, and the optimizer’s own mark. Optional."),
    padding: N("Space left empty after the part above it, so that part can grow without rewriting the file. Optional: only zeros."),
    checksum: N("A checksum of the part it’s in. Optional."),
    video: N("The video, audio and subtitles themselves, in clusters. Required."),
    other: N("Something this page doesn’t know. Optional."),
    empty: N("Zeros past the end of the file that fill out its last block. Not part of the file: ZFS adds them and compresses them away.") };
  /** @param {boolean} [force] */
  function libFetch(force) {
    if (!LIB.key) return;
    if (!force && LIB.data && LIB.data.library === LIB.key && Date.now() - LIB.at < 15000) return;
    LIB.at = Date.now();
    api("/api/library?key=" + encodeURIComponent(LIB.key) + "&offset=" + LIB.offset + "&limit=" + perPage() + (LIB.q ? "&q=" + encodeURIComponent(LIB.q) : ""))
      .then(function (d) {
        LIB.data = d;
        LIB.finishedSeen[d.library] = libJob(d.library).finished;  // (the inspection as it stood when these files were fetched)
        if (page === "library") libAutoDrive();  // (the files to inspect are known now)
        const q = document.activeElement && document.activeElement.id === "lib-q" ? /** @type {Field} */ (document.activeElement) : null;
        if (page === "library" && (q || !editing())) {
          const at = q ? /** @type {[number | null, number | null]} */ ([q.selectionStart, q.selectionEnd]) : null;
          render();
          const nq = at && document.getElementById("lib-q");
          if (nq) { nq.focus(); nq.setSelectionRange(at[0], at[1]); }
        }
      }).catch(function () { LIB.at = 0; });
  }
  // What the Library page does by itself for the library opened (libAutoPlan, pure): the files inspected for Caching
  // when that's needed, and the inspection paused off its view — only the view you're on, only the library opened
  // (Health runs no job: it reads what's been inspected). Paused by hand (Pause), it stays paused until Resume, or the
  // library is opened again.
  const LIB_DRIVE = { at: 0, last: "" };
  function libAutoDrive() {
    const key = LIB.key;
    if (!key || Date.now() - LIB_DRIVE.at < 2000) return;
    const ins = libJob(key), d = LIB.data && LIB.data.library === key ? LIB.data : null;
    const acts = libAutoPlan(LIB.view, {
      inspect: { running: ins.running, paused: ins.paused, needed: !!d && d.surveyed < d.total, known: !!d },
      hold: { inspect: !!LIB.hold.inspect[key] } });
    const sig = key + ":" + acts.join(",");
    if (!acts.length || (sig === LIB_DRIVE.last && Date.now() - LIB_DRIVE.at < 15000)) return;
    LIB_DRIVE.at = Date.now(); LIB_DRIVE.last = sig;
    acts.forEach(function (a) {
      if (a === "inspect:start") api("/api/library/survey", { library: key }).then(function () { void load(); }).catch(function () {});
    });
  }
  // @testable: libAutoPlan — pure: the actions for the library opened, given the view ("health" | "caching") and each
  // job's state {running, paused, needed, known} (hold: paused by hand). Returns ["inspect:start"]: the view's own job
  // started when it's needed and known. Nothing is paused off its view: the inspector reads every library in the
  // background (File Checks' counts wait for it), the library opened first (evaluate.py steers it).
  /** @param {string} view @param {Row} st */
  function libAutoPlan(view, st) {
    const acts = [], job = /** @type {Row} */ ({ inspect: st.inspect }), hold = st.hold || {};
    const mine = view === "caching" ? "inspect" : null;
    /** @param {string} name */
    const wants = function (name) {  // a job that should run: needed (or paused with work left), not held
      const j = job[name];
      if (!j || hold[name]) return false;
      return !!(j.needed || j.paused);
    };
    /** @param {string} name */
    const busy = function (name) { const j = job[name]; return !!(j && (j.running || j.queued)); };
    if (mine && job[mine] && job[mine].known && wants(mine) && !busy(mine)) acts.push(mine + ":start");
    return acts;
  }
  // @end
  // The inspection of a library: {running, paused (with files left), done, total}
  /** @param {string} key */
  function libJob(key) {
    const j = ((ST.inspect || {}).libs || {})[key] || {};
    return { running: !!j.running, paused: !!j.paused && j.done < j.total, done: j.done || 0, total: j.total || 0, finished: j.finished || 0 };
  }
  /** @param {string} path */
  function libDetailFetch(path) {
    api("/api/library/file?path=" + encodeURIComponent(path)).then(function (d) {
      LIB.detail[path] = d;
      // one block of each run is enough: the run's others hold the same
      const bm = d.blocks, ns = bm ? libRuns(bm.start).concat(libRuns(bm.end)).map(function (r) { return r.b.n; }).slice(0, 32) : [];
      if (ns.length) void api("/api/library/blocks?path=" + encodeURIComponent(path) + "&n=" + ns.join(",")).then(function (e) {
        /** @type {Row} */
        const by = {};
        (e.blocks || []).forEach(function (/** @type {Row} */ b) { by[b.n] = b; });
        LIB.est[path] = by;
        if (page === "library") render();
      });
      if (page === "library") render();
    }).catch(function (e) { LIB.detail[path] = { error: e.message }; if (page === "library") render(); });
  }
  // Blocks in a row holding only one thing, full (200 blocks of index): one block, marked ×200
  /** @param {Row[]} blocks */
  function libRuns(blocks) {
    /** @type {Array<{b: Row, only: string | null, count: number, last: number}>} */
    const out = [];
    blocks.forEach(function (/** @type {Row} */ b) {
      const one = b.pieces.length === 1 ? b.pieces[0].kind : null, last = out[out.length - 1];
      if (one && last && last.only === one) { last.count++; last.last = b.n; return; }
      out.push({ b: b, only: one, count: 1, last: b.n });
    });
    return out;
  }
  // One block: its contents side by side, in proportion; past the end of the file, the unused rest
  // A part's name; padding is named after the part it belongs to (the one before it): "Tags padding"
  /** @param {Row} p */
  function partName(p) {
    if (p.kind === "video" && p.stream === "audio") return T("Audio");
    return p.kind === "padding" && p.of ? T("{part} padding", { part: T(PART_NAMES[p.of] || p.of) }) : T(PART_NAMES[p.kind] || p.kind);
  }
  // Its colour: the file header's parts share one; padding takes its part's
  /** @param {Row} p */
  function partClass(p) {
    const k = p.kind === "padding" && p.of ? p.of : p.kind;
    return "lp-" + (HEAD_PARTS[k] ? "head" : k);
  }
  /** @param {Row} b @param {string} path @param {boolean} big @param {boolean} sel @param {number} count @param {Row} est */
  function libBlock(b, path, big, sel, count, est) {
    const inner = b.pieces.map(function (/** @type {Row} */ p) {
      return '<span class="' + partClass(p) + '" data-css="flex:' + p.bytes + ' 0 0" title="' + esc(partName(p) + (p.name ? " · " + p.name : "") + " · " + fmtBytesShort(p.bytes)) + '"></span>';
    }).join("");
    // under a big block: how much ZFS compresses it (estimated), or its number until that's known
    const e = est && est[b.n], rs = b.data + (b.pieces.filter(function (/** @type {Row} */ p) { return p.kind === "empty"; })[0] || { bytes: 0 }).bytes;
    const what = e ? (e.compressed ? T("≈{pct}% compressed", { pct: Math.round(100 * (1 - e.stored / rs)) }) : T("Not compressed")) : T("Block {n}", { n: fmtNum(b.n) });
    const label = big ? '<span class="lbn">' + esc(what) + "</span>" : "";
    const times = count > 1 ? '<span class="lx">×' + esc(fmtNum(count)) + "</span>" : "";
    return '<button type="button" class="lblk' + (big ? " big" : "") + (sel ? " sel" : "") + '"' + (big ? ' data-act="lib-block" data-file="' + esc(path) + '" data-n="' + b.n + '"' : "") +
      ' aria-label="' + esc(T("Block {n}", { n: fmtNum(b.n) })) + '"><span class="lbin">' + inner + times + "</span>" + label + "</button>";
  }
  // What a file's streams are: "Video, Audio, Subs", or just "Audio"
  /** @param {Row} bm */
  function streamNames(bm) {
    /** @type {Row} */
    const names = { video: T("Video"), audio: T("Audio"), subtitles: T("Subs") };
    return (bm.streams || ["video"]).map(function (/** @type {string} */ k) { return names[k] + (k === "subtitles" && bm.forced ? " " + T("({n} forced)", { n: bm.forced }) : ""); }).join(", ");
  }
  // A file's blocks: the start's, then the video (its size, not to scale), then the end's
  /** @param {Row} row @param {boolean} big @param {string} path */
  function libBlocks(row, big, path) {
    const bm = row.blocks;
    if (!bm) return '<span class="muted det">' + (row.missing ? H("File not found") : row.read ? H("Record size not known yet") : H("Not read yet")) + "</span>";
    const sel = (LIB.block[path] || null);
    const est = big ? LIB.est[path] : null;
    /** @param {Row[]} list */
    const draw = function (list) { return libRuns(list).map(function (r) { return libBlock(r.b, path, big, sel === r.b.n, r.count, est); }).join(""); };
    const start = draw(bm.start), end = draw(bm.end);
    // the video between them, not to scale (clickable when big: its tracks, and how much of it is cached)
    const vid = '<span class="lvid">' + esc(streamNames(bm)) + "</span>" +
      (bm.lead_blocks ? '<span class="muted">' + esc(P(bm.lead_blocks, "{n} lead-in block", "{n} lead-in blocks", { n: fmtNum(bm.lead_blocks) })) + "</span>" : "") +
      (big ? '<span class="muted">' + esc(T("Not compressed")) + "</span>" : "");  // (in the list, blocks don't say either: room is short)
    const gap = big ? '<button type="button" class="lgap' + (sel === "video" ? " sel" : "") + '" data-act="lib-block" data-file="' + esc(path) + '" data-n="video">' + vid + "</button>"
      : '<span class="lgap">' + vid + "</span>";
    return '<div class="lblocks' + (big ? " big" : "") + '">' + start + gap + end + "</div>";
  }
  /** @param {string} after */
  function libLegend(after) {
    // in the order an optimized file has them: its header, the streams, then the metadata at its end
    return '<div class="llegend">' + ["head", "video", "image", "font", "chapters", "index", "tags", "other", "empty"].map(function (k) {
      return '<span><i class="lsw lp-' + k + '"></i>' + esc(T(PART_NAMES[k === "video" ? "streams" : k])) + "</span>";
    }).join("") + (after || "") + "</div>";
  }
  // Whether a picture in the file has been compressed losslessly: by the optimizer (its tag is on the
  // file), or — for a JPEG — whether its Huffman tables are the standard ones (not optimized) or its own
  /** @param {Row} a @param {Row} optimized */
  function coverState(a, optimized) {
    if (optimized) return T("{name}: compressed losslessly by Dionysus (where it helped)", { name: a.name });
    if (a.jpeg_tables === "standard") return T("{name}: not compressed losslessly (standard JPEG tables)", { name: a.name });
    if (a.jpeg_tables) return T("{name}: already compressed losslessly (its own JPEG tables)", { name: a.name });
    return T("{name}: not compressed by Dionysus", { name: a.name });
  }
  // What the always-cached blocks take in the cache — compressed, as ZFS keeps them (each run of like
  // blocks counted from its first block's estimate)
  /** @param {Row} bm @param {Row} est */
  function cachedSize(bm, est) {
    let total = 0, guess = false, known = true;
    libRuns(bm.start).concat(libRuns(bm.end)).forEach(function (r) {
      const e = est[r.b.n];
      if (!e) known = false;
      if (e && e.compressed) guess = true;
      total += r.count * (e ? e.stored : bm.record);
    });
    if (!known) return "";
    return " · " + (guess ? T("≈{size} in the cache", { size: fmtBytesShort(total) }) : T("{size} in the cache", { size: fmtBytesShort(total) }));
  }
  /** @type {Row} */
  const HEALTH_BADGE = { ideal: ["pass", N("Ideal")], pass: ["pass", N("Pass")], warn: ["warn", N("Warning")] };
  /** @param {string} st */
  function healthBadge(st) { const b = HEALTH_BADGE[st]; return b ? badge(b[0], T(b[1])) : ""; }
  // How many of a file's checks are Ideal, Pass and Warning (the checks themselves are under its parts)
  /** @param {Row[]} list */
  function checkCounts(list) {
    if (!list || !list.length) return "";
    /** @type {Row} */
    const by = { ideal: [], pass: [], warn: [] };
    list.forEach(function (/** @type {Row} */ c) { by[c.status].push(msg(c.name)); });
    return '<div class="lcount">' + H("Checks:") + ["ideal", "pass", "warn"].map(function (k) {
      return ' <span class="lcountn" title="' + esc(by[k].join(" · ")) + '">' + healthBadge(k) + " " + esc(fmtNum(by[k].length)) + "</span>";
    }).join("") + '<span class="det muted"> ' + H("— each beside what it’s about, in the blocks below") + "</span></div>";
  }
  // Each check beside what it's about: a part's (chapters, index, tags, cover art) on that part's line in a
  // block; the block size and compression on every block; the start of the file and the container — and
  // any check whose part isn't in the file (no index, say) — on the first block. Its explanation is behind ⓘ.
  const CHECK_PARTS = { chapters: ["chapters"], index: ["index"], tags: ["tags"], image: ["cover", "cover_setting"] };
  /** @param {Row} checks @param {string[]} ids @param {boolean} named */
  function checkMarks(checks, ids, named) {
    return (checks || []).filter(function (/** @type {Row} */ c) { return ids.indexOf(c.id) >= 0; }).map(function (/** @type {Row} */ c) {
      return '<span class="lcheck">' + (named ? '<span class="muted">' + esc(msg(c.name)) + "</span> " : "") + healthBadge(c.status) +
        info("<strong>" + esc(msg(c.name)) + "</strong>: " + richText(msg(c.text)), msg(c.name)) + "</span>";
    }).join("");
  }
  /** @param {Row} d @param {Row} b @param {Row[]} shown @param {Row} isStart */
  function blockChecks(d, b, shown, isStart) {
    let ids = ["blocks", "compression"];
    if (isStart) {
      ids = ["front", "container"].concat(ids);
      // a check about a part that isn't in any of the blocks shown (no index, say): here, so it isn't lost
      /** @type {Row} */
      const kinds = {};
      shown.forEach(function (/** @type {Row} */ x) { x.pieces.forEach(function (/** @type {Row} */ p) { kinds[p.kind] = true; }); });
      Object.keys(CHECK_PARTS).forEach(function (k) { if (!kinds[k]) ids = ids.concat(/** @type {Record<string, string[]>} */ (CHECK_PARTS)[k] || []); });
    }
    return checkMarks(d.checks, ids, true);
  }
  // The library's files through their checks: how many are Ideal, Pass or Warning, and what warns most
  /** @param {Row} sm */
  function libSummary(sm) {
    if (!sm || !sm.checked) return "";
    // the files checked, then how many are Ideal, Pass and Warning: chips with the numbers in them, as the tools' pages say it
    let out = '<div class="lsummary">' + libStats({ read: sm.checked, readText: P(sm.checked, "{n} file read", "{n} files read", { n: fmtNum(sm.checked) }),
      extra: ["ideal", "pass", "warn"].map(function (k) { const b = HEALTH_BADGE[k], n = sm[k] || 0; return statChip(k === "warn" && !n ? "pass" : b[0], T(b[1]) + " " + fmtNum(n)); }) });
    if ((sm.warnings || []).length) out += '<div class="det">' + H("Warnings:") + "<ul>" + sm.warnings.map(function (/** @type {Row} */ w) { return "<li>" + esc(msg(w.text)) + "</li>"; }).join("") + "</ul></div>";
    if (sm.cover && sm.cover.files) out += '<div class="det">' + esc(T("Cover art compressed losslessly: {pct}% of the {n} files with cover art",
      { pct: Math.round(100 * sm.cover.compressed / sm.cover.files), n: fmtNum(sm.cover.files) })) + "</div>";
    const sv = sm.views || {};
    // the library as it is now; underneath, once optimized (est.) — only while some of it is still to optimize
    // (the optimized files, first seen against now, are on the Metrics page)
    if (sv.all && sm.mix) {
      const after = sv.after && sm.projected;
      out += '<div class="lmixsum"><div class="what">' + (after ? H("Always cached, all {n} inspected files: existing, and optimized", { n: fmtNum(sm.mix.files) }) +
        info(PROJ_HELP, T("If optimized")) : H("Always cached, all {n} inspected files, as they are now", { n: fmtNum(sm.mix.files) })) + "</div>" +
        (after ? '<div class="det muted">' + esc(P(sm.projected.files, "{n} of them still to optimize", "{n} of them still to optimize", { n: fmtNum(sm.projected.files) })) + "</div>" : "") +
        mixChart(after ? [[T("Existing"), sv.all, ROW_TIPS.existing], [T("Optimized"), sv.after, sv.rewrite ? ROW_TIPS.rewrite : ROW_TIPS.optimized]]
          : [[T("Existing"), sv.all, ROW_TIPS.existing]]) +
        (after ? blocksLine(sv.all.blocks, sv.after.blocks) : "") + "</div>";
    }
    return out + "</div>";
  }
  const PROJ_HELP = H("Estimated from what inspecting each file measured — nothing is read or changed. The optimizer takes out the metadata the library’s choices strip (cover art, tags), moves the rest to the end of the file where it compresses, and writes the file in the dataset’s record size. {server}’s poster, where it’s put in, counts at its real size once that’s known — fetched when you open a file, and learnt in the background for a library; until then the file’s own cover art stands in.");
  /** @param {number} now @param {number} after */
  function blocksLine(now, after) {
    return '<div class="det lgains">' + esc(T("Blocks always cached: {now} → {after}", { now: fmtNum(now || 0), after: fmtNum(after || 0) })) + "</div>";
  }
  // What the always-cached blocks hold (filemap.cache_mix): video, metadata and unused room, as ZFS
  // stores them — a bar, then the numbers. More video and less metadata is better.
  const MIX_HELP = H("The blocks caching always keeps of each file — its start, and the metadata at its end; not the lead-in. Every bar is on one scale. Point at a part to see what’s in it.") + "<ul>" +
    "<li>" + H("<strong>Streamed</strong>: what a play reads of them — the file’s own bytes. The unused room after a file’s end, in its last block, is never read and isn’t counted.") + "</li>" +
    "<li>" + H("<strong>Meaningful</strong> (the coloured part of the line above each bar): what a play needs of it — the lead-in video, and the metadata players use (header, track list, index, chapters, subtitle fonts). The grey rest is dead weight: unused video, tags, cover art. Cached, it’s estimated: that metadata compressed as well as the rest.") + "</li>" +
    "<li>" + H("<strong>Cached</strong>: what they take in RAM and on the SSD — as ZFS stores them, compressed where that saves at least an eighth of a block. A block’s unused room counts as metadata here: it takes space when its block isn’t compressed.") + "</li>" +
    "<li>" + H("<strong>Lead-in video</strong>: the first blocks of the video — what a play starts with, and what the lead-in is for. The more, the better.") + "</li>" +
    "<li>" + H("<strong>Unused video</strong>: video that shares the last blocks with the metadata there. It’s cached with them, but it’s no use to the lead-in: dead weight.") + "</li>" +
    "<li>" + H("<strong>Metadata</strong>: needed, but the less the better.") + "</li>" +
    "<li>" + H("<strong>ZFS rounding</strong>: ZFS stores a compressed block in whole 4 KB sectors, so the rest of each block’s last sector takes space but holds nothing. Cached only.") + "</li>" +
    "<li>" + H("<strong>Taken out</strong>: what optimizing removes, as the library’s choices say (cover art, tags). It’s read and cached now like the rest — players read cover art when they open a file, wherever it is — so it’s part of today’s total; the optimized bar is that much shorter.") + "</li></ul>" +
    H("The line above each bar ends at its total. Compression is estimated (zlib standing in for ZFS’s ZSTD, which is similar on metadata).");
  // The always-cached blocks compared (projection.view's rows): the rows' names once, down the side;
  // Streamed and Cached side by side, on one scale each. Each bar: video at the start, video at the end,
  // metadata, and what optimizing takes out (now: read and cached like the rest; optimized: gone, so its
  // bar is that much shorter — one scale per column); above it, a line as long as the bar, with its total.
  // Each part says what's in it when pointed at.
  /** @param {Row} kinds @param {string} [unit] */
  function kindLines(kinds, unit) {
    return Object.keys(kinds || {}).sort(function (a, b) { return kinds[b] - kinds[a]; }).map(function (k) {
      return "\n" + T(PART_NAMES[k] || k) + ": " + fmtBytesShort(kinds[k]) + (unit || "");
    }).join("");
  }
  // What each row of the charts is (pointed at): the file as it is, and as optimizing would leave it
  const ROW_TIPS = {
    existing: { stream: T("The existing file as it is on the disk now"), cache: T("The existing file as it is on the disk now, with zfs compression estimated") },
    optimized: T("The estimated size of the optimized file"),
    rewrite: T("The file is already optimal, but optimizing zfs storage would likely result in these changes")
  };
  /** @typedef {[string, Row, (Row | string)?]} MixRow @param {MixRow[]} rows */
  function mixChart(rows) {
    rows = rows.filter(function (r) { return r[1]; });
    if (!rows.length) return "";
    const hasRound = rows.some(function (/** @type {Row} */ r) { return r[1].cache.round; });
    const hasOut = rows.some(function (/** @type {Row} */ r) { return r[1].stream.out && !r[1].gone; }), hasTail = rows.some(function (/** @type {Row} */ r) { return r[1].stream.tail; });
    // one scale for every bar: Streamed, Meaningful and Cached stacked, so they compare directly
    /** @type {[string, string][]} */
    const groups = [["stream", T("Streamed")], ["cache", T("Cached")]];
    const scale = Math.max.apply(null, [1].concat.apply([1], groups.map(function (g) { return rows.map(function (/** @type {Row} */ r) { return r[1][g[0]].total; }); })));
    /** @param {string} key @param {MixRow} r */
    const bar = function (key, r) {
      const v = r[1], x = v[key];
      /** @param {string} cls @param {number} n @param {string} tip */
      const seg = function (cls, n, tip) {
        if (!n) return "";
        const pct = 100 * n / scale;
        // its size, as much of it as fits (fitBars: the size, or just the number, or nothing)
        const full = fmtBytesShort(n);
        return '<span class="' + cls + '" data-css="width:' + pct.toFixed(2) + '%" title="' + esc(tip) + '" data-full="' + esc(full) + '" data-short="' +
          esc(full.replace(/[^\d.,]+$/, "")) + '">' + esc(full) + "</span>";
      };
      const inFile = key === "cache" ? T(" in the file") : "";
      const kinds = key === "meaningful" ? v.useful_kinds : v.kinds;
      const metaTip = (key === "cache" ? T("Metadata, as stored: {size}", { size: fmtBytesShort(x.meta) }) : T("Metadata: {size}", { size: fmtBytesShort(x.meta) })) +
        kindLines(kinds, inFile) + (key === "cache" && v.unused_disk ? "\n" + T("Unused room, stored: {size}", { size: fmtBytesShort(v.unused_disk) }) : "");
      const outTip = T("To be taken out by optimizing: {size}", { size: fmtBytesShort(x.out) }) + kindLines(v.out_kinds, inFile);
      const left = Object.keys(v.left_out || {}).length ? "\n" + T("Left out:") + Object.keys(v.left_out).sort(function (a, b) { return v.left_out[b] - v.left_out[a]; }).map(function (k) {
        return "\n" + (k === "unused_video" ? T("Unused video") : T(PART_NAMES[k] || k)) + ": " + fmtBytesShort(v.left_out[k]);
      }).join("") : "";
      const totalTip = key === "meaningful" ? T("Meaningful: {size} — what a play needs of what’s streamed", { size: fmtBytesShort(x.total) }) + left
        : v.gone && x.out ? T("Total: {size} — {out} less, taken out by optimizing:", { size: fmtBytesShort(x.total), out: fmtBytesShort(x.out) }) + kindLines(v.out_kinds, inFile)
        : T("Total: {size}", { size: fmtBytesShort(x.total) });
      // the line above: the meaningful part (lead-in video, then the metadata a play uses) in colour, the
      // rest in grey — "Meaningful" at the end of the colour, "Total" at the end of the line
      const useful = x.useful != null ? x.useful : x.total, w = function (/** @type {number} */ n) { return (100 * n / scale).toFixed(2) + "%"; };
      const usefulTip = T("Meaningful: {size} — what a play needs: the lead-in video and the metadata players use", { size: fmtBytesShort(useful) }) + left;
      const close = (x.total - useful) / scale < 0.2;
      const line = '<div class="lcline">' +
        '<span class="lclv" data-css="width:' + w(x.lead) + '" title="' + esc(usefulTip) + '"></span>' +
        '<span class="lclm" data-css="width:' + w(x.useful_meta || 0) + '" title="' + esc(usefulTip) + '"></span>' +
        '<span class="lclr" data-css="width:' + w(Math.max(0, x.total - useful)) + '" title="' + esc(totalTip) + '"></span>' +
        (close ? '<em data-css="left:' + w(x.total) + '">' + esc(T("Meaningful: {a} · Total: {b}", { a: fmtBytesShort(useful), b: fmtBytesShort(x.total) })) + "</em>"
          : '<em data-css="left:' + w(useful) + '">' + esc(T("Meaningful: {size}", { size: fmtBytesShort(useful) })) + '</em><em data-css="left:' + w(x.total) + '">' + esc(T("Total: {size}", { size: fmtBytesShort(x.total) })) + "</em>") + "</div>";
      return '<div class="lccell">' + line +
        '<div class="lcbar">' + seg("lp-video", x.lead, (v.split ? T("Lead-in video: {size}", { size: fmtBytesShort(x.lead) }) + "\n" + T("The first blocks: what a play starts with.") : T("Video: {size}", { size: fmtBytesShort(x.lead) }))) +
        seg("lcvidend", x.tail, T("Unused video: {size}", { size: fmtBytesShort(x.tail) }) + "\n" + T("In the last blocks, with the metadata: cached with it, but no use to the lead-in.")) +
        seg("lp-index", x.meta, metaTip) + seg("lcround", x.round || 0, T("ZFS rounding: {size}", { size: fmtBytesShort(x.round || 0) }) + "\n" + T("ZFS stores a compressed block in whole 4 KB sectors: the rest of each block’s last sector holds nothing, but takes space.")) +
        (v.gone ? "" : seg("lcout", x.out, outTip)) + "</div></div>";
    };
    // Streamed, then Cached: each a heading over its rows, so the bars get the width; each row's name says
    // what it is when pointed at (r[2]: {stream, cache} — or one text for both)
    const out = '<div class="lcgrid">' + groups.map(function (g) {
      return '<div class="lcgroup">' + esc(g[1]) + "</div>" + rows.map(function (/** @type {MixRow} */ r) {
        const tip = r[2] && (typeof r[2] === "string" ? r[2] : r[2][g[0]]);
        return '<div class="lclbl"' + (tip ? ' title="' + esc(tip) + '"' : "") + ">" + esc(r[0]) + "</div>" + bar(g[0], r);
      }).join("");
    }).join('<div class="lcgap"></div>') + "</div>";
    const legend = '<div class="llegend lclegend"><span><i class="lsw lp-video"></i>' + (hasTail ? H("Lead-in video") : H("Video &amp; audio")) + "</span>" +
      (hasTail ? '<span><i class="lsw lcvidend"></i>' + H("Unused video") + "</span>" : "") + '<span><i class="lsw lp-index"></i>' + H("Metadata") + "</span>" +
      (hasRound ? '<span><i class="lsw lcround"></i>' + H("ZFS rounding") + "</span>" : "") +
      (hasOut ? '<span><i class="lsw lcout"></i>' + H("Taken out by optimizing") + "</span>" : "") + info(MIX_HELP, T("Always cached")) + "</div>";
    return out + legend;
  }
  // Each bar part's size, as much of it as fits: the size ("774 KB"), else just its number ("774"), else
  // nothing (it's in the part's tip either way) — worked out again as the page's width changes
  // the two sides of each comparison card (cmpRow): the cards one height, their buttons starting level (the titles made as tall)
  /** @param {ParentNode} [root] */
  function levelSides(root) {
    (root || main).querySelectorAll(".ssitem").forEach(function (/** @type {Row} */ it) {
      const whats = it.querySelectorAll(".sscard .what");
      whats.forEach(function (/** @type {Row} */ w) { w.style.minHeight = ""; });
      let h = 0;
      whats.forEach(function (/** @type {Row} */ w) { h = Math.max(h, w.offsetHeight); });
      if (whats.length > 1 && window.innerWidth > 760) whats.forEach(function (/** @type {Row} */ w) { w.style.minHeight = h + "px"; });
    });
  }
  /** @param {HTMLElement} [root] */
  function fitBars(root) {
    levelSides(root);
    (root || main).querySelectorAll(".lcbar>span[data-full]").forEach(function (/** @type {Row} */ el) {
      const w = el.clientWidth;
      el.textContent = el.dataset.full;
      if (el.scrollWidth <= w) return;
      el.textContent = el.dataset.short;
      if (el.scrollWidth > w) el.textContent = "";
    });
    // a label over a short bar ("Total: 3 KB") would run off its start, over the row's name: moved along to start there
    (root || main).querySelectorAll(".lcline em").forEach(function (/** @type {Row} */ em) {
      em.style.transform = "";
      const over = em.parentNode.getBoundingClientRect().left - em.getBoundingClientRect().left;
      if (over > 0) em.style.transform = "translateX(calc(-100% + " + Math.ceil(over) + "px))";
    });
  }
  let fitTimer = /** @type {number|undefined} */ (undefined);
  window.addEventListener("resize", function () { clearTimeout(fitTimer); fitTimer = setTimeout(function () { fitBars(); }, 80); });
  // charts drawn later (a file's details, a job's before and after, opened on a click) are fitted as they appear
  // A Plex match pointed at: what it is (title, year, poster, description), looked up once; its link
  // made the public page (watch.plex.tv) when Plex names one
  /** @type {Row} */
  const MATCHES = {};
  document.addEventListener("mouseover", /** @param {On<MouseEvent>} ev */ function (ev) {
    const a = ev.target.closest && ev.target.closest("a.ssguid");
    if (!a || a.dataset.peeked) return;
    a.dataset.peeked = "1";
    const g = /** @type {string} */ (a.dataset.guid), wrap = /** @type {HTMLElement} */ (a.parentElement);   // (drawn with its guid, in its line)
    (MATCHES[g] = MATCHES[g] || api("/api/match?guid=" + encodeURIComponent(g))).then(function (/** @type {Row} */ m) {
      const peek = document.createElement("span");
      peek.className = "sspeek";
      if (m.gone) {
        // an entry Plex has since retired (merged into another): nothing there to open or look at, said where it was
        a.removeAttribute("href");
        setHtml(peek, "<span><strong>" + H("Plex has no entry for this match any more") + '</strong><span class="det">' +
          H("Plex has retired it, most likely merged into another entry. Use Fix Match on this item in Plex to match it again before syncing it.") + "</span></span>");
        wrap.classList.add("sspeekwrap");
        wrap.appendChild(peek);
        return;
      }
      if (m.url) a.href = m.url;
      setHtml(peek, '<img src="/api/match?image=1&guid=' + encodeURIComponent(g) + '" alt="" data-hide-broken>' +
        "<span><strong>" + esc(m.title || g) + "</strong>" + (m.year ? " (" + esc(m.year) + ")" : "") + (m.summary ? '<span class="det">' + esc(m.summary.length > 300 ? m.summary.slice(0, 300) + "…" : m.summary) + "</span>" : "") + "</span>");
      wrap.classList.add("sspeekwrap");
      wrap.appendChild(peek);
    }).catch(function () { delete MATCHES[g]; delete a.dataset.peeked; });
  });
  let fitPending = false;
  new MutationObserver(function (muts) {
    if (fitPending) return;
    for (const mut of muts) {
      const t = /** @type {Element} */ (mut.target);
      if (t.nodeType !== 1 || !t.closest(".lcbar")) {
        fitPending = true;
        requestAnimationFrame(function () { fitPending = false; fitBars(document.body); });
        return;
      }
    }
  }).observe(document.body, { childList: true, subtree: true });
  /** @param {string} path */
  function libDetail(path) {
    const d = LIB.detail[path];
    if (!d) return '<p class="muted">' + H("Reading the file…") + "</p>";
    if (d.error && !d.blocks) return '<p class="bad">' + esc(sentence(d.error)) + "</p>";
    const bm = d.blocks, est = LIB.est[path] || {}, blockRec = d.record;
    if (LIB.block[path] === undefined && bm && bm.start.length) LIB.block[path] = bm.start[0].n;  // the first block, until another is picked
    const shown = bm ? bm.start.concat(bm.end) : [];
    const imgs = (d.attachments || []).filter(function (/** @type {Row} */ a) { return a.image; });
    const facts = [[T("On disk"), d.disk != null ? fmtBytesShort(d.disk) : "—"]];
    // measured: the whole file's size against what it takes on disk — said only when ZFS saved something
    // (its own bookkeeping can outweigh a few hundred KB compressed at the end)
    if (d.saved > 0) facts.push([T("ZFS compression saved"), fmtBytesShort(d.saved)]);
    facts.push(
      [T("Always cached"), bm ? P(bm.start.length + bm.end.length, "{n} block", "{n} blocks", { n: bm.start.length + bm.end.length }) + cachedSize(bm, est) : "—"]);
    if (imgs.length) facts.push([T("Cover art"), imgs.map(function (/** @type {Row} */ a) { return coverState(a, d.optimized); }).join(" · ")]);
    let out = '<div class="ldetail"><div class="det mono s-mb6">' + esc(path.split("/").pop()) + "</div>" + checkCounts(d.checks) + '<div class="lfacts">' + facts.map(function (f) { return "<div><span class=\"muted\">" + esc(f[0]) + "</span> " + esc(f[1]) + "</div>"; }).join("") + "</div>";
    const dv = d.views;
    if (dv && dv.after) out += mixChart([[T("Existing"), dv.now, ROW_TIPS.existing], [T("Optimized"), dv.after, dv.rewrite ? ROW_TIPS.rewrite : ROW_TIPS.optimized]]) +
      blocksLine(dv.now.blocks, dv.after.blocks);
    else if (dv) out += mixChart(dv.before ? [[T("First seen"), dv.before], [T("Existing"), dv.now, ROW_TIPS.existing]] : [[T("Existing"), dv.now, ROW_TIPS.existing]]);
    out += libBlocks(d, true, path);
    const sel = LIB.block[path];
    if (sel === "video" && bm) {
      // the video: its tracks, and how much of it is cached with the lead-in
      out += '<div class="lblkinfo"><div class="what">' + esc(streamNames(bm)) + checkMarks(d.checks, ["container"], true) + "</div>" +
        '<div class="det">' + esc(T("{size} in {n} blocks of {rs}", { size: fmtBytesShort(bm.video), n: fmtNum(Math.ceil(bm.video / blockRec)), rs: fmtRs(blockRec) })) +
        (bm.lead_blocks ? " · " + esc(P(bm.lead_blocks, "the first {n} cached with the lead-in", "the first {n} cached with the lead-in", { n: fmtNum(bm.lead_blocks + bm.start.length) })) : "") + "</div>";
      if ((d.tracks || []).length) {
        out += '<table class="tbl compact"><thead><tr><th scope="col">#</th><th scope="col">' + H("Track") + '</th><th scope="col">' + H("Codec") +
          '</th><th scope="col">' + H("Language") + '</th><th scope="col">' + H("Name") + '</th><th scope="col">' + H("Flags") + '</th><th scope="col">' + H("Compression") + "</th></tr></thead><tbody>" +
          d.tracks.map(function (/** @type {Row} */ t) {
            return "<tr><td>" + esc(t.number) + "</td><td>" + esc(T(/** @type {Record<string, string>} */ ({ video: "Video", audio: "Audio", subtitles: "Subtitles" })[t.type] || t.type || "")) + (t.width ? ' <span class="muted">' + esc(t.width + "×" + t.height) + "</span>" : "") +
              '</td><td>' + (t.codec_name ? '<span title="' + esc(t.codec) + '">' + esc(t.codec_name) + "</span>" : '<span class="mono">' + esc(t.codec) + "</span>") + "</td><td>" + (t.language ? (t.language_name ? esc(t.language_name) + ' <span class="muted">(' + esc(t.language) + ")</span>" : esc(t.language)) : "—") + "</td><td>" + esc(t.name || "—") + "</td><td>" +
              // a subtitle track shown by itself (forced), and the track a player picks first (default)
              ((t.forced ? badge("info", T("Forced")) + " " : "") + (t.default && t.type !== "video" ? '<span class="muted">' + H("default") + "</span>" : "") || "—") +
              (t.channels ? '<div class="det">' + esc(T("{n} channels", { n: t.channels })) + (t.sample_rate ? " · " + esc(T("{khz} kHz", { khz: dec(t.sample_rate / 1000, 1) })) : "") + (t.bit_depth ? " · " + esc(T("{n}-bit", { n: t.bit_depth })) : "") + "</div>" : "") +
              "</td><td>" + esc(t.compression || "—") + "</td></tr>";
          }).join("") + "</tbody></table>";
      }
      out += "</div>";
    }
    // a block: its file data and what it takes on disk, then what's in it
    const b = shown.filter(function (/** @type {Row} */ x) { return x.n === sel; })[0];
    if (b) {
      const run = libRuns(shown).filter(function (r) { return r.b.n === b.n; })[0] || { count: 1, last: 0 };
      const e = est[b.n], zeros = (b.pieces.filter(function (/** @type {Row} */ p) { return p.kind === "empty"; })[0] || { bytes: 0 }).bytes;
      // Streamed: what Plex reads of it (ZFS hands it back uncompressed; the zeros past the end of the
      // file are never read). On disk / cached: what it takes on the disks, in RAM and on the SSD — ZFS
      // keeps it compressed in all three. With zeros, how well the file's own data compressed, apart.
      const line = T("Streamed as {data}", { data: fmtBytesShort(b.data) }) +
        (e ? " · " + (e.compressed ? T("On disk and cached: ≈{stored}", { stored: fmtBytesShort(e.stored) })
          : T("On disk and cached: {stored}", { stored: fmtBytesShort(e.stored) })) : "") +
        (zeros ? " · " + T("plus {z} of zeros past the end of the file, which compress to nearly nothing", { z: fmtBytesShort(zeros) }) : "") +
        (zeros && e && e.compressed && e.stored < b.data ? " · " + T("the data alone ≈{pct}% smaller", { pct: Math.round(100 * (1 - e.stored / b.data)) }) : "");
      const isStart = bm.start.some(function (/** @type {Row} */ x) { return x.n === b.n; }) && b.n === bm.start[0].n;
      out += '<div class="lblkinfo"><div class="what">' + esc(run.count > 1 ? T("Blocks {a}–{b} ({n}, all like this)", { a: fmtNum(b.n), b: fmtNum(run.last), n: fmtNum(run.count) }) : T("Block {n}", { n: fmtNum(b.n) })) +
        blockChecks(d, b, shown, isStart) + "</div>" +
        '<div class="det">' + esc(line) + "</div>" +
        '<table class="tbl compact"><thead><tr><th scope="col">' + H("In this block") + '</th><th scope="col">' + H("Size") + '</th><th scope="col">' + H("Share") + "</th></tr></thead><tbody>" +
        b.pieces.map(function (/** @type {Row} */ p) {
          // the part's ⓘ first (a slot where it has none, so the lines stay aligned), its checks after its name
          const ids = /** @type {Record<string, string[]>} */ (CHECK_PARTS)[p.kind] || [];
          // (padding belonging to the part above: indented after its ⓘ, so every ⓘ lines up)
          return "<tr><td>" + (PART_HELP[p.kind] ? info(H(PART_HELP[p.kind]), partName(p)) : '<span class="infoslot"></span>') +
            (p.kind === "padding" && p.of ? '<span class="lpadgap"></span>' : "") + '<i class="lsw ' + partClass(p) + '"></i> ' + esc(partName(p)) + (p.name ? ' <span class="mono muted">' + esc(p.name) + "</span>" : "") +
            checkMarks(d.checks, ids, ids.length > 1) +
            '</td><td class="nw">' + esc(fmtBytesShort(p.bytes)) + '</td><td class="nw">' + esc(dec(100 * p.bytes / blockRec, 1) + "%") + "</td></tr>";
        }).join("") +
        // what ZFS stores of it that's none of the file's: the rest of its last sector
        (e && e.rounding ? "<tr><td>" + info(H("ZFS stores a compressed block in whole 4 KB sectors: the rest of its last sector holds nothing, but takes space on disk and in the cache."), T("ZFS rounding")) +
          '<i class="lsw lcround"></i> ' + H("ZFS rounding") + '</td><td class="nw">' + esc(fmtBytesShort(e.rounding)) + '</td><td class="nw">' + esc(dec(100 * e.rounding / blockRec, 1) + "%") + "</td></tr>" : "") +
        "</tbody></table></div>";
    }
    return out + "</div>";
  }
  // Two Plex records side by side (Sync Libraries: the two servers'; Merge Duplicates: one film's) — the sides of a
  // comparison card (cmpRow), each record's fields that differ a chip, opening to its value with the other side's beside it
  // Plex's names for the fields you can edit (and lock), as the page says them
  /** @type {Row} */
  const FIELD_NAMES = { title: N("Title"), titleSort: N("Sort title"), originalTitle: N("Original title"), summary: N("Description"), tagline: N("Tagline"), year: N("Year"),
    studio: N("Studio"), contentRating: N("Content rating"), originallyAvailableAt: N("Release date"), genre: N("Genres"), writer: N("Writers"), director: N("Directors"),
    producer: N("Producers"), country: N("Countries"), collection: N("Collections"), label: N("Labels"), thumb: N("Poster"), art: N("Background"), rating: N("Rating"),
    userRating: N("Rating"), editionTitle: N("Edition"), audienceRating: N("Rating") };
  /** @param {string} f */
  function fieldName(f) { return FIELD_NAMES[f] ? T(FIELD_NAMES[f]) : f; }
  // One side of an item: its poster, title and match state, then — the source — what it copies, or
  // — the other server — what it has that would be overwritten. Only the kinds that differ, each a
  // button: pressed, its value shows, and the same field's on the other side with it, to compare.
  /** @param {Row} x @param {Row | null} other @param {string | string[]} kinds @param {boolean} isSource */
  function sideValues(x, other, kinds, isSource) {
    /** @type {Row[]} */
    const lines = [];
    /** @param {string} k */
    const has = function (k) { return kinds.indexOf(k) >= 0; };
    // nothing in a field: no button — unless it's locked with nothing in it (yellow: it would copy that nothing)
    const add = /** @param {string} id @param {string} label @param {unknown} text @param {string} [status] */ function (id, label, text, status) { lines.push({ id: id, label: label, text: text == null ? "" : String(text), status: status || "pass" }); };
    // grey: what comes with the item's match, not copied as it is (only an edited, locked field is)
    /** @param {string} f */
    const mine = function (f) { return (x.locked || []).indexOf(f) >= 0; };
    if (has("match") || has("missing") || has("grouping")) {
      if (x.summary_text) add("summary", T("Description"), x.summary_text, mine("summary") ? "pass" : "grey");
    }
    if (has("edits")) {
      let fields = (x.locked || []).filter(function (/** @type {string} */ f) { return !isSource || !other || !other.locked || other.locked.indexOf(f) < 0 || String(x.fields[f]) !== String((other.fields || {})[f]); });
      // (each its own button already: collections, the edition, the description)
      fields = fields.filter(function (/** @type {string} */ f) {
        return !(has("collections") && f === "collection") && !(has("editions") && f === "editionTitle") && !(f === "summary" && (has("match") || has("missing") || has("grouping")));
      });
      fields.forEach(function (/** @type {string} */ f) { const v = fieldValue(x, f); add("f:" + f, fieldName(f), v || T("Locked, with nothing in it: Plex’s agents can’t fill it in either."), v ? "pass" : "warn"); });
    }
    // the source: the other's edits it doesn't have — what it has there instead comes from its match
    if (has("edits") && isSource && other) (other.locked || []).filter(function (/** @type {string} */ f) { return !mine(f) && !(has("collections") && f === "collection"); }).forEach(function (/** @type {string} */ f) {
      const v = fieldValue(x, f);
      if (v) add("f:" + f, fieldName(f), v, "grey");
    });
    if (has("art")) add("art", T("Poster"), x.art.length ? (isSource ? T("Poster chosen by hand") : T("Poster: chosen by hand, replaced")) : (isSource ? T("Plex’s own poster") : T("Poster: replaced")));
    if (has("collections") && (x.collections.length || !isSource)) add("collections", T("Collections"), x.collections.join(", ") || "—");
    if (has("labels") && (x.labels.length || !isSource)) add("labels", T("Labels"), x.labels.join(", ") || "—");
    if (has("editions") && (x.edition || !isSource)) add("editions", T("Edition"), x.edition || "—");
    return lines;
  }
  // a Plex match, as something to look at: its entry on Plex (plex://), IMDb, TMDB or TheTVDB — else as it is.
  // ``type``: the item's (movie, show, season, episode): TMDB numbers its films and its series apart, so the same
  // number is a different page for each; an older agent's TV guid names the season and episode after the series
  /** @param {string} g @param {string} type */
  function guidLink(g, type) {
    let m, url = /** @type {string|null} */ (null), name = g;
    if ((m = /^plex:\/\/(movie|show|season|episode|artist|album|track)\/([0-9a-f]+)/i.exec(g))) {
      // (its public page, watch.plex.tv, once looked up: pointing at it shows what it is — matchPeek)
      url = "https://app.plex.tv/desktop/#!/provider/tv.plex.provider.discover/details?key=" + encodeURIComponent("/library/metadata/" + m[2]);
      return '<a class="ssguid" href="' + esc(url) + '" target="_blank" rel="noopener" data-guid="' + esc(g) + '">' + esc(g) + "</a>";
    } else if ((m = /(?:imdb):\/\/(tt\d+)/i.exec(g))) { url = "https://www.imdb.com/title/" + m[1] + "/"; name = "IMDb " + m[1]; }
    else if ((m = /(?:themoviedb|tmdb):\/\/(\d+)(?:\/(\d+)(?:\/(\d+))?)?/i.exec(g))) {
      const tv = m[2] != null || ["show", "season", "episode"].indexOf(type || "") >= 0;
      url = "https://www.themoviedb.org/" + (tv ? "tv/" : "movie/") + m[1] + (m[2] != null ? "/season/" + m[2] + (m[3] != null ? "/episode/" + m[3] : "") : "");
      name = "TMDB " + m[1];
    } else if ((m = /(?:thetvdb|tvdb):\/\/(\d+)/i.exec(g))) { url = "https://thetvdb.com/dereferrer/series/" + m[1]; name = "TheTVDB " + m[1]; }
    return url ? '<a href="' + esc(url) + '" target="_blank" rel="noopener">' + esc(name) + '</a> <span class="mono muted">' + esc(g) + "</span>" : '<span class="mono">' + esc(g) + "</span>";
  }
  /** @param {Row} x @param {string} f */
  function fieldValue(x, f) {
    if (!x) return "";
    return x.fields && x.fields[f] != null ? String(x.fields[f]) : x.tags && x.tags[f] ? x.tags[f].join(", ") : "";
  }
  // a field's value on a side that has no button for it (the other side's opened): what it has there, if anything
  /** @param {Row} x @param {string} id */
  function sideValueOf(x, id) {
    if (!x) return "";
    if (id === "summary") return x.summary_text || "";
    if (id === "match") return x.matched ? x.guid || "" : "";
    if (id.indexOf("f:") === 0) return fieldValue(x, id.slice(2));
    if (id === "collections") return (x.collections || []).join(", ");
    if (id === "labels") return (x.labels || []).join(", ");
    if (id === "editions") return x.edition || "";
    return "";
  }
  // the row's files numbered: File 1, File 2… over both sides (fidx: name -> n); a chip per file on a card,
  // green when the other side has the file too, yellow when only this side does — or, with ``explain`` (a tool's
  // comparison card), grey (green: the files of the record kept, ``x.own``), each opening to what happens to the file
  // (explain(file, "own" | "gains")) and named for it: Original File n (the kept record's own), Imported File n (the rest)
  /** @param {Row} x @param {string[]} otherNames @param {Row} fidx @param {string} act @param {string | null | undefined} openId @param {((f: string, how: string) => string) | null} explain */
  function fileChips(x, otherNames, fidx, act, openId, explain) {
    return (x.files || []).map(function (/** @type {string} */ f) {
      const n = fidx[f], id = "file:" + n, on = openId === id, both = otherNames.indexOf(f) >= 0;
      return chipButton({ status: explain ? (x.own ? "pass" : "grey") : both ? "pass" : "warn", on: on, attrs: act + ' data-f="' + id + '"', title: f,
        label: !explain ? T("File {n}", { n: n }) : x.own ? T("Original File {n}", { n: n }) : T("Imported File {n}", { n: n }) });
    }).join("") + (x.gains || []).map(function (/** @type {string} */ f) {  // files it would gain (greyed: what the record looks like after)
      const n = fidx[f], id = "file:" + n, on = openId === id;
      return chipButton({ status: "grey", on: on, attrs: act + ' data-f="' + id + '"', title: T("{file} — joins this record as a version", { file: f }), label: explain ? T("Imported File {n}", { n: n }) : T("File {n}", { n: n }) });
    }).join("");
  }
  // ``slots``: true on a comparison card's side — CHIP_SLOT and SHOWN_SLOT left in its chips' row and under it, where
  // cmpRow puts the side's checks (another tool's red ones, cmpBlocks) among its own chips
  /** @param {Row} x @param {Row | null} other @param {string} server @param {boolean} isSource @param {string | string[]} kinds @param {string} act @param {string | null | undefined} openId @param {Row[] | null} tags @param {Row | null} fidx @param {string[] | null} otherNames @param {((f: string, how: string) => string) | null} explain @param {boolean} slots */
  function syncSide(x, other, server, isSource, kinds, act, openId, tags, fidx, otherNames, explain, slots) {
    if (!x) return '<div class="sscard"><div class="det">' + H("Not on this server.") + "</div></div>";
    // the Plex checks on this record (libhealth): its versions named for different films, say — data that looks bad
    // (an empty locked field is its own orange chip above: not said twice)
    const tagHtml = (tags || []).filter(function (/** @type {Row} */ t) { return t.id !== "locked_empty"; }).map(function (/** @type {Row} */ t) { return '<div class="det"><span title="' + esc(msg(t.text)) + '">' + badge("warn", T("Looks wrong")) + " " + esc(msg(t.text)) + "</span></div>"; }).join("");
    const poster = sidePoster();
    const lines = sideValues(x, other, kinds, isSource); let chipsHtml = "", shown = "";
    // its match: a button when the two are matched differently, its entry shown (a link to it) when pressed
    // its match: only when that's what differs (a button: a change); else nothing — the poster's border says unmatched
    let facts = "";
    if (kinds.indexOf("match") >= 0) {
      const mon = openId === "match";
      facts = chipButton({ status: x.matched ? "pass" : "warn", on: mon, attrs: act + ' data-f="match"', label: x.matched ? T("Matched") : T("Unmatched") });
    }
    if (openId === "match") shown = '<div class="ssval">' + (x.matched && x.guid ? guidLink(x.guid, x.type) : esc(T("Not matched"))) + "</div>";
    lines.forEach(function (l) {
      const on = l.id === openId;
      chipsHtml += chipButton({ status: l.status, on: on, attrs: act + ' data-f="' + esc(l.id) + '"', label: l.label });
      if (on) shown = '<div class="ssval">' + esc(l.text) + "</div>";
    });
    chipsHtml += fileChips(x, otherNames || [], fidx || {}, act, openId, explain);
    if (openId && openId.indexOf("file:") === 0) {
      /** @param {string} f */
      const isFile = function (f) { return "file:" + (fidx || {})[f] === openId; };
      const fn = (x.files || []).filter(isFile)[0], fg = explain && !fn ? (x.gains || []).filter(isFile)[0] : null;
      if (fn || fg) shown = explain ? '<div class="ssval">' + explain(fn || fg, fn ? "own" : "gains") + '<div class="det mono">' + esc(fn || fg) + "</div></div>" : '<div class="ssval mono">' + esc(fn) + "</div>";
    }
    // (a file opened on another side that this one hasn't: nothing open here — only the same file pairs)
    if (openId && openId !== "match" && !shown) {  // opened on the other side: this side's value, to compare
      const v = sideValueOf(x, openId);
      if (v) shown = '<div class="ssval">' + esc(v) + "</div>";
    }
    return recordCard({ cls: isSource ? "src" : "", poster: poster, what: esc(x.label) + (x.year && String(x.label).indexOf("(" + x.year + ")") < 0 ? ' <span class="muted">(' + esc(x.year) + ")</span>" : ""),
      body: '<div class="sschips">' + facts + chipsHtml + (slots ? CHIP_SLOT : "") + "</div>" + shown + (slots ? SHOWN_SLOT : "") + tagHtml });
    function sidePoster() {   // its border says where the poster's from: chosen by hand (green), the match's (grey), unmatched (yellow)
      const pcls = (x.art || []).length ? " p-hand" : x.matched ? " p-match" : " p-warn";
      const ptip = (x.art || []).length ? T("Poster chosen by hand") : x.matched ? T("Poster from its match") : T("Unmatched: the poster isn’t from a match");
      // (``entry``: a side that is an entry of Plex's own, not yet a record here — its poster as Plex's metadata service has it)
      // (one that can't be fetched isn't a title with no poster: Plex gives it the entry's own once matched)
      if (x.entry) return imgOrNone("/api/match?image=1&guid=" + encodeURIComponent(x.entry), "ssposter" + pcls, ptip, T("No preview"));
      return imgOrNone(x.thumb ? "/api/poster?path=" + encodeURIComponent(x.thumb) + (server ? "&server=" + encodeURIComponent(server) : "") : "", "ssposter" + pcls, ptip);
    }
  }
  const CHIP_SLOT = "\u0001chips\u0001", SHOWN_SLOT = "\u0001shown\u0001";
  // The Library page's Health view: the content checks (libhealth.py) — file checks on the files as
  // inspected, Plex checks on how Plex has the items — each with its switch, and the items flagged
  // a view's data on its way: a bar that moves, not a word — how far it is where that's known (pg: {done, total}: a bar
  // that fills, with the count), else one that sweeps back and forth. Every waiting bar is this one.
  /** @param {string} text @param {Row} [pg] */
  function loadingBar(text, pg) {
    if (pg && pg.total) {
      const pct = Math.min(100, Math.round(100 * (pg.done || 0) / pg.total));
      return '<div class="loading"><div class="meter thin" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '" aria-label="' + esc(text || T("Loading")) + '"><div data-css="width:' + pct + '%"></div></div>' +
        '<div class="det">' + esc(text || T("Loading…")) + " " + H("{done} of {total} · {pct}%", { done: fmtNum(pg.done || 0), total: fmtNum(pg.total), pct: pct }) + "</div></div>";
    }
    return '<div class="loading"><div class="meter thin busy" role="progressbar" aria-busy="true" aria-label="' + esc(text || T("Loading")) + '"><div></div></div><div class="det">' + esc(text || T("Loading…")) + "</div></div>";
  }
  /** @type {Row} */
  const LH_OPEN = {};  // the issue chips opened on the Health view: "item key/check id" -> true
  /** @type {Record<string, number>} */
  const HEALTH_PAGES = { library: 1, filechecks: 1, plexchecks: 1, mirrorchecks: 1 };  // the pages that draw the Health view
  // each category's own page: where its checks are set (checksPage, every one of them)
  /** @type {Record<string, [string, string]>} */
  const CHECK_PAGES = { file: ["filechecks", "File Checks"], plex: ["plexchecks", "Plex Checks"], mirror: ["mirrorchecks", "Mirror Checks"] };
  // a check page's [path, name], by its category (one CHECK_PAGES names)
  /** @param {string} cat */
  function checkPage(cat) { const p = CHECK_PAGES[cat]; if (!p) throw new RangeError("no check page " + cat); return p; }
  /** @type {Record<string, string>} */
  const CHECK_TOOLS = { file: "files", plex: "server" };  // (the section of the Tools page whose tools a check page lists: TOOL_GROUPS)
  // a library's answer fetched (again): the one on the page kept while a newer one comes — the state's count names the
  // answer that's out (health_counts' rev: worked out again in the background as the data changes, or a scan finishes)
  const LH_NEXT = /** @type {Row} */ ({}), LH_ASKED = /** @type {Row} */ ({});
  /** @param {string} key @param {Row} rev */
  function healthFetch(key, rev) {
    if (LH_NEXT[key]) return;
    LH_NEXT[key] = 1;
    LH_ASKED[key] = rev;  // (asked once for each answer the state names: an answer newer than the state isn't asked for again)
    if (LIB.health[key] === undefined) LIB.health[key] = null;
    void api("/api/library/health?key=" + encodeURIComponent(key)).then(function (got) { LIB.health[key] = got; })
      .catch(function () { if (!LIB.health[key]) LIB.health[key] = { error: true }; })  // (said, with Try Again)
      .then(function () { delete LH_NEXT[key]; if (HEALTH_PAGES[page]) render(); });
  }
  // a check page whose findings are worked out in the background (Mirror Checks: libhealth.SOURCES): Scan / Scan Again, as
  // every tool's, for a library it can scan
  // Why findings (their check ids) can't be acted on now in library ``key`` — their action, Ignore, Bring Back: the source
  // whose checks they are (Mirror Checks) is scanning it, what was found being worked out again (the state's health_scans
  // "busy"; the server refuses them the same way, libhealth.scanning) — else "". busyAttr: a button's, disabled saying why
  /** @param {string} key @param {string[]} ids */
  function scanBusy(key, ids) {
    const sc = ST.health_scans || {}, cats = Object.keys(sc);
    for (const cat of cats) {
      const s = sc[cat];
      if ((s.busy || []).map(String).indexOf(String(key)) >= 0 && (ids || []).some(function (/** @type {string} */ id) { return (s.checks || []).indexOf(id) >= 0; }))
        return T("{page} is scanning this library: wait for it to finish.", { page: CHECK_PAGES[cat] ? toolTitle(checkPage(cat)[0]) : cat });
    }
    return "";
  }
  // Why a check's Fix can't be pressed now in library ``key``: a fix of it there is running or queued (checkfix.FixJob) — else ""
  /** @param {string} key @param {Row} check */
  function fixBusy(key, check) {
    /** @param {string} kind @param {Row} a */
    const mine = function (kind, a) { return kind === "fix" && String(a.library) === String(key) && a.check === check; };
    const j = ST.job;
    if ((j && (j.running || j.waiting) && mine(j.kind, { library: j.library, check: j.mode })) || (ST.queue || []).some(function (/** @type {Row} */ q) { return mine(q.kind, q.args || {}); }))
      return T("Being fixed now: its run is under way.");
    return "";
  }
  let LH_FIX_CONFIRM = /** @type {string|null} */ (null);  // "library:check" whose Fix all waits for a yes
  /** @param {string} why @param {string} tip */
  function busyAttr(why, tip) { return why ? ' disabled title="' + esc(why) + '"' : tip ? ' title="' + tip + '"' : ""; }
  /** @param {string} only @param {string} key */
  function lhScanBar(only, key) {
    const sc = (ST.health_scans || {})[only];
    if (!sc || (sc.libraries || []).map(String).indexOf(String(key)) < 0) return "";
    const at = (sc.at || {})[key], scanning = String(sc.running) === String(key);
    return scanButton({ attrs: 'data-act="lh-scan" data-key="' + esc(key) + '" data-cat="' + esc(only) + '"', disabled: !!sc.running, scanning: scanning, at: at });
    // (no bar of its own: a scan makes the page's count pending, and its placeholder — countBox — is the one bar shown)
  }
  // only: a check page's category ("file", "plex", "mirror"), drawn as every tool's page — its library tabs (tabs) and the
  // top (toolTop: what was found on their right, the checks as options under them, Scan for a category that scans); without,
  // the Library page's Health view
  // ---- A Shared Folder: the other libraries over the same files (the state's library.shared: servers.shared_folders) —
  // another server's, most often (Plex's Audiobooks and Audiobookshelf's), each server with metadata of its own
  /** @param {string} key @returns {Row[]} */
  function sharedOf(key) {
    const l = ((ST.library || {}).libraries || []).filter(function (/** @type {Row} */ x) { return String(x.key) === String(key); })[0];
    return (l && l.shared) || [];
  }
  /** @param {string} key */
  function sharedWith(key) {
    return sharedOf(key).map(function (o) { return T("{library} on {server}", { library: o.title, server: o.server }); }).join(", ");
  }
  /** @param {string} key */
  function sharedNote(key) {
    const others = sharedWith(key);
    return others ? '<div class="note">' + badge("info", T("Shared Folder")) + " " + H("The same files as {others}. Each server keeps its own metadata, posters and matches; what the file checks find is in the files themselves, the same for both.", { others: others }) + "</div>" : "";
  }
  /** @param {string} [only] @param {string} [tabs] */
  function libHealthView(only, tabs) {
    // (key: the library shown, chosen before its view is drawn)
    const key = /** @type {string} */ (LIB.key); let d = LIB.health[key]; const scanBar = only ? lhScanBar(only, key) : "", head = only ? toolTop({ tabs: tabs, scan: scanBar }) : "";
    // the page's count for the library (countOf: a check page's, or the Library page's own): until it's done, what was found
    // isn't counted — no stats, no counts by the checks, and on a check page the placeholder in place of the items, or, with
    // a partial count (the files still being inspected), above the items found so far
    const cnt = countOf(only ? checkPage(only)[0] : "library", key), ready = countDone(cnt), partial = !ready && cnt.s === "pending" && cnt.partial != null;
    d = healthGot();
    if (d && d.error) return head + '<p class="bad">' + H("The checks couldn’t be loaded.") + ' <button class="btn sm" type="button" data-act="lh-retry">' + H("Try Again") + "</button></p>";
    if (!d) return head + (ready || !only ? loadingBar(T("Running the checks…")) : countBox(cnt, function (k) { return 'data-act="lib-tab" data-key="' + esc(k) + '"'; }));
    // (a check page's category: its ⓘ on the Library page)
    /** @type {Row} */
    const cats = { file: T("What’s in each file, as inspected: its tracks."), plex: T("How Plex has each item."), mirror: T("Whether the two sites of a mirror hold the same files, and each Plex lists them.") };
    const dflt = ((ST.library_health_defaults || {}).checks) || {};
    const mig = d.migration ? '<div class="note">' + H("A folder of this library is on its way to a dataset of its own ({step}): <a href=\"/dataset\" data-nav>Child Dataset</a> carries on.", { step: d.migration.step }) + "</div>" : "";
    let out = (only ? "" : mig) + sharedNote(key);
    // the language the subtitle check wants: chosen beside it, from the languages the library's files hold
    const langSel = '<select class="sel sm" data-lhlang aria-label="' + H("Subtitle language") + '">' + (d.languages || []).map(function (/** @type {Row} */ l) {
      return '<option value="' + esc(l.code) + '"' + (l.code === d.language ? " selected" : "") + ">" + esc(l.name) + "</option>";
    }).join("") + "</select>";
    // the audio quality level: every codec's floor scaled alike
    /** @type {Row} */
    const LEVELS = { poor: T("Only clearly poor"), fair: T("Fair"), good: T("Good"), best: T("Transparent") };
    const qualSel = '<select class="sel sm" data-lhquality aria-label="' + H("Audio quality level") + '">' + Object.keys(LEVELS).map(function (k) {
      return '<option value="' + k + '"' + (k === d.audio_quality ? " selected" : "") + ">" + esc(LEVELS[k]) + "</option>";
    }).join("") + "</select>";
    // the findings held are every check's: the switches as they are now (the settings, not the answer's copy of them —
    // a switch flipped shows at once, with no new scan) decide what's shown and counted
    const chosen = (S.library_health || {}).checks || {}, onIds = /** @type {Row} */ ({}), parentOn = /** @type {Row} */ ({});
    Object.keys(d.checks).forEach(function (cat) { (d.checks[cat] || []).forEach(function (/** @type {Row} */ c) { c.on = chosen[c.id] !== undefined ? !!chosen[c.id] : dflt[c.id] !== undefined ? dflt[c.id] : !!c.on; parentOn[c.id] = c.on; }); });
    Object.keys(d.checks).forEach(function (cat) { (d.checks[cat] || []).forEach(function (/** @type {Row} */ c) { onIds[c.id] = c.on && (!c.of || !!parentOn[c.of]); }); });
    // every item of the library: the ones flagged (by the checks switched on — and, on a check page, that page's) first,
    // then the ones with nothing flagged, each said so
    /** @type {Row} */
    const catOf = {};
    Object.keys(d.checks).forEach(function (cat) { (d.checks[cat] || []).forEach(function (/** @type {Row} */ c) { catOf[c.id] = cat; }); });
    // on the Library page, File Checks' and Plex Checks' chips shown or not as a tool's are (page_<page>: on unless turned off)
    const pageOn = /** @type {Row} */ ({}), catCounts = /** @type {Row} */ ({});  // (and the items each check page flags, its findings ignored left out)
    Object.keys(CHECK_PAGES).forEach(function (cat) { pageOn[cat] = chosen["page_" + checkPage(cat)[0]] !== false; catCounts[cat] = 0; });
    (d.items || []).forEach(function (/** @type {Row} */ it) {
      Object.keys(catCounts).forEach(function (cat) { if (it.results.some(function (/** @type {Row} */ r) { return onIds[r.id] && catOf[r.id] === cat && !r.ignored; })) catCounts[cat]++; });
    });
    let shownItems = (d.items || []).map(function (/** @type {Row} */ it) {
      return Object.assign({}, it, { results: it.results.filter(function (/** @type {Row} */ r) { return onIds[r.id] && (only ? catOf[r.id] === only : !CHECK_PAGES[catOf[r.id]] || pageOn[catOf[r.id]]); }) });
    });
    const flaggedItems = shownItems.filter(function (/** @type {Row} */ it) { return it.results.length; }).length;
    // a check page (only: one category) shows only what its checks found — the items with an orange chip or a grey one
    // (ignored), as a tool's page shows only its rows with something on them; every item is the Library page's
    if (only) shownItems = shownItems.filter(function (/** @type {Row} */ it) { return it.results.length; });
    /** @type {Row} */
    const counts = {};
    shownItems.forEach(function (/** @type {Row} */ it) { it.results.forEach(function (/** @type {Row} */ r) { if (!r.ignored) counts[r.id] = (counts[r.id] || 0) + 1; }); });
    // the Library page: every tool a line of its own, File Checks and Plex Checks among them — its name a link to its page,
    // how many items it flags, and Hide or Show: its chips shown here or not, a view and nothing more (no box, which would
    // read as a setting). The checks themselves are set on their own pages and nowhere else: never their switches here,
    // nor the subtitle language or the quality level
    /** @type {Row} */
    const allCounts = {};  // (each tool's items whether its chips are shown or not, its findings ignored left out)
    (d.items || []).forEach(function (/** @type {Row} */ it) {
      /** @type {Row} */
      const seen = {};
      it.results.forEach(function (/** @type {Row} */ r) { if (!r.ignored && !seen[r.id]) { seen[r.id] = 1; allCounts[r.id] = (allCounts[r.id] || 0) + 1; } });
    });
    // (each line's number once its page's count for the library is done — countChip's placeholder until then)
    const toolLine = /** @param {string} id @param {boolean} on @param {string} href @param {string} name @param {string} help @param {number} n @param {boolean} [bad] */ function (id, on, href, name, help, n, bad) {
      const pc = countOf(href.replace(/^\//, "").replace(/[#?].*$/, ""), key);
      return '<div class="chk lhchk lhtool' + (on ? "" : " lhhidden") + '">' + info(help, name) +
        '<button class="btn sm" type="button" data-act="lh-show" data-id="' + esc(id) + '" data-on="' + (on ? "0" : "1") + '" aria-pressed="' + !on + '" aria-label="' + (on ? H("Hide {tool}", { tool: name }) : H("Show {tool}", { tool: name })) + '">' +
        (on ? H("Hide") : H("Show")) + "</button>" + '<a href="' + esc(href) + '" data-nav>' + esc(name) + "</a>" +
        (!countDone(pc) ? countChip(pc, bad) : bad ? statChip("fail", fmtNum(n), T("Some checks couldn’t run: this count leaves them out")) : badge(n ? "warn" : "pass", fmtNum(n))) + "</div>";
    };
    let checksHtml = only ? "" : (d.checks.tools || []).map(function (/** @type {Row} */ c) { return toolLine(c.id, c.on, c.link, msg(c.name), richText(msg(c.help)), allCounts[c.id] || 0); })
      .concat(Object.keys(CHECK_PAGES).map(function (cat) { const pg = checkPage(cat); return toolLine("page_" + pg[0], pageOn[cat], "/" + pg[0], T(pg[1]), esc(cats[cat]), catCounts[cat],
        ((d.unchecked || {})[cat] || []).some(function (/** @type {Row} */ u) { return (u.checks || []).some(function (/** @type {string} */ id) { return onIds[id]; }); })); })).join("");
    // the checks the category's last scan couldn't run (Mirror Checks: the other site's files while the link to its Plex
    // Cache is down), a group for each reason: a red chip on top, a link to where it's put right, and their counts red
    const unchecked = only ? (d.unchecked || {})[only] || [] : [], notRun = /** @type {Row} */ ({});
    unchecked.forEach(function (/** @type {Row} */ u) { (u.checks || []).forEach(function (/** @type {string} */ id) { notRun[id] = u; }); });
    if (only) checksHtml = [only].map(function (cat) {
      const all = d.checks[cat] || [], byId = /** @type {Row} */ ({});
      all.forEach(function (/** @type {Row} */ c) { byId[c.id] = c; });
      // (while the page's count is worked out again — a scan, a restart — each check keeps the number it had, its border turning)
    const again = !ready && !!cnt.last;
    /** @param {Row} c */
    const row = function (c) {
        const n = counts[c.id] || 0, sub = !!c.of;
        const rv = dflt[c.id] !== undefined && c.on !== dflt[c.id] ? ' <button type="button" class="revert" data-lhcheck-revert="' + c.id + '" title="' + H("Back to the default ({value})", { value: dflt[c.id] ? T("on") : T("off") }) + '">↺</button>' : "";
        const help = richText(msg(c.help)) + (c.link ? '<p><a href="' + esc(c.link) + '" target="_blank" rel="noopener">' + H("The research behind it ↗") + "</a></p>" : "");
        return optionRow({ sub: sub, help: help, title: msg(c.name), label: '<input type="checkbox" data-lhcheck="' + c.id + '"' + (c.on ? " checked" : "") + ">" + esc(msg(c.name)), revert: rv,
          chip: !ready && !again ? "" : sub ? (c.on && n ? badge("warn", fmtNum(n), again) : "") : c.on ? (notRun[c.id] ? statChip("fail", fmtNum(n), T("Not checked: {why}", { why: msg(notRun[c.id].why) })) : n ? badge("warn", fmtNum(n), again) : badge("pass", "0", again)) : "",
          more: (ready && c.fix && c.on && n ? fixAll(c, n) : "") + (c.tool ? openTool(c.tool) : "") +
          (c.id === "subtitles_language" ? '<div class="lhlang"><span>' + H("Language") + "</span>" + langSel +
            (d.language !== ((ST.library_health_defaults || {}).subtitle_language || "en") ? ' <button type="button" class="revert" data-lhlang-revert title="' + H("Back to the default ({value})", { value: "English" }) + '">↺</button>' : "") + "</div>" : "") +
          (c.id === "audio_low_bitrate" && c.on ? '<div class="lhlang"><span>' + H("Quality level") + "</span>" + qualSel +
            (d.audio_quality !== ((ST.library_health_defaults || {}).audio_quality || "poor") ? ' <button type="button" class="revert" data-lhquality-revert title="' + H("Back to the default ({value})", { value: LEVELS.poor }) + '">↺</button>' : "") + "</div>" : "") });
      };
      // a check's options (c.of) under it, only while it's on — on a check page, the check and its options one cell of the
      // options' grid (optionGrid: the tools' options' layout)
      const rows = all.filter(function (/** @type {Row} */ c) { return !c.of; }).map(function (/** @type {Row} */ c) {
        return row(c) + (c.on ? all.filter(function (/** @type {Row} */ o) { return o.of === c.id; }).map(row).join("") : "");
      });
      // the tools of the check page's section of the Tools page (TOOL_GROUPS: File Checks the Media File Tools', Plex Checks
      // the Media Server Tools'), each one line as a check is: what it does, what it has found to do here (its page's count,
      // red as its tab is: toolBad), and Open to fix it there
      // (a tool whose rows are all a check's findings — libhealth.CHECKS' "tool", "tool_rows" null: Unlink Files, Linked
      // file's — is that check's row, with Open under it: not a line of its own as well)
      const ofChecks = all.filter(function (/** @type {Row} */ c) { return c.tool_rows === null; }).map(function (/** @type {Row} */ c) { return c.tool; });  // (a tool only part of whose rows are a check's keeps its line)
      const tools = TOOLS.filter(function (t) { return t.group === CHECK_TOOLS[cat] && t.part === "fixes" && ofChecks.indexOf(t.page) < 0; }).map(function (t) {
        return optionRow({ help: esc(T(t.blurb)), title: T(t.card || t.name), label: icon(t.page) + esc(T(t.short || t.name)), chip: countChip(countOf(t.page, key), toolBad(t.page, key)),
          more: openTool(t.page) });
      });
      return optionGrid(rows.map(function (/** @type {string} */ r) { return '<div class="optcell">' + r + "</div>"; })) +
        (tools.length ? '<h3 class="subh">' + H("Fixes and changes") + "</h3>" + optionGrid(tools.map(function (r) { return '<div class="optcell">' + r + "</div>"; })) : "");
      /** @param {string} name */
      function openTool(name) {
        const t = toolOf(name);
        return t ? '<div class="det"><a class="btn sm" href="/' + t.page + '" data-nav>' + H("Open {tool}", { tool: T(t.short || t.name) }) + "</a></div>" : "";
      }
      // a check that can be put right (libhealth.CHECKS' "fix"): Fix all N on it, asked first as a tool's Apply is — what Fix
      // does and the backup it makes, then Yes, Do It or Cancel — the same route as each finding's Fix under its chip
      /** @param {Row} c @param {number} n */
      function fixAll(c, n) {
        const busy = fixBusy(key, c.id) || scanBusy(key, [c.id]);
        if (LH_FIX_CONFIRM === key + ":" + c.id && !busy) {
          return '<div class="det">' + esc(msg(c.fix)) + (plexBackupText() ? " " + plexBackupText() : "") + "</div>" +
            '<div class="row s-aic-gap12-wrap-mt10">' + askFirst(H("Fix {check} on all {n} items?", { check: msg(c.name), n: fmtNum(n) }),
              'data-act="lh-fix-all-yes" data-key="' + esc(key) + '" data-check="' + esc(c.id) + '"', 'data-act="lh-fix-all-no"') + "</div>";
        }
        return '<div class="det"><button class="btn sm" type="button" data-act="lh-fix-all" data-key="' + esc(key) + '" data-check="' + esc(c.id) + '"' +
          busyAttr(busy, esc(msg(c.fix))) + ">" + H("Fix All {n}", { n: fmtNum(n) }) + "</button></div>";
      }
    }).join("");
    if (only) {
      checkPageTop();
      if (!ready) { out += countBox(cnt, function (k) { return 'data-act="lib-tab" data-key="' + esc(k) + '"'; }); if (!partial) return out; }
    } else {
      healthChips();
    }
    if (!shownItems.length) return out + nothingFound();
    const hper = only ? cardsPer() : perPage();  // (a check page is a tool's page: the tools' page size)
    const hpages = { pages: pageRanges(shownItems.map(function (/** @type {Row} */ it) { return it.label; }), hper), total: shownItems.length };
    healthOffset();
    const hoff = LIB.healthOffset;
    shownItems = shownItems.slice(hoff, hoff + hper);
    // each item flagged as a record card — its poster, its name as Plex has it (title, year, edition) — with a chip per
    // issue on the right; a chip opened shows what the check found (the file concerned, when the item has several)
    out += '<div class="sshdr lhhdr"><div>' + H("Item") + "</div><div></div><div>" + H("Flagged") + "</div></div>";
    out += shownItems.map(function (/** @type {Row} */ it, /** @type {string} */ i) {
      const poster = imgOrNone(it.poster ? "/api/poster?path=" + encodeURIComponent(it.poster) : "", "ssposter");
      // one chip per check (an item flagged by the same check several times — nine files alike — says ×9), its findings under it
      let chipsHtml = "", shown = ""; let muted = 0; const byCheck = /** @type {Row} */ ({});
      /** @type {string[]} */
      const live = [];
      /** @type {string[]} */
      const order = [];
      it.results.forEach(function (/** @type {Row} */ r) {
        const ck = r.id + (r.ignored ? ":off" : "");
        if (!byCheck[ck]) { byCheck[ck] = []; order.push(ck); }
        byCheck[ck].push(r);
        if (r.ignored) muted++; else if (live.indexOf(r.id) < 0) live.push(r.id);
      });
      order.forEach(function (ck) {
        const rs = byCheck[ck], r = rs[0], id = i + "/" + ck, on = !!LH_OPEN[key + ":" + id];
        const name = ((d.checks[r.category] || []).filter(function (/** @type {Row} */ c) { return c.id === r.id; })[0] || {}).name;
        chipsHtml += chipButton({ status: r.ignored ? "grey" : "warn", on: on, attrs: 'data-act="lh-open" data-key="' + esc(key) + '" data-id="' + esc(id) + '"',
          title: r.ignored ? T("Ignored") : "", label: (name ? msg(name) : r.id) + (rs.length > 1 ? " ×" + rs.length : "") });
        if (on) rs.forEach(function (/** @type {Row} */ x) {
          shown += '<div class="ssval' + (x.ignored ? " muted" : "") + '">' + links(msg(x.text)) + (x.file && (it.files || []).length > 1 ? ' <span class="mono muted">' + esc(x.file) + "</span>" : "") +
            (x.lines || []).map(function (/** @type {Row} */ l) { return '<div class="det">' + links(msg(l)) + "</div>"; }).join("") +
            (x.link ? '<div class="det"><a href="' + esc(x.link) + '" data-nav>' + H("Open {tool}", { tool: x.link_name ? msg(x.link_name) : name ? msg(name) : r.id }) + "</a></div>" : "") + "</div>";
        });
        // what can be done about it (Mirror Checks' Scan Folder, a check's Fix), once under the chip, and when it was last asked for
        const ra = r.action;
        if (on && ra && !r.ignored) shown += '<div class="det"><button class="btn sm" type="button" data-act="lh-action" data-key="' + esc(key) + '" data-item="' + esc(it.key) + '" data-check="' + esc(r.id) + '"' +
          busyAttr(scanBusy(key, [r.id]) || (ra.fix ? fixBusy(key, r.id) : ""), ra.tip ? esc(msg(ra.tip)) : "") + ">" + esc(msg(ra.label)) + "</button>" + (ra.done_at ? " " + H("Asked {when}", { when: ago(ra.done_at) }) : "") + "</div>";
      });
      // ignored: the item's issues as they are now greyed out and kept so (a new kind of issue still warns); brought back on request
      const ignTip = H("Greys out this item’s issues as they are now, for good. A new kind of issue on it still shows as a warning."), backTip = H("Shows this item’s ignored issues as warnings again.");
      const acts = (live.length ? '<button class="btn sm" type="button" data-act="lh-ignore" data-key="' + esc(key) + '" data-item="' + esc(it.key) + '" data-ids="' + esc(live.join(",")) + '"' + busyAttr(scanBusy(key, live), ignTip) + ">" + H("Ignore") + "</button> " : "") +
        (muted ? '<button class="btn sm" type="button" data-act="lh-restore" data-key="' + esc(key) + '" data-item="' + esc(it.key) + '"' + busyAttr(scanBusy(key, it.results.filter(function (/** @type {Row} */ r) { return r.ignored; }).map(function (/** @type {Row} */ r) { return r.id; })), backTip) + ">" + H("Bring Back") + "</button>" : "");
      if (!it.results.length) chipsHtml = badge("pass", T("Nothing flagged"));
      // the item a check's Fix has in hand (checkfix.FixJob's current_id): said on it, as a tool's row is
      const hand = runInHand(function (/** @type {Row} */ j) { return j.kind === "fix" && String(j.library) === String(key); }, it.key);
      if (hand) chipsHtml = inHandBadge(hand) + chipsHtml;
      const rid = recordId(key, it.key);
      return '<div class="ssitem lhitem' + (live.length ? "" : " lhquiet") + (REVEAL && REVEAL.id === rid ? " revealed" : "") + '" id="' + esc(rid) + '">' + recordCard({ poster: poster, what: esc(it.label), body: '<div class="lhacts">' + acts + "</div>" }) +
        '<div class="ssarrow"></div><div class="lhflags"><div class="sschips">' + chipsHtml + "</div>" + shown + "</div></div>";
    }).join("");
    out += pager(hpages, hoff, hper, 'data-act="lh-page"');
    if ((d.items || []).length < (d.total || 0)) out += '<p class="muted">' + H("The first {n} shown.", { n: fmtNum(d.items.length) }) + "</p>";
    return out;
    function healthChips() {   // the Library page: what was found, as chips, then every tool a line of its own
      // what was found, as chips — the tools' pages' (toolStats): the items checked, those with something shown here (each
      // once), those with nothing, then those with more than one issue, the files not inspected yet and the items' pages read
      const live = shownItems.filter(function (/** @type {Row} */ it) { return it.results.some(function (/** @type {Row} */ r) { return !r.ignored; }); });
      const multi = live.filter(function (/** @type {Row} */ it) { const ids = /** @type {Row} */ ({}); it.results.forEach(function (/** @type {Row} */ r) { if (!r.ignored) ids[r.id] = 1; }); return Object.keys(ids).length > 1; }).length;
      const checked = d.checked || 0, extra = [];
      if (multi) extra.push(statChip("grey", P(multi, "{n} item with more than one issue", "{n} items with more than one issue", { n: fmtNum(multi) })));
      if (d.unread) extra.push(statChip("grey", P(d.unread, "{n} file not inspected yet", "{n} files not inspected yet", { n: fmtNum(d.unread) }), T("Files the inspector hasn’t read yet: their tracks aren’t checked until it has.")));
      if (d.pages_read != null) extra.push(statChip("grey", T("{n} items’ pages read", { n: fmtNum(d.pages_read) }), T("The locked-field check needs them: they’re read after the records, and again as items change.")));
      out += ready ? libStats({ read: checked, readText: P(checked, "{n} item read", "{n} items read", { n: fmtNum(checked) }), issues: live.length,
        passNow: checked - flaggedItems - (d.total || 0) + (d.items || []).length, extra: extra }) : countBox(cnt);
      out += '<div class="lhtools">' + checksHtml + "</div>";
    }
    function checkPageTop() {   // a check page: what was found, as on every tool's page, and what its source says
      // what was found, as on every tool's page: the items read, those flagged by this page's checks as they're set, and
      // with every check of the page on (each item once, whatever its chips)
      // (an item whose findings are all ignored isn't an issue — as the tab's count — nor does it pass)
      const total = (d.items || []).length, failAll = (d.items || []).filter(function (/** @type {Row} */ it) { return it.results.some(function (/** @type {Row} */ r) { return catOf[r.id] === only; }); }).length;
      const issues = shownItems.filter(function (/** @type {Row} */ it) { return it.results.some(function (/** @type {Row} */ r) { return !r.ignored; }); }).length;
      out += mig + toolTop({ tabs: tabs, options: checksHtml, scan: scanBar, stats: ready && { read: total, readText: P(total, "{n} item read", "{n} items read", { n: fmtNum(total) }), issues: issues,
        passNow: total - flaggedItems, passAll: total - failAll,
        extra: unchecked.map(function (/** @type {Row} */ u) {
          return u.link ? '<a class="badge b-fail" href="' + esc(u.link) + '" data-nav title="' + esc(unlinked(msg(u.why))) + '">' + esc(msg(u.label)) + "</a>" : statChip("fail", msg(u.label), msg(u.why));
        }).concat(d.unread ? [statChip("grey", P(d.unread, "{n} file not inspected yet", "{n} files not inspected yet", { n: fmtNum(d.unread) }), T("Files the inspector hasn’t read yet: their tracks aren’t checked until it has."))] : []) } });
      // what the category's source says above its findings (Mirror Checks: the link not healthy, the library held, what
      // couldn't be compared): a warning boxed, the rest as a line
      out += ((d.notes || {})[only || ""] || []).map(function (/** @type {Row} */ n) {
        return n.status === "warn" ? '<div class="note warnbox">' + links(msg(n.text)) + "</div>" : '<p class="muted">' + links(msg(n.text)) + "</p>";
      }).join("");
    }
    function healthGot() {   // the library's answer: fetched (again) when there's none, or the state names a newer one
      const hcNow = (ST.health_counts || {})[key];
      if (d === undefined) healthFetch(key, hcNow && hcNow.rev);
      else if (d && d.rev && hcNow && hcNow.rev && !hcNow.stale && hcNow.rev !== d.rev && hcNow.rev !== LH_ASKED[key]) healthFetch(key, hcNow.rev);
      return LIB.health[key];
    }
    function nothingFound() {   // no item to list: nothing found, or no items yet
      return (partial && only ? "" : '<p class="muted">' + (only && (d.items || []).length ? badge("pass", T("Nothing found")) + " " + H("No item has anything these checks flag.") : H("No items in this library yet.")) + "</p>");
    }
    function healthOffset() {   // the page of the list open: the one holding a record a link points to, else as it was
      if (REVEAL && String(REVEAL.lib) === String(key)) {  // (a link to a record: the page of the list that holds it)
        const at = shownItems.map(function (/** @type {Row} */ it) { return String(it.key); }).indexOf(String(REVEAL.rk));
        if (at >= 0) LIB.healthOffset = Math.floor(at / hper) * hper;
      }
      if (LIB.healthOffset >= shownItems.length) LIB.healthOffset = 0;
    }
  }
  function pageLibrary() {
    const libs = ((ST.library || {}).libraries || []).filter(function (/** @type {Row} */ l) { return l.kind; });
    // the settings changed (an optimizer choice, say): the checks and estimates are fetched again —
    // they're worked out from the settings, never kept past a change
    if (LIB.rev !== ST.settings_rev) {
      if (LIB.rev !== null) {
        LIB.at = 0;
        Object.keys(LIB.detail).forEach(function (p) { if (p !== LIB.open) delete LIB.detail[p]; });
        if (LIB.open) libDetailFetch(LIB.open);  // (shown as it was until the new one is in: no flicker)
      }
      LIB.rev = ST.settings_rev;
    }
    if (!LIB.key || !libs.some(function (/** @type {Row} */ l) { return String(l.key) === String(LIB.key); })) LIB.key = libs.length ? String(libs[0].key) : null;
    libFetch();
    libAutoDrive();
    const lj = LIB.key ? libJob(LIB.key) : /** @type {Row} */ ({}), job = lj.running || lj.paused ? lj : null;
    if (lj.running) LIB.inspecting = true;
    else if (LIB.inspecting) { LIB.inspecting = false; libFetch(true); }  // just finished (or paused): the files as they are now
    // an inspection that ended since the files were fetched (even one that began and ended between two refreshes): fetched again
    if (lj.finished && LIB.data && LIB.data.library === LIB.key && LIB.finishedSeen[LIB.key || ""] !== lj.finished) libFetch(true);
    // one button: Pause while inspecting, Resume when paused, otherwise inspect every file again
    const btn = !LIB.key ? "" : lj.running ? '<button class="btn" type="button" data-act="lib-survey" data-how="pause">' + H("Pause") + "</button>"
      : lj.paused ? '<button class="btn" type="button" data-act="lib-survey" data-how="resume">' + H("Resume") + "</button>"
      : '<button class="btn" type="button" data-act="lib-survey" data-how="again">' + H("Inspect Files Again") + "</button>";
    if (LIB.view !== "caching") LIB.view = "health";
    let out = top(T("Library"), LIB.view === "health" ? H("The content itself: what’s in each file, and how Plex has each item. Each check can be turned off.")
      : H("What’s where in each file — its start, the video, and the metadata at its end — the blocks they land on, and what caching keeps of it.") +
      " " + H("Files are inspected when the page opens: only ones new or changed since."), LIB.view !== "caching" ? "" : btn);
    out += '<div class="stack"><section class="card">';
    if (!LIB.key) {  // (until the first scan: Plex's libraries are still being read)
      const plexSet = serverSet();
      const lib0 = ST.library || {};
      return out + '<p class="muted">' + (lib0.error ? esc(lib0.error) : lib0.scanning || plexSet ? H("Reading your libraries from {server}…")
        : H("No libraries yet. Connect {server} in <a href=\"/system\" data-nav>System</a>.")) + "</p></section></div>";
    }
    out += '<div class="lctl"><div class="seg small strong" role="tablist" aria-label="' + H("Library") + '">' + libs.map(function (/** @type {Row} */ l) {
      return '<button role="tab" type="button" aria-selected="' + (String(l.key) === String(LIB.key)) + '" data-act="lib-tab" data-key="' + esc(l.key) + '">' + libIcon(l.key) + esc(l.title) + "</button>";
    }).join("") + "</div>" +
      // the views: the content checks, and caching health (the files' blocks)
      '<div class="seg small" role="tablist" aria-label="' + H("View") + '">' + [["health", T("Health")], ["caching", T("Caching")]].map(function (v) {
        return '<button role="tab" type="button" aria-selected="' + (LIB.view === v[0]) + '" data-act="lib-view" data-view="' + v[0] + '">' + esc(v[1]) + "</button>";
      }).join("") + "</div></div>";
    if (LIB.view === "health") return out + libHealthView() + "</section></div>";
    const d = LIB.data && LIB.data.library === LIB.key ? LIB.data : null;
    // while inspecting (or waiting to): a progress bar
    if (job) {
      inspectBar(job);
    }
    // the legend with the search after it (taking the room the legend's last line leaves), kept at the
    // top of the window while the files scroll under it, with the table's column names
    out += "<!--lsummary-->" + '<div class="lstick">' + libLegend('<input type="search" id="lib-q" class="lsearch" placeholder="' + esc(T("Find a title")) + '" value="' + esc(LIB.q) + '">') + "</div>";
    if (!d) return out + "</section></div>";
    out = out.replace("<!--lsummary-->", libSummary(d.summary));
    if (!d.files.length) return out + '<p class="muted">' + H("No files.") + "</p></section></div>";
    /** @param {Row} x */
    const key = function (x) { return x.label; };
    out += '<div class="tbl-wrap lfwrap"><table class="tbl lfiles"><thead><tr><th scope="col"><span class="sr-only">' + H("Status") + '</span></th><th scope="col">' + H("File") + '</th><th scope="col">' + H("Size") +
      '</th><th scope="col" class="s-w60p">' + H("Blocks always cached: the start · the end") + "</th></tr></thead><tbody>";
    /** @type {string | null} */
    let openHere = null;
    d.files.forEach(function (/** @type {Row} */ f, /** @type {number} */ i) {
      const first = i === 0 || key(d.files[i - 1]) !== key(f); let span = 1;
      if (first) while (i + span < d.files.length && key(d.files[i + span]) === key(f)) span++;
      const more = i + 1 < d.files.length && key(d.files[i + 1]) === key(f);
      const name = (first ? '<div class="what">' + esc(f.label) + "</div>" : "") + (span > 1 || !first ? '<div class="det mono">' + esc(f.file.split("/").pop()) + "</div>" : "");
      out += '<tr class="lrow' + (more ? " ingrp" : "") + (LIB.open === f.file ? " open" : "") + '" data-act="lib-open" data-file="' + esc(f.file) + '">' +
        (first ? "<td" + (span > 1 ? ' rowspan="' + span + '"' : "") + ">" + posterImg(f.poster) + "</td>" : "") +
        '<td class="s-minw200">' + name + '</td><td class="nw">' + esc(fmtBytesShort(f.size)) + (f.health ? '<div class="det">' + healthBadge(f.health) + "</div>" : "") +
        "</td><td>" + libBlocks(f, false, f.file) + "</td></tr>";
      if (LIB.open === f.file) openHere = f.file;
      if (openHere && !more) { out += '<tr class="ldrow"><td colspan="4">' + libDetail(openHere) + "</td></tr>"; openHere = null; }
    });
    out += "</tbody></table></div>";
    out += pager(d, d.offset, perPage(), 'data-act="lib-page"');
    return out + "</section></div>";
    /** @param {Row} at */
    function inspectBar(at) {   // while inspecting (or waiting to): a progress bar
      const pct = at.total ? Math.round(100 * (at.done || 0) / at.total) : 0;
      out += '<div class="linspect"><div class="meter" role="progressbar" aria-label="' + esc(T("Progress")) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '"><div data-css="width:' + pct + '%"></div></div>' +
        '<div class="det">' + (at.paused ? H("Inspecting paused: {done} of {total} files", { done: fmtNum(at.done || 0), total: fmtNum(at.total || 0) })
          : H("Inspecting files: {done} of {total}", { done: fmtNum(at.done || 0), total: fmtNum(at.total || 0) })) + "</div></div>";
    }
  }
  let libTyping = /** @type {number|undefined} */ (undefined);
  document.addEventListener("input", /** @param {On<Event>} e */ function (e) {
    if (!e.target || e.target.id !== "lib-q") return;
    clearTimeout(libTyping);
    libTyping = setTimeout(function () { LIB.q = e.target.value.trim(); LIB.offset = 0; LIB.open = null; libFetch(true); }, 250);
  });

  function pageSsd() {
    const c = ST.cache || {}, pools = ST.zfs.pools || {}, names = Object.keys(pools).filter(function (k) { return pools[k]; });
    let out = top(T("SSD Cache"), H("Caching is planned around an SSD cache (L2ARC) on the media pool. Here’s what you have, and how big it needs to be."), "");
    out += modeLegend();
    out += '<div class="stack">';
    // ---- what's there
    const rows = names.map(function (k) {
      const p = pools[k];
      return "<tr><td class=\"mono\">" + esc(p.name || k) + "</td><td>" + (p.l2_online ? badge("pass", P(p.l2_online, "{n} device", "{n} devices")) : p.cache_devices ? badge("warn", T("Not ONLINE")) : badge("info", T("None"))) +
        '</td><td class="nw">' + (p.l2_total ? esc(fmtBytes(p.l2_total)) : "—") + "</td></tr>";
    }).join("");
    const arc = ST.zfs.arc;
    out += '<section class="card"><h2>' + H("L2ARC on Your Media Pools") + "</h2>" +
      (rows ? '<div class="tbl-wrap"><table class="tbl mid"><thead><tr><th scope="col">' + H("Pool") + '</th><th scope="col">' + H("Cache devices") + '</th><th scope="col">' + H("Size") + "</th></tr></thead><tbody>" + rows + "</tbody></table></div>"
        : '<p class="muted">' + (ST.pending || ST.checking ? H("Checking the pools…") : ST.l2arc === "unknown" ? H("Couldn’t check the pools yet. <a href=\"/system\" data-nav>Connect TrueNAS in System</a> to see them.") : H("No media pools found yet.")) + "</p>") +
      (arc && arc.l2_present ? '<p class="muted s-fs13-m10-0-0">' + H("L2ARC (SSD cache): {used} of {total} filled", { used: fmtBytes(arc.l2_asize), total: fmtBytes(ST.zfs.l2_total || arc.l2_size || 0) }) + "</p>" : "") +
      (ST.l2arc === "absent" && !c.no_l2arc && !ST.pending ? '<div class="note">' + howtoH("truenas.add_l2arc_vdev") + "</div>" : "") +
      '<div class="s-mt14">' + setRow("general_no_l2arc") + "</div>" +
      "</section>";
    out += l2arcSettingsCard();
    // ---- how big
    out += '<section class="card"><h2>' + H("L2ARC Sizing Estimator") + "</h2>" +
      '<p class="help s-m4-0-0">' + H("How much cache it takes to keep every library’s lead-ins in the Lead-in Cache — on the SSD with an L2ARC, in RAM without one. Libraries without a warm-up need less. " +
        "Try a different lead-in length per library below to see what it would need — the <strong>Target</strong> column follows. These sliders are only a what-if: they don’t change your settings (lead-in length is set per library in <a href=\"/caching#leadin\" data-nav>Caching → Lead-in Cache</a>), and they start from the default lengths each time this page opens. All the way down is one record.") + "</p>" +
      estimatorSliders() +
      sizingControls() + estimateHtml() + sizingHtml(true) + sizingAdvanced() + "</section>";
    out += "</div>";
    return out;
  }

  // Prefetch's choices per library (see dionysus/prefetch.py): the same ladder for every kind,
  // in the library's own words.
  /** @type {Row} */
  const PF_NAMES = {
    tv: { off: T("Don’t prefetch"), none: T("Nothing"), next: T("Next episode"), rest: T("Rest of the season"), whole: T("Whole season"), next_group: T("Next season"),
      all_groups: T("All seasons of the show"), library: T("Every show in the library") },
    music: { off: T("Don’t prefetch"), none: T("Nothing"), next: T("Next track"), rest: T("Rest of the album"), whole: T("Whole album"),
      all_groups: T("All the artist’s albums"), library: T("All music in the library") },
    books: { off: T("Don’t prefetch"), none: T("Nothing"), next: T("Next chapter"), rest: T("Rest of the book"), whole: T("Whole book"), next_group: T("Next book"),
      all_groups: T("All the author’s books"), library: T("Every book in the library") },
    movies: { off: T("Don’t prefetch"), none: T("Nothing"), next: T("Next movie in the collection"), rest: T("Rest of the collection"), whole: T("Whole collection"),
      library: T("Every movie in the library") },
    podcasts: { off: T("Don’t prefetch"), none: T("Nothing"), next: T("Next episode"), rest: T("The podcast’s later episodes"), whole: T("Every episode of the podcast"),
      library: T("Every podcast in the library") }
  };
  /** @type {Row} */
  const PF_KIND = { tv: T("TV"), music: T("music"), books: T("audiobooks"), movies: T("movies"), podcasts: T("podcasts") };
  const PF_START = ["off", "next", "rest", "whole", "next_group", "all_groups", "library"], PF_END = ["none", "next", "rest"];
  // How each choice is read: what's needed soon straight into RAM, what's needed later to the SSD
  // (in the background, at the L2ARC pacing). The notes say so in each dropdown.
  const PF_NOTES = {
    start: { next: T("Straight away, into RAM"), rest: T("Straight away, into RAM"), whole: T("To the SSD, in the background"),
      next_group: T("To the SSD, in the background"), all_groups: T("To the SSD, in the background"), library: T("To the SSD, in the background") },
    end: { next: T("Straight away, into RAM"), rest: T("The next one into RAM; the rest to the SSD, in the background") }
  };
  const PF_END_AT = [{ value: "80", label: T("At 80% watched") }, { value: "90", label: T("At 90% watched"), note: T("About when {server} marks it watched"), isDefault: true }];
  /** @param {string} key @param {string} field */
  function libChoice(key, field) {
    const libs = S.nextepisode.libraries || {}, c = (libs[key] || libs["*"] || {})[field];
    return c || (field === "end_at" ? "90" : "default");
  }
  // All the way down (0) is the least: each file's metadata (its start through 60% of a record of video, and its end).
  /** @type {Record<string, number[]>} */
  const SEC_LIMITS = { movie: [0, 180], tv: [0, 180], audio: [0, 60] };
  /** @param {string} n @param {string} [unit] */
  function secText(n, unit) { return Number(n) === 0 ? T("Metadata only") : n + " " + (unit || "s"); }
  const WARM_NAMES = { none: T("No warm-up"), boot: T("At boot only"), twice_monthly: T("At boot + twice monthly"), weekly: T("At boot + weekly"),
    twice_weekly: T("At boot + twice weekly"), daily: T("At boot + daily") };
  const WARM_ORDER = ["none", "boot", "twice_monthly", "weekly", "twice_weekly", "daily"];
  const WARM_TIMED = ["twice_monthly", "weekly", "twice_weekly", "daily"];
  /** @type {Record<string, string>} */
  const WARM_KIND = { movies: "movie", tv: "tv", music: "audio", books: "audio", podcasts: "audio" };
  /** @param {string} key @param {string} field */
  function warmChoice(key, field) { return ((S.warmup.libraries || {})[key] || {})[field]; }
  function cacheLibs() { return ((ST.library && ST.library.libraries) || []).filter(function (/** @type {Row} */ l) { return !l.excluded && l.kind; }); }
  /** @param {Row} l */
  function libKind(l) { return l.prefetch_kind || (l.kind === "movie" ? "movies" : l.kind === "tv" ? "tv" : "music"); }
  /** @param {Row} l @param {string} kind @param {string} [extra] */
  function libHead(l, kind, extra) {
    const k = PF_KIND[kind], says = l.title.toLowerCase().indexOf(k.toLowerCase()) >= 0;  // "Movies · movies": once is enough
    return '<div class="pflib-head">' + libIcon(l.key) + esc(l.title) + (says ? "" : ' <span class="muted">· ' + esc(k) + "</span>") + (extra || "") + "</div>";
  }

  const L2ARC_NOTE = H("What’s needed soon is read straight away, into RAM: RAM keeps one-off reads for hours at most. What’s needed later goes to the SSD: choices with the grey SSD icon need an L2ARC, " +
    "and read in the background at the L2ARC pacing, pausing for players, scrubs and busy disks (<a href=\"/ssd#l2arc-settings\" data-nav>SSD Cache → L2ARC Cache Settings</a>). " +
    "They don’t count against the RAM limit — they only pass through RAM on their way to the SSD — and never hold up the steps before them. Without an L2ARC they use the RAM default instead, and Health says so.");

  // ---- Lead-in Cache: a file's first seconds plus its index, per library — how long a lead-in
  // is, Warm-up (whole libraries on a schedule) and Prefetch (what's likely to play next).
  function leadInCard() {
    const noL2 = ST.l2arc === "absent";
    let out = '<section class="card" id="leadin"><div class="head"><h2>' + H("Lead-in Cache") + '</h2><span class="s-flex1"></span>' + guideBtn("leadin") + "</div>" +
      '<p class="lede">' + H("The first seconds of each file, plus its metadata, kept ready so anything you press play on starts instantly.") + "</p>" +
      guide("leadin", [
        [H("Lead-in length"), H("How many seconds of playback each lead-in holds, set per library and scaled by each file’s own bitrate, so a 4K remux gets more bytes than a 720p episode. " +
          "Its metadata is found from the file’s own layout and always included, read first — the seek index (MKV Cues, MP4 <span class=\"mono\">moov</span>), tags, subtitle fonts and cover art at the end (players read them all when they open a file), and at the start everything in front of the video, plus at least 60% of a record of video.")],
        [H("Warm-up"), H("Reads the lead-in of every movie, episode and track in a library onto the SSD cache (L2ARC): at boot, and if you like again twice a month (the 1st and 15th), weekly, twice weekly (the chosen day and three days later) or daily. " +
          "Press play on anything — especially titles nobody has watched in a while — and it starts at SSD speed. Large libraries on HDD pools gain the most. " +
          "Needs an L2ARC on the media pool, plus <span class=\"mono\">primarycache=all</span> and <span class=\"mono\">secondarycache=all</span> on the media dataset; Health checks all three. " +
          "If the lead-ins don’t fit the L2ARC, they’re shortened automatically (see <a href=\"/ssd\" data-nav>SSD Cache</a>).")],
        [H("Prefetch"), H("Once Now Playing Cache is done, reads the lead-ins of what’s likely to play next, in {server}’s own order (across seasons and any folder layout): " +
          "next episode · rest of the season · whole season · next season · all seasons · the whole library. Music and audiobooks use the same ladder for tracks and chapters, albums and books; movies follow their Plex collections. " +
          "Each step includes the ones before it, read in order. The season is that of what plays next: at the last episode of season 1, “Rest of the season” means season 2.")],
        [H("L2ARC and cooldown"), L2ARC_NOTE + " " + H("Nothing is read again within its cooldown (<a href=\"/caching#ram-only\" data-nav>RAM Only Settings</a>, or with an L2ARC <a href=\"/ssd#l2arc-settings\" data-nav>L2ARC Cache Settings</a>). Without an L2ARC, lead-ins stay in RAM within Prefetch’s RAM limit.")]]);
    if (unavailable("nextepisode")) out += unavailableNote("nextepisode", esc(unavailable("nextepisode")));
    // Warm-up's runs (what each library warms, and when, is chosen per library below)
    if (!noL2 && !unavailable("warmup")) {
      out += '<div class="cachegrp">';
      if (ST.l2arc === "unknown") out += '<div class="note">' + (ST.pending || ST.checking ? H("Checking whether the media pool has an L2ARC…") : H("Couldn’t confirm the media pool has an L2ARC. <a href=\"/system\" data-nav>Connect TrueNAS in System</a> to check.")) + "</div>";
      const scheds = ST.warmup.schedules || {};
      const used = Object.keys(scheds).map(function (k) { return scheds[k]; });
      const timed = used.filter(function (v) { return WARM_TIMED.indexOf(v) >= 0; }).length > 0;
      out += warmupStatus() + '<div class="grid s-mt0">' +
        '<div class="fld">' + setRow("warmup_time") + '<div class="help">' +
          (ST.warmup.next_run ? H("Next run {when}", { when: fmtIso(ST.warmup.next_run) }) : timed ? "" : H("Every library warms up at boot only.")) +
          (used.indexOf("twice_weekly") >= 0 ? " " + H("Twice weekly: this day and three days later.") : "") +
          (used.indexOf("twice_monthly") >= 0 ? " " + H("Twice monthly: the 1st and 15th.") : "") + "</div></div>" +
        '<div class="fld"><span class="lbl">' + H("Manual warm-up") + '</span><div class="acts s-mt0"><button type="button" class="btn" data-act="warmup-run"' + (ST.warmup.running ? " disabled" : "") +
        ">" + H("Run Now") + '</button></div><div class="help">' + (ST.warmup.last_run ? H("Last run {when}", { when: fmtIso(ST.warmup.last_run) }) : H("Hasn’t run yet")) + " · " +
        H("Full speed, every library with a warm-up.") + "</div></div>" +
        "</div>" + estimateHtml() + "</div>";
    }
    const libs = cacheLibs();
    if (!libs.length) return out + '<p class="muted">' + H("No libraries yet. Connect {server} in <a href=\"/system\" data-nav>System</a>.") + "</p></section>";
    out += '<div class="pflibs">' + libs.map(function (/** @type {Row} */ l) {
      const kind = libKind(l), names = PF_NAMES[kind];
      const wk = /** @type {string} */ (WARM_KIND[kind]), lim = /** @type {number[]} */ (SEC_LIMITS[wk]), def = (ST.kind_seconds || {})[wk];
      const secs = warmChoice(l.key, "seconds") != null ? warmChoice(l.key, "seconds") : def, sched = warmChoice(l.key, "schedule") || "default";
      const order = PF_START.filter(function (v) { return names[v]; });
      const start = libChoice(l.key, "start");
      // Video and audiobooks (M4B) have metadata players read before starting; music files don't
      const id = "f-lib-" + l.key, unit = kind === "music" ? T("s of playback") : T("s of playback + metadata");
      return '<div class="pflib">' + libHead(l, kind) +
        '<div class="pflib-grid">' +
        '<div><label class="sublbl" for="' + id + '" aria-label="' + H("Lead-in length") + '"><span class="val" data-val="' + id + '">' + esc(secText(secs, unit)) + "</span>" +
          (secs !== def ? ' <button type="button" class="revert" data-libsec-revert="' + esc(l.key) + '" title="' + H("Back to the default ({value})", { value: def + " s" }) + '">↺</button>' : "") + "</label>" +
          '<input id="' + id + '" type="range" min="' + lim[0] + '" max="' + lim[1] + '" step="1" value="' + esc(secs) + '" data-libsec="' + esc(l.key) + '" data-unit="' + esc(unit) + '"></div>' +
        '<div><span class="sublbl">' + H("Warm-up") + pickRevert("warm:" + l.key, sched, dynOptions("warmup.schedule", WARM_ORDER, WARM_NAMES)) + "</span>" +
          pickHtml("warm:" + l.key, sched, dynOptions("warmup.schedule", WARM_ORDER, WARM_NAMES), T("{name}: warm-up", { name: l.title })) +
          fallbackNote("warmup.schedule", sched, WARM_NAMES) + "</div>" +
        '<div><span class="sublbl">' + H("Prefetch after Now Playing Cache") + pickRevert("lib:" + l.key + ".start", start, dynOptions("prefetch.start", order, names, PF_NOTES.start)) + "</span>" +
          pickHtml("lib:" + l.key + ".start", start, dynOptions("prefetch.start", order, names, PF_NOTES.start), T("{name}: Lead-in Cache prefetch", { name: l.title })) +
          fallbackNote("prefetch.start", start, names) + "</div>" +
        "</div></div>";
    }).join("") + "</div></section>";
    return out;
  }

  // ---- Whole File Cache: whole files Prefetch reads near the end of what's playing, per library.
  function wholeFileCard() {
    let out = '<section class="card" id="wholefile"><div class="head"><h2>' + H("Whole File Cache") + '</h2><span class="s-flex1"></span>' + guideBtn("wholefile") + "</div>" +
      '<p class="lede">' + H("Whole files read near the end of what’s playing, so the next one plays entirely from cache.") + "</p>" +
      guide("wholefile", [
        [H("When it helps"), H("Binge watching, and listening to an album or audiobook straight through: no pause before the next episode or track, and skips in it land in cache.")],
        [H("How it reads"), H("At 80% or 90% through, reads whole files in {server}’s own order: the next episode, or the rest of the season (tracks and albums, chapters and books, movies in a collection likewise). " +
          "The next one always comes first, straight into RAM; with “Rest of the season” the others follow to the SSD in the background. The season is that of what plays next. “Nothing” turns it off for a library. " +
          "Episodes already watched aren’t offered: reading them in full would only push lead-ins off the SSD.")],
        [H("Cost"), H("The next one counts against Prefetch’s RAM limit (<a href=\"/caching#arc\" data-nav>Cache Settings</a>); the rest of the season only passes through RAM on its way to the SSD, where each episode takes the space of many lead-ins. " +
          "A file isn’t read again within its cooldown, and Now Playing Cache doesn’t re-read one that’s here.")],
        [H("L2ARC"), L2ARC_NOTE]]);
    const libs = cacheLibs();
    if (!libs.length) return out + '<p class="muted">' + H("No libraries yet. Connect {server} in <a href=\"/system\" data-nav>System</a>.") + "</p></section>";
    out += '<div class="pflibs">' + libs.map(function (/** @type {Row} */ l) {
      const kind = libKind(l), names = PF_NAMES[kind];
      const end = libChoice(l.key, "end"), endAt = libChoice(l.key, "end_at");
      const endOpts = dynOptions("prefetch.end", PF_END, names, PF_NOTES.end, ((ST.prefetch_kind_defaults || {})[kind] || {}).end);
      // (the "when" choice has no name of its own: its ↺ goes beside the library's)
      return '<div class="pflib">' + libHead(l, kind, pickRevert("lib:" + l.key + ".end_at", endAt, PF_END_AT)) +
        // Reads as a sentence: "At 90% watched, prefetch: the next episode"
        '<div class="pf-end">' + pickHtml("lib:" + l.key + ".end_at", endAt, PF_END_AT, T("{name}: when to prefetch whole files", { name: l.title })) +
        '<span class="pf-word">' + H("Prefetch:") + pickRevert("lib:" + l.key + ".end", end, endOpts) + "</span>" +
        pickHtml("lib:" + l.key + ".end", end, dynOptions("prefetch.end", PF_END, names, PF_NOTES.end, ((ST.prefetch_kind_defaults || {})[kind] || {}).end), T("{name}: Whole File Cache prefetch", { name: l.title })) + "</div>" +
        fallbackNote("prefetch.end", end, names, ((ST.prefetch_kind_defaults || {})[kind] || {}).end) + "</div>";
    }).join("") + "</div></section>";
    return out;
  }

  // ---- How Long Cached Data Lasts: every read again is timed, so each one says whether what
  // was cached N hours earlier was still there (dionysus/cachelog.py). RAM and SSD apart, and
  // per library. Two views of the same reads: "Hit age" (still cached, by age) and "Fresh vs
  // stale" (hit rate on each side of an age you pick; only changes what's shown).
  let lastsView = "age", lastsTier = "ram"; const lastsStale = /** @type {Row} */ ({}); let lastsFirst = true;
  try {
    lastsView = localStorage.getItem("pc-lasts-view") || "age";
    lastsTier = localStorage.getItem("pc-lasts-tier") || "ram";
    lastsFirst = localStorage.getItem("pc-lasts-first") !== "hide";
  } catch { /* storage unavailable */ }
  // The Hit age columns: each is "up to" this many seconds (they line up with cachelog.AGES)
  const LASTS_COLS = [600, 1800, 7200, 21600, 86400, 172800, 604800, 2592000, 15552000];
  const LASTS_FEW = 3;  // fewer reads than this at an age: shown faded (the same minimum as a suggested cooldown)

  // A measured age as a time, abbreviated: "45 min", "2 h 50 min", "3 d 4 h"
  /** @param {number} sec */
  function ageShort(sec) {
    const m = Math.max(1, Math.round(sec / 60));
    if (m < 60) return T("{m} min", { m: m });
    if (m < 2 * 1440) { const h = Math.floor(m / 60), mm = m % 60; return mm ? T("{h} h {m} min", { h: h, m: mm }) : T("{h} h", { h: h }); }
    let d = Math.floor(m / 1440), hh = Math.round((m % 1440) / 60);
    if (hh === 24) { d += 1; hh = 0; }
    return hh ? T("{d} d {h} h", { d: d, h: hh }) : T("{d} d", { d: d });
  }
  // "30m", "2h", "7d", "6mo": for the narrow column headings (the full text is on hover)
  /** @param {number} sec */
  function ageTiny(sec) {
    const m = Math.round(sec / 60);
    if (m < 60) return T("{n}m", { n: m });
    if (m < 2880) return T("{n}h", { n: Math.round(m / 60) });
    if (m >= 43200 * 2) return T("{n}mo", { n: Math.round(m / 43200) });
    return T("{n}d", { n: Math.round(m / 1440) });
  }
  /** @param {Row} route */
  function lastsLibs(route) {
    // "All libraries" (every read, including those from before reads were noted per library), then each library
    return [{ key: "*", name: T("All libraries"), rows: route.rows, all: true, suggest: route.suggest, fully: route.fully }].concat((route.libs || []).map(function (/** @type {Row} */ l) {
      return { key: l.key, name: l.name || (l.key ? T("Library {key}", { key: l.key }) : T("Other")), rows: l.rows, fine: l.fine, first: l.first, cached: l.cached !== false, l2arc: l.l2arc, suggest: l.suggest, fully: l.fully };
    }));
  }

  /** @param {Row} route */
  function lastsAgeHtml(route) {
    const cols = LASTS_COLS.length; let prev = 0;
    const heads = LASTS_COLS.map(function (upto) {
      const t = prev ? T("{from} to {to}", { from: ageText(prev), to: ageText(upto) }) : T("Up to {to}", { to: ageText(upto) });
      const short = prev ? T("{from} to {to}", { from: ageTiny(prev), to: ageTiny(upto) }) : T("Up to {to}", { to: ageTiny(upto) });
      prev = upto;
      return '<div class="lh" title="' + esc(t) + '">' + esc(short) + "</div>";
    }).join("");
    let out = '<div class="tbl-wrap"><div class="lgrid" data-css="--cols:' + cols + '"><div class="lh lh0">' + H("Read again after") + "</div>" + heads;
    lastsLibs(route).forEach(function (lib) {
      let lo = 0;
      const pts = LASTS_COLS.map(function (upto) {
        let kept = 0, n = 0;
        lib.rows.forEach(function (/** @type {Row} */ r) { if (r.upto > lo && r.upto <= upto) { kept += r.kept; n += r.kept + r.gone; } });
        lo = upto;
        return { n: n, pct: n ? Math.round(100 * kept / n) : null };
      });
      // The line: one point per column, at the height the share still cached reaches
      const W = 100 * cols, Hh = 60, pad = 7, X = function (/** @type {number} */ i) { return (i + 0.5) * 100; }, Y = function (/** @type {number} */ p) { return pad + (100 - p) / 100 * (Hh - 2 * pad); };
      let d = "";
      pts.forEach(function (q, i) { if (q.pct != null) d += (d ? "L" : "M") + X(i) + " " + Y(q.pct); });
      const dots = pts.map(function (q, i) {
        return q.pct == null ? "" : '<span class="ldot' + (q.n < LASTS_FEW ? " few" : "") + '" data-css="left:' + ((i + 0.5) / cols * 100) + "%;top:" + Y(q.pct) + 'px"></span>';
      }).join("");
      out += '<div class="lname' + (lib.all ? " all" : "") + '">' + esc(lib.name) +
        '<div class="lcool">' + (lib.suggest ? H("Cooldown: up to {age}", { age: ageShort(lib.suggest) }) :
          lib.fully && lib.fully.n >= SUGGEST_MIN && !lib.fully.age ? H("Cooldown: none to suggest") : H("Cooldown: not enough data")) + "</div></div>" +
        '<div class="lline"><svg viewBox="0 0 ' + W + " " + Hh + '" preserveAspectRatio="none" aria-hidden="true">' +
        '<line x1="0" x2="' + W + '" y1="' + Y(100) + '" y2="' + Y(100) + '"/><line x1="0" x2="' + W + '" y1="' + Y(0) + '" y2="' + Y(0) + '"/>' +
        (d ? '<path d="' + d + '"/>' : "") + "</svg>" + dots +
        (d ? "" : '<span class="lnone">' + (lib.all ? H("No history yet") : lastsNone(lib, H("No history yet"))) + "</span>") + "</div>" +
        '<div class="lsub"></div>' + pts.map(function (q) {
          const cls = !q.n ? " muted" : q.n < LASTS_FEW ? " muted" : (q.pct || 0) >= 95 ? " ok" : (q.pct || 0) < 70 ? " bad" : "";   // (a pct is there wherever there's an n)
          return '<div class="lpct' + cls + '">' + (q.n ? q.pct + "%" : "—") + "</div>";
        }).join("") +
        '<div class="lsub lsamp">' + H("Samples") + "</div>" + pts.map(function (q) {
          return '<div class="lsamp">' + (q.n ? fmtNum(q.n) : "") + "</div>";
        }).join("");
    });
    return out + "</div></div>" + '<p class="help s-m8-0-0">' + H("How much was still cached when read again that long after it was cached. Faded: fewer than {n} reads so far.", { n: LASTS_FEW }) + "</p>";
  }

  /** @returns {number} @param {number[]} fine @param {Row} route */
  function lastsStaleIndex(fine, route) {
    if (lastsStale[lastsTier] != null) return lastsStale[lastsTier];
    const want = route.suggest || 7200;  // the suggested cooldown, or 2 hours
    for (let i = 0; i < fine.length; i++) if (nthOf(fine, i) >= want) return i;
    return fine.length - 1;
  }
  /** @param {Row} route @param {number[]} fine @param {number} idx */
  function lastsFreshRows(route, fine, idx) {
    const libs = /** @type {Row[]} */ (lastsLibs(route)).filter(function (l) { return !l.all; });
    if (!libs.length) return '<p class="muted s-m8-0-0">' + H("No libraries yet. They show up here once {server} has been scanned.") + "</p>";
    // "All libraries" here adds up the libraries (reads from before they were noted apart don't have the finer ages)
    const all = { name: T("All libraries"), all: true, fine: fine.map(function () { return /** @type {[number, number]} */ ([0, 0]); }), first: [0, 0] };
    libs.forEach(function (l) {
      l.fine.forEach(function (/** @type {[number, number]} */ c, /** @type {number} */ i) { const at = nthOf(all.fine, i); at[0] += c[0]; at[1] += c[1]; });
      all.first[0] += l.first[0]; all.first[1] += l.first[1];
    });
    // A segment holds its share and its count, one above the other (cut short if it's narrow: the tooltip has both)
    /** @param {string} cls @param {number} flex @param {string} topH @param {string} bottom @param {string} tip */
    const seg = function (cls, flex, topH, bottom, tip) {
      return '<div class="' + cls + '" data-css="flex:' + flex + ' 1 0" title="' + esc(tip) + '"><span>' + topH + "</span><span>" + bottom + "</span></div>";
    };
    /** @param {number} hit @param {number} miss @param {boolean} left @param {number} flex */
    const side = function (hit, miss, left, flex) {
      const n = hit + miss, cls = "fhalf" + (left ? " at-left" : " at-right"), fl = ' data-css="flex:' + flex + ' 1 0"';
      if (!n) return '<div class="' + cls + '"' + fl + '><div class="fbar"><div class="fempty">' + H("No reads") + "</div></div></div>";
      const hp = Math.round(100 * hit / n); let bar = "";
      if (hit) bar += seg("fhit", hp, hp + "%", PH(hit, "{n} hit", "{n} hits"), T("{pct}% hit · {n} of {total} reads", { pct: hp, n: fmtNum(hit), total: fmtNum(n) }));
      if (miss) bar += seg("fmiss", 100 - hp, (100 - hp) + "%", PH(miss, "{n} miss", "{n} misses"), T("{pct}% miss · {n} of {total} reads", { pct: 100 - hp, n: fmtNum(miss), total: fmtNum(n) }));
      return '<div class="' + cls + '"' + fl + '><div class="fbar">' + bar + "</div></div>";
    };
    // Each row: fresh | virgin | stale. The two sides are each their own 100% (hits and misses);
    // virgin has no hit rate (how long it had been cached isn't known), its width is its share of all reads.
    /** @param {Row} l */
    const split = function (l) {
      const o = { fh: 0, fm: 0, sh: 0, sm: 0, first: lastsFirst ? l.first[0] + l.first[1] : 0, n: 0, mid: 0 };
      l.fine.forEach(function (/** @type {[number, number]} */ c, /** @type {number} */ i) { if (i <= idx) { o.fh += c[0]; o.fm += c[1]; } else { o.sh += c[0]; o.sm += c[1]; } });
      o.n = o.fh + o.fm + o.sh + o.sm + o.first;
      o.mid = !o.first ? 0 : Math.max(4, 100 * o.first / o.n);
      return o;
    };
    const age = ageShort(nthOf(fine, idx)), mid = lastsFirst ? 24 : 0;  // (the rows' middles vary; the headings just mark left, middle and right)
    const out = '<div></div><div class="fband fheads' + (lastsFirst ? " ends" : "") + '"><div class="fhead at-left" data-css="flex:' + (100 - mid) / 2 + ' 1 0"><strong>' + H("Fresh cache") + '</strong><div class="help">' + H("Cached {age} ago or less", { age: age }) + "</div></div>" +
      (lastsFirst ? '<div class="fhead at-mid" data-css="flex:' + mid + ' 1 0"><strong>' + H("Virgin cache") + '</strong><div class="help">' + H("Not in the log before") + "</div></div>" : "") +
      '<div class="fhead at-right" data-css="flex:' + (100 - mid) / 2 + ' 1 0"><strong>' + H("Stale cache") + '</strong><div class="help">' + H("Cached more than {age} ago", { age: age }) + "</div></div></div>";
    return out + /** @type {Row[]} */ ([all]).concat(libs).map(function (l) {
      const o = split(l), half = (100 - o.mid) / 2;
      const name = '<div class="lname' + (l.all ? " all" : "") + '">' + (l.all ? "" : libIcon(l.key)) + esc(l.name) + "</div>";
      // Nothing to show is worth knowing too: say why instead of leaving the library out
      if (!l.all && !(o.n + l.first[0] + l.first[1])) {
        const why = lastsNone(l, H("No reads"));
        return name + '<div class="fband"><div class="fhalf at-left s-flex1-1-0"><div class="fbar"><div class="fempty">' + why + "</div></div></div>" +
          '<div class="fhalf at-right s-flex1-1-0"><div class="fbar"><div class="fempty">' + why + "</div></div></div></div>";
      }
      const pct = o.n ? Math.round(100 * o.first / o.n) : 0;
      const midHtml = !o.mid ? "" : '<div class="fmid" data-css="flex:' + o.mid + ' 1 0"><div class="fbar">' +
        seg("ffirst", 1, pct + "%", esc(T("{n} of {total} virgin", { n: fmtNum(o.first), total: fmtNum(o.n) })),
          T("Virgin: {n} of {total} reads ({pct}%)", { n: fmtNum(o.first), total: fmtNum(o.n), pct: pct })) + "</div></div>";
      return name + '<div class="fband">' + side(o.fh, o.fm, true, half) + midHtml + side(o.sh, o.sm, false, half) + "</div>";
    }).join("");
  }
  // Why a library has nothing to show: not cached at all, no SSD cache on its pool (SSD view), or
  // simply nothing measured yet (``otherwise``)
  /** @param {Row} lib @param {string} otherwise */
  function lastsNone(lib, otherwise) {
    if (lib.cached === false) return H("Not being cached");
    if (lastsTier === "ssd" && lib.l2arc === false) return H("No SSD cache (L2ARC) on this library’s pool");
    return otherwise;
  }
  /** @param {Row} route @param {number[]} fine */
  function lastsFreshHtml(route, fine) {
    const idx = lastsStaleIndex(fine, route), age = ageShort(nthOf(fine, idx));
    return '<div class="fslider"><label for="lasts-stale">' + H("Stale after") + "</label>" +
      '<input type="range" id="lasts-stale" min="0" max="' + (fine.length - 1) + '" step="1" value="' + idx + '" data-lasts-stale>' +
      '<strong id="lasts-stale-val">' + esc(age) + "</strong></div>" +
      '<div class="fopts"><button class="link" type="button" data-lasts-first aria-expanded="' + lastsFirst + '">' + (lastsFirst ? H("Hide virgin cache") : H("Show virgin cache")) + "</button></div>" +
      '<div class="frows" id="lasts-fresh">' + lastsFreshRows(route, fine, idx) + "</div>" +
      '<p class="help s-m8-0-0"><span class="fkey fhit"></span> ' + H("Hit: read from cache") + ' &nbsp; <span class="fkey fmiss"></span> ' + H("Miss: read from the disk") +
      '<span id="lasts-first-key"' + (lastsFirst ? "" : " hidden") + '> &nbsp; <span class="fkey ffirst"></span> ' + H("Virgin: established cache entry, history unknown") + "</span></p>";
  }
  /** @param {number | null} idx */
  function lastsFreshUpdate(idx) {
    const sv = ST.survival, route = sv && sv.routes[lastsTier];
    if (!route) return;
    if (idx == null) idx = lastsStaleIndex(sv.fine, route);
    lastsStale[lastsTier] = idx;
    sole("#lasts-stale-val", main).textContent = ageShort(sv.fine[idx]);
    setHtml(main.querySelector("#lasts-fresh"), lastsFreshRows(route, sv.fine, idx));
    sole("#lasts-first-key", main).hidden = !lastsFirst;
    const b = sole("[data-lasts-first]", main);
    b.setAttribute("aria-expanded", String(lastsFirst));
    b.textContent = lastsFirst ? T("Hide virgin cache") : T("Show virgin cache");
  }
  // Fully cached age, day by day (cachelog.fully_cached_days): one line per library, every
  // library in bold. A hollow point means no misses that day, so it lasted at least that long.
  const FC_COLORS = ["#3987e5", "#e66b39", "#1baf7a", "#e0a000", "#d96a95", "#7f6bd9", "#2f9e2f", "#e05555"];
  let lastsRange = "30d";
  try { lastsRange = localStorage.getItem("pc-lasts-range") || "30d"; } catch { /* storage unavailable */ }
  /** @param {Row} route */
  function lastsFullyHtml(route) {
    // 24 hours and 7 days hour by hour, 30 days day by day. Points: [age, no misses, re-reads, youngest miss]
    const src = lastsRange === "30d" ? route.days : route.hours;
    if (!src) return "";
    const cut = lastsRange === "24h" ? src.starts.length - 24 : 0;
    /** @param {Row} a */
    const pick = function (a) { return (a || []).slice(cut).map(function (/** @type {Row[]} */ p) { return p && { age: p[0], bound: !!p[1], n: p[2], miss: p[3] }; }); };
    const d = { days: src.starts.slice(cut), all: pick(src.all), libs: /** @type {Row} */ ({}) };
    (route.libs || []).forEach(function (/** @type {Row} */ l) { d.libs[l.key] = pick(src.libs[l.key]); });
    const hourly = lastsRange !== "30d";
    const series = [{ name: T("All libraries"), pts: d.all, all: true, color: "var(--ink)" }].concat((route.libs || []).map(function (/** @type {Row} */ l, /** @type {number} */ i) {
      return { name: l.name || T("Library {key}", { key: l.key }), pts: d.libs[l.key] || [], color: FC_COLORS[i % FC_COLORS.length] };
    }));
    /** @param {string} v @param {string} label */
    const seg = function (v, label) { return '<button role="tab" type="button" aria-selected="' + (v === lastsRange) + '" data-lasts-range="' + v + '">' + label + "</button>"; };
    const ranges = '<div class="seg small s-m0-0-10" role="tablist" aria-label="' + H("Range") + '">' + seg("24h", H("24 hours")) + seg("7d", H("7 days")) + seg("30d", H("30 days")) + "</div>";
    const W = 700, Hh = 260, L = 64, R = 12, Tp = 12, B = 30, n = d.days.length;
    const lo = Math.log(60), hi = Math.log(15552000);
    /** @param {number} i */
    const X = function (i) { return L + (W - L - R) * (n > 1 ? i / (n - 1) : 0.5); };
    const Y = /** @param {number} [sec] */ function (sec) { const v = Math.log(Math.max(60, Math.min(15552000, sec || 60))); return Tp + (Hh - Tp - B) * (1 - (v - lo) / (hi - lo)); };
    let svg = '<svg viewBox="0 0 ' + W + " " + Hh + '" class="fcchart" role="img" aria-label="' + esc(T("Fully cached age by day, for every library and each one apart")) + '">';
    /** @type {Array<[number, string]>} */ ([[60, "0"], [600, "10m"], [3600, "1h"], [21600, "6h"], [86400, "1d"], [604800, "7d"], [2592000, "30d"]]).forEach(function (t) {
      svg += '<line class="fcgrid" x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(t[0]) + '" y2="' + Y(t[0]) + '"/><text class="fctick" x="' + (L - 8) + '" y="' + (Y(t[0]) + 4) + '" text-anchor="end">' + t[1] + "</text>";
    });
    d.days.forEach(function (/** @type {number} */ t, /** @type {number} */ i) {
      const at = new Date(t * 1000); let label = /** @type {string|null} */ (null);
      if (lastsRange === "30d") { if (i % 7 === (n - 1) % 7) label = at.toLocaleDateString(LOCALE, { month: "short", day: "numeric" }); }
      else if (lastsRange === "7d") { if (at.getHours() === 0) label = at.toLocaleDateString(LOCALE, { weekday: "short", day: "numeric" }); }
      else if (at.getHours() % 3 === 0) label = at.toLocaleTimeString(LOCALE, { hour: "numeric" });
      if (label) svg += '<line class="fcgrid" x1="' + X(i) + '" x2="' + X(i) + '" y1="' + Tp + '" y2="' + (Hh - B) + '" opacity=".5"/><text class="fctick" x="' + X(i) + '" y="' + (Hh - 8) + '" text-anchor="' + (i > n - 3 ? "end" : "middle") + '">' + esc(label) + "</text>";
    });
    let any = false;
    series.slice().reverse().forEach(function (s) {
      let path = "", pen = false;
      s.pts.forEach(function (/** @type {Row} */ p, /** @type {number} */ i) {
        if (!p) { pen = false; return; }
        any = true;
        path += (pen ? "L" : "M") + X(i) + " " + Y(p.age);
        pen = true;
      });
      if (path) svg += '<path d="' + path + '" fill="none" data-css="stroke:' + s.color + '" stroke-width="' + (s.all ? 3 : 2) + '" stroke-linejoin="round" stroke-linecap="round"/>';
      s.pts.forEach(function (/** @type {Row} */ p, /** @type {number} */ i) {
        if (!p) return;
        const at = new Date(d.days[i] * 1000);
        const day = hourly ? at.toLocaleString(LOCALE, { weekday: "short", hour: "numeric", minute: "2-digit" }) : at.toLocaleDateString(LOCALE, { weekday: "short", month: "short", day: "numeric" });
        const what = p.bound ? T("at least {age}", { age: ageShort(p.age) }) : (p.age ? ageShort(p.age) : T("under {age}", { age: ageShort(p.miss) }));
        svg += '<circle cx="' + X(i) + '" cy="' + Y(p.age) + '" r="' + (lastsRange === "7d" ? (s.all ? 3 : 2.5) : (s.all ? 5 : 4)) + '" data-css="stroke:' + s.color + ";fill:" + (p.bound ? "var(--panel)" : s.color) + '" stroke-width="2"><title>' +
          esc(day + " · " + s.name + ": " + what + " · " + P(p.n, "{n} re-read", "{n} re-reads")) + "</title></circle>";
      });
    });
    svg += "</svg>";
    const legend = '<div class="fclegend">' + series.map(function (s) {
      return '<span><i data-css="background:' + s.color + (s.all ? ";height:4px" : "") + '"></i>' + esc(s.name) + "</span>";
    }).join("") + '<span><i class="ring"></i>' + H("no misses: at least this long") + "</span></div>";
    if (!any) return ranges + legend + '<p class="muted s-m8-0-0">' + H("No history yet. A point shows up for each hour in which something cached is read again.") + "</p>";
    return ranges + legend + '<div class="fcwrap">' + svg + "</div>" +
      '<p class="help s-m8-0-0">' + (hourly ? H("Each hour: everything read again in that hour, up to this age, was still cached. Hover a point for the details.") :
        H("Each day: everything read again that day, up to this age, was still cached. Hover a point for the details.")) + "</p>";
  }

  // ---- Library cached over time (coverage.py): each hour, the share of a library cached within
  // the last hour, 24 hours, 7 days, 30 days and 6 months. Fetched on its own (it's big), every few minutes.
  let COV = /** @type {Row|null} */ (null), covAt = 0, covLib = "*", covMode = "bands", covBy = 0, covRange = 1000, covHover = /** @type {number|null} */ (null);
  try { covMode = localStorage.getItem("pc-cov-mode") || "bands"; covBy = Number(localStorage.getItem("pc-cov-by") || 0); } catch { /* storage unavailable */ }
  const COV_NAMES = [N("1 hour"), N("24 hours"), N("7 days"), N("30 days"), N("6 months")];
  function covFetch() {
    if (Date.now() - covAt < 5 * 60 * 1000) return;
    covAt = Date.now();
    api("/api/coverage").then(function (d) { COV = d; if (page === "activity" && !editing()) render(); }).catch(function () { covAt = 0; });
  }
  function covData() {
    if (!COV) return null;
    const pts = covLib === "*" ? COV.all : (COV.libs[covLib] || []);
    const hours = Math.max(1, Math.round(Math.exp(covRange / 1000 * Math.log(Math.max(2, COV.hours.length)))));
    const from = Math.max(0, COV.hours.length - hours);
    return { t: COV.hours.slice(from), v: pts.slice(from).map(function (/** @type {Row} */ p) { return p ? p[covBy].map(function (/** @type {number} */ x) { return x / 10; }) : null; }), hours: hours };
  }
  function covBody() {
    const d = covData();
    if (!d || !d.t.length) return '<p class="muted s-m8-0-0">' + H("No history yet: the first hour is recorded once the libraries have been scanned.") + "</p>";
    const n = d.t.length; let last = null;
    for (let j = n - 1; j >= 0 && !last; j--) last = d.v[j] && { i: j, v: d.v[j] };
    const at = covHover != null && d.v[covHover] ? { i: covHover, v: d.v[covHover] } : last;
    const when = at ? new Date(d.t[at.i] * 1000).toLocaleString(LOCALE, { weekday: "short", month: "short", day: "numeric", hour: "numeric" }) : "";
    // the shares first, then the hour on the right: a changing date doesn't push the numbers about
    const legend = '<div class="covlegend">' + [4, 3, 2, 1, 0].map(function (k) {
      return '<span><i class="covsw cov' + k + '"></i>' + esc(T(COV_NAMES[k] || "")) + " <b>" + (at ? (Math.round(at.v[k] * 10) / 10) + "%" : "—") + "</b></span>";
    }).join("") + '<span class="covwhen">' + esc(at && covHover != null ? when : T("Now")) + "</span></div>";
    const W = 700, Hh = 260, L = covMode === "lines" ? 44 : 10, R = 10, Tp = 10, B = 26;
    /** @param {number} i */
    const X = function (i) { return L + (W - L - R) * (n > 1 ? i / (n - 1) : 0.5); };
    const step = Math.max(1, Math.ceil(n / 350));
    /** @type {Array<{i: number, v: number[]}>} */
    const pts = [];
    for (let i = 0; i < n; i += step) {
      const chunk = d.v.slice(i, i + step).filter(Boolean);
      if (chunk.length) pts.push({ i: i + Math.floor((Math.min(n, i + step) - i - 1) / 2), v: [0, 1, 2, 3, 4].map(function (k) { return chunk.reduce(function (/** @type {number} */ a, /** @type {number[]} */ r) { return a + /** @type {number} */ (r[k]); }, 0) / chunk.length; }) });
    }
    // the scale: up to the most shown, rounded up to a round share (a library mostly in RAM may be a few %)
    const most = pts.reduce(function (a, p) { return Math.max(a, Math.max.apply(null, p.v)); }, 0);
    const topPct = [1, 2, 5, 10, 20, 25, 50, 100].filter(function (v) { return v >= most * 1.1; })[0] || 100;
    let svg = '<svg viewBox="0 0 ' + W + " " + Hh + '" class="covchart" role="img" aria-label="' + esc(T("Share of the library cached, hour by hour")) + '">';
    if (covMode === "lines") {
      /** @param {number} v */
      const Y = function (v) { return Tp + (Hh - Tp - B) * (1 - v / topPct); };
      [0, 0.25, 0.5, 0.75, 1].forEach(function (f) {
        const v = topPct * f;
        svg += '<line class="fcgrid" x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(v) + '" y2="' + Y(v) + '"/><text class="fctick" x="' + (L - 6) + '" y="' + (Y(v) + 4) + '" text-anchor="end">' + (Math.round(v * 100) / 100) + "%</text>";
      });
      [4, 3, 2, 1, 0].forEach(function (k) {
        const path = pts.map(function (p, m) { return (m ? "L" : "M") + X(p.i).toFixed(1) + " " + Y(nthOf(p.v, k)).toFixed(1); }).join("");
        svg += '<path class="covline cov' + k + '" d="' + path + '"/>';
      });
    } else {
      // Bands: each span centred on the middle line, as wide as its share — the smallest in the centre
      const mid = Tp + (Hh - Tp - B) / 2, half = (Hh - Tp - B) / 2;
      svg += '<line class="fcgrid" x1="' + L + '" x2="' + (W - R) + '" y1="' + mid + '" y2="' + mid + '"/>';
      [4, 3, 2, 1, 0].forEach(function (k) {
        const upper = pts.map(function (p) { return X(p.i).toFixed(1) + "," + (mid - half * nthOf(p.v, k) / topPct).toFixed(1); });
        const bot = pts.map(function (p) { return X(p.i).toFixed(1) + "," + (mid + half * nthOf(p.v, k) / topPct).toFixed(1); }).reverse();
        svg += '<polygon class="cov' + k + '" points="' + upper.concat(bot).join(" ") + '"/>';
      });
      svg += '<text class="fctick" x="' + (W - R) + '" y="' + (Tp + 10) + '" text-anchor="end">' + esc(topPct === 100 ? T("full height = the whole library") : T("full height = {pct}% of the library", { pct: topPct })) + "</text>";
    }
    for (let q = 0; q <= 5; q++) {
      const ii = Math.round((n - 1) * q / 5), dd = new Date(d.t[ii] * 1000);
      const lab = d.hours <= 48 ? dd.toLocaleTimeString(LOCALE, { hour: "numeric" }) : dd.toLocaleDateString(LOCALE, { month: "short", day: "numeric" });
      svg += '<text class="fctick" x="' + X(ii) + '" y="' + (Hh - 6) + '" text-anchor="' + (q === 0 ? "start" : q === 5 ? "end" : "middle") + '">' + esc(lab) + "</text>";
    }
    if (covHover != null) svg += '<line class="covcross" x1="' + X(covHover) + '" x2="' + X(covHover) + '" y1="' + Tp + '" y2="' + (Hh - B) + '"/>';
    svg += '<rect class="covhit" x="' + L + '" y="0" width="' + (W - L - R) + '" height="' + Hh + '" data-cov-n="' + n + '"/></svg>';
    return legend + svg;
  }
  function coverageCard() {
    covFetch();
    const libs = COV ? (COV.names || []).map(function (/** @type {Row[]} */ x) { return { key: x[0], title: x[1] || x[0] }; }) : [];
    /** @param {string} attr @param {string | number} v @param {string | number} cur @param {string} label */
    const tab = function (attr, v, cur, label) { return '<button role="tab" type="button" aria-selected="' + (String(v) === String(cur)) + '" ' + attr + '="' + v + '">' + label + "</button>"; };
    const hours = COV ? Math.max(1, Math.round(Math.exp(covRange / 1000 * Math.log(Math.max(2, COV.hours.length))))) : 1;
    const span = hours < 48 ? P(hours, "{n} hour", "{n} hours") : hours < 24 * 60 ? P(Math.round(hours / 24), "{n} day", "{n} days") : P(Math.round(hours / 720), "{n} month", "{n} months");
    return '<section class="card s-mb20" id="coverage"><h2>' + H("Library Cached Over Time") + "</h2>" +
      '<p class="hint">' + H("Each hour: the share of the library this app cached within the last hour, 24 hours, 7 days, 30 days and 6 months — in RAM or on the SSD. Wider means more of it. Hover for any hour.") + "</p>" +
      '<div class="lctl"><div class="seg small strong" role="tablist" aria-label="' + H("Library") + '">' + tab("data-cov-lib", "*", covLib, H("All libraries")) +
      libs.map(function (/** @type {Row} */ l) { return tab("data-cov-lib", l.key, covLib, libIcon(l.key) + esc(l.title)); }).join("") + "</div>" +
      '<div class="seg small strong" role="tablist" aria-label="' + H("Chart") + '">' + tab("data-cov-mode", "bands", covMode, H("Bands")) + tab("data-cov-mode", "lines", covMode, H("Lines")) + "</div>" +
      '<div class="seg small strong" role="tablist" aria-label="' + H("Count") + '">' + tab("data-cov-by", 0, covBy, H("By files")) + tab("data-cov-by", 1, covBy, H("By size")) + "</div></div>" +
      '<div class="fslider"><label for="cov-range">' + H("Show the last") + '</label><input type="range" id="cov-range" min="0" max="1000" step="1" value="' + covRange + '" data-cov-range><strong id="cov-range-val">' + esc(span) + "</strong></div>" +
      '<div id="cov-body">' + covBody() + "</div></section>";
  }

  function lastsCard() {
    const sv = ST.survival;
    if (!sv) return "";
    const noL2 = !!(S.general && S.general.no_l2arc);
    if (noL2) lastsTier = "ram";  // "I won't use an L2ARC": only RAM is measured, so no switch
    const route = sv.routes[lastsTier] || sv.routes.ram;
    /** @param {string} attr @param {string} val @param {string} cur @param {string} label */
    const segBtn = function (attr, val, cur, label) { return '<button role="tab" type="button" aria-selected="' + (val === cur) + '" ' + attr + '="' + val + '">' + label + "</button>"; };
    const sug = (route.suggest ? H("Suggested cooldown: up to {age} (fully cached age, last 7 days)", { age: ageShort(route.suggest) }) : noSuggestion(route)) +
      (route.auto ? " · " + H("Automatic uses up to {age} now", { age: ageShort(route.auto) }) : "");
    let out = '<section class="card s-mb20" id="lasts"><div class="s-dflex-wrap-jcsb-gap10-aib"><h2>' + H("How Long Cached Data Lasts") + "</h2>" +
      guideBtn("lasts") + "</div>" +
      '<div class="muted s-fs13">' + H("Since {when}", { when: fmtTime(sv.since) }) + ' · <button class="link" type="button" data-act="lasts-reset">' + H("Start again") + "</button>" +
      ' · <a class="link" href="/api/cachelog/export" download>' + H("Export log") + "</a></div>" +
      guide("lasts", [
        [H("What’s measured"), H("Every time something is read again — by Now Playing Cache, Prefetch or warm-up — the read is timed, so it tells us whether what was cached that long ago was still there. " +
          "Nothing is read again within its cooldown, so ages shorter than the cooldown aren’t measured: a short cooldown, even none, collects data fastest.")],
        [H("RAM and SSD"), H("<strong>RAM</strong>: reads meant to stay in RAM. Every re-read counts, its age measured from the last time the app read that data (what the cooldown counts from too); a write from before the last reboot isn’t counted, since a reboot empties RAM. " +
          "<strong>SSD</strong>: reads on their way to the L2ARC; a hit there doesn’t move the data, so every re-read counts. The L2ARC is per pool, so some libraries may have one and others not.")],
        [H("Hit age"), H("How much was still cached when read again, by how long ago it was cached.")],
        [H("Fully cached age"), H("Of the re-reads in a window, ordered by age: the age of the oldest one still cached before the first that had to come from the disks. Everything read again up to that age was still cached; with no misses at all, it lasted at least that long (≥). " +
          "Shown hour by hour (or day by day over 30 days), for every library and each one apart: the peaks and valleys show how much what the NAS is doing changes it. " +
          "The suggested cooldown is the fully cached age over the last 7 days (with at least 3 re-reads), and so is the Automatic one — per library where it has enough reads. A miss at the youngest age measured sets Automatic to 10 minutes, so shorter ages get measured again.")],
        [H("Fresh vs stale"), H("Pick an age with the slider — it only changes what’s shown here, not caching. Reads of data cached that long ago or less are fresh, older ones stale, and each side shows its hits and misses. " +
          "<strong>Virgin cache</strong>, in the middle: data the log hasn’t seen in its 6 months. It may have been cached before that, or by Plex itself, so its history is unknown and it has no hit rate — but a wide middle means mostly new data is being read, not data read again.")]
      ]);
    out += '<div class="lctl"><div class="seg small strong" role="tablist" aria-label="' + H("View") + '">' +
      segBtn("data-lasts-view", "age", lastsView, H("Hit age")) + segBtn("data-lasts-view", "fresh", lastsView, H("Fresh vs stale")) + segBtn("data-lasts-view", "fully", lastsView, H("Fully cached age")) + "</div>" +
      (noL2 ? "" : '<div class="seg small strong" role="tablist" aria-label="' + H("Cache") + '">' +
      segBtn("data-lasts-tier", "ram", lastsTier, H("RAM") + " " + mark("ram-only")) + segBtn("data-lasts-tier", "ssd", lastsTier, H("SSD (L2ARC)") + " " + mark("ssd-only")) + "</div>") + "</div>";
    if (!(lastsTier === "ssd" && ST.l2arc === "absent"))
      out += '<p class="help s-m0-0-12">' + sug + " · " + PH(route.first, "{n} cached for the first time", "{n} cached for the first time") + "</p>";
    // The SSD cache is per pool: none at all, or only under some libraries, is worth saying
    if (lastsTier === "ssd") {
      const bare = (route.libs || []).filter(function (/** @type {Row} */ l) { return l.cached !== false && l.l2arc === false; });
      if (ST.l2arc === "absent") out += '<div class="note s-m0-0-12">' + H("There’s no SSD cache (L2ARC) on the pools holding your libraries, so nothing is cached on an SSD to measure. See <a href=\"/ssd\" data-nav>SSD Cache</a>.") + "</div>";
      else if (bare.length) out += '<div class="note s-m0-0-12">' + H("No SSD cache (L2ARC) on the pool of: {list}. Their data only stays in RAM.", { list: bare.map(function (/** @type {Row} */ l) { return l.name; }).join(", ") }) + "</div>";
    }
    out += lastsView === "fresh" ? lastsFreshHtml(route, sv.fine) : lastsView === "fully" ? lastsFullyHtml(route) : lastsAgeHtml(route);
    return out + "</section>";
  }

  // Each library's optimized files: what caching keeps of them, on average per file — as each was when this
  // app first saw it (before the optimizer touched it), and now. Optimizing again widens the gap. Files that
  // were optimized somewhere else before they came here have no known original: left out, and counted.
  function optimizedHistoryCard() {
    const libs = ST.optimized_history || [];
    if (!libs.length) return "";
    let out = '<section class="card s-mb20">' + heading(esc(T("Optimized Files")),
      H("What caching keeps of each library’s optimized files, on average per file: as each file was when first seen, before any optimizing, and as it is now. Kept for good."));
    libs.forEach(function (/** @type {Row} */ l) {
      out += '<div class="lmixsum"><div class="what">' + libIcon(l.key) + esc(l.title || l.key) + "</div>";
      if (l.files) out += '<div class="det muted">' + esc(P(l.files, "{n} optimized file", "{n} optimized files · average per file", { n: fmtNum(l.files) })) + "</div>" +
        mixChart([[T("Original"), l.original], [T("Existing"), l.now, ROW_TIPS.existing]]);
      if (l.unknown) out += '<div class="det muted">' + esc(P(l.unknown, "The origin of {n} file is unknown (it was optimized before it came here), so it’s left out.",
        "The origins of {n} files are unknown (they were optimized before they came here), so they’re left out.", { n: fmtNum(l.unknown) })) + "</div>";
      out += "</div>";
    });
    return out + "</section>";
  }

  function pageActivity() {
    const z = ST.zfs, arc = z.arc, a = ST.activity;
    let out = top(T("Metrics"), H("Whether caching is making playback better — and where it needs a hand."), "");
    out += periodSwitch() + reportHtml(ST.reports && ST.reports[actPeriod], z, arc);
    out += optimizedHistoryCard();

    // sessions
    const ss = ST.playback.sessions;
    out += '<section class="card s-mb20"><h2 class="s-mb14">' + H("Playing Now") + "</h2>";
    if (ST.playback.error) out += '<div class="note">' + esc(ST.playback.error) + "</div>";
    if (!ss.length) out += '<p class="muted s-m0">' + H("Nothing is playing.") + "</p>";
    ss.forEach(function (/** @type {Row} */ s) {
      out += '<div class="sess"><div class="withposter">' + posterImg(s.poster) + '<div><div class="what">' + esc(s.label) + '</div><div class="muted s-fs13">' + esc(s.player || T("Unknown player")) + " · " +
        (s.local === false ? H("remote") : H("local")) + " · " + (s.transcoding ? H("transcoding") : H("direct play")) + " · " + H("{pct}% watched", { pct: s.progress }) + "</div></div></div><div>";
      if (!s.jobs.length) out += '<span class="muted s-fs13">' + H("No cache work for this stream yet") + "</span>";
      const nextJobs = s.jobs.filter(function (/** @type {Row} */ j) { return j.feature === "nextepisode" && j.state !== "cancelled"; });
      let shown = s.jobs;
      if (nextJobs.length > 3) {
        // A long queue (music, audiobooks): one line for it, plus what's being read now.
        const doneN = nextJobs.filter(function (/** @type {Row} */ j) { return j.state === "done"; }).length;
        const bytes = nextJobs.reduce(function (/** @type {Row} */ t, /** @type {Row} */ j) { return t + (j.read || 0); }, 0);
        const now = nextJobs.filter(function (/** @type {Row} */ j) { return j.state === "reading" && !j.paused; })[0];
        const held = nextJobs.filter(function (/** @type {Row} */ j) { return j.paused; })[0];
        out += '<div class="muted s-fs13">' + H("Prefetch") + '</div><div class="s-dflex-gap10-aic-m4-0-8-wrap">' +
          badge(doneN === nextJobs.length ? "done" : "running", doneN === nextJobs.length ? T("Done") : T("Reading")) + "<span>" +
          PH(nextJobs.length, "{done} of {n} track ready · {size}", "{done} of {n} tracks ready · {size}", { done: doneN, size: fmtBytes(bytes) }) +
          (now ? " · " + H("now: {title}", { title: now.target }) : "") +
          (held ? " · " + H("L2ARC-only reads paused: {why}", { why: msg(held.paused) }) : "") + "</span></div>";
        shown = s.jobs.filter(function (/** @type {Row} */ j) { return j.feature !== "nextepisode"; });
      }
      shown.forEach(function (/** @type {Row} */ j) {
        const label = /** @type {Row} */ ({ waiting: T("Waiting"), reading: T("Reading"), done: T("Done"), failed: T("Failed"), cancelled: T("Stopped") })[j.state];
        const feat = j.feature === "nextepisode" ? T("Prefetch") : T("Now Playing Cache");
        const of = j.whole ? " " + T("(whole file)") : (j.size ? " " + T("({pct}% of the file)", { pct: Math.round(j.length / j.size * 100) }) : "");
        let amt = j.state === "reading" ? T("{read} of {size} loaded", { read: fmtBytes(j.read), size: fmtBytes(j.length) }) + of :
          (j.state === "done" ? T("{size} loaded", { size: fmtBytes(j.read) }) + of + " " + ago(j.finished) :
          (j.state === "waiting" ? fmtBytes(j.length) + of + (j.delay ? " · " + T("starts {n} s after playback began", { n: j.delay }) : "") : fmtBytes(j.length)));
        if (j.paused) amt += " · " + T("paused: {why}", { why: msg(j.paused) });
        out += '<div class="muted s-fs13">' + esc(feat) + '</div><div class="s-dflex-gap10-aic-m4-0-8-wrap">' +
          (j.paused ? badge("warn", T("Paused")) : badge(j.state, label)) + "<span>" + esc(j.target) + " · " + esc(amt) + "</span></div>";
      });
      out += "</div></div>";
    });
    out += "</section>";

    // runs
    out += '<section class="card s-mb20"><div class="s-dflex-wrap-jcsb-gap10-aib"><h2>' + H("Warm-up Runs") + info(H("“L2ARC grew” compares cache size before and after each run. ZFS fills the L2ARC gradually, so it can lag a little. " +
      "If it stays near zero and “Already cached” stays low on repeat runs, reads aren’t landing in the L2ARC — Health will flag it."), T("warm-up runs")) + '</h2><span class="muted s-fs13">' +
      (isOn("warmup") ? (ST.warmup.next_run ? H("Next run {when}", { when: fmtIso(ST.warmup.next_run) }) : H("No timed runs")) : H("No library has a warm-up")) + "</span></div>" + warmupStatus();
    if (!a.runs.length) out += '<p class="muted">' + H("No runs yet.") + "</p>";
    else {
      out += '<div class="tbl-wrap"><table class="tbl"><thead><tr>' + [N("Started"), N("Files"), N("Read"), N("Already cached"), N("L2ARC grew"), N("Next day"), N("Took"), N("Result")].map(function (c) {
        return '<th scope="col">' + H(c) + (c === "Next day" ? info(H("A day after each run, one quick read from the start of a sample of the files it warmed up shows how many are still on the SSD. " +
          "The L2ARC reuses its space oldest first, so this is how long lead-ins really last on your NAS: if it’s low, warm up more often, or send less of everything else to the SSD (fewer whole files in the Whole File Cache)."), T("Next day")) : "") + "</th>"; }).join("") + "</tr></thead><tbody>";
      a.runs.slice(0, 20).forEach(function (/** @type {Row} */ r) {
        out += '<tr><td class="nw">' + esc(fmtTime(r.started)) + (r.manual ? " " + badge("manual", T("manual")) : "") + '</td><td class="nw">' + fmtNum(r.files) + '</td><td class="nw">' + esc(fmtBytes(r.bytes)) +
          '</td><td class="nw">' + (r.hit_rate == null ? "—" : Math.round(r.hit_rate * 100) + "%") + '</td><td class="nw">' +
          (r.l2_growth == null ? "—" : (r.l2_growth >= 0 ? "+" : "−") + esc(fmtBytes(Math.abs(r.l2_growth)))) + '</td><td class="nw">' +
          (r.next_day == null ? '<span class="muted">' + (Date.now() / 1000 - r.finished < 86400 ? H("tomorrow") : "—") + "</span>" : r.next_day + "%") + '</td><td class="nw">' +
          esc(fmtDur(r.finished - r.started)) + "</td><td>" +
          badge(r.result, /** @type {Row} */ ({ ok: T("OK"), stopped: T("Stopped"), errors: T("Errors") })[r.result] || r.result) + (r.errors ? ' <span class="muted s-fs13">' + H("{n} unreadable", { n: r.errors }) + "</span>" : "") + "</td></tr>";
      });
      out += "</tbody></table></div>";

    }
    out += "</section>";

    out += lastsCard();
    out += coverageCard();

    // events
    out += '<section class="card"><div class="s-dflex-jcsb-gap10-wrap-aic"><h2>' + H("Recent Events") + '</h2></div><div class="log s-mt12" tabindex="0" role="log" aria-label="' + esc(T("Recent Events")) + '">';
    if (!a.events.length) out += '<div class="muted">' + H("Nothing yet.") + "</div>";
    a.events.forEach(function (/** @type {Row} */ e) {
      const t = new Date(e.t * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      const kind = EVENT_KINDS[e.kind] ? T(EVENT_KINDS[e.kind]) : e.kind, pic = EVENT_ICONS[e.kind] ? icon(EVENT_ICONS[e.kind] || "") : '<span class="pic gap"></span>';
      out += '<div class="' + (e.level === "warn" ? "w" : "") + '">' + pic + esc(t) + "  " + esc((kind + "             ").slice(0, Math.max(13, kind.length + 1))) + " " + links(e.message) + "</div>";
    });
    out += "</div></section>";
    return out;
  }

  // ---- Activity: period switch and the "Over time" chart
  let actPeriod = "week", chartMetric = "skips";
  try { actPeriod = localStorage.getItem("pc-period") || "week"; chartMetric = localStorage.getItem("pc-chart") || "skips"; } catch { /* storage unavailable */ }
  const PERIOD_NAMES = [["today", T("Today")], ["week", T("7 days")], ["month", T("30 days")], ["year", T("12 months")]];
  function periodSwitch() {
    return '<div class="seg" role="tablist" aria-label="' + H("Period") + '">' + PERIOD_NAMES.map(function (p) {
      return '<button type="button" role="tab" aria-selected="' + (p[0] === actPeriod) + '" data-period="' + p[0] + '">' + p[1] + "</button>";
    }).join("") + "</div>";
  }
  /** @type {Row} */
  const CHARTS = {
    skips: { name: T("Skips"), keys: [["skips_cached", T("From cache")], ["skips_missed", T("From disk")]], fmt: fmtNum,
      hint: T("Each bar: skips that landed in cached data, and those that had to wait on the disks.") },
    preloaded: { name: T("Data cached ahead"), keys: [["preloaded", T("Read ahead")]], fmt: fmtBytes,
      hint: T("How much Now Playing Cache and Prefetch read ahead for viewers.") },
    retention: { name: T("Still cached"), keys: [["retention", T("Still in RAM 30 min later")]], fmt: pctFmt, max: 100,
      hint: T("Average share of cached-ahead data still in RAM 30 minutes after loading.") },
    busy: { name: T("Disk load"), keys: [["busy", T("Disks busy during streams")]], fmt: pctFmt, max: 100,
      hint: T("How busy the media pool’s disks were, on average, while people watched.") }
  };
  /** @param {string} v */
  function pctFmt(v) { return T("{n}%", { n: v }); }
  // A bar's label in the reader's language: the server sends each bar's start time.
  /** @param {Row} d @param {string} period */
  function barLabel(d, period) {
    if (d.start == null) return d.label;
    const t = new Date(d.start * 1000);
    if (period === "today") return t.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
    if (period === "week") return t.toLocaleDateString(LOCALE, { weekday: "short" });
    if (period === "month") return t.toLocaleDateString(LOCALE, { month: "short", day: "numeric" });
    return t.toLocaleDateString(LOCALE, { month: "short" });
  }
  // ---- Skips served from cache, in detail: each library and the total, and over the period.
  // Each skip counts by how likely it came from cache (report.py: skips_p, skips_by).
  let skipsLib = "*";
  /** @param {Row} r */
  function skipsCard(r) {
    const t = r.tiles.skips, libs = (t.by_lib || []);
    /** @param {number} p @param {number} n */
    const pct = function (p, n) { return n ? Math.round(100 * p / n) : null; };
    /** @param {number} p @param {number} n */
    const bar = function (p, n) {
      const v = pct(p, n);
      if (v == null) return '<div class="sbar"><div class="fempty s-flex1">' + H("No skips") + "</div></div>";
      return '<div class="sbar" title="' + esc(T("{pct}% expected from cache, over {n} skips", { pct: v, n: fmtNum(n) })) + '">' +
        (v ? '<div class="fhit" data-css="flex:' + v + ' 1 0">' + (v >= 10 ? v + "%" : "") + "</div>" : "") +
        (v < 100 ? '<div class="fmiss" data-css="flex:' + (100 - v) + ' 1 0">' + (100 - v >= 10 ? (100 - v) + "%" : "") + "</div>" : "") + "</div>";
    };
    const known = libs.reduce(function (/** @type {Row} */ a, /** @type {Row} */ l) { return a + l.total; }, 0);
    /** @type {Row[]} */ const rows = [{ key: "*", name: T("All libraries"), total: t.total, expected: t.expected, all: true }].concat(libs);
    if (t.total > known) rows.push({ key: "?", name: T("Library not recorded"), total: t.total - known, expected: Math.max(0, t.expected - libs.reduce(function (/** @type {Row} */ a, /** @type {Row} */ l) { return a + l.expected; }, 0)) });
    let out = '<section class="card s-mb20" id="skips"><h2>' + H("Skips Served from Cache") + "</h2>" +
      '<p class="hint">' + H("{period}: each skip counted by how likely it came from cache — where it landed, how long ago that part was cached, and how long cached data lasts in its library.", { period: r.span }) + "</p>";
    out += '<div class="srows">' + rows.map(function (l) {
      return '<div class="lname' + (l.all ? " all" : "") + '">' + (l.all ? "" : libIcon(l.key)) + esc(l.name) + '</div><div>' + bar(l.expected, l.total) + "</div>" +
        '<div class="scount">' + (l.total ? PH(l.total, "{n} skip", "{n} skips") : "") + "</div>";
    }).join("") + "</div>";
    // Over the period: one bar per hour, day or month, as tall as the share expected from cache
    const keyChips = rows.filter(function (l) { return l.key !== "?"; }).map(function (l) {
      return '<button role="tab" type="button" aria-selected="' + (l.key === skipsLib) + '" data-skips-lib="' + l.key + '">' + libIcon(l.key) + esc(l.name) + "</button>";
    }).join("");
    out += '<div class="seg small strong s-m16-0-8" role="tablist" aria-label="' + H("Library") + '">' + keyChips + "</div>";
    const data = (r.series || []).map(function (/** @type {Row} */ d) {
      const nv = skipsLib === "*" ? [d.skips || 0, d.skips_p || 0] : ((d.skips_by || {})[skipsLib] || [0, 0]);
      return { label: barLabel(d, r.period), n: nv[0], p: nv[1] };
    });
    const narrow = window.innerWidth < 640, W = narrow ? 360 : 720, CH = 170, L = 40, R = 8, CT = 8, B = 24, n = Math.max(1, data.length);
    const band = (W - L - R) / n, bw = Math.min(24, Math.max(4, band * 0.6));
    let svg = '<svg class="chart" viewBox="0 0 ' + W + " " + CH + '" role="img" aria-label="' + esc(T("Share of skips expected from cache, {period}", { period: r.span })) + '">';
    [0, 50, 100].forEach(function (v) {
      const y = CT + (CH - CT - B) * (1 - v / 100);
      svg += '<line class="grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + y + '" y2="' + y + '"/><text class="axis" x="' + (L - 6) + '" y="' + (y + 4) + '" text-anchor="end">' + v + "%</text>";
    });
    const every = Math.ceil(n / (narrow ? 6 : 12)); let any = false;
    data.forEach(function (/** @type {Row} */ d, /** @type {number} */ i) {
      const x = L + band * i + (band - bw) / 2, full = CH - CT - B, base = CH - B;
      if (d.n) {
        any = true;
        const v = d.p / d.n, hit = full * v;
        svg += '<g><title>' + esc(d.label + " — " + T("{pct}% expected from cache, over {n} skips", { pct: Math.round(100 * v), n: fmtNum(d.n) })) + "</title>" +
          '<rect class="smissbar" x="' + x + '" y="' + CT + '" width="' + bw + '" height="' + (full - hit) + '" rx="2"/>' +
          '<rect class="shitbar" x="' + x + '" y="' + (base - hit) + '" width="' + bw + '" height="' + hit + '" rx="2"/></g>';
      }
      if (i % every === 0) svg += '<text class="axis" x="' + (x + bw / 2) + '" y="' + (CH - 6) + '" text-anchor="middle">' + esc(d.label) + "</text>";
    });
    svg += "</svg>";
    out += any ? svg : '<p class="muted s-m6-0-0">' + H("No skips in this period.") + "</p>";
    return out + '<p class="help s-m8-0-0"><span class="fkey fhit"></span> ' + H("From cache") + ' &nbsp; <span class="fkey fmiss"></span> ' + H("From the disks") + "</p></section>";
  }

  /** @param {number} v */
  function niceMax(v) {
    if (v <= 0) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v))), m = v / p;
    return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p;
  }
  /** @param {Row} r */
  function chartCard(r) {
    if (!CHARTS[chartMetric]) chartMetric = "skips";  // (e.g. "Next episodes", no longer shown)
    const c = CHARTS[chartMetric], data = (r.series || []).map(function (/** @type {Row} */ d) { return Object.assign({}, d, { label: barLabel(d, r.period) }); });
    const tabs = Object.keys(CHARTS).map(function (k) {
      return '<button type="button" role="tab" aria-selected="' + (k === chartMetric) + '" data-chart="' + k + '">' + esc(CHARTS[k].name) + "</button>";
    }).join("");
    const totals = data.map(function (/** @type {Row} */ d) { return c.keys.reduce(function (/** @type {number} */ t, /** @type {[string, string]} */ k) { return t + (d[k[0]] || 0); }, 0); });
    let scaleTop = c.max || niceMax(Math.max.apply(null, totals.concat([0])));
    if (!c.max && c.fmt === fmtNum && scaleTop % 2) scaleTop += 1;  // counts: keep the middle gridline a whole number
    const narrow = window.innerWidth < 640, W = narrow ? 360 : 720, CH = narrow ? 180 : 200, L = 44, R = 8, CT = 10, B = 26, n = Math.max(1, data.length);
    const band = (W - L - R) / n, bw = Math.min(24, Math.max(4, band * 0.6));
    let svg = '<svg class="chart" viewBox="0 0 ' + W + " " + CH + '" role="img" aria-label="' + H("{chart}, {period}", { chart: c.name, period: r.span }) + '">';
    [0, 0.5, 1].forEach(function (f) {
      const y = CT + (CH - CT - B) * (1 - f);
      svg += '<line class="grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + y + '" y2="' + y + '"/><text class="axis" x="' + (L - 6) + '" y="' + (y + 4) + '" text-anchor="end">' +
        esc(c.fmt(Math.round(scaleTop * f * 10) / 10)) + "</text>";
    });
    const every = Math.ceil(n / (narrow ? 6 : 12)); let any = false;
    data.forEach(function (/** @type {Row} */ d, /** @type {number} */ i) {
      const x = L + band * i + (band - bw) / 2; let y0 = CH - B; const tip = d.label + " — ";
      /** @type {string[]} */
      const parts = [];
      c.keys.forEach(function (/** @type {[string, string]} */ k, /** @type {number} */ j) {
        const v = d[k[0]];
        parts.push(T("{what}: {value}", { what: k[1], value: v == null ? "—" : c.fmt(v) }));
        if (!v) return;
        any = true;
        const h = Math.max(1, (CH - CT - B) * Math.min(v, scaleTop) / scaleTop), last = j === c.keys.length - 1 || !d[c.keys[j + 1] && c.keys[j + 1][0]];
        const gap = j > 0 ? 2 : 0;  // a 2px surface gap between stacked segments
        y0 -= gap;
        const yTop = y0 - h;
        svg += last ? '<path class="s' + j + '" d="M' + x + " " + y0 + "V" + (yTop + Math.min(4, h)) + "q0 -" + Math.min(4, h) + " " + Math.min(4, bw / 2) + " -" + Math.min(4, h) +
          "H" + (x + bw - Math.min(4, bw / 2)) + "q" + Math.min(4, bw / 2) + " 0 " + Math.min(4, bw / 2) + " " + Math.min(4, h) + "V" + y0 + 'Z"/>' :
          '<rect class="s' + j + '" x="' + x + '" y="' + yTop + '" width="' + bw + '" height="' + h + '"/>';
        y0 = yTop;
      });
      svg += '<rect class="hit" x="' + (L + band * i) + '" y="' + CT + '" width="' + band + '" height="' + (CH - CT - B) + '" data-tip="' + esc(tip + parts.join(" · ")) + '"/>';
      if (i % every === 0 || i === n - 1) svg += '<text class="axis" x="' + (L + band * i + band / 2) + '" y="' + (CH - 8) + '" text-anchor="middle">' + esc(d.label) + "</text>";
    });
    svg += "</svg>";
    const legend = c.keys.length > 1 ? '<div class="legend">' + c.keys.map(function (/** @type {Row[]} */ k, /** @type {string} */ j) { return '<span><i class="k' + j + '"></i>' + esc(k[1]) + "</span>"; }).join("") + "</div>" : "";
    const table = '<div class="tbl-wrap"><table class="tbl"><thead><tr><th scope="col">' + esc(r.period === "today" ? T("Hour") : r.period === "year" ? T("Month") : T("Day")) + "</th>" +
      c.keys.map(function (/** @type {Row[]} */ k) { return '<th scope="col">' + esc(k[1]) + "</th>"; }).join("") + "</tr></thead><tbody>" +
      data.map(function (/** @type {Row} */ d) { return "<tr><td>" + esc(d.label) + "</td>" + c.keys.map(function (/** @type {[string, string]} */ k) { return "<td>" + (d[k[0]] == null ? "—" : esc(c.fmt(d[k[0]]))) + "</td>"; }).join("") + "</tr>"; }).join("") +
      "</tbody></table></div>";
    return '<section class="card chartcard s-mb20"><div class="head"><h2>' + H("Over Time") + '</h2><span class="s-flex1"></span><div class="seg small" role="tablist" aria-label="' + H("Chart") + '">' + tabs + "</div></div>" +
      '<p class="hint">' + esc(c.hint) + "</p>" + legend +
      (any ? '<div class="chartwrap">' + svg + '<div class="chart-tip" hidden></div></div>' : '<p class="muted s-m18-0">' + H("Nothing measured in this period yet.") + "</p>") +
      details("chart-table", H("Show as a table"), table) + "</section>";
  }

  // The Activity report card: a verdict, four numbers, a chart, and what needs attention.
  /** @param {Row} r @param {Row} z @param {Row} arc */
  function reportHtml(r, z, arc) {
    if (!r) return "";
    const t = r.tiles; let out = banner(r.verdict, false);
    /** @param {string} title @param {string} big @param {string} sub @param {string} status @param {string} why @param {string} [goTo] */
    function rtile(title, big, sub, status, why, goTo) {
      // go: the detailed view this tile opens (a card further down the page): a click anywhere on it, or its › (the
      // button the keyboard reaches: the tile holds the ⓘ, and a button can't hold another)
      return '<div class="card tile rtile r-' + status + (goTo ? ' rgo" data-goto="' + goTo + '" title="' + esc(T("Show the details")) : "") + '"><div class="muted s-fs13">' + esc(title) + info(esc(why), title) + '</div><div class="big">' + big +
        '</div><div class="muted s-fs13">' + sub + (goTo ? ' <button type="button" class="rmore" data-goto="' + goTo + '" aria-label="' + esc(T("Show the details")) + '">›</button>' : "") + "</div></div>";
    }
    out += '<div class="tiles rtiles">';
    // Weighted by how likely each one really came from cache: how long ago that part was cached,
    // and how long cached data lasts in its library (Metrics → How Long Cached Data Lasts)
    /** @param {number} x @param {number} total */
    function est(x, total) { return total ? Math.round(100 * x / total) : null; }
    const sk = est(t.skips.expected, t.skips.total);
    out += rtile(T("Skips served from cache"), sk == null ? "—" : H("{n}%", { n: sk }),
      t.skips.total ? PH(t.skips.total, "expected, over {n} skip", "expected, over {n} skips") : H("no skips yet"),
      sk == null ? "none" : (sk >= 90 ? "ok" : "warn"),
      T("When someone jumps ahead or back (more than 30 seconds), was that part cached? Each skip counts by how likely it really came from cache: where it landed, how long ago that part was cached (by Now Playing Cache, a whole file, or the lead-in), and how long cached data lasts in that library. Added up, that’s the share of skips expected to have started straight away instead of waiting on the disks."), "skips");
    const fc = t.fully || {};
    out += rtile(T("Fully cached age"), fc.n ? (fc.age ? esc(ageShort(fc.age)) : H("under {age}", { age: ageShort(fc.miss) })) : "—",
      // (the first miss only when it says something the age above doesn't)
      fc.n ? (fc.bound ? PH(fc.n, "no misses in {n} re-read", "no misses in {n} re-reads") :
        (fc.age && ageShort(fc.miss) !== ageShort(fc.age) ? H("first miss at {age}", { age: ageShort(fc.miss) }) + " · " : "") + PH(fc.n, "{n} re-read", "{n} re-reads")) : H("no history yet"),
      !fc.n ? "none" : "ok",
      T("Everything read again up to this age was still cached: of the re-reads in this period, ordered by age, the oldest one before the first that had to come from the disks. With no misses, it lasted at least this long."), "lasts:fully");
    out += rtile(T("Plays started from cache"), t.lead.pct == null ? "—" : H("{n}%", { n: t.lead.pct }),
      t.lead.streams ? PH(t.lead.streams, "expected, over {n} play", "expected, over {n} plays") : H("no plays yet"),
      t.lead.pct == null ? "none" : (t.lead.pct >= 50 ? "ok" : "warn"),
      T("Of everything played, how much started from a lead-in (or whole file) that was already cached — by warm-up, Prefetch, or an earlier play. Each play counts by how likely that lead-in was still there, from how long ago it was cached and how long cached data lasts in its library."), "lasts:fresh");
    out += rtile(T("Data cached ahead"), t.preloaded.bytes ? esc(fmtBytes(t.preloaded.bytes)) : "—",
      (t.preloaded.cached_pct != null ? H("{pct}% was in cache already", { pct: t.preloaded.cached_pct }) : H("by Now Playing Cache and Prefetch")) +
        (t.preloaded.ssd_bytes ? " · " + H("{size} more to the SSD", { size: fmtBytes(t.preloaded.ssd_bytes) }) : ""), t.preloaded.bytes ? "ok" : "none",
      T("How much Now Playing Cache and Prefetch read ahead for viewers, into RAM. The part already in cache cost the disks nothing (each 32 MiB is timed: four times faster than the disks means it came from cache). Prefetch’s L2ARC-only reads, on their way to the SSD in the background, are shown separately."));
    out += "</div>" + chartCard(r) + skipsCard(r);

    if (r.attention.length) {
      out += '<section class="card s-mb20"><h2>' + H("Needs Attention") + '</h2><p class="hint">' + H("Only shows up when something could be better.") + "</p>";
      r.attention.forEach(function (/** @type {Row} */ x) {
        out += itemRow({ status: x.status, title: x.title, detail: x.detail, fix: x.fix },
          x.link ? '<a href="' + esc(x.link) + '" data-nav class="s-fs13">' + H("Go there") + "</a>" : "");
      });
      out += "</section>";
    }

    // RAM limits right now, and how busy the disks were while people watched
    /** @param {Row} ranOut */
    function ramShort(ranOut) {  // what ran out of room in the period, or that nothing did
      const bits = [];
      if (ranOut.ram.limited) bits.push(P(ranOut.ram.limited, "{n} file only partly fitted", "{n} files only partly fitted"));
      if (ranOut.ram.no_room) bits.push(P(ranOut.ram.no_room, "{n} time there was no room at all", "{n} times there was no room at all"));
      return bits.length ? H("{period}: {list}", { period: ranOut.span, list: bits.join(" · ") }) : H("{period}: nothing ran out of room.", { period: ranOut.span });
    }
    /** @param {string} label @param {number} used @param {number} limit */
    function meter(label, used, limit) {
      const pct = limit ? Math.min(100, used / limit * 100) : 0;
      return '<div class="s-m6-0-12"><div class="s-dflex-jcsb-fs13"><span>' + esc(label) + '</span><span class="muted">' +
        H("{used} of {limit}", { used: fmtBytes(used), limit: fmtBytes(limit) }) + '</span></div><div class="meter usage"><div data-css="width:' + pct.toFixed(1) + '%"></div></div></div>';
    }
    out += '<div class="cols2 s-mb20"><section class="card"><h2>' + H("RAM Limits") + '</h2><p class="hint">' + H("In use right now, by streams that are playing.") + "</p>" +
      meter(T("Now Playing Cache"), r.ram.nowplaying.in_use, r.ram.nowplaying.limit) + meter(T("Prefetch"), r.ram.nextepisode.in_use, r.ram.nextepisode.limit) +
      '<div class="muted s-fs13">' + ramShort(r) + "</div></section>";
    out += '<section class="card"><h2>' + H("Disks While People Watched") + '</h2><p class="hint">' + H("How busy the media pool’s disks were during streams.") + "</p>";
    if (r.disk.avg == null) out += '<p class="muted s-m0">' + H("Measured during streams; nothing yet.") + "</p>";
    else out += '<div class="big s-fs28">' + H("{n}% <small class=\"muted s-fs14\">average</small>", { n: r.disk.avg }) + '</div><div class="meter usage"><div data-css="width:' + r.disk.avg + '%"></div></div>' +
      '<div class="muted s-fs13-mt6">' + PH(r.disk.streams, "Peak {peak}% · over {n} stream", "Peak {peak}% · over {n} streams", { peak: r.disk.peak }) + "</div>";
    if (z.l2_total && arc) {
      out += '<div class="muted s-fs13-mt12">' + H("L2ARC (SSD cache): {used} of {total} filled", { used: fmtBytes(arc.l2_asize), total: fmtBytes(z.l2_total) }) + "</div>";
    }
    out += "</section></div>";
    return out;
  }

  // The Dionysus at each mirror's site (peerlink.py): found from that Plex server's addresses, paired by itself through the
  // synced folders when that's safe, then asked directly — what Mirror Checks' disk comparison relies on. One block per
  // server some library is mirrored by, with its five lights and Pair Now, Unpair; the found/paired/talking light is on the Mirror page too.
  /** @param {string} key */
  function mirrorName(key) {
    const p2 = ST.plex2 || {}, p = (p2.pairs || {})[key], st = (p2.states || {})[key] || {};
    return (p && p.name) || st.name || T("the mirror");
  }
  // The mark of each thing Dionysus connects to, before its card's heading (System) and beside an address reached through
  // it (lightEach): from Simple Icons (CC0, simpleicons.org), in their own colours — a mark whose colour is near black or
  // white on a tile of that colour, as its app icon is, so it shows in light and dark alike; Plex's chevron drawn here.
  // Trademarks of their owners.
  /** @type {Record<string, string>} */
  const BRANDS = {
    plex: '<path fill="#E5A00D" d="M3.5 2h7.2L20 12l-9.3 10H3.5l9.3-10z"/>',
    cloudflare: '<path fill="#F38020" d="M16.5088 16.8447c.1475-.5068.0908-.9707-.1553-1.3154-.2246-.3164-.6045-.499-1.0615-.5205l-8.6592-.1123a.1559.1559 0 0 1-.1333-.0713c-.0283-.042-.0351-.0986-.021-.1553.0278-.084.1123-.1484.2036-.1562l8.7359-.1123c1.0351-.0489 2.1601-.8868 2.5537-1.9136l.499-1.3013c.0215-.0561.0293-.1128.0147-.168-.5625-2.5463-2.835-4.4453-5.5499-4.4453-2.5039 0-4.6284 1.6177-5.3876 3.8614-.4927-.3658-1.1187-.5625-1.794-.499-1.2026.119-2.1665 1.083-2.2861 2.2856-.0283.31-.0069.6128.0635.894C1.5683 13.171 0 14.7754 0 16.752c0 .1748.0142.3515.0352.5273.0141.083.0844.1475.1689.1475h15.9814c.0909 0 .1758-.0645.2032-.1553l.12-.4268zm2.7568-5.5634c-.0771 0-.1611 0-.2383.0112-.0566 0-.1054.0415-.127.0976l-.3378 1.1744c-.1475.5068-.0918.9707.1543 1.3164.2256.3164.6055.498 1.0625.5195l1.8437.1133c.0557 0 .1055.0263.1329.0703.0283.043.0351.1074.0214.1562-.0283.084-.1132.1485-.204.1553l-1.921.1123c-1.041.0488-2.1582.8867-2.5527 1.914l-.1406.3585c-.0283.0713.0215.1416.0986.1416h6.5977c.0771 0 .1474-.0489.169-.126.1122-.4082.1757-.837.1757-1.2803 0-2.6025-2.125-4.727-4.7344-4.727"/>',
    // (Tailscale's mark is near black, lost on a dark page: drawn as its app icon is — white dots on its own dark tile —
    // so it reads on any ground, without leaning on the page's colours)
    tailscale: '<rect width="24" height="24" rx="5" fill="#242424"/><path fill="#FFF" transform="translate(4 4) scale(.6667)" d="M24 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0zm-9 9a3 3 0 1 1-6 0 3 3 0 0 1 6 0zm0-9a3 3 0 1 1-6 0 3 3 0 0 1 6 0zm6-6a3 3 0 1 1 0-6 3 3 0 0 1 0 6zm0-.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM3 24a3 3 0 1 1 0-6 3 3 0 0 1 0 6zm0-.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zm18 .5a3 3 0 1 1 0-6 3 3 0 0 1 0 6zm0-.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM6 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0zm9-9a3 3 0 1 1-6 0 3 3 0 0 1 6 0zm-3 2.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM6 3a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM3 5.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z"/>',
    jellyfin: '<path fill="#00A4DC" d="M12 .002C8.826.002-1.398 18.537.16 21.666c1.56 3.129 22.14 3.094 23.682 0C25.384 18.573 15.177 0 12 0zm7.76 18.949c-1.008 2.028-14.493 2.05-15.514 0C3.224 16.9 9.92 4.755 12.003 4.755c2.081 0 8.77 12.166 7.759 14.196zM12 9.198c-1.054 0-4.446 6.15-3.93 7.189.518 1.04 7.348 1.027 7.86 0 .511-1.027-2.874-7.19-3.93-7.19z"/>',
    emby: '<path fill="#52B54B" d="M11.041 0c-.007 0-1.456 1.43-3.219 3.176L4.615 6.352l.512.513.512.512-2.819 2.791L0 12.961l1.83 1.848c1.006 1.016 2.438 2.46 3.182 3.209l1.351 1.359.508-.496c.28-.273.515-.498.524-.498.008 0 1.266 1.264 2.794 2.808L12.97 24l.187-.182c.23-.225 5.007-4.95 5.717-5.656l.52-.516-.502-.513c-.276-.282-.5-.52-.496-.53.003-.009 1.264-1.26 2.802-2.783 1.538-1.522 2.8-2.776 2.803-2.785.005-.012-3.617-3.684-6.107-6.193L17.65 4.6l-.505.505c-.279.278-.517.501-.53.497-.013-.005-1.27-1.267-2.793-2.805A449.655 449.655 0 0011.041 0zM9.223 7.367c.091.038 7.951 4.608 7.957 4.627.003.013-1.781 1.056-3.965 2.32a999.898 999.898 0 01-3.996 2.307c-.019.006-.026-1.266-.026-4.629 0-3.7.007-4.634.03-4.625Z"/>',
    audiobookshelf: '<path fill="#82612C" d="M12 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0Zm-.023.402A11.598 11.598 0 0 1 23.575 12a11.598 11.598 0 0 1-11.598 11.598A11.598 11.598 0 0 1 .378 12 11.598 11.598 0 0 1 11.977.402Zm0 1.776a7.093 7.093 0 0 0-7.092 7.093v1.536a6.395 6.395 0 0 0-.439.33.35.35 0 0 0-.126.27v1.84a.36.36 0 0 0 .126.272c.22.182.722.564 1.504.956v.179c0 .483.31.873.694.873.384 0 .694-.392.694-.873v-4.415c0-.483-.31-.873-.694-.873-.369 0-.67.359-.694.812h-.002v-.91a6.027 6.027 0 1 1 12.054.003v.91c-.025-.454-.326-.813-.695-.813-.384 0-.694.391-.694.873v4.415c0 .483.31.873.694.873.384 0 .695-.392.695-.873v-.179a7.964 7.964 0 0 0 1.503-.956.35.35 0 0 0 .126-.272v-1.843a.342.342 0 0 0-.124-.27 5.932 5.932 0 0 0-.438-.329V9.271a7.093 7.093 0 0 0-7.092-7.093zm-3.34 5.548a.84.84 0 0 0-.84.84v9.405c0 .464.376.84.84.84h.866a.84.84 0 0 0 .84-.84V8.566a.84.84 0 0 0-.84-.84Zm2.905 0a.84.84 0 0 0-.84.84v9.405c0 .464.377.84.84.84h.867a.84.84 0 0 0 .84-.84V8.566a.84.84 0 0 0-.84-.84zm2.908 0a.84.84 0 0 0-.84.84v9.405c0 .464.376.84.84.84h.867a.84.84 0 0 0 .84-.84V8.566a.84.84 0 0 0-.84-.84zM8.112 9.983h1.915v.2H8.112Zm2.906 0h1.915v.2h-1.915Zm2.908 0h1.915v.2h-1.915zm-7.58 9.119a.633.633 0 0 0 0 1.265h11.26a.632.632 0 0 0 0-1.265z"/>',
    truenas: '<path fill="#0095D5" d="M24 10.049v5.114l-10.949 6.324v-5.114L24 10.049zm-24 0v5.114l10.956 6.324v-5.114L0 10.049zm12.004-.605l-4.433 2.559 4.433 2.559 4.429-2.559-4.429-2.559zm10.952-1.207l-9.905-5.723v5.118l5.473 3.164 4.432-2.559zm-12-.605V2.513L1.044 8.236l4.432 2.555 5.48-3.159z"/>',
    mqtt: '<path fill="#660066" d="M10.657 23.994h-9.45A1.212 1.212 0 0 1 0 22.788v-9.18h.071c5.784 0 10.504 4.65 10.586 10.386Zm7.606 0h-4.045C14.135 16.246 7.795 9.977 0 9.942V6.038h.071c9.983 0 18.121 8.044 18.192 17.956Zm4.53 0h-.97C21.754 12.071 11.995 2.407 0 2.372v-1.16C0 .55.544.006 1.207.006h7.64C15.733 2.49 21.257 7.789 24 14.508v8.291c0 .663-.544 1.195-1.207 1.195ZM16.713.006h6.092A1.19 1.19 0 0 1 24 1.2v5.914c-.91-1.242-2.046-2.65-3.158-3.762C19.588 2.11 18.122.987 16.714.005Z"/>',
    homeassistant: '<path fill="#18BCF2" d="M22.939 10.627 13.061.749a1.505 1.505 0 0 0-2.121 0l-9.879 9.878C.478 11.21 0 12.363 0 13.187v9c0 .826.675 1.5 1.5 1.5h9.227l-4.063-4.062a2.034 2.034 0 0 1-.664.113c-1.13 0-2.05-.92-2.05-2.05s.92-2.05 2.05-2.05 2.05.92 2.05 2.05c0 .233-.041.456-.113.665l3.163 3.163V9.928a2.05 2.05 0 0 1-1.15-1.84c0-1.13.92-2.05 2.05-2.05s2.05.92 2.05 2.05a2.05 2.05 0 0 1-1.15 1.84v8.127l3.146-3.146A2.051 2.051 0 0 1 18 12.239c1.13 0 2.05.92 2.05 2.05s-.92 2.05-2.05 2.05c-.25 0-.488-.047-.709-.13L12.9 20.602v3.088h9.6c.825 0 1.5-.675 1.5-1.5v-9c0-.825-.477-1.977-1.061-2.561z"/>',
    nodered: '<path fill="#8F0000" d="M3 0C1.338 0 0 1.338 0 3v6.107h2.858c1.092 0 1.97.868 1.964 1.96v.021c.812-.095 1.312-.352 1.674-.683.416-.382.69-.91 1.016-1.499.325-.59.71-1.244 1.408-1.723.575-.395 1.355-.644 2.384-.686v-.45c0-1.092.88-1.976 1.972-1.976h7.893c1.091 0 1.974.884 1.974 1.976v1.942c0 1.091-.883 2.029-1.974 2.029h-7.893c-1.092 0-1.972-.938-1.972-2.03v-.453c-.853.037-1.408.236-1.798.504-.48.33-.774.802-1.086 1.368-.312.565-.63 1.22-1.222 1.763l-.077.069c3.071.415 4.465 1.555 5.651 2.593 1.39 1.215 2.476 2.275 6.3 2.288v-.46c0-1.092.894-1.946 1.986-1.946H24V3c0-1.662-1.338-3-3-3zm10.276 5.41c-.369 0-.687.268-.687.637v1.942c0 .368.318.636.687.636h7.892a.614.614 0 0 0 .635-.636V6.047a.614.614 0 0 0-.635-.636zM0 10.448v3.267h2.858a.696.696 0 0 0 .678-.69v-1.942c0-.368-.31-.635-.678-.635zm4.821 1.67v.907A1.965 1.965 0 0 1 2.858 15H0v6c0 1.662 1.338 3 3 3h18c1.662 0 3-1.338 3-3v-1.393h-2.942c-1.092 0-1.986-.913-1.986-2.005v-.445c-4.046-.032-5.598-1.333-6.983-2.544-1.437-1.257-2.751-2.431-7.268-2.496zM21.058 15a.644.644 0 0 0-.647.66v1.942c0 .368.278.612.647.612H24V15z"/>',
    openhab: '<path fill="#E64A19" d="m12 9.103-9.76 9.768c-.376-.553-.725-1.123-.998-1.738l9.39-9.397L12 6.368l1.368 1.368 6.931 6.931-.01.035-.136.403-.156.393-.174.384-.192.374-.175.304L12 9.103zM12 0C5.39 0 0 5.39 0 12c0 1.306.211 2.563.6 3.741l.893-.893.668-.67A10.039 10.039 0 0 1 1.922 12C1.922 6.45 6.45 1.922 12 1.922S22.078 6.449 22.078 12c0 5.55-4.527 10.078-10.078 10.078a10.06 10.06 0 0 1-7.698-3.588l-.012.012-.309.309-.308.309-.308.308-.424.425C5.144 22.39 8.39 24 12.001 24 18.61 24 24 18.61 24 12S18.61 0 12 0z"/>',
    openzfs: '<path fill="#2A667F" d="M19.3573 3.4035a.6337.6337 0 0 1-.9017 0 .64.64 0 0 1 0-.9043.6337.6337 0 0 1 .9017 0 .6287.6287 0 0 1 0 .9043m-.1407 17.8587c-.4348.4332-1.1383.4332-1.5731 0-.4349-.4396-.4349-1.1429 0-1.5762.4348-.4333 1.1447-.4333 1.5731 0a1.1038 1.1038 0 0 1 0 1.5762m-3.7218-2.1539c-.4348-.4333-.4348-1.1428 0-1.5698.4349-.4396 1.1447-.4396 1.5731 0 .4349.4332.4349 1.1428 0 1.5698-.4348.4396-1.1446.4396-1.5731 0m-.5755 2.1539c-.4349.4332-1.1447.4332-1.5732 0-.4348-.4396-.4348-1.1429 0-1.5762.4349-.4333 1.1447-.4333 1.5732 0 .4348.4333.4348 1.1429 0 1.5762m-3.7219-2.1539c-.4412-.4333-.4412-1.1428 0-1.5698a1.1032 1.1032 0 0 1 1.5732 0c.4348.4332.4348 1.1428 0 1.5698-.4349.4396-1.1447.4396-1.5732 0m-.5755 2.1539c-.4349.4332-1.1447.4332-1.5731 0-.4349-.4396-.4349-1.1429 0-1.5762.4348-.4333 1.1446-.4333 1.5731 0 .4349.4333.4349 1.1429 0 1.5762m-3.7282-2.1539c-.4349-.4333-.4349-1.1428 0-1.5698.4412-.4396 1.1447-.4396 1.5795 0 .4349.4332.4349 1.1428 0 1.5698-.4348.4333-1.1447.4396-1.5795 0m-.5692 2.1476c-.4348.4395-1.1446.4395-1.5731 0-.4412-.4333-.4412-1.1429 0-1.5699a1.1032 1.1032 0 0 1 1.5731 0c.4349.4333.4349 1.1429 0 1.5699M4.6043 2.5809c.2558-.2512.6587-.2512.908 0a.64.64 0 0 1 0 .9042c-.2493.2512-.6586.2512-.908 0-.243-.2512-.2494-.653 0-.9043M5.992 3.9686c.2494-.2512.6587-.2512.908 0a.64.64 0 0 1 0 .9042c-.2493.245-.6586.245-.908 0a.64.64 0 0 1 0-.9042m1.3877 1.3815c.2494-.245.6587-.245.908 0 .2495.2512.2495.6593 0 .9042-.2493.2512-.6586.2512-.908 0-.2494-.2449-.2494-.653 0-.9042m0-2.7693c.2494-.2511.6587-.2511.908 0a.64.64 0 0 1 0 .9043c-.2493.2512-.6586.2449-.908 0a.64.64 0 0 1 0-.9043m1.3877 4.157c.2494-.2449.6587-.2511.908 0a.64.64 0 0 1 0 .9043c-.2493.2511-.6586.2511-.908 0a.64.64 0 0 1 0-.9043m0-2.7692c.2494-.2512.6587-.2512.908 0a.64.64 0 0 1 0 .9042c-.2493.2512-.6586.2512-.908 0-.2494-.2511-.2494-.6593 0-.9042m1.3877-1.3878c.2494-.2511.6523-.2511.908 0a.64.64 0 0 1 0 .9043c-.2557.2512-.6586.2512-.908 0a.64.64 0 0 1 0-.9043m1.3877 4.157c.2494-.2511.6522-.2449.9016 0 .2494.2512.2494.6594 0 .9043-.243.2511-.6522.2511-.9016 0a.64.64 0 0 1 0-.9043m0-2.7692a.6337.6337 0 0 1 .9016 0c.2558.2449.2494.653 0 .9042-.2494.245-.6522.245-.9016 0-.2494-.2511-.2494-.6593 0-.9042m1.3877-1.3878a.6337.6337 0 0 1 .9016 0 .64.64 0 0 1 0 .9043.6337.6337 0 0 1-.9016 0 .64.64 0 0 1 0-.9043m.4284 12.8038c.4349-.4333 1.1447-.4333 1.5732 0 .4348.4396.4348 1.1429 0 1.5762-.4349.4332-1.1447.4332-1.5732 0-.4348-.4396-.4348-1.1429 0-1.5762m.4732-6.3924a.6337.6337 0 0 1-.9016 0c-.2494-.245-.2494-.6531 0-.9043a.6393.6393 0 0 1 .9016.0063c.2494.2449.2494.653 0 .898m0-2.7693a.6337.6337 0 0 1-.9016 0 .64.64 0 0 1 0-.9042.6337.6337 0 0 1 .9016 0 .64.64 0 0 1 0 .9042m-2.2893 3.2528c.2494-.245.6522-.245.9016 0 .2494.2511.2494.6593 0 .9042a.6337.6337 0 0 1-.9016 0 .64.64 0 0 1 0-.9042m-.339 3.7614c.4349-.4396 1.1447-.4396 1.5732 0a1.1038 1.1038 0 0 1 0 1.576c-.4349.4334-1.1383.4334-1.5732 0-.4348-.4395-.4348-1.1428 0-1.576m-.5691 2.1475c.4348.4396.4348 1.1429 0 1.5762-.4413.4332-1.1447.4332-1.5795 0-.4349-.4333-.4349-1.1429 0-1.5762.4348-.4333 1.1446-.4333 1.5795 0m-.4796-10.066c.2494-.2511.6523-.2511.908 0 .243.2513.243.6531 0 .9043-.2557.2512-.6586.2512-.908 0a.64.64 0 0 1 0-.9042m0 2.7755a.6394.6394 0 0 1 .9017-.0063c.2494.2512.2494.6593 0 .9105-.2494.245-.6523.245-.9017 0-.2494-.2512-.2494-.6593 0-.9042m4.163-1.3878a.6337.6337 0 0 1 .9017 0 .64.64 0 0 1 0 .9043.6337.6337 0 0 1-.9017 0 .64.64 0 0 1 0-.9043m0-2.7755c.2494-.2449.6523-.2449.9017 0 .2494.2512.2494.6594 0 .9043a.6337.6337 0 0 1-.9017 0c-.2494-.245-.2494-.6531 0-.9043m1.3877 1.3878a.6337.6337 0 0 1 .9017 0 .64.64 0 0 1 0 .9042.6337.6337 0 0 1-.9017 0 .64.64 0 0 1 0-.9042m0-2.7693a.6337.6337 0 0 1 .9017 0c.2494.245.2494.6531 0 .898a.6337.6337 0 0 1-.9017 0c-.2494-.2449-.2494-.653 0-.898m1.3877 1.3815c.2494-.2449.6523-.2449.9017 0a.64.64 0 0 1 0 .9043.6337.6337 0 0 1-.9017 0c-.2494-.245-.2494-.6531 0-.9043M24 1.8273C24 .8226 23.1878 0 22.171 0H1.8354C.825 0 0 .8163 0 1.8273V8.81h2.7242L0 15.19v6.9764C0 23.1711.8185 24 1.8353 24h20.3358C23.1815 24 24 23.1774 24 22.1664V15.19h-2.7242L24 8.81Z"/>',
    syncthing: '<path fill="#0891D1" d="M12 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0zm0 2.412c3.115 0 5.885 1.5 7.629 3.815a1.834 1.834 0 0 1 1.564 3.162c.23.818.354 1.68.354 2.57a9.504 9.504 0 0 1-2.166 6.05c.128.281.189.595.162.92a1.854 1.854 0 0 1-2.004 1.678 1.86 1.86 0 0 1-.877-.322A9.486 9.486 0 0 1 12 21.505c-3.84 0-7.154-2.277-8.668-5.552-.3-.01-.601-.092-.879-.254-.858-.51-1.144-1.634-.633-2.513.164-.276.39-.493.653-.643a9.62 9.62 0 0 1-.02-.584c0-5.265 4.282-9.547 9.547-9.547zm0 1.227a8.311 8.311 0 0 0-8.31 8.683c.22.036.439.111.644.23.323.2.564.484.713.805l6.984-.644a1.78 1.78 0 0 1 .787-1.08c.288-.19.612-.286.936-.295.34-.01.68.08.978.254l3.51-2.914a1.82 1.82 0 0 1 .317-1.84A8.3 8.3 0 0 0 12 3.638zm7.027 5.98-3.502 2.91a1.829 1.829 0 0 1-.23 1.719l1.904 2.744c.212-.06.436-.085.668-.066.238.024.46.092.66.193a8.285 8.285 0 0 0 1.793-5.16 8.38 8.38 0 0 0-.265-2.092 1.835 1.835 0 0 1-1.028-.248zm-6.886 4.315-6.975.644a1.8 1.8 0 0 1-.66 1.004A8.312 8.312 0 0 0 12 20.279a8.294 8.294 0 0 0 3.938-.986 1.845 1.845 0 0 1-.075-.69c.028-.341.148-.65.332-.908L14.29 14.95a1.839 1.839 0 0 1-2.148-1.015z"/>'
  };
  /** @param {string} name */
  function brand(name) { return BRANDS[name] ? '<svg class="brandmark" viewBox="0 0 24 24" aria-hidden="true">' + BRANDS[name] + "</svg>" : ""; }
  // The icons of the app's own places, drawn as the menu's are (strokes on a 24 grid): one per tool, part of its definition
  // (TOOLS, where icon() finds it), and here one per card on the System page and the menu's own, so a place is known by
  // its picture before its name is read.
  /** @type {Record<string, string>} */
  const ICONS = {
    tools: '<path d="M14.7 6.3a4 4 0 0 0 5 5L22 9l-3-3-2.3 1.3a4 4 0 0 0-2 0z"/><path d="m14 10-9.5 9.5a2.1 2.1 0 0 0 3 3L17 13"/><path d="M5 5l3 3"/>',
    mirror: '<path d="M4 3h16a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM4 14h16a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2z"/><path d="M6 6.5h.01M6 17.5h.01"/>',
    library: '<path d="M4 4h4v16H4zM10 4h4v16h-4z"/><path d="m16 5 3.8-1 3 15.6-3.8 1z"/>',
    watched: '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/>',
    uses: '<path d="M12 22v-5M9 8V2M15 8V2M18 8v5a6 6 0 0 1-12 0V8z"/>',
    access: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    prefs: '<path d="M20 7h-9M14 17H5"/><circle cx="17" cy="17" r="3"/><circle cx="7" cy="7" r="3"/>',
    updates: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>',
    speed: '<path d="m12 14 4-4"/><path d="M3.34 19a10 10 0 1 1 17.32 0"/>',
    mappings: '<path d="m16 3 4 4-4 4M20 7H4M8 21l-4-4 4-4M4 17h16"/>',
    home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9v11h14V9"/><path d="M10 20v-6h4v6"/>',
    globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15 15 0 0 1 0 20 15 15 0 0 1 0-20z"/>',
    themes: '<path d="M12 22a10 10 0 1 1 10-10c0 2.8-2.2 4-4.5 4H15a2 2 0 0 0-1.5 3.3c.4.5.5 1 .5 1.5 0 .7-.6 1.2-2 1.2z"/><circle cx="7.5" cy="11" r="1.2"/><circle cx="10.5" cy="7" r="1.2"/><circle cx="15.5" cy="7.5" r="1.2"/>'
  };
  // a place's icon by its name: a tool's from its definition, the rest from ICONS — the one way an icon is drawn
  /** @param {string} name */
  function icon(name) {
    const t = toolOf(name), d = t ? t.icon : ICONS[name];
    return d ? '<svg class="ico pic" viewBox="0 0 24 24" aria-hidden="true">' + d + "</svg>" : "";
  }
  // the icon of a file job: the tool's, the dataset's for a conversion, the optimizer's otherwise
  /** @param {Row} job */
  function jobIcon(job) { return icon(job.kind === "tool" ? job.tool : job.kind === "fix" ? ((ST.health_fixes || {})[job.mode] || {}).page : job.kind === "copy" ? "dataset" : "optimizer"); }
  // a check with a fix, by its id: its name (a fix's run is named for it: libhealth.fixes, the state's health_fixes)
  /** @param {string} id */
  function fixName(id) { const f = (ST.health_fixes || {})[id]; return f ? msg(f.name) : id || ""; }
  // a run that changes things a row or an item at a time, with a backup first and Revert after: a tool's Apply, a check's Fix
  /** @param {Row} j */
  function changesRun(j) { return j.kind === "tool" || j.kind === "fix"; }
  // A Dionysus's fingerprint (of its own key: one per server, the same wherever it's shown) as a picture, Syncthing's way: a
  // 5×5 grid mirrored left to right, its cells read off the fingerprint's bits, in the text's colour — known at a glance
  // before the code is read. Sizes: "" (large, with the code), "md" (beside a line), "sm" (before a name).
  // an identity's picture: Syncthing's identicon of its ID (stIdenticon), whatever the ID is — Syncthing's device ID where
  // Syncthing is there, this app's own fingerprint where it isn't — so every mark is drawn one way
  /** @param {string} id @param {string} [size] */
  function identicon(id, size) {
    if (!id) return "";
    return stIdenticon(id).replace('class="identicon"', 'class="identicon' + (size ? " " + size : "") + '"');
  }
  // how an identity was had, for its ⓘ
  /** @param {Row} idn */
  function identitySource(idn) {
    return idn.source === "plex" ? T("Plex’s machine identifier, which Plex gives everyone who asks; it stays through moves and reinstalls.")
      : idn.source === "truenas" ? T("TrueNAS’s id for this host, through its API: it stays through updates and reinstalls of the apps, and changes only with a fresh TrueNAS install.")
      : idn.source === "certificate" && idn.name === "TrueNAS" ? T("TrueNAS’s web certificate, since no API key is in; a key gives the host’s own id, which outlives a new certificate.")
      : idn.source === "syncthing" ? T("Syncthing’s device ID, read through its API.") : idn.source === "certificate" ? T("Syncthing’s device ID, read off its sync port’s certificate.")
      : idn.source === "syncthing-device" ? T("The Syncthing device connected from the mirror’s address, since the Dionysus there doesn’t say yet (an older build).")
      : T("This Dionysus’s own key, since no Syncthing is known here.");
  }
  // the other side's fingerprint, at the top right of its lights: its picture, its code and what to compare it with
  /** @param {Row} lk */
  function peerMark(lk) {
    const idn = lk.identity || (lk.fingerprint ? { id: lk.fingerprint, short: lk.fingerprint, source: "own" } : null);
    if (!idn) return "";
    return '<div class="fpmark"><div class="fpstack">' + identicon(idn.id) + '<span class="fpcode" title="' + esc(idn.id) + '">' + esc(idn.short) + "</span></div>" +
      info(H("{name}’s fingerprint, the picture and code the Dionysus there shows as its own, at the top right of its own Mirror Dionysus card. Compare the two before pairing by hand, or when in doubt that this is it. This one’s own is at the top right of this card, and beside the app’s name in the menu.", { name: lk.name }), T("{name} fingerprint", { name: lk.name })) + "</div>";
  }
  /** @param {Row} lk @param {Row} pe */
  function peerServerBlock(lk, pe) {
    const lt = lk.lights || {}, sid = lk.server, url = ((S.peer || {}).servers || {})[sid] || {};
    const peerSign = peerMark(lk);
    let out = '<fieldset class="sub"><legend>' + (peerSign ? identicon(lk.fingerprint, "sm") : "") + esc(lk.name) + "</legend>" +
      '<div class="lights' + (peerSign ? " marked" : "") + '">' + peerSign + integrationLights("peer", false, null, null, { found: lt.found, key: lt.paired, api: lt.api, talking: lt.talking, folders: lt.folders, version: lt.version }) + "</div>" +
      '<div class="grid"><div class="fld"><label for="s-peerurl-' + esc(sid) + '">' + H("Its address") + '</label>' +
      '<input id="s-peerurl-' + esc(sid) + '" type="text" value="' + esc(url.url || "") + '" placeholder="' + esc(lk.detected || "192.168.1.20:8642") + '" data-peerurl="' + esc(sid) + '">' +
      (url.url ? ' <button type="button" class="revert" data-peerurl-revert="' + esc(sid) + '" title="' + H("Back to the default ({value})", { value: T("found by itself") }) + '">↺</button>' : "") +
      '<div class="help">' + H("Found by itself. Enter it when the other one runs on another port, or is reached at another address: host:port is enough. Once paired, the two move to HTTPS by themselves.") + "</div></div></div>";
    if (lk.window) {  // (open here: this side's one-time code, and a link to the other one's Pair Now, where it's known)
      const there = (lk.detected || (lk.paired || {}).url || url.url || "").replace(/\/+$/, "");
      const code = (lk.code || "").replace(/^(.{4})(.{4})$/, "$1-$2");
      out += '<div class="note">' + (code
        ? H("Pairing is open for {n} more minutes. This side’s code is <strong>{code}</strong>: entering it with Pair Now on the other Dionysus proves the pairing.", { n: Math.max(1, Math.ceil(lk.window / 60)), code: code })
        : H("Pairing is open for {n} more minutes: press Pair Now on the other Dionysus too.", { n: Math.max(1, Math.ceil(lk.window / 60)) })) +
        (there ? ' <a href="' + esc(there) + '/system#peer" target="_blank" rel="noopener">' + H("Open Pair Now on the other one ↗") + "</a>" : "") +
        // (the code with Copy beside it, as a command is shown: to paste into the other side without selecting it)
        (code ? '<div class="cmd"><code>' + esc(code) + '</code><button class="btn" type="button" data-copy="' + esc(code) + '">' + H("Copy") + "</button></div>" : "") + "</div>";
    }
    const asked = !!((pe.asked || {})[sid]);
    const unproven = !!(lk.paired && !lk.paired.proven);  // (paired, but nothing vouched for it: Pair Now with the code proves it)
    // one pairing per server: Pair Now while there's none (or the other side asks for a new one, or it isn't proven), Unpair while there is
    out += '<div class="acts">' + (!lk.paired || asked || unproven ? '<input type="text" class="mono" maxlength="9" data-paircode="' + esc(sid) +
      '" placeholder="' + H("code from the other side") + '" aria-label="' + H("Pairing code shown on the other Dionysus") + '">' +
      '<button class="btn' + ((lt.found && lt.found.status === "ok" && !lk.paired) || asked ? " pri" : "") + '" type="button" data-act="peer-pair" data-server="' + esc(sid) + '">' + H("Pair Now") + "</button>" +
      info(H("Opens pairing for 10 minutes, without waiting for the synced folder or the mirror’s address: press it on both. Each side shows a one-time code; type one side’s code into the other before pressing, and the pairing is proven — without it the two still pair, but only read from each other. The fingerprints tell you it’s the right machine: what each shows for the other is what the other shows as its own."), T("Pair Now")) : "") +
      (lk.paired ? '<button class="btn" type="button" data-act="peer-unpair" data-server="' + esc(sid) + '" title="' + H("Forgets the pairing on both sides. Neither pairs again by itself: Pair Now on both does.") + '">' + H("Unpair") + "</button>" : "") + "</div>";
    return out + "</fieldset>";
  }
  function peerCard() {
    const pe = ST.peer || {}, ps = S.peer || {}, own = pe.own || {}, peerLinks = Object.keys(pe.links || {}).map(function (k) { return pe.links[k]; });
    let out = '<section class="card' + (integrationMark("peer", own.name || T("This Dionysus")) ? " hasfp" : "") + '" id="peer">' + integrationMark("peer", own.name || T("This Dionysus")) + "<h2>" + icon("mirror") + H("Mirror Dionysus") + ' <span class="muted s-fw400-fs14">· ' + H("optional") + "</span></h2>" +
      '<p class="hint">' + H("The Dionysus at the site of each server your libraries are mirrored by, if there is one. The two talk directly, over your network or a VPN, so Mirror Checks can compare both sites’ files.") +
      info(H("They find each other from the mirror’s Plex addresses, and pair by themselves when it’s safe: each writes a public key into the synced .plexcache folder, and a pairing is taken only from the mirror’s address, with the key the folder carried. " +
        "Every request after that is signed with a key the two work out from those, which never leaves either side. What they ask each other only reads: how each side is, and a library’s list of files.<br><br>" +
        "Meant for your network, a VPN or Tailscale: don’t open its port to the internet."), T("Mirror Dionysus")) + "</p>" +
      '<div class="s-mt10">' + setRow("peer_enabled") + "</div>";
    if (!ps.enabled) return out + "</section>";
    out += setRow("peer_auto_pair");
    out += setRow("peer_remote_update");
    out += '<div class="grid">' + setRow("peer_port") + "</div>";
    // (and over HTTPS where its own is on: a paired Dionysus learns its certificate authority over the pairing, nothing to trust by hand)
    if ((own.addresses || []).length) out += '<div class="det">' + ((ST.https || {}).on
      ? H("This one answers at {addresses}, port {port}, over HTTPS: a paired Dionysus learns its certificate authority through the pairing.", { addresses: own.addresses.join(", "), port: String(own.port) })
      : H("This one answers at {addresses}, port {port}.", { addresses: own.addresses.join(", "), port: String(own.port) })) + "</div>";
    if (!peerLinks.length) return out + '<div class="det muted">' + H("No library is mirrored yet: the Dionysus at a mirror’s site is looked for once one is (<a href=\"/mirrors\" data-nav>Mirror</a>).") + "</div></section>";
    out += peerLinks.map(function (lk) { return peerServerBlock(lk, pe); }).join("") +
      '<div class="acts"><button class="btn' + (pe.busy ? " spinning" : "") + '" type="button" data-act="peer-test"' + (pe.busy ? " disabled" : "") + ">" + (pe.busy ? H("Testing…") : H("Test Again")) + "</button></div>";
    return out + "</section>";
  }
  // Syncthing (syncthing.py): the folder sync on this server, read through its API — four lights (found, the key, a folder
  // over every mirrored library, the devices those are shared with), this device's name and ID with Syncthing's own
  // picture of it at the card's top right (stMark), and the address and key it's reached with. Its checks are Mirror
  // Checks' (mirror_syncthing_*); Convert Folder to Child Dataset pauses and resumes the folder through it.
  // Keep remote playback smooth's lights, under its switch: the upload it goes by, who plays from away, what Syncthing is
  // held to (syncthing.giveway_lights) — drawn as every light is, none while it's off
  /** @param {Row} g */
  function giveLights(g) {
    if (!g || !g.upload || g.upload.status === "off") return "";
    return '<div class="lights">' + ["upload", "remote", "held"].map(function (k) { const x = g[k] || {}; return light(x.status, x.text, x.detail); }).join("") + "</div>";
  }
  function syncthingCard() {
    const sy = ST.syncthing || {}, lt = sy.lights || {}, testing = !!sy.busy || !!ST.testing;  // (asked again with the other connections; the lights: integrationLights)
    const out = '<section class="card' + (integrationMark("syncthing", "Syncthing") ? " hasfp" : "") + '" id="syncthing">' + integrationMark("syncthing", "Syncthing") + "<h2>" + brand("syncthing") + 'Syncthing <span class="muted s-fw400-fs14">· ' + H("optional") + "</span></h2>" +
      '<p class="hint">' + H("The folder sync between the sites of a mirror, read through its API on this server. Mirror Checks then see that it runs, has a folder over each mirrored library, watches for changes and sends the smallest files first; Convert Folder to Child Dataset pauses the folder and adds its ignore patterns itself.") +
      info(H("Asked every couple of minutes: its folders and their settings, which devices they’re shared with and whether each is connected, and what’s still on its way. The only things it’s ever asked to change are a folder’s pause, Watch for Changes, its pull order and its ignore patterns — each from a button here, never by itself. The key is kept with the settings and never shown again.<br><br>" +
        "<strong>Smallest First</strong> matters: the markers and claims in the hidden .plexcache folder are small files about big ones. Sent first, the other site knows a file is being optimized before it arrives; sent after, both sites can optimize the same file."), "Syncthing") + "</p>" +
      '<div class="lights">' + integrationLights("syncthing", testing, { api: info(H("Syncthing’s REST API changes between releases. This light tries every call the app makes — its status and version, the configuration, the connections, a folder’s state and ignore patterns, changing a folder’s and a device’s settings — against this Syncthing, and is green when each one answers. A scan isn’t tried, since it would start one.<br><br>" +
        "<strong>If it’s orange, please report it on GitHub</strong> with your Syncthing version and the calls it names: the app then learns the new path, and the features that need it work again. A weekly check against the next Syncthing release runs on GitHub too."), T("API compatibility")) },
      { reach: Object.keys((lt.reach || {}).fix || {}).map(function (did) {
        return '<button class="btn" type="button" data-act="syncthing-address" data-device="' + esc(did) + '" title="' + H("Gives the device the mirror’s address as tcp://host:22000, keeping what it has.") + '">' + H("Add Its Address") + "</button>";
      }).join(" ") }) + certLight("syncthing", "Syncthing", testing) + "</div>" +
      '<div class="grid">' + setRow("syncthing_url") +
      setRow("syncthing_api_key") + "</div>" +
      details("stkey", H("How to find the API key"),
        "<ol class=\"s-m8-0-0-pl20\"><li>" + howtoH("syncthing.key_open_settings") + "</li>" +
        "<li>" + howtoH("syncthing.key_copy") + "</li>" +
        "<li>" + H("Paste it above.") + "</li></ol>",
        !!(S.syncthing || {}).url && !(lt.key && lt.key.status === "ok")) +
      '<div class="s-mt12">' + setRow("syncthing_verify_tls") + "</div>" +   // (shown for an https:// address alone: settings.toml's shown_when)
      '<div class="s-mt12">' + setRow("syncthing_giveway") + giveLights(sy.giveway) +   // (Keep remote playback smooth first, its upload under it, then its three lights: syncthing.giveway_lights)
      ((S.syncthing || {}).giveway ? details("st-giveway-more", H("More settings"), setRow("syncthing_giveway_floor_kbps") + setRow("syncthing_giveway_both"), false) : "") +
      setRow("syncthing_throttle") + "</div>" +   // (the disks' hold after: its own settings under it, syncthing_throttle_kbps…)
      '<div class="acts"><button class="btn' + (testing ? " spinning" : "") + '" type="button" data-act="syncthing-test"' + (testing ? " disabled" : "") + ">" + (testing ? H("Testing…") : H("Test Again")) + "</button></div>";
    return out + "</section>";
  }
  // Syncthing's picture of a device (its identicon), cell for cell as its UI draws it (identiconDirective.js): every
  // non-word character dropped, then a 5×5 grid, each cell of the left half filled when the character at row + column × 5
  // has an even code (none there: filled), mirrored to the right. syncthing.st_cells is the same rule, and
  // dev/syncthing_api.py holds both to Syncthing's source.
  /** @param {string} id */ function stIdenticon(id) {
    const value = String(id).replace(/[\W_]/g, ""); let cells = "";
    for (let row = 0; row < 5; row++) {
      for (let col = 2; col >= 0; col--) {
        if (value.charCodeAt(row + col * 5) % 2) continue;
        cells += '<rect x="' + col + '" y="' + row + '" width="1" height="1"/>';
        if (col !== 2) cells += '<rect x="' + (4 - col) + '" y="' + row + '" width="1" height="1"/>';
      }
    }
    return '<svg class="identicon" viewBox="0 0 5 5" shape-rendering="crispEdges" aria-hidden="true"><g fill="currentColor">' + cells + "</g></svg>";
  }
  // Mirrored Libraries: one row per library here, its mirror chosen from a list — not decided (nothing assumed), no mirror,
  // or a library of one of the account's servers, each with how many of a sample of this library's files it has (sync.py
  // discover: Look for Mirrors, weekly, and by itself when the page opens — lookIfDue; the same look compares the mirror
  // chosen over all of them: plex2.match_rate) — under a light per server in use (reached, its libraries read) and one for
  // the Dionysus at its site. The state is per library (plex2.libraries): any server for any library. Nothing is said of
  // a library before it was looked at, and a mirror chosen whose files aren't this library's gets a warning in place of
  // Mirrored.
  const MIRROR_LIBS_HELP = N("Whether another Plex server has the same files is a choice per library, since one server can mirror some of your libraries and not others, and two libraries can be mirrored by two servers. <strong>Not decided</strong> (how every library starts): nothing is assumed — Health asks, and converted files’ originals aren’t deleted, since a mirror that isn’t known could lose its item. <strong>No mirror</strong>: this server’s alone. <strong>A library of another server</strong>: converting waits for both servers, Sync Libraries and Mirror Checks compare the two, the file tools refuse what a folder sync would carry wrongly, and Convert Folder to Child Dataset converts both sides — through the Dionysus at the other site (<a href=\"/system#peer\" data-nav>System → Mirror Dionysus</a>), whose light is above the table.<br><br>The list holds every library of the kind on your account’s other servers, each with how many of a sample of this library’s files it has, by path (<strong>Look for Mirrors</strong>, and weekly while a library isn’t decided): nearly all of them, and it looks like the mirror. The same look compares the mirror chosen over all of this library’s files, and runs by itself when this page opens after an hour, or with a library it hasn’t scored: most of them not there, and its row warns instead of saying Mirrored — the wrong library, or a folder sync that’s behind. A server is reached when a library of it is chosen: its addresses are tried, local ones first and each at the address itself rather than through its plex.direct name, and the first that answers from here is kept; Plex’s relay is the last resort, and the light says when it’s the one in use.");
  // the lights: per server some library is mirrored by, whether it answers and its libraries are read, and the Dionysus at
  // its site — the first of that link's lights that isn't green, since that one says what's missing, with where to fix it
  /** @param {Row} p2 @param {Row} pe */
  function mirrorLights(p2, pe) {
    const servers = p2.servers || [], ps = S.peer || {}, peerLinks = pe.links || {};
    if (!servers.length) return '<div class="lights">' + light("off", T("No mirror yet"), T("Choose a library’s mirror below: its server is reached from then on.")) + "</div>";
    let out = "";
    servers.forEach(function (/** @type {Row} */ sv) {
      out += '<div class="det s-dflex-aic-gap8-m6-0-2">' + identicon(sv.id, "sm") + "<strong>" + esc(sv.name) + "</strong><span class=\"muted\" title=\"" + esc(sv.id) + "\">" + esc(String(sv.id).slice(0, 7).toUpperCase()) + "</span></div>";  // (its identity: Plex's machine identifier, as its own Plex card shows it there)
      // (reached through Plex's relay only — a Plex-run proxy, slow, limited and apt to drop: said, with the way out)
      const relayHint = T("Only Plex’s relay reaches {name} from here: slow, limited, and it drops. Give this NAS a direct way to it — Remote Access on in its Plex settings, a VPN between the sites, or enter an address this NAS can reach, below.", { name: sv.name });
      if (!sv.reached) out += light("fail", T("{name} isn’t reached", { name: sv.name }), T("None of its addresses answered from here. Choose its library again, or enter an address this NAS can reach, below."));
      else if (sv.error && !sv.known) out += light("fail", sv.relay ? T("Plex’s relay to {name} isn’t answering", { name: sv.name }) : T("{name} isn’t answering", { name: sv.name }), sv.error);  // (a relay's failure says its way out already: plex2._said)
      else if (!sv.known) out += light("testing", T("{name}: reading its libraries…", { name: sv.name }), sv.url);
      else if (sv.relay) out += light("warn", sv.error ? T("{name} answered through Plex’s relay, then stopped", { name: sv.name }) : T("{name} answers through Plex’s relay", { name: sv.name }), sv.error ? sv.error : T("{url} · {n} libraries", { url: sv.url, n: fmtNum((sv.libraries || []).length) }) + " " + relayHint);
      else out += light(sv.error ? "warn" : "ok", sv.error ? T("{name} answered, then stopped", { name: sv.name }) : T("{name} answers", { name: sv.name }), sv.error ? sv.error : T("{url} · {n} libraries", { url: sv.url, n: fmtNum((sv.libraries || []).length) }));
      if (sv.tls && sv.tls.changed) out += certChanged("plex2:" + sv.id, sv.name, sv.tls.changed);  // (its pinned certificate changed: refused until trusted here)
      const lk = peerLinks[sv.id], lt = (lk || {}).lights || {};
      if (!ps.enabled) out += light("off", T("No Dionysus at {name}’s site", { name: sv.name }), T("Not looked for: Mirror Checks compare the two Plexes only. [System → Mirror Dionysus](/system#peer)"));
      else if (!lk) out += light("off", T("Dionysus at {name}’s site", { name: sv.name }), T("Looked for once the server is reached."));
      else {
        const first = ["found", "paired", "talking"].map(function (k) { return lt[k]; }).filter(function (r) { return r && r.status !== "ok"; })[0] || lt.talking;
        out += first ? light(first.status, msg(first.text), msg(first.detail || "") + (first.status === "ok" ? "" : " " + T("How to fix it: [System → Mirror Dionysus](/system#peer).")))
          : light("testing", T("Dionysus at {name}’s site", { name: sv.name }), "");
      }
    });
    return '<div class="lights">' + out + "</div>";
  }
  // under a mirrored library's status: its folder in Syncthing and how it stands (syncthing.py), when Syncthing is connected
  /** @param {string} key */
  function syncthingLine(key) {
    const sy = ST.syncthing || {};
    if (!sy.wanted) return "";
    if (!sy.ok) return '<div class="det muted">' + navLinks(H("Syncthing: not answering ([System → Syncthing](/system#syncthing))")) + "</div>";
    const cover = (sy.libraries || {})[key] || [], f = cover.length ? (sy.folders || []).filter(function (/** @type {Row} */ x) { return x.id === cover[0].folder; })[0] : null;
    const chosen = (((S.syncthing || {}).folders || {})[key] || {}).folder || "";
    const pick = folderPick();
    if (!f && sy.busy) return '<div class="det muted">' + H("Syncthing: looking at its folders…") + " " + pick + "</div>";  // (a mirror just chosen: its folder is looked for now)
    if (!f) {  // (none of its folders holds the library's folder: named, with the two ways out)
      const where = (ST.locations || []).filter(function (/** @type {Row} */ l) { return String(l.key) === String(key) && l.local_path; }).map(function (/** @type {Row} */ l) { return l.local_path; }).join(", ");
      return '<div class="det bad">' + H("Syncthing: none of its folders holds this library’s folder ({folder}). Share that folder with the other site in Syncthing, or, if Syncthing has it under another name, pick it here:", { folder: where || "?" }) + " " + pick + "</div>";
    }
    // what's on its way: Syncthing lists at most 500 files (in, and out per device), so past that "at least" — or, coming in, the
    // folder's own count; a folder over several libraries: this library's own files first, then the whole folder's
    const tr = (sy.transit || {})[key] || {}, others = (f.libraries || []).filter(function (/** @type {number} */ k) { return String(k) !== String(key); });
    const inN = typeof f.need_files === "number" && f.need_files >= (f.need_n || 0) ? f.need_files : f.need_n || 0, inMore = inN === f.need_n && f.need_n >= 500, outMore = (f.out_n || 0) >= 500;
    let how = f.paused ? T("paused") : inN ? (inMore ? T("at least {n} files on their way here", { n: fmtNum(inN) }) : T("{n} files on their way here", { n: fmtNum(inN) }))
      : f.out_n ? (outMore ? T("at least {n} files still to send", { n: fmtNum(f.out_n) }) : T("{n} files still to send", { n: fmtNum(f.out_n) }))
        : f.state === "syncing" || f.state === "scanning" ? T(f.state) : T("up to date");
    if (others.length && !f.paused && (inN || f.out_n)) {
      const mine = libraryShare();
      const names = others.map(function (/** @type {number} */ k) { const l = ((ST.library || {}).libraries || []).filter(function (/** @type {Row} */ x) { return String(x.key) === String(k); })[0]; return l ? l.title : String(k); });
      how = T("{mine} · the whole folder, shared with {libraries}: {total}", { mine: mine, libraries: names.join(", "), total: how });
    }
    return '<div class="det muted">' + esc(T("Syncthing: “{label}” · {how}", { label: f.label, how: how })) + (cover[0].how === "chosen" ? " · " + esc(T("chosen by hand")) : "") + " " + pick + "</div>";
    function folderPick() {   // the folder, chosen by hand when it isn't found by itself (a mount under another name, a listing Syncthing won't give)
      const sel = '<select data-stfolder="' + esc(key) + '" aria-label="' + esc(T("The Syncthing folder of {library}", { library: key })) + '"><option value=""' + (chosen ? "" : " selected") + ">" + H("found by itself") + "</option>" +
        (sy.folders || []).map(function (/** @type {Row} */ x) { return '<option value="' + esc(x.id) + '"' + (chosen === x.id ? " selected" : "") + ">" + esc(x.label) + " (" + esc(x.path) + ")</option>"; }).join("") + "</select>" +
        (chosen ? ' <button type="button" class="revert" data-stfolder-revert="' + esc(key) + '" title="' + H("Back to the default ({value})", { value: T("found by itself") }) + '">↺</button>' : "");
      return sel;
    }
    function libraryShare() {   // this library's own files on their way, in a folder over several libraries
      const mine = tr.in ? (tr.more ? T("at least {n} of this library’s files on their way here", { n: fmtNum(tr.in) }) : T("{n} of this library’s files on their way here", { n: fmtNum(tr.in) }))
        : tr.out ? (tr.more ? T("at least {n} of this library’s files still to send", { n: fmtNum(tr.out) }) : T("{n} of this library’s files still to send", { n: fmtNum(tr.out) }))
          : tr.more ? T("none of this library’s files among the first 500 listed") : T("none of this library’s files on their way");
      return mine;
    }
  }
  // the list a library's mirror is chosen from: not decided, no mirror, then every library of its kind on each server — the
  // ones in use first (their libraries as read), then those found by looking — each named with its server, and with how
  // many of this library's files it has: of a sample, where looking counted; of all of them, for the mirror chosen
  /** @param {Row} l @param {Row} st @param {Row} p2 @param {Row} sy */
  function mirrorOptions(l, st, p2, sy) {
    const key = String(l.key), servers = /** @type {Row[]} */ ([]), byId = /** @type {Row} */ ({}), counts = (p2.counts || {})[key];
    (p2.servers || []).forEach(function (/** @type {Row} */ sv) {
      byId[sv.id] = { id: sv.id, name: sv.name, libs: (sv.libraries || []).filter(function (/** @type {Row} */ t) { return t.kind === l.kind; }).map(function (/** @type {Row} */ t) { return { key: t.key, title: t.title, found: null, of: 0 }; }) };
      servers.push(byId[sv.id]);
    });
    (sy.candidates || []).forEach(function (/** @type {Row} */ c) {
      if (!c.url) return;
      const libs = (c.libraries || []).filter(function (/** @type {Row} */ t) { return t.kind === l.kind; }).map(function (/** @type {Row} */ t) {
        const m = (t.matches || {})[key]; return { key: t.key, title: t.title, found: m ? m.found : null, of: m ? m.of : 0 }; });
      if (byId[c.id]) {  // (the same server, as looking saw it: its counts added to what was read)
        /** @type {Row} */
        const have = {};
        byId[c.id].libs.forEach(function (/** @type {Row} */ t) { have[t.key] = t; });
        libs.forEach(function (/** @type {Row} */ t) { if (have[t.key]) { have[t.key].found = t.found; have[t.key].of = t.of; } else byId[c.id].libs.push(t); });
      } else { byId[c.id] = { id: c.id, name: c.name, libs: libs }; servers.push(byId[c.id]); }
    });
    const cur = st.state === "mirror" ? (st.server || "") + ":" + (st.there_key || st.key) : st.state; let seen = false;
    let opts = '<option value="unset"' + (cur === "unset" ? " selected" : "") + ">" + H("Not decided") + '</option><option value="none"' + (cur === "none" ? " selected" : "") + ">" + H("No mirror") + "</option>";
    servers.forEach(function (sv) {
      if (!sv.libs.length) return;
      opts += '<optgroup label="' + esc(sv.name) + '">' + sv.libs.map(function (/** @type {Row} */ t) {
        const v = sv.id + ":" + t.key, sel = v === cur || (st.state === "mirror" && st.server === sv.id && !st.key && t.title.toLowerCase() === String(l.title).toLowerCase()); seen = seen || sel;
        const found = sel && counts ? counts.found : t.found, of = sel && counts ? counts.of : t.of;
        return '<option value="' + esc(v) + '"' + (sel ? " selected" : "") + ">" + esc(T("{library} ({server})", { library: t.title, server: sv.name })) +
          (found != null ? " · " + esc(T("{found} of {of} files there", { found: fmtNum(found), of: fmtNum(of) })) : "") + "</option>";
      }).join("") + "</optgroup>";
    });
    if (st.state === "mirror" && !seen) {
      const sv = (p2.servers || []).filter(function (/** @type {Row} */ x) { return x.id === st.server; })[0];
      opts += '<option value="' + esc(cur) + '" selected>' + esc(!sv || !sv.known ? T("{library} ({server}): reading…", { library: st.key || l.title, server: st.name || st.server }) : T("{library} ({server}): not there now", { library: st.key || l.title, server: st.name || st.server })) + "</option>";
    }
    return opts;
  }
  function mirrorLibrariesCard() {
    const p2 = ST.plex2 || {}, sy = ST.sync || {}, pe = ST.peer || {}, libs = ((ST.library || {}).libraries || []).filter(function (/** @type {Row} */ l) { return l.kind; });
    let out = '<section class="card" id="mirrorlibs">' + heading(icon("library") + esc(T("Mirrored Libraries")), MIRROR_LIBS_HELP) +
      '<p class="hint">' + H("Which libraries another server mirrors — chosen per library, from your account’s servers; any server for any library. A library not decided holds back what would act on a mirror.") + "</p>";
    out += mirrorLights(p2, pe);
    // a server in use that isn't reached, stopped answering, or is reached through Plex's relay only: an address this NAS can reach, by hand
    (p2.servers || []).forEach(function (/** @type {Row} */ sv) {
      if (sv.reached && !sv.error && !sv.relay) return;
      out += '<div class="grid s-mt8"><div class="fld"><label for="s-p2addr-' + esc(sv.id) + '">' + esc(T("Address for {name}", { name: sv.name })) + "</label>" +
        '<input id="s-p2addr-' + esc(sv.id) + '" type="text" value="" placeholder="https://" data-p2addr="' + esc(sv.id) + '">' +
        '<div class="help">' + H("An address this NAS can reach: the other site’s public address with Remote Access on, or one over a VPN. Its token comes from your sign-in.") + "</div></div>" +
        '<div class="acts"><button class="btn" type="button" data-act="plex2-address" data-server="' + esc(sv.id) + '">' + H("Use This Address") + "</button></div></div>";
    });
    // looking for mirrors: a sample of each library's files looked for on each of the account's servers' libraries, by path
    out += '<div class="s-mt10">' + setRow("sync_discover") + "</div>" +
      '<div class="acts"><button class="btn" type="button" data-act="sync-discover"' + (sy.running ? " disabled" : "") + ">" + (sy.running ? H("Looking…") : H("Look for Mirrors")) + "</button>" +
      ' <span class="muted s-fs13">' + esc(sy.discovered_at ? T("looked {when}", { when: ago(sy.discovered_at) }) : T("Not looked yet")) + "</span></div>";
    if (sy.error) out += '<div class="det bad">' + esc(sy.error) + "</div>";
    (sy.candidates || []).forEach(function (/** @type {Row} */ c) {  // (a server in use: its light above says how it is)
      if ((p2.servers || []).some(function (/** @type {Row} */ sv) { return sv.id === c.id; })) return;
      if (!c.url) out += '<div class="det muted">' + esc(T("{name}: can’t be reached from here.", { name: c.name })) + "</div>";
      else if (c.error) out += '<div class="det bad">' + esc(c.name) + ": " + esc(c.error) + "</div>";
    });
    if (!libs.length) return out + '<p class="muted">' + (librariesPending() ? H("Reading your libraries from {server}…") : H("No libraries yet.")) + "</p></section>";
    const states = p2.states || {}, found = sy.libraries || {}, pairs = p2.pairs || {};
    out += '<div class="tbl-wrap"><table class="tbl mid"><thead><tr><th scope="col">' + H("Library here") + '</th><th scope="col">' + H("Mirrored by") + '</th><th scope="col"><span class="sr-only">' + H("Actions") + '</span></th></tr></thead><tbody>' +
      libs.map(function (/** @type {Row} */ l) {
        const key = String(l.key), st = states[key] || { state: "unset", server: "", key: "", there: "", there_key: "", name: "" }, f = found[key], rate = f ? Math.round(100 * f.rate) : null;
        const sel = '<select data-p2lib="' + esc(key) + '" aria-label="' + esc(T("The mirror of {library}", { library: l.title })) + '">' + mirrorOptions(l, st, p2, sy) + "</select>" +
          (st.state !== "unset" ? ' <button type="button" class="revert" data-p2lib-revert="' + esc(key) + '" title="' + H("Back to the default ({value})", { value: T("not decided") }) + '">↺</button>' : "");
        let status;
        if (st.state === "mirror") {
          // the mirror chosen: Mirrored while its files are this library's (plex2.match_rate, over all of them: the count is in
          // the list) — a warning once they aren't, and what's in the way before that's known
          const rt = (p2.rates || {})[key], sv = (p2.servers || []).filter(function (/** @type {Row} */ x) { return x.id === st.server; })[0] || {}, pair = pairs[key], cerr = (p2.compare_errors || {})[key];
          const differ = !!pair && rt != null && rt < (p2.matched || 0.9);
          const where = !sv.reached ? '<span class="bad">' + esc(T("{name} isn’t reached", { name: st.name || st.server })) + "</span>"
            : !sv.known && sv.error ? '<span class="bad">' + esc(T("{name} isn’t answering", { name: sv.name })) + "</span>"
            : !sv.known ? '<span class="muted">' + esc(T("{name}: reading its libraries…", { name: sv.name })) + "</span>"
            : !pair ? '<span class="bad">' + esc(T("no such library on {name} now", { name: sv.name })) + "</span>"
            : differ ? '<span class="bad">' + esc(T("{library} on {name} doesn’t have most of this library’s files: the wrong library, or a folder sync that’s behind?", { library: pair.title, name: pair.name })) + "</span>"
            : cerr ? '<span class="bad">' + esc(T("{library} on {name}: its files couldn’t be compared — {why}", { library: pair.title, name: pair.name, why: cerr })) + "</span>"
            : '<span class="muted">' + esc(T("{library} on {name}", { library: pair.title, name: pair.name })) + (rt == null ? " · " + esc(T("files not compared yet")) : "") + "</span>";
          status = (differ ? badge("warn", T("Files differ")) : badge("pass", T("Mirrored"))) + " " + where + syncthingLine(key);
        } else if (st.state === "none") status = "";
        else {  // not decided: what looking found for it (the list says the state) — nothing said of a library not looked at yet
          const seen = f ? esc(f.name) + ": " + esc(f.their_title) + ' <span class="muted">' + esc(T("{found} of {of} files there", { found: fmtNum(f.found), of: fmtNum(f.of) })) + "</span>" : "";
          status = rate != null && rate >= 90 ? badge("pass", T("Looks like a mirror")) + " " + seen : rate != null && rate >= 20 ? badge("warn", T("Partly the same")) + " " + seen
            : '<span class="muted">' + (sy.running ? H("Looking…") : (sy.compared || []).indexOf(key) >= 0 ? H("Nothing found that looks like one") : H("Not looked for yet")) + "</span>";
        }
        return "<tr><td>" + libIcon(key) + esc(l.title) + "</td><td>" + sel + "</td><td>" + status + "</td></tr>";
      }).join("") + "</tbody></table></div>";
    if ((sy.peers || []).length) out += '<div class="note">' + H("Another Dionysus shares these folders (it marked itself in them): {n} system(s). Each optimizes its own side; claims keep them off the same file.", { n: sy.peers.length }) + "</div>";
    // the sign-in the servers are listed from: this server's, or an account of its own
    const signin = '<button class="btn" type="button" data-act="plex2-signin">' + (p2.own_signin ? H("Sign In Again") : H("Use Another Plex Account")) + "</button>";
    out += '<div class="acts s-mt10">' + signin + "</div>" +
      '<div class="det muted">' + (p2.signed_in ? H("Your account’s servers are listed from this server’s sign-in (<a href=\"/system#plex\" data-nav>System → Plex</a>) — or sign in to another account, when the mirror is on one.")
        : H("Sign in with Plex first (<a href=\"/system#plex\" data-nav>System → Plex</a>): your account’s servers are listed from there.")) + "</div>";
    return out + "</section>";
  }
  // Mirror: the server kept in step with this one (sync.py: the servers that may be one), each library's state, Plex's own
  // sync of watched state, and what uses the mirror — Sync Libraries (the tool that brings its libraries in line) among them
  function pageMirrors() {
    const p2 = ST.plex2 || {};
    let out = top(T("Mirror"), H("Other Plex servers with the same files — at another site, kept in step by syncing the folders — chosen per library, from the servers of your Plex account."), "");
    out += '<div class="stack s-maxw980">';
    // ---- each library: its mirror, chosen from the account's servers (what looking found for it), under the lights
    out += mirrorLibrariesCard();
    // ---- what Plex's own sync carries (Sync Libraries leaves it to Plex)
    out += '<section class="card"><h2>' + icon("watched") + H("Watched State") + "</h2>" +
      '<p class="hint">' + H("What each person has watched, and their ratings: Plex carries these between your servers itself. Everything else about a library is brought in line by <a href=\"/sync\" data-nav>Sync Libraries</a>.") + "</p>" +
      '<div class="grid">' +
      setRow("sync_watched") +
      setRow("sync_users") +
      "</div></section>";
    // ---- what uses it
    const on = !!p2.any_mirror;
    out += '<section class="card">' + heading(icon("uses") + esc(T("What Uses It")), "") + '<div class="row">' + badge(on ? "pass" : "info", on ? T("On") : T("Waiting")) +
      '<div class="grow"><div class="what">' + H("Converting to MKV") + '</div><div class="det">' +
      H("A converted file’s original is deleted only once its library’s mirror has the MKV as a version of the same item too. <a href=\"/convert\" data-nav>Tools → Convert to MKV</a>") + "</div></div></div>" +
      '<div class="row">' + badge(on ? "pass" : "info", on ? T("On") : T("Waiting")) + '<div class="grow"><div class="what">' + H("Sync Libraries") + '</div><div class="det">' +
      H("Brings each paired library in line with the other server’s, one way, from the side whose edits win — when you press Apply. <a href=\"/sync\" data-nav>Tools → Sync Libraries</a>") + "</div></div></div>" +
      '<div class="row">' + badge(on ? "pass" : "info", on ? T("On") : T("Waiting")) + '<div class="grow"><div class="what">' + H("Mirror Checks") + '</div><div class="det">' +
      H("What Sync Libraries can’t bring in line, and what the folder sync or a Plex scan missed. <a href=\"/mirrorchecks\" data-nav>Tools → Mirror Checks</a>") + "</div></div></div>" +
      '<div class="row">' + badge(on ? "pass" : "info", on ? T("On") : T("Waiting")) + '<div class="grow"><div class="what">' + H("Convert Folder to Child Dataset") + '</div><div class="det">' +
      H("Both servers converted one after the other, the folder sync kept off the new dataset and the old folder, and a conversion left partway on either side found. <a href=\"/dataset\" data-nav>Tools → Convert Folder to Child Dataset</a>") + "</div></div></div></section>";
    return out + "</div>";
  }
  // ---- Themes (dionysus/themes.py): how every page looks, the built-in themes and any uploaded; a theme downloads as a
  // file that shows every value it sets, to change and upload as one's own
  /** @type {Row} */
  const THEME_NAMES = { classic: N("Classic"), dionysus: N("Dionysus") };
  /** @param {Row} t */
  function themeName(t) { return t.builtin && THEME_NAMES[t.id] ? T(THEME_NAMES[t.id]) : t.name; }
  const THEME_MODES = ["auto", "light", "dark"];
  function themesCard() {
    const list = ST.themes || [], own = (window.PCTHEME && window.PCTHEME.own()) || {};
    const opts = list.map(function (/** @type {Row} */ t) { return [t.id, themeName(t)]; });
    const modes = [["auto", T("Auto")], ["light", T("Light")], ["dark", T("Dark")]];
    // this browser's own choice (theme.js: localStorage "pc-theme"), not a setting: the same everywhere else
    const mine = /** @param {string} key @param {string} label @param {string[][]} options @param {string | {s?: string, more?: string}} [help] */ function (key, label, options, help) {
      const id = "f-theme-own-" + key, cur = own[key] || "", h = splitHelp(help);
      return '<div class="fld"><span class="lbl"><label for="' + id + '">' + esc(label) + "</label>" + info(h.more, label) + '</span><select id="' + id + '" data-own="' + key + '">' +
        [["", T("As set above")]].concat(options).map(function (o) { return '<option value="' + esc(o[0]) + '"' + (o[0] === cur ? " selected" : "") + ">" + esc(o[1]) + "</option>"; }).join("") +
        "</select>" + helpDiv(h) + "</div>";
    };
    const rows = list.map(function (/** @type {Row} */ t) {
      return '<div class="row themerow"><div class="grow"><div class="what">' + esc(themeName(t)) + "</div>" +
        '<div class="det">' + H("Light and dark") + " · " + (t.builtin ? H("Comes with Dionysus") : H("Added by you")) + "</div></div>" +
        '<button class="btn sm" type="button" data-act="theme-download" data-id="' + esc(t.id) + '">' + H("Download") + "</button>" +
        (t.builtin ? "" : '<button class="btn sm danger" type="button" data-act="theme-remove" data-id="' + esc(t.id) + '">' + H("Remove") + "</button>") + "</div>";
    }).join("");
    return '<section class="card" id="themes"><h2>' + icon("themes") + H("Themes") + '</h2><p class="hint">' +
      H("How Dionysus looks, on every page. Each theme has a light and a dark look. Kept with its settings, so every browser that opens it shows the same, unless a device picks its own below.") + "</p>" +
      '<div class="grid">' +
      setRow("themes_theme") +
      setRow("themes_mode") +
      mine("theme", T("Theme on this device"), opts,
        { s: H("Only this browser on this device, for example Classic on a phone and Dionysus on a computer."),
          more: H("Kept in this browser, not with the settings: other devices keep showing the theme set above. Clearing the browser’s site data forgets it.") }) +
      mine("mode", T("Mode on this device"), modes) +
      "</div>" +
      '<div class="themelist">' + rows + "</div>" +
      '<div class="acts"><button class="btn" type="button" data-act="theme-upload">' + H("Upload a Theme") + "</button>" +
      '<input type="file" id="theme-file" accept=".json,application/json" hidden>' +
      '<span class="muted s-fs13">' + H("To make your own, download a theme, change its colours, give it a new name and upload it.") +
      info(H("A theme file lists every colour of its light look and of its dark look (as #hex), its two fonts and its decorations, each with what it colours or does. Any colour left out comes from the theme it was based on."), T("Themes")) + "</span></div></section>";
  }
  // the theme the settings name, put on the page (theme.js: PCTHEME) as soon as it changes here or on another browser
  let themeKey = "";
  function applyTheme() {
    if (!window.PCTHEME || !S || !S.themes || !ST || !ST.themes) return;
    const ts = S.themes, about = /** @type {Row} */ ({});
    ST.themes.forEach(function (/** @type {Row} */ t) { about[t.id] = t.decor; });
    const ids = Object.keys(about).join(",");
    const sel = { theme: about[ts.theme] ? ts.theme : "dionysus", mode: THEME_MODES.indexOf(ts.mode) >= 0 ? ts.mode : "light" };
    const key = sel.theme + "|" + sel.mode + "|" + ids;
    if (key === themeKey) return;
    const themesChanged = themeKey && themeKey.split("|")[2] !== ids;
    themeKey = key;
    if (themesChanged) {  // (a theme added or removed: its colours fetched again)
      const link = document.querySelector('link[href^="/theme.css"]');
      if (link) link.href = "/theme.css?r=" + Date.now();
    }
    window.PCTHEME.use(sel, about);
  }
  // The four lights of how this browser reaches Dionysus: plain HTTP, HTTPS (encrypted, with the app's own certificate),
  // trusted HTTPS (this browser trusts the app's authority: no warning — green only where this page's own test says so,
  // trustsThisPage), and HTTPS on a domain (the aim: passkeys and browser notifications need a name). The last two are
  // wayIn's, for this page's address as for each way in.
  // Whether this browser trusts the certificate this page came with (System → Access's Trusted HTTPS): a service worker
  // registered (and taken away again) — a browser registers none on a page it warned about, even one gone on past the
  // warning, which the trust page's probe can't tell from trusted. true, false, or null where it can't tell (no service
  // workers here, as in Brave with some Shields settings; a refusal worded some other way): never trusted then — the
  // trust page's probe can't tell trusted from gone on past a warning. undefined: not asked yet.
  let trustSeen = /** @type {unknown} */ (undefined), trustAsking = false, trustPolicy = /** @type {{createScriptURL(s: string): any}|null} */ (null), trustSteps = false;
  // The authority this browser last showed it trusts (its fingerprint, kept in this browser each time the test passes:
  // TRUSTED_CA, as login.js keeps it): where it isn't the one Dionysus has now, a new authority was made since, and this
  // browser trusts the old one only (caChanged). RESTART: a browser that stays open can keep its last answer, even once
  // the computer trusts the authority (seen in Brave on macOS 26, 2026-12-14).
  const TRUSTED_CA = "pc-trusted-ca";
  const CA_CHANGED = N("Dionysus made a new certificate authority since this browser last trusted one, so the one it trusts no longer matches. Trust the new one (its fingerprint is below); the old one, also named Dionysus local authority, can be deleted.");
  const RESTART = N("Trusted it already? Quit the browser completely (on a Mac, ⌘Q: closing its windows isn’t enough) and open this page again, since a browser that stays open can keep its last answer.");
  /** @param {Row} tls */
  function caChanged(tls) {
    let was = "";
    try { was = localStorage.getItem(TRUSTED_CA) || ""; } catch { /* storage unavailable */ }
    return !!(was && tls.fingerprint && was !== tls.fingerprint);
  }
  // (whether this browser refused the certificate this page came with, where it's made for this address: System's top
  // says so too, so it isn't missed under Access)
  /** @param {Row} tls */
  function trustRefused(tls) {
    return wayIn(tls, { host: location.hostname, secure: location.protocol === "https:", seen: trustSeen }).trusted === "no";
  }
  // How to trust it, open under Access's Trusted HTTPS light (trustSteps): this device's steps (PCI18N.system), as the
  // sign-in page's box says them, and the authority's fingerprint to compare. Over HTTPS only: the certificate it names
  // is fetched over the page.
  /** @param {Row} tls */
  function trustBox(tls) {
    const sys = PCI18N.system(), ids = /** @type {Record<string, string[]>} */ ({ mac: ["macos.trust_certificate", "macos.trust_certificate_terminal"], windows: ["windows.trust_certificate"],
      ios: ["ios.trust_certificate"], android: ["android.trust_certificate"], linux: ["linux.trust_certificate"] })[sys.os] || [];
    const steps = (caChanged(tls) ? "<p>" + H(CA_CHANGED) + "</p>" : "") + ids.map(function (/** @type {string} */ id) { return "<p>" + howtoH(id) + "</p>"; }).join("") +
      (sys.os === "other" ? "<p>" + H("Download the certificate and add it to this device’s trusted certificate authorities.") + "</p>" : "") +
      (sys.firefox ? "<p>" + howtoH("firefox.trust_certificate") + "</p>" : "") + "<p>" + H(RESTART) + "</p>";
    return '<div class="login-help" id="access-steps">' + steps +
      "<p>" + H("Its fingerprint (SHA-256):") + ' <code class="mono">' + esc(tls.fingerprint || "") + "</code></p></div>";
  }
  // (a registration refused for the certificate: the script couldn't be fetched — Chromium says "An unknown error
  // occurred when fetching the script" or "An SSL certificate error…", Firefox "The operation is insecure" — and not
  // for an answer the server gave, which says its HTTP response)
  /** @param {Row} e */
  function refused(e) {
    const said = String(e && e.message || "");
    return /SSL|certificate|insecure|fetching the script/i.test(said) && !/HTTP response|MIME/i.test(said);
  }
  function trustsThisPage() {
    if (location.protocol !== "https:" || !navigator.serviceWorker) return Promise.resolve(null);
    let url = "/trust/sw.js";
    try {
      if (window.trustedTypes) {
        trustPolicy = trustPolicy || window.trustedTypes.createPolicy("dionysus-trust", { createScriptURL: function () { return "/trust/sw.js"; } });
        url = trustPolicy.createScriptURL("/trust/sw.js");
      }
    } catch { return Promise.resolve(null); }
    return navigator.serviceWorker.register(url, { scope: "/trust/" }).then(function (reg) {
      return reg.unregister().catch(function () { return null; }).then(function () { return true; });
    }, function (e) { return refused(e) ? false : null; });
  }
  function checkTrust() {
    if (trustAsking) return;
    trustAsking = true;
    void trustsThisPage().catch(function () { return null; }).then(function (seen) {
      trustSeen = seen;
      const fp = (ST.https || {}).fingerprint;
      if (seen === true && fp) try { localStorage.setItem(TRUSTED_CA, fp); } catch { /* storage unavailable */ }
      render();
    });
  }
  // How one way into Dionysus stands, for System → Access's Trusted HTTPS and HTTPS on a domain (this page's address)
  // and for each row of its Ways in (waysList): {host, byName, covered, trusted, domain, fix}. way: {host, secure
  // (opened over https://), seen (its trust test: true, false, null where it can't tell, undefined not asked yet),
  // signs (whether Dionysus's certificate authority signs for it, as the server says)}.
  // trusted: "off" (no HTTPS), "plain" (opened over http://), "uncovered" (the certificate isn't for host: every
  // browser warns), "asking", "yes" (the test passed: nothing else makes it green), "no" (refused for the certificate),
  // "unsure" (no test here). domain: "off", "address" (opened by an address, not a name), "uncovered", "asking",
  // "untrusted" (by a name the certificate is for, but not trusted HTTPS), "yes" (by name, covered and trusted). fix:
  // "" (covered), "add" (the authority signs for it: Add puts it in the certificate), "new" (it doesn't: Use {name}
  // makes a new one, and each device trusts it once more).
  /** @param {Row} tls @param {Row} way */
  function wayIn(tls, way) {
    const host = String(way.host || "").replace(/^\[|\]$/g, "").toLowerCase();
    const byName = host.indexOf(":") < 0 && !/^[0-9.]+$/.test(host) && host !== "localhost";
    const covered = (tls.names || []).indexOf(host) >= 0;
    const trusted = !tls.on ? "off" : !way.secure ? "plain" : !covered ? "uncovered" : way.seen === undefined ? "asking"
      : way.seen === true ? "yes" : way.seen === false ? "no" : "unsure";
    const domain = !tls.on ? "off" : !byName ? "address" : !covered ? "uncovered" : trusted === "yes" ? "yes" : trusted === "asking" ? "asking" : "untrusted";
    return { host: host, byName: byName, covered: covered, trusted: trusted, domain: domain, fix: covered ? "" : way.signs ? "add" : "new" };
  }
  // System → Access's Ways in, under the four lights: one row for each address and name Dionysus knows it's reached by
  // (the server's tls.ways: the NAS's LAN and tailnet addresses, IPv6 too, the router's and Tailscale's names for it,
  // the YAML's, and those browsers used), each as wayIn says it stands — covered, Add, or Use {name} with why — and a
  // line first where any isn't covered.
  /** @param {Row} tls */
  function waysList(tls) {
    const ways = tls.on ? tls.ways || [] : [];
    if (!ways.length) return "";
    /** @type {Row} */
    const kinds = { lan: T("Network address"), tailnet: T("Tailscale address"), router: T("Your router’s name for this NAS"),
      magicdns: T("Tailscale’s name for this NAS (MagicDNS)"), yaml: T("Named in the app’s YAML"), browser: T("A name a browser used") };
    let open = 0, rows = "";
    ways.forEach(function (/** @type {Row} */ w) {
      const way = wayIn(tls, { host: w.host, secure: true, signs: w.signs }), kind = kinds[w.kind] || kinds.browser;
      if (way.fix) open++;
      if (!way.fix) rows += light("ok", way.host, kind + ". " + T("The certificate covers it."));
      else if (way.fix === "add") rows += light("warn", way.host, kind + ". " + T("The certificate isn’t made for it yet. Dionysus’s certificate authority signs for it, so Add puts it in the certificate with nothing to trust again."), false,
        '<button class="btn" type="button" data-act="https-add" data-name="' + esc(way.host) + '">' + H("Add") + "</button>");
      else rows += light("warn", way.host, kind + ". " + T("Dionysus’s certificate authority can’t sign for {name}, so every browser warns there. Use {name} makes a new authority that signs for it too, keeping the rest; each device then trusts it once more.", { name: way.host }), false,
        '<button class="btn" type="button" data-act="https-remake" data-name="' + esc(way.host) + '">' + H("Use {name}", { name: way.host }) + "</button>");
    });
    const sum = open ? light("warn", T("Ways in"), T("The certificate doesn’t cover {n} of the {all} ways in Dionysus knows of: a browser warns there.", { n: open, all: ways.length })) : "";
    return '<fieldset class="sub"><legend>' + H("Ways In") + '</legend><div class="lights">' + sum + rows + "</div></fieldset>";
  }
  // System → Access, the account: what's left in the app's YAML to take out (the lines from before the app kept the
  // password itself, a temporary password that's done its work), and one still waiting, which chooses a new password.
  /** @param {Row} au */
  function accountLights(au) {
    let out = "";
    if (au.legacy) out += light("warn", T("Old sign-in lines"), T("The app’s YAML still has the username and password from before, as plain text. They’re no longer read.") + " " + howto("truenas.signin_old_lines"));
    if (au.temporary === "waiting" && au.signs) out += light("warn", T("A temporary password is waiting"), T("For an hour after the app started, whoever types it on the sign-in page chooses a new password."));
    if (au.temporary === "used" || au.temporary === "expired") out += light("off", T("Temporary password"), (au.temporary === "used" ? T("It’s been used, and won’t work again.") : T("It ran out, and won’t work again.")) + " " + howto("truenas.temporary_remove"));
    return out ? '<div class="lights s-mt10">' + out + "</div>" : "";
  }
  // System → Access: every step that changes who may sign in — each way in's set up or change and its Disable and
  // Delete (STEP: "password-set", "account-remove", "recovery-new", "recovery-remove", "totp-setup", "totp-off",
  // "passkey-add", "passkey-remove", with the passkey's id in STEP_ID, or "passkeys-remove") — opened only by its button.
  // Then it asks you to confirm it's you, as the sign-in page does (prove.js, the same fields, "all"): every way that's
  // kept and can be used here at once, any one enough — none presumed, not the password either; with no way kept,
  // nothing to confirm. What's typed is kept (ACCT) while the page is drawn again under it, and forgotten once it's sent;
  // nothing at rest asks for a password a password manager fills.
  let ACCT = { new_password: "", proof_current: "", proof_code: "", proof_key: "", key_typed: "" };
  let STEP = "", STEP_ID = "", PROVED = false;   // (PROVED: a passkey's proof given ahead of adding a passkey, held by the server)
  // (the sign-in's name, as the sign-in page's form saves it with the password: a password manager matches the saved login,
  // and the authenticator code kept with it, by it; out of sight, as on the sign-in page — once, ahead of an open step's
  // fields, and only there: at rest the card has nothing to type in)
  const ACCT_USER = '<input id="acct-user" class="sr-only" name="username" type="text" autocomplete="username" value="Dionysus" tabindex="-1" aria-hidden="true">';
  const PROOF_IDS = { password: "acct-proof-pw", passwordFld: "acct-proof-pw-fld", code: "acct-proof-code", codeFld: "acct-proof-code-fld",
    recovery: "acct-proof-key", recoveryFld: "acct-proof-key-fld" };
  // What confirms it's you for a step (the server's rule, server.py _proof): any one way that's kept — the password, the
  // authenticator's code (with codes taken), the recovery key (in a field of its own) and a passkey that can be used here.
  // Adding a passkey opens a box of its own, so a passkey's proof for it is given first (passkey/prove).
  /** @param {Row} au @param {Row} tls */
  function proofWays(au, tls) {
    return { password: !!au.password, code: !!au.totp && au.codes === "ok",   // (not while wrong ones have paused or stopped codes)
      recovery: au.recovery === "ok" || au.recovery === "unconfirmed", passkey: (au.passkeys || []).length > 0 && passkeyCan(tls) };
  }
  // (how many ways in are kept: the last one's Disable and Delete turns the sign-in off)
  /** @param {Row} au */
  function waysKept(au) {
    const kept = au.stored || {};
    return (au.password ? 1 : 0) + (kept.totp ? 1 : 0) + (kept.recovery ? 1 : 0) + (kept.passkeys ? 1 : 0);
  }
  // A step open: what it asks (extra: a new password's field), then the confirm-it's-you fields, its own button, a
  // passkey's where one can be used, and Cancel — with no way in kept, its button and Cancel alone
  /** @param {Row} au @param {Row} tls @param {string} act @param {string} label @param {string} [id] @param {string} [extra] */
  function challenge(au, tls, act, label, id, extra) {
    const ways = proofWays(au, tls), asks = !!au.signs && !(act === "passkey-add" && PROVED);
    if (asks && ways.passkey && !proofAsking && Date.now() - proofAt > 240000) void proofReady();
    const unusable = asks && !ways.passkey && (au.passkeys || []).length > 0;
    const typed = ways.password || ways.code || ways.recovery;
    return ((asks && typed) || extra ? ACCT_USER : "") + (extra || "") + (asks ? '<p class="hint">' + H("Confirm it’s you: any one of these.") + "</p>" : "") +
      // (as narrow as the sign-in page's card, the same wherever it's asked)
      (asks && typed ? '<div class="s-maxw420">' + PCPROVE.fields({ ids: PROOF_IDS, ways: ways, mode: "all", values: { password: ACCT.proof_current, code: ACCT.proof_code, recovery: ACCT.proof_key },
        labels: { password: H("Your password") } }) + "</div>" : "") +
      (unusable ? '<div class="det muted">' + H("Your passkeys can be used here once Dionysus is opened by its name over HTTPS this browser trusts.") + "</div>" : "") +
      (act === "passkey-add" && PROVED ? '<div class="det muted">' + H("Confirmed with your passkey.") + "</div>" : "") +
      '<div class="acts"><button class="btn pri" type="button" data-act="' + act + '"' + (id ? ' data-id="' + esc(id) + '"' : "") + ">" + label + "</button>" +
      (asks && ways.passkey ? PCPROVE.passkeyButton({ id: "acct-proof-passkey", label: H("Use a Passkey (Fingerprint or Face ID)"), shown: true }) : "") +
      '<button class="btn" type="button" data-act="acct-cancel">' + H("Cancel") + "</button></div>";
  }
  // What's sent as the proof: the first way filled in (the password, or the recovery key in its place as the server takes
  // it, or the code), or a passkey's answer; nothing with no way kept
  /** @param {Row} au @param {Row} tls @param {string} step @param {Row} [said] */
  function proofSent(au, tls, step, said) {
    if (said) return { current: "", code: "", passkey: said };
    if (!au.signs) return {};
    const got = PCPROVE.given(PROOF_IDS);
    return !got ? { current: "", code: "" } : got.way === "code" ? { current: "", code: got.value } : { current: got.value, code: "" };
  }
  /** @param {Row} au @param {Row} tls @param {string} step */
  function proofGiven(au, tls, step) { return !au.signs || (step === "passkey-add" && PROVED) || !!PCPROVE.given(PROOF_IDS); }
  // (a passkey's challenge for a step, fetched ahead so Use a Passkey opens the browser's box straight from its press)
  let proofAsk = /** @type {Row | null} */ (null), proofAt = 0, proofAsking = false;
  function proofReady() {
    proofAsking = true;
    return api("/api/account/passkey/proof", {}).then(function (o) { proofAsk = o; proofAt = Date.now(); return o; })
      .catch(function () { proofAsk = null; proofAt = Date.now(); return null; })
      .then(function (o) { proofAsking = false; return o; });
  }
  // A step done with its proof (or a passkey's answer, said): a password set or changed, a way in's Disable and Delete,
  // a new recovery key, a passkey removed.
  /** @type {Record<string, string>} */
  const FORGOTTEN = { "recovery-remove": "recovery", "passkeys-remove": "passkeys" };
  /** @param {string} step @param {string} id @param {Row} [said] */
  function stepDo(step, id, said) {
    const au = ST.auth || {};
    const sent = proofSent(au, ST.https || {}, step, said);
    const what = FORGOTTEN[step] || (step === "totp-off" && !au.totp ? "totp" : "");
    const path = /** @type {string} */ (what ? "/api/account/forget" : { "password-set": "/api/account/password", "account-remove": "/api/account/remove", "recovery-new": "/api/account/recovery",
      "totp-off": "/api/account/totp/off", "passkey-remove": "/api/account/passkey/remove" }[step]);
    const body = step === "passkey-remove" ? Object.assign(sent, { id: id }) : what ? Object.assign(sent, { what: what })
      : step === "password-set" ? Object.assign(sent, { new_password: ACCT.new_password }) : sent;
    return api(path, body).then(function (got) {
      ACCT = Object.assign(ACCT, { new_password: "", proof_current: "", proof_code: "", proof_key: "" });
      STEP = ""; STEP_ID = ""; PROVED = false;
      if (step === "account-remove") { location.reload(); return null; }
      if (step === "recovery-new") { RKEY = got.key ? { key: got.key, back: false } : null; ACCT.key_typed = ""; }
      if (step !== "recovery-new") toast({ "password-set": au.password ? T("Password changed. Every other browser is signed out.") : T("Password set. Every other browser is signed out."),
        "totp-off": T("Authenticator deleted."), "recovery-remove": T("Recovery key deleted."), "passkeys-remove": T("Passkeys deleted.") }[step] || T("Passkey removed."));
      return load().then(function () { render(); });
    }, function (e) { toast(e.message, true); throw e; });
  }
  // (what a step says when pressed with nothing to confirm it's you)
  function proofAsked() { return T("Confirm it’s you first: your password, a code from your authenticator app, your recovery key or a passkey."); }
  /** @param {string} step @param {string} label @param {string} [id] */
  function stepBtn(step, label, id) {
    return '<button class="btn" type="button" data-act="acct-step" data-step="' + step + '"' + (id ? ' data-id="' + esc(id) + '"' : "") + ">" + label + "</button>";
  }
  // The Access card held as it is over the page's own refresh (render's): a step open, the setup or its codes showing —
  // its fields stay the very ones typed or filled in, and aren't drawn anew under the person (or their password manager)
  // every few seconds
  function accessHeld() { return page === "system" && !!(STEP || TOTP || RKEY); }
  // A way in's Disable and Delete: its button, offered wherever something of it is kept; pressed, what it deletes (says)
  // and the confirm-it's-you step (with no way kept, nothing to confirm)
  /** @param {string} step */
  function deleteBtn(step) { return stepBtn(step, H("Disable and Delete")); }
  /** @param {Row} au @param {Row} tls @param {string} step @param {string} says */
  function deleteOpen(au, tls, step, says) {
    return '<p class="hint">' + says + "</p>" + challenge(au, tls, step, H("Disable and Delete"));
  }
  // (what each Disable and Delete says it deletes: the last way in kept, that the sign-in turns off with it)
  /** @param {string} step @param {Row} au */
  function deleteSays(step, au) {
    const last = waysKept(au) <= 1 ? " " + H("It’s your only way in, so the sign-in turns off: anyone on your network can open Dionysus.") : "";
    if (step === "account-remove") return H("Deletes your password, and signs every other browser out. Your other ways in still sign you in.") + last;
    if (step === "recovery-remove") return H("Deletes your recovery key: it no longer signs you in. You can make a new one after.") + last;
    if (step === "passkeys-remove") return H("Deletes every passkey kept here: none of them signs in any more.") + last;
    return H("Deletes the authenticator: codes from the app stop working.") + last;
  }
  // System → Access, the password: set (with none) or changed, and its Disable and Delete — each through the
  // confirm-it's-you step, which never presumes a password: asking for one to set one would lock out whoever has none
  /** @param {Row} au @param {Row} tls */
  function accountForm(au, tls) {
    let out = '<fieldset class="sub"><legend>' + H("Password") + "</legend>";
    if (STEP === "account-remove" && au.password) {
      out += deleteOpen(au, tls, "account-remove", deleteSays("account-remove", au));
    } else if (STEP === "password-set") {
      out += challenge(au, tls, "password-set", au.password ? H("Change Password") : H("Set Password"), "",
        '<div class="grid s-maxw420"><div class="fld"><label for="acct-new">' + H("New password") + '</label><input id="acct-new" name="new-password" type="password" autocomplete="new-password" value="' + esc(ACCT.new_password) + '">' +
        '<div class="help">' + H("At least 8 characters. A new password signs every other browser out.") + "</div></div></div>");
    } else {
      out += '<div class="lights">' + (au.password ? light("ok", T("Password set"), T("Sign in with your password."))
        : light("off", T("No password"), T("Set one to sign in with it. Your other ways in work without it."))) + "</div>" +
        '<div class="acts">' + stepBtn("password-set", au.password ? H("Change Password") : H("Set Password")) + (au.password ? deleteBtn("account-remove") : "") + "</div>";
    }
    return out + (location.protocol === "https:" ? "" : '<div class="det muted">' + H("A password is taken over HTTPS only: open Dionysus by its https:// address to change it.") + "</div>") + "</fieldset>";
  }
  // System → Access, the recovery key: the account's own, whatever signs in (the password alone, the authenticator,
  // passkeys) — typed in the password's field on the sign-in page, it sets a way in anew and signs in, once. Make a
  // (New) Recovery Key, with any one proof, shows the new key (Copy, Download), then I've Saved It asks for its first four
  // characters, the key not shown (Back shows it again; a few wrong and the server says to look again), which keeps it in
  // the old one's place. Cancel, or leaving the page, keeps the old one (RKEY: {key, back (the typing-back page)}, held
  // still under the page's refresh while it's up).
  let RKEY = /** @type {{key: string, back: boolean}|null} */ (null);
  /** @param {Row} au @param {Row} tls */
  function recoveryForm(au, tls) {
    let out = '<fieldset class="sub"><legend>' + H("Recovery Key") + "</legend>";
    if (RKEY && RKEY.back) {
      out += '<p class="hint">' + H("Type the first four characters of the recovery key you saved. Back shows it again.") + "</p>" +
        '<div class="grid s-maxw420"><div class="fld"><label for="acct-key">' + H("First four characters of your recovery key") + "</label>" +
        '<input id="acct-key" name="recovery-key" type="text" autocomplete="off" spellcheck="false" autocapitalize="characters" value="' + esc(ACCT.key_typed) + '"></div></div>' +
        '<div class="acts"><button class="btn pri" type="button" data-act="recovery-keep">' + H("Keep This Key") + "</button>" +
        '<button class="btn" type="button" data-act="recovery-back">' + H("Back") + "</button>" +
        '<button class="btn" type="button" data-act="recovery-cancel">' + H("Cancel") + "</button></div>";
    } else if (RKEY) {
      out += '<div class="lights">' + light("warn", T("Your new recovery key"), T("Write it down or save it somewhere safe now: it isn’t shown again. If you forget your password or lose your phone, type it on the sign-in page to sign in, once.")) + "</div>" +
        '<div class="cmd"><code>' + PCPROVE.keyHtml(RKEY.key) + '</code><button class="btn" type="button" data-copy="' + esc(RKEY.key) + '">' + H("Copy") + "</button>" +
        '<button class="btn" type="button" data-act="recovery-download">' + H("Download") + "</button></div>" +
        '<div class="acts"><button class="btn pri" type="button" data-act="recovery-next">' + H("I’ve Saved It") + "</button>" +
        '<button class="btn" type="button" data-act="recovery-cancel">' + H("Cancel") + "</button></div>";
    } else {
      out += '<div class="lights">' + (au.recovery === "ok" ? light("ok", T("Recovery key kept"), T("If you forget your password or lose your phone, type it on the sign-in page to sign in, once."))
        : au.recovery === "unconfirmed" ? light("warn", T("Recovery key not confirmed"), T("It wasn’t typed back after it was shown, so it may not have been kept. Make a new one."))
        : light("warn", T("No recovery key"), T("Make one: if you forget your password or lose your phone, it signs you in, once."))) + "</div>";
      const label = au.recovery === "none" ? H("Make a Recovery Key") : H("Make a New Recovery Key");
      out += STEP === "recovery-new" ? challenge(au, tls, "recovery-new", label)
        : STEP === "recovery-remove" ? deleteOpen(au, tls, "recovery-remove", deleteSays("recovery-remove", au))
        : '<div class="acts">' + stepBtn("recovery-new", label) + ((au.stored || {}).recovery ? deleteBtn("recovery-remove") : "") + "</div>";
    }
    return out + (location.protocol === "https:" ? "" : '<div class="det muted">' + H("A recovery key is made over HTTPS only: open Dionysus by its https:// address.") + "</div>") + "</fieldset>";
  }
  // System → Access, the authenticator: a code from an authenticator app, which signs in in place of the password. Set up
  // with the password: the setup (prove.js's) — Launch the app (Apple's Passwords on a Mac, iPhone or iPad) or Enter it
  // manually, then the code it shows, which Turn Authenticator On takes to turn it on. Cancel forgets it (TOTP: the setup
  // {secret, uri} while it's on the page: the card is held still under the page's refresh). The recovery key isn't part
  // of it: it has a box of its own (recoveryForm).
  let TOTP = /** @type {{secret: string, uri: string}|null} */ (null);
  /** @param {Row} au @param {Row} tls */
  function totpForm(au, tls) {
    let out = '<fieldset class="sub"><legend>' + H("Authenticator") + "</legend>";
    if (TOTP) {
      // (the password given to set it up is kept, sent again with the code: only the code is asked for here)
      out += PCPROVE.setup({ secret: TOTP.secret, uri: TOTP.uri, ids: PROOF_IDS, code: ACCT.proof_code }) +
        '<div class="acts"><button class="btn pri" type="button" data-act="totp-finish">' + H("Turn Authenticator On") + "</button>" +
        '<button class="btn" type="button" data-act="totp-cancel">' + H("Cancel") + "</button></div>";
    } else if (au.totp) {
      out += '<div class="lights">' + light("ok", T("Authenticator on"), T("Sign in with a 6-digit code from your authenticator app in place of your password.")) +
        (au.codes === "paused" ? light("warn", T("Codes paused for an hour"), T("Too many wrong codes were typed, so codes don’t sign in for an hour. Five more wrong ones after that stop them until you sign in another way."))
          : au.codes === "stopped" ? light("bad", T("Codes stopped: sign in another way to turn them back on"), T("Too many wrong codes were typed. Sign in with your password or a passkey over HTTPS, or with a temporary password, and codes sign in again."))
          : "") + "</div>";
      out += STEP === "totp-off" ? deleteOpen(au, tls, "totp-off", deleteSays("totp-off", au))
        : STEP === "totp-setup" ? challenge(au, tls, "totp-setup", H("Set Up Again"))   // (a new phone: in the old one's place once its code is typed)
        : '<div class="acts">' + stepBtn("totp-setup", H("Set Up Again")) + deleteBtn("totp-off") + "</div>";
    } else {
      out += '<div class="lights">' + light("off", T("Authenticator off"), T("Sign in with a 6-digit code from an authenticator app (Apple’s Passwords, or any other) in place of your password.")) + "</div>" +
        (STEP === "totp-setup" ? challenge(au, tls, "totp-setup", H("Set Up Authenticator"))
          : STEP === "totp-off" ? deleteOpen(au, tls, "totp-off", deleteSays("totp-off", au))   // (one kept that can't be read: deleted, all the same)
          : '<div class="acts">' + stepBtn("totp-setup", H("Set Up Authenticator")) + ((au.stored || {}).totp ? deleteBtn("totp-off") : "") + "</div>");
    }
    return out + (location.protocol === "https:" ? "" : '<div class="det muted">' + H("The authenticator is set up over HTTPS only: open Dionysus by its https:// address.") + "</div>") + "</fieldset>";
  }
  // System → Access, passkeys (a fingerprint or Face ID, through the browser's own box, in place of the password and
  // code): the ones kept, each with Remove, and Add a Passkey — offered where a passkey can be made: opened by Dionysus's
  // name over HTTPS this browser trusts (HTTPS on a domain's green: wayIn), in a browser with WebAuthn. The challenge for a
  // new one is fetched ahead (passkeyReady), so the step's button opens the browser's box at once (Safari opens it only
  // straight from a press); one older than four minutes is fetched again first.
  let passkeyAsk = /** @type {Row | null} */ (null), passkeyAt = 0, passkeyAsking = false;
  /** @param {Row} tls */
  function passkeyCan(tls) {
    return wayIn(tls, { host: location.hostname, secure: location.protocol === "https:", seen: trustSeen }).domain === "yes" &&
      !!window.PublicKeyCredential && !!navigator.credentials;
  }
  function passkeyReady() {
    if (passkeyAsking) return Promise.resolve(null);
    passkeyAsking = true;
    return api("/api/account/passkey/options", {}).then(function (o) { passkeyAsk = o; passkeyAt = Date.now(); return o; })
      .catch(function () { passkeyAsk = null; passkeyAt = Date.now(); return null; })
      .then(function (o) { passkeyAsking = false; return o; });
  }
  /** @param {Row} au @param {Row} tls */
  function passkeyForm(au, tls) {
    const can = passkeyCan(tls), keys = au.passkeys || [];
    if (can && !passkeyAsking && Date.now() - passkeyAt > 240000) void passkeyReady();
    let out = '<fieldset class="sub"><legend>' + H("Passkeys") + '</legend><div class="lights">' +
      light(keys.length ? "ok" : "off", T("Passkey (fingerprint or Face ID)"), keys.length ? T("Signing in can use your fingerprint or Face ID in place of your password and code.")
        : T("Sign in with your fingerprint or Face ID in place of your password and code: your device keeps the passkey, and Dionysus keeps no secret of it."));
    keys.forEach(function (/** @type {Row} */ k) {
      out += light("ok", k.name, T("Added {when}.", { when: fmtTime(k.added) }) + " " + (k.used ? T("Last used {when}.", { when: fmtTime(k.used) }) : T("Not used yet.")), false,
        stepBtn("passkey-remove", H("Remove"), k.id));
    });
    out += "</div>";
    const adding = STEP === "passkey-add" && can, removing = STEP === "passkey-remove" && keys.some(function (/** @type {Row} */ k) { return k.id === STEP_ID; });
    const kept = (au.stored || {}).passkeys > 0;
    if (adding) out += challenge(au, tls, "passkey-add", H("Add a Passkey"));
    else if (removing) out += challenge(au, tls, "passkey-remove", H("Remove"), STEP_ID);
    else if (STEP === "passkeys-remove" && kept) out += deleteOpen(au, tls, "passkeys-remove", deleteSays("passkeys-remove", au));
    else if (can || kept) out += '<div class="acts">' + (can ? stepBtn("passkey-add", H("Add a Passkey")) : "") + (kept ? deleteBtn("passkeys-remove") : "") + "</div>";
    if (!can) out += '<div class="det muted">' + H("A passkey is added where Dionysus is opened by its name over HTTPS this browser trusts: see HTTPS on a domain, below.") + "</div>";
    return out + "</fieldset>";
  }
  /** @param {Row} tls */
  function reachLights(tls) {
    const secure = location.protocol === "https:";
    const way = wayIn(tls, { host: location.hostname, secure: secure, seen: trustSeen });
    const port = location.port ? ":" + location.port : "";
    const names = (tls.names || []).filter(function (/** @type {string} */ n) { return n !== "localhost" && n.indexOf(":") < 0 && !/^[0-9.]+$/.test(n); });
    // (the certificate is offered over HTTPS only, fetched over the page it's on; over plain HTTP, the way to the sign-in
    // page over HTTPS, whose How to trust it has it — the browser warns once on the way)
    const crt = '<a class="btn" href="/authority.crt" download="dionysus-authority.crt" data-fetch-download>' + H("Download the Certificate") + "</a>";
    const steps = '<a class="btn" href="https://' + esc(location.host) + '/login#steps">' + H("Open the Secure Page") + "</a>";
    const how = '<div class="fopts"><button class="link" type="button" data-act="trust-steps" aria-expanded="' + trustSteps + '" aria-controls="access-steps">' +
      (trustSteps ? H("Hide how to trust it") : H("How to trust it")) + "</button></div>" + (trustSteps ? trustBox(tls) : "");
    const use = '<button class="btn" type="button" data-act="https-remake" data-name="' + esc(way.host) + '">' + H("Use {name}", { name: way.host }) + "</button>";
    const domain = T("HTTPS on a domain"), trusted = T("Trusted HTTPS");
    let out;
    if (!tls.asked) out = light("warn", T("HTTP only"), T("DIONYSUS_HTTPS is off in the app’s YAML, so the password and the session cookie travel unencrypted on your network. Take that line out to turn HTTPS on."));
    else if (!tls.on) out = light("warn", T("HTTP only"), T("HTTPS couldn’t be set up: {why}. Dionysus answers plain HTTP.", { why: tls.problem }));
    else out = light("ok", T("HTTP"), T("An http:// address opens a page that checks this device trusts Dionysus, then sends it on to HTTPS. Nothing signed in is taken over plain HTTP."));
    if (!tls.on) out += light("off", T("HTTPS"), T("Off."));
    else if (secure) out += light("ok", T("HTTPS"), T("This browser reaches Dionysus over HTTPS, encrypted with a certificate of Dionysus’s own."));
    else out += light("warn", T("HTTPS"), T("This browser reaches Dionysus over plain HTTP."), false, '<a class="btn" href="https://' + esc(location.host + location.pathname) + '">' + H("Switch to HTTPS") + "</a>");
    if (way.trusted === "off") out += light("off", trusted, T("Needs HTTPS first."));
    else if (way.trusted === "plain") out += light("warn", trusted, T("Its steps are on the secure page. The browser warns you once there: go on past the warning, and the steps download the certificate and trust it."), false, steps);
    else if (way.trusted === "uncovered") out += light("warn", trusted, T("The certificate isn’t made for {name} yet, so the browser warns here whichever authority it trusts: see HTTPS on a domain.", { name: way.host }));
    else if (way.trusted === "asking") { checkTrust(); out += light("testing", trusted, "", true); }
    else if (way.trusted === "yes") out += light("ok", trusted, T("This browser trusts Dionysus’s certificate authority, so it shows no warning."));
    else if (way.trusted === "no") out += light("warn", trusted, caChanged(tls) ? T(CA_CHANGED) : T("This browser doesn’t trust the certificate this page came with: it warned you before opening it. Download the certificate and trust it once, then open this page again."), false, crt, how);
    else out += light("warn", trusted, T("Can’t confirm this browser trusts the certificate: it doesn’t let this page test it (some browsers, or their privacy settings, turn off what the test uses). If it warned you before opening this page, download the certificate and trust it once."), false, crt, how);
    if (way.domain === "off") out += light("off", domain, T("Needs HTTPS first."));
    else if (way.domain === "yes") out += light("ok", domain, T("Opened by name ({name}), with trusted HTTPS: passkeys and browser notifications can be used here.", { name: way.host }));
    else if (way.domain === "asking") out += light("testing", domain, "", true);
    else if (way.domain === "untrusted") out += light("warn", domain, way.trusted === "plain" ? T("Opened by name ({name}), but over plain HTTP: switch to HTTPS (above).", { name: way.host })
      : T("Opened by name ({name}), but this browser hasn’t shown that it trusts the certificate: trust it once (Trusted HTTPS, above).", { name: way.host }));
    else if (way.domain === "uncovered") out += light("warn", domain, T("Opened by name ({name}), but the certificate isn’t made for it yet, so every browser warns here. Use {name} makes it for {name} too; where Dionysus’s certificate authority can’t sign for it, a new one is made, and each device trusts it once.", { name: way.host }), false, use);
    else if (names.length) out += light("warn", domain, T("Opened by an address. Open Dionysus by its name to use passkeys and browser notifications."), false,
      names.slice(0, 2).map(function (/** @type {string} */ n) { return '<a class="btn" href="https://' + esc(n + port) + '/system#access">' + H("Open {name}", { name: n }) + "</a>"; }).join(""));
    else if ((tls.unsignable || []).length) out += light("warn", domain, T("Your network calls this NAS {name}, a name Dionysus’s certificate authority can’t sign for yet. Use {name} makes a new authority that can; each device then trusts it once.", { name: tls.unsignable[0] }), false,
      '<button class="btn" type="button" data-act="https-remake" data-name="' + esc(tls.unsignable[0]) + '">' + H("Use {name}", { name: tls.unsignable[0] }) + "</button>");
    else if (Object.keys(tls.looked || {}).length) out += light("off", domain, T("Dionysus asked your network’s DNS ({servers}) what {address} is called and got no name. It asks again every 10 minutes. Open Dionysus by its name once and sign in, and it offers that name here.",
      { servers: ["Docker"].concat(tls.servers || []).join(", "), address: Object.keys(tls.looked)[0] }));
    else out += light("off", domain, T("Your router hasn’t given this NAS a name yet. Most routers name a device that gets its address from them (such as truenas.lan); give the NAS a DHCP reservation, or a name in the router’s DNS settings, and this finds it."));
    return out;
  }
  function pageSystem() {
    const c = ST.connections || {}, testing = ST.testing;
    let out = top(T("System"), H("Connections and system-wide options. Stored in the app’s config folder, so they survive updates."),
      '<button type="button" class="btn' + (testing ? " spinning" : "") + '" data-act="retest"' + (testing ? " disabled" : "") + ">" + (testing ? H("Testing…") : H("Re-test Settings")) + "</button>");
    out += banner(settingsSummary(c.summary), testing);
    if (trustRefused(ST.https || {})) out += banner({ status: "warn", text: T("This browser doesn’t trust Dionysus’s certificate, so it warns before each visit and passkeys can’t be used here. How to fix it is in the Access card below, under Trusted HTTPS.") });
    out += '<div class="stack s-maxw980">';

    // ---- Access: who may use the web UI and the API
    accessCard();

    // ---- the connections to other services, together, most used first: each folds to its heading and one light
    // (foldCard); Expand All and Collapse All set them all
    out += '<div class="connhead"><h2>' + H("Connections") + '</h2><button class="btn" type="button" data-act="fold-all" data-open="1">' + H("Expand All") + "</button>" +
      '<button class="btn" type="button" data-act="fold-all" data-open="0">' + H("Collapse All") + "</button></div>";

    // ---- TrueNAS
    truenasCard();

    // ---- Plex
    plexCard();

    // ---- the media servers added beside the first Plex (settings "servers"): a card each, as Plex's is — its kind's
    // logo, its identity at the top right, its own lights and settings (the state's "server_rows") — then the one place
    // a server is added from. The first one's card is #server (where a check's fix links); the others' carry their id
    const rows = ST.server_rows || {};
    Object.keys(S.servers || {}).forEach(function (sid, i) {
      const sv = S.servers[sid], row = rows[sid] || {}, product = /** @type {Record<string, string>} */ (SERVER_KINDS)[sv.kind] || sv.kind, name = sv.name || row.name || product;
      out += foldCard('<section class="card' + (integrationMark("server", name, row.identity || null) ? " hasfp" : "") + (i ? '" id="server-' + esc(sid) + '">' : '" id="server">') + integrationMark("server", name, row.identity || null) +
        "<h2>" + brand(sv.kind) + esc(name) + (name !== product ? ' <span class="muted s-fw400-fs14">· ' + esc(product) + "</span>" : "") + '</h2><p class="hint">' + H("Used to list your libraries and see what’s playing.") +
        info(H("Everything that caches works with this server as it does with the first Plex. The tools and checks built on Plex’s own records work on the first Plex only."), name) + "</p>" +
        '<div class="lights">' + integrationLights("server", testing, { api: info(H("This light tries every read the app makes of {server} — the server, its libraries, a library’s items, an item, what’s playing — and is green when each one answers. <strong>If it’s orange, please report it on GitHub</strong> with the server’s version and the calls it names.", { server: product }), T("API compatibility")) }, null, row.lights || {}) +
        certLight("server:" + sid, name, testing, { tls: row.tls, url: sv.url }) + "</div>" +
        '<div class="grid">' + setRow("server_url", sid) + setRow("server_api_key", sid) + setRow("server_name", sid) + "</div>" +
        (String(sv.url || "").toLowerCase().indexOf("https://") === 0 ? '<div class="s-mt12">' + setRow("server_verify_tls", sid) + "</div>" : "") +
        ((((CATALOG && CATALOG.states) || {})["server_plain_http|" + sid] || {}).shown ? '<div class="s-mt12">' + setRow("server_plain_http", sid) + "</div>" : "") +   // (offered for a kind with no https, at a plain http address on the home network: settings.toml's shown_when)
        ((((CATALOG && CATALOG.states) || {})["server_backup_before_apply|" + sid] || {}).shown ? '<div class="s-mt12">' + setRow("server_backup_before_apply", sid) + "</div>" : "") +   // (a kind that makes backups of its own: Sync Audiobooks' backup before Apply, its keep and its days under it)
        ((((CATALOG && CATALOG.states) || {})["server_match_provider|" + sid] || {}).shown ? '<div class="s-mt12">' + setRow("server_match_provider", sid) + matchProviders(sid) + "</div>" : "") +   // (a kind whose Match tab can be given the app's providers: Better matches, and once it's on their addresses and key)
        serverFolders(sid) +   // (its library folders and where they are here: serverFolders)
        '<div class="acts">' + (sv.kind === "plex" ? '<button class="btn' + (sv.api_key_set ? "" : " pri") + '" type="button" data-act="plex-signin" data-server="' + esc(sid) + '">' + (sv.api_key_set ? H("Sign In Again") : H("Sign In with Plex")) + "</button>" : "") +
        '<button class="btn" type="button" data-act="server-remove" data-server="' + esc(sid) + '" title="' + H("Takes this server, its key and its pinned certificate out of the settings. Nothing on the server changes.") + '">' + H("Remove {server}", { server: name }) + "</button></div></section>");
    });
    out += '<section class="card" id="server-add"><h2>' + H("Media Servers") + '</h2><p class="hint">' + H("Add each server your libraries are on: several of a kind too.") +
      info(H("What’s playing and the libraries of every server are read together, so caching follows whichever one someone is watching on. The tools and checks built on Plex’s own records work on the first Plex only."), T("Media Servers")) + "</p>" +
      '<div class="acts">' + (addOpen ? Object.keys(SERVER_KINDS).map(function (k) {
        return '<button class="btn" type="button" data-act="server-add" data-kind="' + esc(k) + '">' + brand(k) + esc(/** @type {Record<string, string>} */ (SERVER_KINDS)[k]) + "</button>"; }).join("") +
        '<button class="link" type="button" data-act="server-add-open">' + H("Cancel") + "</button>"
        : '<button class="btn" type="button" data-act="server-add-open" title="' + H("Choose the kind of server to add.") + '">' + H("+ Add a Media Server") + "</button>") + "</div></section>";

    // ---- Syncthing (syncthing.py), the Dionysus at the mirror's site, and MQTT
    out += foldCard(syncthingCard());
    out += foldCard(peerCard());
    out += foldCard(mqttCard());


    // ---- Media Mappings
    out += mappingsCard();

    // ---- Preferences: lists, and what stands in for a snapshot before files change
    out += '<section class="card" id="prefs"><h2>' + icon("prefs") + H("Preferences") + '</h2><div class="grid">' +
      setRow("general_page_size") +
      setRow("general_tool_page_size") +
      setRow("general_backup") +
      setRow("general_backup_days") +
      "</div></section>";
    out += themesCard();
    // ---- Updates
    out += '<section class="card" id="updates"><h2>' + icon("updates") + H("Updates") + '</h2>' +
      '<div class="s-mt8">' + setRow("general_update_check") + updateLine() + "</div>" + mirrorUpdates() + "</section>";
    out += diskSpeedCard();
    out += "</div>";
    return out;
    function accessCard() {   // who may use the web UI and the API
      const au = ST.auth || {}, tls = ST.https || {};
      out += '<section class="card" id="access"><h2>' + icon("access") + H("Access") + '</h2><p class="hint">' + H("Who can open Dionysus and change its settings.") + "</p>" +
        '<div class="det">' + (au.enabled ? badge("pass", T("Sign-in required")) + " " + H("Dionysus keeps your password itself, hashed.")
          : badge(S.general.lan_only ? "info" : "warn", T("No sign-in")) + " " +
            (S.general.lan_only ? H("Any device on your local network can change settings and run the optimizer.") : H("Any device that can reach it can change settings and run the optimizer.")) + " " +
            howtoH("truenas.signin_yaml")) + "</div>" +
        accountLights(au) + accountForm(au, tls) + recoveryForm(au, tls) + totpForm(au, tls) + passkeyForm(au, tls) +
        // (how this browser reaches Dionysus: plain HTTP, HTTPS, and HTTPS on a domain — the aim: passkeys and notifications need it)
        '<div class="lights s-mt10">' + reachLights(tls) + "</div>" + waysList(tls) +
        '<div class="s-mt10">' + setRow("general_lan_only") + "</div></section>";
    }
    function truenasCard() {   // the TrueNAS API: read-only, for cache devices and dataset settings
      const pf = ST.platform || {};
      out += foldCard('<section class="card' + (integrationMark("truenas", "TrueNAS") ? " hasfp" : "") + '" id="truenas">' + integrationMark("truenas", "TrueNAS") + "<h2>" + brand("truenas") + 'TrueNAS <span class="muted s-fw400-fs14">· ' + H("optional, recommended") + "</span></h2>" +
        // where this is running: TrueNAS for certain (the API, or the host's version file), or another Linux host
        '<div class="lights">' + light(pf.truenas ? "ok" : pf.truenas === false ? "off" : "warn", T("Platform"), esc(msg(pf.label || "")) +
          (pf.truenas === null || pf.truenas === undefined ? " · " + esc(T("Connect the API, or mount the host’s /etc/version at /host/etc/version in the app’s YAML, to be sure")) : pf.how === "kernel" ? " · " + esc(T("told by the kernel; the API would add the version")) : ""),
          pf.truenas == null && (ST.pending || ST.checking || testing)) + "</div>" +
        // not TrueNAS: the fields are there to see, greyed out, with the pitch
        (pf.truenas === false ? '<div class="note pitch">' + H("Not running on TrueNAS, so there’s no API to connect here. Upgrade your server to TrueNAS to supercharge it with caching: SSD speeds from regular HDDs!") + "</div>" : "") +
        '<fieldset class="plain' + (pf.truenas === false ? " greyed" : "") + '"' + (pf.truenas === false ? " disabled" : "") + '><legend class="sr-only">TrueNAS</legend>' +
        '<p class="hint">' + H("Read-only: checks cache devices and dataset settings.") + info(H("It’s also how the app sizes the L2ARC, pauses for scrubs and resilvers, and checks the optimizer’s service. It never changes anything."), "TrueNAS") + "</p>" +
        '<div class="lights">' + integrationLights("truenas", testing, { api: info(H("TrueNAS renames API methods between releases (<code>zfs.snapshot.*</code> became <code>pool.snapshot.*</code> in 25.04). This light checks every call Dionysus makes — signing in, the version, pools, disks, dataset settings, apps, updates, snapshots — against the list of methods this TrueNAS offers, and is green when each has a name there. " +
          "<strong>If it’s orange, please report it on GitHub</strong> with your TrueNAS version and the calls it names: the app then learns the new name, and the features that need it work again. A weekly check against the next TrueNAS release runs on GitHub too, so most renames are caught before they reach you."), T("API compatibility")) }) + certLight("truenas", "TrueNAS", testing) + "</div>" +
        '<div class="grid">' +
        setRow("truenas_url") +
        setRow("truenas_api_key") + "</div>" +
        '<div class="s-mt12">' + setRow("truenas_verify_tls") + setRow("truenas_keep_atime") + "</div>" +
        details("apikey", H("How to create an API key"),
          "<ol class=\"s-m8-0-0-pl20\"><li>" + howtoH("truenas.api_key_open") + "</li>" +
          "<li>" + howtoH("truenas.api_key_add") + "</li>" +
          "<li>" + howtoH("truenas.api_key_copy") + "</li></ol>",
          !(c.truenas_key && c.truenas_key.status === "ok")) +
        "</fieldset></section>");
    }
    function plexCard() {   // the first Plex: its URL, its token, and signing in
      const tokOk = c.plex_token && c.plex_token.status === "ok";
      const listed = ST.servers || [{ id: "plex" }], plexListed = listed.some(function (/** @type {Row} */ x) { return x.id === "plex"; });
      if (plexListed || addPlex) out += foldCard('<section class="card' + (integrationMark("plex", "Plex") ? " hasfp" : "") + '" id="plex">' + integrationMark("plex", "Plex") + "<h2>" + brand("plex") + 'Plex</h2><p class="hint">' + H("Used to list your libraries and see what’s playing.") + "</p>" +
        '<div class="lights">' + integrationLights("plex", testing, { api: info(H("Plex publishes no list of its API, so this light tries every read the app makes — the server, its identity, the libraries, what’s playing, a library’s items and collections, an item, a show’s episodes — and is green when each one answers. The changes the tools make go to the same paths and aren’t tried."), T("API compatibility")) },
          { lan: (c.plex_lan && c.plex_lan.add && c.plex_lan.add.length ? '<button class="btn" type="button" data-act="plex-lan" title="' + howtoH("plex.lan_button") + '">' + H("Add Subnets to Plex LAN") + "</button>" : "") +
              (c.plex_lan && c.plex_lan.iface ? '<button class="btn" type="button" data-act="plex-iface" title="' + howtoH("plex.iface_button") + '">' + H("Answer on All Networks") + "</button>" : ""),
            urls: c.plex_urls && c.plex_urls.add && c.plex_urls.add.length ? '<button class="btn" type="button" data-act="plex-urls" title="' + howtoH("plex.urls_button") + '">' + H("Add URLs to Plex") + "</button>" : "" }) + certLight("plex", "Plex", testing) + "</div>" +
        '<div class="grid">' +
        setRow("plex_url") +
        setRow("plex_token") +
        setRow("general_poll_seconds") + "</div>" +
        (String((S.plex || {}).url || "").toLowerCase().indexOf("https://") === 0 ? '<div class="s-mt12">' + setRow("plex_verify_tls") + "</div>" : "") +
        serverFolders("plex") +
        '<div class="acts"><button type="button" class="btn' + (tokOk ? "" : " pri") + '" data-act="plex-signin">' + (tokOk ? H("Sign In Again") : H("Sign In with Plex")) + "</button>" +
        ((S.plex || {}).url || (S.plex || {}).token_set ? '<button class="btn" type="button" data-act="server-remove" data-server="plex" title="' + H("Takes this server, its key and its pinned certificate out of the settings. Nothing on the server changes.") + '">' + H("Remove {server}", { server: "Plex" }) + "</button>" : "") +
        '<span class="muted s-fs13">' + H("Why sign in?") + info(H("Plex only shares your libraries and what’s playing with apps that hold a token for your account, so this step is required. " +
        "“Sign In with Plex” opens plex.tv; once you approve “Dionysus”, Plex gives this app a token. It’s kept only in this app’s config folder and is used to read from your server — " +
        "it can’t see your password. If you already have a token, you can paste it instead."), T("signing in")) + "</span></div></section>");
    }
  }

  /** @type {[string, string][]} */
  const MQTT_STEPS = [["broker", T("Broker found")], ["tls", T("Encrypted (TLS)")], ["login", T("Login accepted")], ["publish", T("Publishing")]];
  /** @type {Record<string, string>} */
  const MQTT_WAITING = { broker: T("Looking for the broker…"), tls: T("Starting TLS…"), login: T("Signing in…"), publish: T("Sending…") };
  // the paired Dionysus at each mirror's site and its build: asked to update from here once this one is up to date
  // (peerlink._offer_update; off on the side asked with Mirror Dionysus's "The other Dionysus may start updates here")
  function mirrorUpdates() {
    const peerLinks = (ST.peer || {}).links || {}, u = ST.updates || {}, said = /** @type {string[]} */ ([]);
    Object.keys(peerLinks).forEach(function (k) {
      const lk = peerLinks[k];
      if (!lk.paired || !lk.version_there) return;
      if (lk.version_there === ST.version) said.push(H("{name} runs the same build.", { name: lk.name }));
      else if (lk.newer_there) said.push(H("{name} runs {version}, newer than this one: this one is the side to update.", { name: lk.name, version: lk.version_there }));
      else if (u.error || !u.checked) said.push(H("{name} runs {version}: it’s asked to update once this one’s update check works.", { name: lk.name, version: lk.version_there }));
      else if (u.available) said.push(H("{name} runs {version}: it’s asked to update once this one has updated.", { name: lk.name, version: lk.version_there }));
      else said.push(H("{name} runs {version}: it’s asked to update, since this one is up to date (how that went: the Version light under Mirror Dionysus).", { name: lk.name, version: lk.version_there }));
    });
    if (!said.length) return "";
    return '<div class="det s-mt8">' + said.join(" ") + " " +
      H("A paired Dionysus behind this one is asked to update from here, the update its own check finds; the side asked can turn that off under <a href=\"/system#peer\" data-nav>Mirror Dionysus</a>.") + "</div>";
  }
  let UPDATING = false;  // Update Now pressed on this page: said as updating until the page comes back on the new build
  /** @param {Row} u */
  function updateStage(u) {
    if (UPDATING || u.updating) return "updating";
    if (!u.checked && !u.error) return "checking";  // (just started: GitHub asked in a moment)
    if (!u.available) return "";
    if (!(ST.platform || {}).truenas) return "link";
    if (!ST.connections || ST.testing) return "checking";  // (the connections not tested yet: nothing said of what TrueNAS can do until they are)
    return ((ST.connections || {}).truenas_key || {}).status === "ok" ? "button" : "needkey";  // (TrueNAS could do it, with a key)
  }
  function updateLine() {
    const u = ST.updates || {};
    if (!S.general.update_check) return "";
    const stage = updateStage(u);
    const build = '<span class="muted s-fs13">' + (u.channel === "dev" ? H("Dev build v{version}{commit}.", { version: ST.version, commit: u.commit ? " (" + u.commit + ")" : "" }) : H("Stable build v{version}.", { version: ST.version })) + "</span> ";
    if (stage === "updating") return build + '<span class="muted s-fs13">' + H("Updating: TrueNAS is pulling the newer image and restarting the app. This page comes back by itself.") + "</span>";
    const btn = ' <button class="btn sm' + (u.checking || stage === "checking" ? " spinning" : "") + '" type="button" data-act="updates-check"' + (u.checking || stage === "checking" ? " disabled" : "") + ">" + (u.checking || stage === "checking" ? H("Checking…") : H("Check Now")) + "</button>" +
      (stage === "button" ? ' <button class="btn sm pri" type="button" data-act="updates-apply">' + H("Update Now") + "</button>" : "");
    let line = "";
    if (stage === "checking") line = H("Checking GitHub…");
    else if (u.available) line = (u.latest && u.latest !== ST.version.replace(/-dev$/, "") ? H("v{version} is available.", { version: u.latest }) : H("A newer dev build is available (dev is at {head}).", { head: u.latest_commit })) +
      (stage === "needkey" ? " " + H("To install it from here, add a TrueNAS API key in <a href=\"/system#truenas\" data-nav>System → TrueNAS</a>; TrueNAS will pull the image and restart the app.") : "");
    else if (u.error) line = u.checked ? H("Couldn’t check: {why} (the last check that worked was {when}).", { why: u.error, when: ago(u.checked) }) : H("Couldn’t check: {why}", { why: u.error });
    else if (u.checked) line = H("Up to date (checked {when}).", { when: ago(u.checked) });
    return build + '<span class="muted s-fs13">' + line + "</span>" + btn;
  }
  function mqttLights() {
    const m = ST.mqtt || {}, M = S.mqtt, steps = m.steps || {};
    if (!M.enabled) return light("off", T("Off"), T("Tick “Publish over MQTT” below to start."));
    return (m.tls && m.tls.changed ? certChanged("mqtt", "MQTT", m.tls.changed) : "") + MQTT_STEPS.map(function (st) {
      const r = steps[st[0]] || { status: "off", text: "" }; let detail = msg(r.text);
      if (st[0] === "publish" && r.status === "ok") {
        detail = detail + (m.last_publish ? " · " + T("last update {when}", { when: ago(m.last_publish) }) : "") +
          (m.ha_seen ? " · " + T("Home Assistant last said hello {when}", { when: ago(m.ha_seen) }) : "");
      }
      if (r.status === "testing") return light("testing", st[1], MQTT_WAITING[st[0]] || "");
      if (r.status === "off") return light("off", st[1], detail || (m.state === "error" ? T("Waiting for the step before") : ""));
      return light(r.status, st[1], detail);
    }).join("");
  }
  function mqttRetryLine() {
    const m = ST.mqtt || {};
    if (!S.mqtt.enabled || !S.mqtt.host) return "";
    let txt = "";
    if (m.state === "error" && m.next_retry) {
      const secs = Math.max(0, Math.round(m.next_retry - Date.now() / 1000));
      txt = secs ? H("Trying again in {n} s.", { n: secs }) : H("Trying again…");
    } else if (m.state === "connecting") txt = H("Connecting…");
    return '<div class="acts"><button type="button" class="btn" data-act="mqtt-retry"' + (m.state === "connecting" ? " disabled" : "") + ">" +
      (m.state === "connected" ? H("Reconnect") : H("Reconnect Now")) + "</button>" +
      (txt ? '<span class="muted s-fs13">' + txt + "</span>" : "") + "</div>";
  }
  function mqttCard() {
    const M = S.mqtt, on = M.enabled;
    let out = '<section class="card" id="mqtt"><h2>' + brand("mqtt") + 'MQTT · ' + brand("homeassistant") + 'Home Assistant · ' + brand("nodered") + 'Node-RED · ' + brand("openhab") + 'openHAB <span class="muted s-fw400-fs14">· ' + H("and more · optional") + "</span></h2>" +
      '<p class="hint">' + H("Publishes status and lots of metrics, and takes commands to switch features and run jobs.") +
      info(H("MQTT is a common way for home automation and monitoring tools to share data, through a <strong>broker</strong> that everything connects to. " +
        "Dionysus publishes everything as one JSON message on <code>{base}/state</code> (every {n} s, and straight away after a change), " +
        "says <code>online</code>/<code>offline</code> on <code>{base}/availability</code>, and takes commands on <code>{base}/set/…</code>. " +
        "Node-RED, openHAB, ioBroker, Telegraf and others can read those directly.<br><br>" +
        "<strong>Home Assistant:</strong> with discovery on, a “Dionysus” device appears with sensors for health, streams, RAM, ARC/L2ARC, warm-up, " +
        "the Metrics figures and lifetime totals, plus switches, buttons and selects.", { base: M.base_topic, n: M.interval }) + " " + howtoH("homeassistant.mqtt_setup") + "<br><br>" + H(
        "<strong>Security:</strong> the broker login is the lock. Use a separate login per device, use TLS if your broker offers it, and switch off " +
        "“Allow control” for a watch-only connection. Broker ACLs can limit this login to the <code>{base}/#</code> and <code>{prefix}/#</code> topics.",
        { base: M.base_topic, prefix: M.discovery_prefix }), "MQTT") + "</p>" +
      '<div class="lights">' + mqttLights() + "</div>" + mqttRetryLine() +
      setRow("mqtt_enabled");
    if (!on) return out + "</section>";
    out += '<div class="grid">' +
      setRow("mqtt_host") +
      setRow("mqtt_port") +
      setRow("mqtt_username") +
      setRow("mqtt_password") +
      setRow("mqtt_language") + "</div>" +
      '<div class="s-mt12">' + setRow("mqtt_tls") + setRow("mqtt_verify_tls") + setRow("mqtt_allow_plain") + setRow("mqtt_discovery") + setRow("mqtt_allow_control") + "</div>" +
      details("mqtt-more", H("More options"), '<div class="grid">' +
        setRow("mqtt_interval") +
        setRow("mqtt_report_period") +
        setRow("mqtt_base_topic") +
        setRow("mqtt_discovery_prefix") +
        "</div>", false) +
      "</section>";
    return out;
  }

  // While a benchmark runs: which dataset it's reading now, and which are still to come.
  /** @param {string} name */
  function benchState(name) {
    const p = ST.benchmark.running && ST.benchmark.progress;
    if (!p || p.finished.indexOf(name) >= 0) return "";
    return p.dataset === name ? badge("running", T("Measuring…")) : badge("info", T("Waiting"));
  }
  function diskSpeedCard() {
    const g = S.general, b = ST.benchmark, speeds = g.disk_speeds || {};
    const ds = (ST.zfs.datasets || []).filter(function (/** @type {Row} */ d) { return d.keys.length; });
    let out = '<section class="card" id="disk-speed"><div class="head"><h2>' + icon("speed") + H("Disk Speed") + '</h2><span class="s-flex1"></span>' +
      '<button type="button" class="btn' + (b.running ? " spinning" : "") + '" data-act="benchmark"' + (b.running || !ds.length ? " disabled" : "") + ">" +
      (b.running ? (b.progress ? H("Measuring {n} of {total}…", { n: b.progress.done + 1, total: b.progress.total }) : H("Measuring…")) : H("Benchmark Now")) + "</button></div>" +
      '<p class="hint">' + H("How fast each dataset reads when nothing is cached.") + info(H("The app uses it to tell a cache hit from a disk read " +
      "(a read at least 4× faster came from cache) — that’s how warm-up reports what was already cached — to time Now Playing Cache’s automatic start, and to work out how hard background " +
      "warm-up is working your disks. Datasets on different disks (HDD, SSD, mixed) get their own speed.<br><br>" +
      "<strong>Benchmark Now</strong> reads up to 64 MB from five random media files on each dataset and times it. The middle result becomes that dataset’s speed, " +
      "so one file that happened to be cached already doesn’t skew it. It takes a few seconds per dataset, only reads, and is harmless. " +
      "Run it again after adding disks or SSDs, or type a speed in by hand."), T("disk speed")) + "</p>";
    if (!ds.length) {
      out += '<p class="muted s-m0">' + H("Datasets appear here once a library’s files are readable (see Media Mappings above).") + "</p>";
    } else {
      out += '<div class="tbl-wrap"><table class="tbl mid"><thead><tr><th scope="col">' + H("Dataset") + '</th><th scope="col">' + H("Libraries") + '</th><th scope="col">' + H("Uncached speed") +
        '</th><th scope="col">' + H("Measured") + "</th></tr></thead><tbody>";
      ds.forEach(function (/** @type {Row} */ d) {
        const name = d.dataset || d.mountpoint, row = speeds[name];
        out += '<tr><td class="mono nw">' + esc(name) + "</td><td>" + esc(d.libraries.join(", ")) + '</td><td class="nw"><input type="number" min="10" max="20000" aria-label="' + H("Speed of {name} in MB/s", { name: name }) +
          '" data-speed="' + esc(name) + '" value="' + esc(row ? row.mb_s : g.hdd_mb_per_sec) + '"> MB/s</td><td class="muted">' +
          (benchState(name) || (row && row.measured_at ? esc(fmtIso(row.measured_at)) : (row ? H("Set by hand") : H("Not yet — using the speed below")))) + "</td></tr>";
      });
      out += "</tbody></table></div>";
    }
    out += '<div class="grid">' + setRow("general_hdd_mb_per_sec") + "</div>";
    if (b.last && b.last.error) out += '<div class="note">' + esc(b.last.error) + "</div>";
    if (b.last && b.last.rows && b.last.rows.length) {
      let rowsHtml = "";
      b.last.rows.forEach(function (/** @type {Row} */ r) {
        rowsHtml += '<tr><td class="mono">' + esc(r.dataset) + "</td><td>" + esc(KIND_NAME[r.kind]) + "</td><td>" + esc(r.mb_s) + " MB/s</td><td>" + esc(r.mb) + ' MB</td><td class="mono">' + esc(r.file) + "</td></tr>";
      });
      out += details("bench", H("Last benchmark details"), '<div class="tbl-wrap"><table class="tbl"><thead><tr>' + [N("Dataset"), N("Type"), N("Speed"), N("Read"), N("File")].map(function (c) {
        return "<th>" + H(c) + "</th>"; }).join("") + "</tr></thead><tbody>" + rowsHtml + "</tbody></table></div>");
    }
    return out + "</section>";
  }

  // Connections alone aren't "everything": ticked libraries whose folders can't be found count too.
  /** @param {Row} sum */
  function settingsSummary(sum) {
    if (!sum) return sum;
    /** @type {Row} */
    const bad = {}; let n = 0;
    const off = S.general.excluded_libraries || [];  // unticked libraries never count against the summary
    (ST.locations || []).forEach(function (/** @type {Row} */ l) { if (off.indexOf(l.key) < 0 && l.status !== "ok" && !bad[l.key]) { bad[l.key] = l.library; n++; } });
    if (!n) return sum;
    const names = Object.keys(bad).map(function (k) { return bad[k]; });
    if (sum.status === "ok") return { status: "warn", text: P(n, "Connected, but {n} library isn’t being cached: {list} — see Media Mappings below.", "Connected, but {n} libraries aren’t being cached: {list} — see Media Mappings below.", { list: names }) };
    return { status: sum.status, text: msg(sum.text) + " " + P(n, "Also, {n} library isn’t being cached: {list} — see Media Mappings below.", "Also, {n} libraries aren’t being cached: {list} — see Media Mappings below.", { list: names }) };
  }

  // A service's lights, the standard's way (integrations.py): the steps in their order — found, server, key, API
  // compatibility, then the service's own — from the state's "integrations". infos: an ⓘ's HTML by step (the API light's).
  // an integration's identity (integrations.py: Plex's machine identifier, TrueNAS's host id, Syncthing's device ID, the
  // link's server identity) as the mark at its card's top right — the same picture for the same server wherever it's shown
  // (own: one server's identity where the integration has several — an added media server's, from its row)
  /** @param {string} name @param {string} title @param {Row | null} [own] */
  function integrationMark(name, title, own) {
    const idn = own === undefined ? ((ST.integrations || {})[name] || {}).identity : own;
    if (!idn || !idn.id) return "";
    const label = idn.name || title;
    return '<div class="fpmark own"><div class="fpstack">' + identicon(idn.id) + '<span class="fpcode" title="' + esc(idn.id) + '">' + esc(idn.short) + '</span><span class="fpname">' + esc(label) + "</span></div>" +
      info(H("{title}’s identity: the same picture wherever this server is shown, here and at the mirror’s site, whatever address reaches it. {source} In full: {id}", { title: title, source: identitySource(idn), id: idn.id }), T("{title} identity", { title: title })) + "</div>";
  }
  // how a keyed service's TLS is verified (integrations "tls", from app.tls_state): one quiet light while all is well,
  // and a loud one with Trust New Certificate when it answers with another certificate than its pin — old and new drawn
  // as identicons, so what's being trusted is seen before it is (tlspin.py)
  // (row: an added media server's own — {tls, url} — where the service is one of several under its integration)
  /** @param {string} name @param {string} title @param {boolean} testing @param {Row} [row] */
  function certLight(name, title, testing, row) {
    const tls = row ? row.tls : ((ST.integrations || {})[name] || {}).tls, url = String(row ? row.url || "" : (S[name] || {}).url || "");
    if (!tls || url.toLowerCase().indexOf("https://") !== 0) return "";  // (no TLS in play: plain http, or nothing set)
    if (tls.changed) return certChanged(name, title, tls.changed, testing);
    if (tls.verify === "ca") return light("ok", T("Certificate fully verified"), T("Checked against your system’s certificate authorities on every connection, like a browser."), testing);
    if (tls.verify === "pin") return light("ok", T("Certificate pinned ({fp})", { fp: fpShort(tls.pin) }), T("{title} must answer with this very certificate from now on: anything else is refused before the key is sent.", { title: title }), testing);
    return light("off", T("Certificate not confirmed yet"), T("Nothing is sent to {title} until you confirm the certificate it answers with: it’s shown here once it has answered, and every connection after that must show it.", { title: title }), testing);
  }
  /** @param {string} fp */
  function fpShort(fp) { fp = String(fp || "").toUpperCase(); return fp ? fp.slice(0, 4) + "-" + fp.slice(4, 8) + "-" + fp.slice(8, 12) : ""; }
  // the pinned certificate and the one answering now, each its identicon and code, with the one act that changes anything
  // (none pinned yet: the one answering, alone, to be confirmed before anything is sent — F-1-2026-053)
  /** @param {string} service @param {string} title @param {Row} ch @param {boolean} [testing] */
  function certChanged(service, title, ch, testing) {
    if (!ch.pinned) {
      const first = '<button class="btn" type="button" data-act="tls-trust" data-service="' + esc(service) + '" data-fp="' + esc(ch.seen) + '" title="' + H("Pins this certificate, if the service still answers with it: from then on it must answer with this very one.") + '">' + H("Trust This Certificate") + "</button>";
      return '<div class="lightrow"><span class="light l-fail" aria-hidden="true"></span><div class="grow"><div class="what">' + H("{title}’s certificate isn’t confirmed yet — nothing was sent to it", { title: title }) + "</div>" +
        '<div class="det">' + H("Check this fingerprint against the one {title} shows for its own certificate, then trust it. If they differ, don’t: something on the network may be standing in for it.", { title: title }) + "</div>" +
        '<div class="det fp"><span class="fpstack">' + identicon(ch.seen, "md") + '<span class="fpcode" title="' + esc(ch.seen) + '">' + esc(fpShort(ch.seen)) + '</span><span class="fpname">' + H("answering now") + "</span></span></div></div>" + (testing ? "" : first) + "</div>";
    }
    const act = '<button class="btn" type="button" data-act="tls-trust" data-service="' + esc(service) + '" data-fp="' + esc(ch.seen) + '" title="' + H("Pins the certificate shown as answering now in the old one’s place, if the service still answers with it.") + '">' + H("Trust New Certificate") + "</button>";
    return '<div class="lightrow"><span class="light l-fail" aria-hidden="true"></span><div class="grow"><div class="what">' + H("{title}’s certificate changed — refused, nothing was sent to it", { title: title }) + "</div>" +
      '<div class="det">' + H("If you renewed or reinstalled {title}, trust the new certificate. If you didn’t, don’t: something on the network may be standing in for it.", { title: title }) + "</div>" +
      '<div class="det fp"><span class="fpstack">' + identicon(ch.pinned, "md") + '<span class="fpcode" title="' + esc(ch.pinned) + '">' + esc(fpShort(ch.pinned)) + '</span><span class="fpname">' + H("pinned") + '</span></span><span aria-hidden="true">→</span>' +
      '<span class="fpstack">' + identicon(ch.seen, "md") + '<span class="fpcode" title="' + esc(ch.seen) + '">' + esc(fpShort(ch.seen)) + '</span><span class="fpname">' + H("answering now") + "</span></span></div></div>" + (testing ? "" : act) + "</div>";
  }
  // acts: {step: the button for what that light found (its HTML), or ""}, shown in the light's row (light)
  // (lights: another set drawn in the same order — the link's per server, from that link's own lights)
  /** @param {string} name @param {boolean} testing @param {Row | null} infos @param {Row | null} [acts] @param {Row} [lights] */
  function integrationLights(name, testing, infos, acts, lights) {
    const ig = (ST.integrations || {})[name] || {}, lt = lights || ig.lights || {}, labels = ig.labels || {};
    return (ig.steps || []).map(function (/** @type {string} */ k) {
      const title = labels[k] ? msg(labels[k]) : k, act = acts && acts[k];
      return infos && infos[k] ? lightInfo(lt[k], title, testing, infos[k], act) : lightFor(lt[k], title, testing, act);
    }).join("");
  }
  /** @param {Row | null | undefined} r @param {string} title @param {boolean} testing @param {string} [act] */
  function lightFor(r, title, testing, act) {
    if (!r) return light("off", title, T("Not tested yet"), testing);
    return light(r.status, r.text, r.detail, testing, act, lightEach(r));
  }
  // a light with an ⓘ after its title: what the check looks at
  /** @param {Row | null | undefined} r @param {string} title @param {boolean} testing @param {string} infoHtml @param {string} [act] */
  function lightInfo(r, title, testing, infoHtml, act) {
    const st = testing ? "testing" : r ? r.status : "off", text = testing ? T("Checking…") : r ? r.text : title, detail = r ? r.detail : T("Not tested yet");
    return '<div class="lightrow"><span class="light l-' + esc(st) + '" aria-hidden="true"></span><div class="grow"><div class="what">' + esc(text) + infoHtml + "</div>" +
      (detail && !testing ? '<div class="det">' + links(detail) + "</div>" : "") + (testing ? "" : lightEach(r)) + "</div>" + (r && act && !testing ? act : "") + "</div>";
  }

  // A library folder's mapping, by the server it's on (path_map rows carry its id; a row from before that carries none
  // counts for every server until the server moves it: App.move_folder_rows) — the key mapPending and otherOpen use
  /** @param {string} server @param {string} plexPath */
  function mapKey(server, plexPath) { return (server || "plex") + "|" + plexPath; }
  /** @param {string} server @param {string} plexPath */
  function currentMapping(server, plexPath) {
    const rows = (S.general.path_map || []).filter(function (/** @type {Row} */ r) { return r.plex === plexPath && (!r.server || r.server === (server || "plex")); });
    const m = rows.filter(function (/** @type {Row} */ r) { return r.server; })[0] || rows[0];
    return m ? m.local : "";
  }
  // where a server's folders are set: its card on System (the first Plex's #plex, an added one's serverCardId)
  /** @param {string} server */
  function folderCardId(server) { return !server || server === "plex" ? "plex" : serverCardId(server); }
  /** @param {string} server */
  function serverLabel(server) {
    const s = (ST.servers || []).filter(function (/** @type {Row} */ x) { return x.id === (server || "plex"); })[0];
    return s ? s.name : "Plex";
  }

  // A folder already serving another library (green light), or anything inside it.
  /** @param {string} folder @param {Row} except the location row it's offered for */
  function inUse(folder, except) {
    return (ST.locations || []).some(function (/** @type {Row} */ l) {
      if (l.status !== "ok" || l.excluded || (l.plex_path === except.plex_path && l.server === except.server)) return false;
      return folder === l.local_path || folder.indexOf(l.local_path.replace(/\/$/, "") + "/") === 0;
    });
  }

  // Better matches' addresses and key (bookmatch.py), as Audiobookshelf's Custom Metadata Providers take them: plain
  // http at the address this page was opened by, which the app answers them at from the local network
  function matchProviders(/** @type {string} */ sid) {
    const key = /** @type {Record<string, string>} */ (ST.match_providers || {})[sid];
    if (!key) return "";
    const base = "http://" + location.host + "/provider/";
    const row = function (/** @type {string} */ label, /** @type {string} */ text) {
      return '<p class="hint">' + label + '</p><div class="cmd"><code>' + esc(text) + '</code><button class="btn" type="button" data-copy="' + esc(text) + '">' + H("Copy") + "</button></div>";
    };
    return row(H("LibriVox’s address"), base + "librivox") + row(H("Best match’s address"), base + "best") + row(H("Authorization header value, for both"), key);
  }

  // ---- A media server's folders, on its card: each of its library folders, where it is here (a light), the folder
  // TrueNAS mounts into its app there (app_at) or its files were found in (found_at) offered with a Use, and the choice
  /** @param {string} server */
  function serverFolders(server) {
    const locs = (ST.locations || []).filter(function (/** @type {Row} */ l) { return (l.server || "plex") === (server || "plex"); });
    const name = serverLabel(server);
    let out = '<div class="s-m14-0-0"><strong>' + H("Folders") + '</strong></div><p class="hint">' + H("Where this server’s library folders are in this app. Only this server’s libraries use these.") +
      info(H("{name} lists each library’s folders as it sees them inside its own app. If this app has a folder mounted somewhere else, choose where. When {name} runs as a TrueNAS app here, the folder TrueNAS mounts into it is offered first; otherwise the folders that hold its files, found by their names. Folders marked ✓ contain that library’s files.", { name: name }), T("Folders")) + "</p>";
    if (!locs.length) return out + '<p class="muted s-m0">' + (librariesPending() || ST.checking ? H("Reading the libraries…") : H("Its library folders appear here once it’s connected.")) + "</p>";
    const healthAt = ST.health ? ST.health.at : 0;
    out += '<div class="tbl-wrap"><table class="tbl"><thead><tr>' + [H("{name} folder", { name: name }), H("Library"), H("In this app")].map(function (c) {
      return '<th scope="col">' + c + "</th>"; }).join("") + "</tr></thead><tbody>";
    locs.forEach(function (/** @type {Row} */ l) {
      const mk = mapKey(server, l.plex_path), cur = currentMapping(server, l.plex_path);
      const mapBusy = mapPending[mk] && mapPending[mk] >= healthAt;
      const found = l.found_at || [];
      let opts = '<option value=""' + (cur === "" ? " selected" : "") + ">" + H("Same path as {name} ({path})", { name: name, path: l.plex_path }) + "</option>";
      /** @type {Row} */
      const seen = {};
      seen[l.plex_path] = 1;
      found.forEach(function (/** @type {string} */ f) { seen[f] = 1; opts += '<option value="' + esc(f) + '"' + (cur === f ? " selected" : "") + ">✓ " + esc(f) + "</option>"; });
      if (cur && !seen[cur]) { seen[cur] = 1; opts += '<option value="' + esc(cur) + '" selected>' + esc(cur) + "</option>"; }
      (ST.mapping_choices || []).forEach(function (/** @type {string} */ f) {
        const insideMatch = found.some(function (/** @type {string} */ m) { return f.indexOf(m.replace(/\/$/, "") + "/") === 0; });
        if (!seen[f] && !insideMatch && !inUse(f, l)) opts += '<option value="' + esc(f) + '">' + esc(f) + "</option>";
      });
      opts += '<option value="__other__"' + (otherOpen[mk] ? " selected" : "") + ">" + H("Other path…") + "</option>";
      const st = mapBusy ? "" : l.excluded ? "off" : (/** @type {Row} */ ({ ok: "ok", missing: "fail", empty: "fail", unreadable: "fail" }))[l.status];
      const lightText = mapBusy ? "" : (l.excluded ? T("Not cached") : /** @type {Row} */ ({ ok: T("Files readable"), missing: T("Not found"), empty: T("Folder is empty"), unreadable: T("Files not found here") })[l.status]);
      const app = l.app_at, use = l.status !== "ok" && found.length ? found[0] : "";
      const detail = mapBusy || l.status === "ok" ? "" : app && use === app.local
        ? T("TrueNAS mounts {host} into {app} at {path}. That’s {local} here.", { host: app.host, app: app.app, path: l.plex_path, local: app.local })
        : use ? T("Found by its files’ names at {path}.", { path: use }) : T("{why}. Mount it, or untick it in Media Mappings to stop caching it.", { why: l.detail });
      const act = use && !mapBusy ? '<button class="btn sm" type="button" data-map-use="' + esc(l.plex_path) + '" data-map-server="' + esc(server) + '" data-map-local="' + esc(use) + '">' + H("Use {path}", { path: use }) + "</button>" : "";
      out += '<tr class="' + (l.excluded ? "excl" : "") + '"><td class="mono">' + esc(l.plex_path) + "</td><td>" + esc(l.library) + "</td><td>" +
        light(st, lightText, detail, mapBusy, act) +
        '<select aria-label="' + H("Where {path} is mounted in this app", { path: l.plex_path }) + '" data-map="' + esc(l.plex_path) + '" data-map-server="' + esc(server) + '">' + opts + "</select>" +
        (otherOpen[mk] ? '<input type="text" class="mono" placeholder="/path/in/this/app" aria-label="' + H("Other path") + '" data-map-other="' + esc(l.plex_path) + '" data-map-server="' + esc(server) + '" value="' + esc(cur) + '">' : "") +
        "</td></tr>";
    });
    return out + "</tbody></table></div>";
  }

  // ---- Media Mappings: every server's libraries together — which are cached (the tick), where each one's folders are
  // here (set on its server's card), and the Shared Folders: two libraries over the same files, asked about once
  function mappingsCard() {
    const locs = ST.locations || [];
    let out = '<section class="card" id="mappings"><h2>' + icon("mappings") + H("Media Mappings") + "</h2>" +
      '<p class="hint">' + H("Tick the libraries to cache. Each server’s folders are set on its card above.") + info(H("Unticked libraries are skipped by every feature and by the health checks. " +
      "A library is only cached once all its folders are found. Two libraries over the same files (a Shared Folder: Plex’s Audiobooks and Audiobookshelf’s, say) are cached once, and each server keeps its own metadata."), T("media mappings")) + "</p>";
    if (!locs.length) return out + '<p class="muted s-m0">' + (librariesPending() || ST.checking ? H("Reading your libraries from {server}…") : H("Your library folders appear here once {server} is connected.")) + "</p></section>";
    const healthAt = ST.health ? ST.health.at : 0;
    out += '<div class="tbl-wrap"><table class="tbl"><thead><tr>' + [N("Cache"), N("Library"), N("Server"), N("In this app")].map(function (c) {
      return '<th scope="col">' + H(c) + "</th>"; }).join("") + "</tr></thead><tbody>";
    /** @type {string[]} */
    const keys = [];
    locs.forEach(function (/** @type {Row} */ l) { if (keys.indexOf(l.key) < 0) keys.push(l.key); });
    keys.forEach(function (key) {
      const libRows = locs.filter(function (/** @type {Row} */ x) { return x.key === key; }), first = libRows[0], server = first.server || "plex";
      const libOk = libRows.every(function (/** @type {Row} */ x) { return x.status === "ok"; });
      const excluded = (S.general.excluded_libraries || []).indexOf(key) >= 0;  // the saved setting, not the last check
      // The box is the setting: ticked = you want it cached. A ticked library whose folder can't be found shows red until it's fixed or unticked.
      const tick = '<label class="tick" title="' + (excluded ? H("Not cached — tick to cache it") : (libOk ? H("Cached") : H("Wanted, but its folder isn’t found yet"))) +
        '"><input type="checkbox" data-lib="' + esc(key) + '"' + (excluded ? "" : " checked") + '><span class="sr">' + H("Cache {name}", { name: first.library }) + "</span></label>";
      const folders = libRows.map(function (/** @type {Row} */ l) {
        const mk = mapKey(server, l.plex_path), mapBusy = mapPending[mk] && mapPending[mk] >= healthAt;
        let st = excluded ? "off" : (/** @type {Row} */ ({ ok: "ok", missing: "fail", empty: "fail", unreadable: "fail" }))[l.status];
        let detail = "";
        if (excluded) detail = T("Unticked, so it isn’t cached or checked.");
        else if (l.status !== "ok") detail = T("[Choose where on {server}’s card](/system#{card}).", { server: serverLabel(server), card: folderCardId(server) });
        else {
          // Which dataset the folder is on, and whether that dataset can cache at all.
          const ds = (ST.zfs.datasets || []).filter(function (/** @type {Row} */ d) { return d.dataset === l.dataset || d.mountpoint === l.dataset; })[0];
          const pc = ds && ds.props && ds.props.primarycache;
          if (ds) detail = pc && pc !== "all" ? T("On {dataset} — primarycache={value}, so it can’t be cached until that’s fixed in [Health](/health#datasets).", { dataset: ds.dataset, value: pc }) : T("On {dataset}", { dataset: ds.dataset });
          if (pc && pc !== "all") st = "warn";
        }
        return light(st, l.status === "ok" ? l.local_path : T("Not found"), detail, mapBusy);
      }).join("");
      // (a Shared Folder is known, not guessed: two servers' folders that come to one folder here are the same files)
      const shared = sharedOf(key).map(function (/** @type {Row} */ o) {
        return '<div class="det s-mt8">' + badge("info", T("Shared Folder")) + " " + H("Shared with {library} on {server}", { library: o.title, server: o.server }) + "</div>";
      }).join("");
      out += '<tr class="' + (excluded ? "excl" : "") + '"><td>' + tick + "</td><td>" + esc(first.library) +
        (libRows.length > 1 ? '<div class="muted s-fs12">' + PH(libRows.length, "{n} folder", "{n} folders") + "</div>" : "") + "</td><td>" + brand(serverKind(server)) + esc(serverLabel(server)) + "</td><td>" + folders + shared + "</td></tr>";
    });
    out += "</tbody></table></div>";
    out += details("mounting", H("Mounting media in this app"),
      "<p class=\"s-m8-0-0\">" + H("Each library folder needs to be mounted (read-only) into this app. You can mount one shared folder that holds everything, " +
      "or each library separately. If you use the same container paths as your media server’s app, nothing needs choosing.") + " " +
      howtoH("truenas.mounts") + "</p>");
    return out + "</section>";
  }
  /** @param {string} server */
  function serverKind(server) {
    const s = (ST.servers || []).filter(function (/** @type {Row} */ x) { return x.id === (server || "plex"); })[0];
    return s ? s.kind : "plex";
  }

  // --------------------------------------------------------------- render
  /** @type {Row} */
  const PAGES = { health: pageHealth, caching: pageCaching, ssd: pageSsd, library: pageLibrary, tools: pageTools, optimizer: pageOptimizer, convert: pageConvert, dataset: pageDataset,
    merge: pageMerge, split: pageSplit, agents: pageAgents, declared: pageDeclared, versions: pageVersions, folders: pageFolders, unlink: pageUnlink, sync: pageSync, audiobooks: pageAudiobooks, filechecks: pageFilechecks, plexchecks: pagePlexchecks, mirrorchecks: pageMirrorchecks,
    processes: pageProcesses, mirrors: pageMirrors, activity: pageActivity, system: pageSystem };
  // The tools, under the Tools entry in the menu — each one's definition: its page, its name, the short name the menu and
  // the tabs use, the shorter name its card on the Tools page uses (card, where there is one), its icon (its drawing,
  // strokes on a 24 grid as the menu's; the dataset's is TrueNAS's, from its web UI, GPL), and what it does: its card's
  // text on the Tools page, and the description its page opens with. The icon is
  // shown wherever the tool is named — its card, the Tools menu, its page's heading, its jobs on Processes and Health —
  // from here and nowhere else (test_tool_icons_come_from_their_definitions).
  const DECLARED_HELP = N("A folder or file name can declare which title it is — “The Thing (1982) {imdb-tt0084787}”, {tmdb-…}, {tvdb-…} — and Plex matches by it when it reads the name. This finds the titles where that didn’t happen: a title with no match, or one matched to an entry of another id at the same site. Each is matched to the id its name declares, one title at a time.<br><br>To what: the one entry Plex’s own agent lists under that id. Plex’s own agent doesn’t have an entry for everything — a title on IMDb that TMDB never took up, say. Such a title is matched with the older agent of that site instead, by the id itself: Plex Movie (Legacy) for a film’s IMDb id, The Movie Database (Legacy) for a TMDB id, TheTVDB (Legacy) for a show’s TheTVDB id. That needs the server to still have that agent; if Plex doesn’t take the match, it’s said as failed and the record is left as it was. A title matched this way shows on Upgrade Agents as held, with no Plex entry: ignore it there.<br><br>What you edited stays, as on Upgrade Agents, the records are backed up first, and Revert puts each back as it was. Nothing is renamed, ever: the name is what says which title it is. Only this server’s records: no file is touched.");
  function pageDeclared() {
    return toolPage({ name: "declared", title: "Match Declared Ids", types: ["movie", "show"],
      help: DECLARED_HELP,
      /** @param {Row} sc */
      stale: function (sc) { return sc.rows.some(function (/** @type {Row} */ r) { return !r.now || !r.site; }); },
      /** @param {Row} sc */
      read: function (sc) { return sc.records == null ? null : { n: sc.records, text: P(sc.records, "{n} record read", "{n} records read", { n: fmtNum(sc.records) }) }; },
      empty: H("Every title whose name declares an id is matched by it."),
      /** @param {Row} r */
      card: function (r) { return agentsCard(r, "declared"); },
      /** @param {number} n */
      confirm: function (n) { return P(n, "Match {n} title to the id its name declares? Its match and metadata become the entry’s; what you edited stays.", "Match {n} titles to the ids their names declare? Their matches and metadata become the entries’; what you edited stays.", { n: n }); },
      /** @param {Row} sc */
      applies: function (sc) {
        const m = sc.mirror;
        return { warn: false,
          does: H("Each ticked title is matched to the entry shown for it, with Plex’s own Fix Match; its record is then read back, and what you edited put back where the match changed it."),
          changes: H("Only this server’s Plex records. No file is touched or renamed, so the folder sync carries nothing.") +
            (m ? " " + H("{name}’s Plex keeps its own matches: run Match Declared Ids there too, or let <a href=\"/sync\" data-nav>Sync Libraries</a> carry the matches across.", { name: m.name }) : "") };
      } });
  }
  const TOOLS = [
    { page: "filechecks", name: N("File Checks"), icon: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M9 15l2 2 4-4"/>',
      blurb: N("What’s in each file, as inspected: its tracks — audio, subtitles, their languages and codecs — checked against what a good file has. Each check can be turned off."), group: "files", part: "checks" },
    { page: "mirrorchecks", name: N("Mirror Checks"), icon: '<circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M13 6h3a2 2 0 0 1 2 2v7M11 18H8a2 2 0 0 1-2-2V9"/>',
      blurb: N("Compares the two sites of a mirror: the files on each one’s disk, and what each Plex lists. Finds what the folder sync or a Plex scan missed, and has Plex look again."), group: "files", part: "checks" },
    { page: "versions", name: N("Duplicate Versions"), icon: '<rect x="8" y="8" width="14" height="14" rx="2"/><path d="M4 16V4a2 2 0 0 1 2-2h12"/>',
      blurb: N("Where one Plex item holds the same file twice, removes the extra copy — the file and Plex’s part — after a hold."), group: "files", part: "fixes" },
    { page: "folders", name: N("Organize Folders"), icon: '<path d="M2 9V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.7.9l.8 1.2a2 2 0 0 0 1.7.9H20a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-1"/><path d="M2 13h10m-3-3 3 3-3 3"/>',
      blurb: N("Moves loose files into a folder of their own, and renames folders to Title (Year) {edition}, without Plex losing anything."), group: "files", part: "fixes" },
    { page: "unlink", name: N("Unlink Files"), icon: '<path d="m18.84 12.25 1.72-1.71a5 5 0 0 0-7.07-7.07l-1.72 1.71M5.17 11.75l-1.71 1.71a5 5 0 0 0 7.07 7.07l1.71-1.71M8 2v3M2 8h3M16 19v3M19 16h3"/>',
      blurb: N("Replaces hard links and symlinks with files of their own — the same bytes — so synced folders match everywhere and the duplicate tools can tidy them safely."), group: "files", part: "fixes" },
    { page: "optimizer", name: N("Optimizer"), icon: '<path d="M15 4V2M15 16v-2M8 9h2M20 9h2M17.8 11.8 19 13M17.8 6.2 19 5M12.2 6.2 11 5M3 21l9-9"/>',
      blurb: N("Rewrites media files so they suit caching: the dataset’s record size and compression, and MKV files laid out with their metadata at the end."), group: "files", part: "fixes" },
    { page: "convert", name: N("Convert to MKV"), icon: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7 3v18M17 3v18M3 8h4M3 16h4M17 8h4M17 16h4M7 12h10"/>',
      blurb: N("Converts other containers (AVI, MPEG-TS, VOB…) to MKV when nothing in them would be lost — backed up first, revertable after — and sees the new file into {server} on every server before the original goes."), group: "files", part: "fixes" },
    { page: "dataset", name: N("Convert Folder to Child Dataset"), short: N("Child Dataset"), card: N("Folder to Child Dataset"), icon: '<path fill="currentColor" stroke="none" d="M6 8C5.72 8 5.48 7.9 5.29 7.71C5.1 7.52 5 7.28 5 7C5 6.72 5.1 6.48 5.29 6.29C5.48 6.1 5.72 6 6 6H18C18.28 6 18.52 6.1 18.71 6.29C18.9 6.48 19 6.72 19 7C19 7.28 18.9 7.52 18.71 7.71C18.52 7.9 18.28 8 18 8H6ZM8 5C7.72 5 7.48 4.9 7.29 4.71C7.1 4.52 7 4.28 7 4C7 3.72 7.1 3.48 7.29 3.29C7.48 3.1 7.72 3 8 3H16C16.28 3 16.52 3.1 16.71 3.29C16.9 3.48 17 3.72 17 4C17 4.28 16.9 4.52 16.71 4.71C16.52 4.9 16.28 5 16 5H8ZM3 9L5 21H19L21 9H3ZM14.71 15.1C14.52 15.29 14.28 15.39 14 15.39H10C9.72 15.39 9.48 15.29 9.29 15.1C9.1 14.91 9 14.67 9 14.39C9 14.11 9.1 13.87 9.29 13.68C9.48 13.49 9.72 13.39 10 13.39H14C14.28 13.39 14.52 13.49 14.71 13.68C14.9 13.87 15 14.11 15 14.39C15 14.67 14.9 14.91 14.71 15.1Z"/>',
      blurb: N("Turns a library folder into a dataset of its own, at the same path, with the record size that suits it."), group: "files", part: "fixes" },
    { page: "plexchecks", name: N("Plex Checks"), icon: '<path d="m3 17 2 2 4-4M3 7l2 2 4-4M13 6h8M13 12h8M13 18h8"/>',
      blurb: N("How Plex has each item: its versions, their names and lengths, the fields you locked. Each check can be turned off."), group: "server", part: "checks" },
    { page: "sync", name: N("Sync Libraries"), icon: '<path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8M3 3v5h5M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16M16 16h5v5"/>',
      blurb: N("Makes a library on its mirror the same as here, or here the same as there — the files it doesn’t list, versions, matches, edited fields, posters, collections and editions — one way, from the side whose edits win."), group: "server", part: "fixes" },
    { page: "audiobooks", name: N("Sync Audiobooks"), icon: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/><path d="m9 10 2 2 4-4"/>',
      blurb: N("Brings an audiobook library and the same books on another server — Plex’s and Audiobookshelf’s, over one folder — in line, field by field and both ways, as you choose. No audio file is touched."), group: "server", part: "fixes" },
    { page: "merge", name: N("Merge Duplicates"), icon: '<circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M6 21V9a9 9 0 0 0 9 9"/>',
      blurb: N("Finds the same film on several Plex records and makes them versions of one, keeping its edits, poster and watched state. No file is touched."), group: "server", part: "fixes" },
    { page: "split", name: N("Split Apart"), icon: '<circle cx="12" cy="5" r="2.5"/><circle cx="5" cy="19" r="2.5"/><circle cx="19" cy="19" r="2.5"/><path d="M12 7.5V11l-5.5 5.5M12 11l5.5 5.5"/>',
      blurb: N("Finds the films’ Plex records holding files named for different films, shows which file becomes which record, and splits each apart with Plex’s own Split Apart. No file is touched."), group: "server", part: "fixes" },
    { page: "agents", name: N("Upgrade Agents"), icon: '<circle cx="12" cy="12" r="9"/><path d="M12 16V8m-4 4 4-4 4 4"/>',
      blurb: N("Finds the titles still matched by one of Plex’s older agents and matches them again with Plex’s own, by the same id, one by one — keeping what you edited. No file is touched."), group: "server", part: "fixes" },
    { page: "declared", name: N("Match Declared Ids"), icon: '<path d="M8 3H7a2 2 0 0 0-2 2v5a2 2 0 0 1-2 2 2 2 0 0 1 2 2v5a2 2 0 0 0 2 2h1M16 3h1a2 2 0 0 1 2 2v5a2 2 0 0 0 2 2 2 2 0 0 0-2 2v5a2 2 0 0 1-2 2h-1"/>',
      blurb: N("Finds the titles whose folder or file name declares an id — {imdb-tt…}, {tmdb-…}, {tvdb-…} — that Plex didn’t match by it, and matches each to that id: with an older agent where Plex’s own has no entry. Nothing is renamed."), group: "server", part: "fixes" }];
  /** @param {string} name */
  function toolOf(name) { return TOOLS.filter(function (t) { return t.page === name; })[0]; }
  /** @type {Record<string, number>} */
  const TOOL_PAGES = { optimizer: 1, convert: 1, dataset: 1, merge: 1, split: 1, agents: 1, declared: 1, versions: 1, folders: 1, unlink: 1, sync: 1, audiobooks: 1, filechecks: 1, plexchecks: 1, mirrorchecks: 1 };
  // the Tools page and the menu's tools in two sections (a tool's group: its definition's): what changes or reports on the
  // media files, then what works on the media server's records and libraries; in each, the checks first, then the fixes and
  // changes (a tool's part)
  const TOOL_GROUPS = [{ id: "files", name: N("Media File Tools"), about: N("What checks or changes the media files themselves.") },
    { id: "server", name: N("Media Server Tools"), about: N("What works on {server}’s own records and libraries. No file is touched.") }];
  const TOOL_PARTS = [{ id: "checks", name: N("Checks") }, { id: "fixes", name: N("Fixes and changes") }];
  /** @param {Row} g */
  function groupTools(g) { return TOOLS.filter(function (t) { return t.group === g.id; }); }
  /** @param {string} current */
  function toolsNav(current) {
    return '<div class="lctl s-mb14"><div class="seg small" role="tablist" aria-label="' + H("Tools") + '">' +
      // a section's tools a line of their own (TOOL_GROUPS: the media file tools, then the media server's); the way back to
      // the Tools page is the arrow beside the title (top)
      TOOL_GROUPS.map(function (g) {
        return groupTools(g).map(function (t) { return '<a role="tab" href="/' + t.page + '" data-nav aria-selected="' + (current === t.page) + '">' + esc(T(t.short || t.name)) + "</a>"; }).join("");
      }).join('<span class="segbreak" aria-hidden="true"></span>') + "</div></div>";
  }
  // ---- Counts: every number a page shows of what's been found, one standard (evaluate.py). The state's "counts" give every
  // page of the Tools menu — and the Library page — its count for each library and over them all ("tools": the menu's),
  // each in one of four states: done {s, n}; pending {s, why, progress?, partial?}: not in yet — a placeholder, never a
  // number, not even 0 — but for a count that grows as it's read (partial: File Checks while the files are inspected),
  // what's been found so far, its border turning — or, worked out again ("last": a check page after a
  // restart, Mirror Checks scanning again), what was found last time, its findings shown meanwhile; na {s, why}: the page doesn't apply there (not set up) —
  // a grey dash, information rather than a result; failed {s, why}: couldn't be worked out — red. Drawn
  // by countChip (the tabs, the Tools page's cards, the menu, the Library page's lines) and countBox (in place of what a
  // page found while its count isn't done); never worked out here (test_every_count_is_evaluated_before_it_shows).
  /** @param {string} pageKey @param {string | null} [key] */
  function countOf(pageKey, key) {
    let c = (ST.counts || {})[pageKey];
    c = c && (key == null ? c.total : (c.libraries || {})[String(key)]);
    return c && c.s ? c : { s: "pending" };  // (not in the state yet: still to come)
  }
  /** @param {Row} c */
  function countDone(c) { return !!c && c.s === "done"; }
  // what a count says of itself, as plain text (a title): why it isn't a number, and how far it's got
  /** @param {Row} c */
  function countWhy(c) {
    let w = c.why ? unlinked(msg(c.why)) : c.s === "pending" ? T("Counting…") : ""; const p = c.progress;
    if (c.partial != null) w = (c.last ? P(c.partial, "{n} found last time, checking again.", "{n} found last time, checking again.", { n: fmtNum(c.partial) })
      : P(c.partial, "{n} found so far, still counting.", "{n} found so far, still counting.", { n: fmtNum(c.partial) })) + " " + w;
    return p && p.total ? w + " " + T("{done} of {total} · {pct}%", { done: fmtNum(p.done || 0), total: fmtNum(p.total), pct: Math.round(100 * (p.done || 0) / p.total) }) : w;
  }
  // A count as a chip, one way everywhere: its border turning while it's still to come — around what's been found so far, for
  // a count that grows as it's read (partial); a grey dash where the page doesn't apply; a red ! where it couldn't be
  // worked out; else the number — red (bad: toolBad) while something red on the page stops part of it, whatever the
  // number; yellow with something to do; green at 0. What's been found so far takes the colour of what it holds the same
  // way (partialTone) — red over yellow — but grey, never green, while it's 0: nothing found yet isn't a result
  /** @param {Row} c @param {boolean} [bad] */
  // @testable: partialTone
  function partialTone(c, bad) {
    return c.s !== "pending" || c.partial == null ? "" : bad ? "fail" : c.partial ? "warn" : "";
  }
  // @end
  /** @param {Row} c @param {boolean} [bad] */
  function countChip(c, bad) {
    c = c || { s: "pending" };
    const why = esc(countWhy(c)), tone = partialTone(c, bad);
    if (c.s === "pending") return ' <span class="count busy' + (c.partial != null ? " partial" : "") + (tone ? " " + tone : "") + ' spinning" role="status" title="' + why + '" aria-label="' + why + '">' +
      (c.partial != null ? fmtNum(c.partial) : "…") + "</span>";
    if (c.s === "na") return ' <span class="count na" role="img" title="' + why + '" aria-label="' + why + '">–</span>';
    if (c.s === "failed") return ' <span class="count fail" title="' + why + '" aria-label="' + why + '">!</span>';
    if (bad) return ' <span class="count fail" title="' + H("Something red on its page stops part of it, or couldn’t be checked") + '">' + fmtNum(c.n || 0) + "</span>";
    return ' <span class="count ' + (c.n ? "warn" : "ok") + '" title="' + H("Found to do") + '">' + fmtNum(c.n || 0) + "</span>";
  }
  // What a page found, while its count isn't done: in place of its stats and its rows, what it waits for (and how far it's
  // got; with a partial count, what's been found so far — the rows found so far drawn under it) — or, where the page doesn't
  // apply or couldn't be worked out, why
  /** @param {Row} c */
  // tab: the attributes of a library tab's button on this page (its data-act…), for a count that stands in another
  // library's (twin: a Shared Folder's files, counted once) — offered as a button that opens that tab
  /** @param {Row | null | undefined} c @param {(key: string) => string} [tab] */
  function countBox(c, tab) {
    c = c || { s: "pending" };
    const why = c.why ? links(msg(c.why)) : esc(T("Counting…"));
    if (c.s === "na" && c.twin) return '<p class="muted toolempty countbox">' + badge("info", T("Shared Folder")) + " " + why +
      (tab ? ' <button class="btn sm" type="button" ' + tab(c.twin) + ">" + H("Show It") + "</button>" : "") + "</p>";
    if (c.s === "na") return '<p class="muted toolempty countbox">' + badge("off", T("Doesn’t apply")) + " " + why + "</p>";
    if (c.s === "failed") return '<p class="muted toolempty countbox">' + badge("fail", T("Couldn’t be worked out")) + " " + why + "</p>";
    const p = c.progress, pct = p && p.total ? Math.round(100 * (p.done || 0) / p.total) : null;
    return '<div class="migprog countbox" role="status"><div class="what">' + (c.partial != null ? (c.last ? PH(c.partial, "{n} found last time — checking again", "{n} found last time — checking again", { n: fmtNum(c.partial) })
      : PH(c.partial, "{n} found so far — still counting", "{n} found so far — still counting", { n: fmtNum(c.partial) }))
      : H("Not in yet")) + '</div><div class="det">' + why +
      (pct != null ? " " + H("{done} of {total} · {pct}%", { done: fmtNum(p.done || 0), total: fmtNum(p.total), pct: pct }) : "") + "</div>" +
      (pct != null ? '<div class="meter thin" role="progressbar" aria-label="' + esc(T("Progress")) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '"><div data-css="width:' + pct + '%"></div></div>'
        : '<div class="meter thin busy" role="progressbar" aria-label="' + esc(T("Progress")) + '" aria-busy="true"><div></div></div>') + "</div>";
  }
  // whether something red on a tool's page stops part of it (or a check page's checks couldn't all run), in library ``key``
  // or in any: the server's word for every tool alike (the state's tools_red, App._tools_red), so the red on a page reaches
  // its library tab (libTabs), its card on the Tools page and the menu — never worked out here, nor tool by tool
  /** @param {string} name @param {string | null} [key] */
  function toolBad(name, key) {
    const libs = (ST.tools_red || {})[name] || [];
    return key == null ? libs.length > 0 : libs.indexOf(String(key)) >= 0;
  }
  function pageTools() {
    let out = top(T("Tools"), H("What Dionysus can do to your library beyond caching it. Each tool has a page of its own; none changes anything until you ask it to. The number on a card is what the tool has found to do, across your libraries."), "");
    out += '<div class="stack">' + toolsNav("tools") + TOOL_GROUPS.map(function (g) {
      return '<section><h2 class="toolgrp">' + esc(T(g.name)) + '</h2><p class="sub">' + esc(T(g.about)) + "</p>" + TOOL_PARTS.map(function (part) {
        const tools = groupTools(g).filter(function (t) { return t.part === part.id; });
        return tools.length ? '<h3 class="subh">' + esc(T(part.name)) + '</h3><div class="grid s-mt0">' + tools.map(function (t) {
          return '<section class="card toolcard"><h2><a href="/' + t.page + '" data-nav>' + icon(t.page) + esc(T(t.card || t.name)) + "</a>" +
            countChip(countOf(t.page), toolBad(t.page)) + "</h2><p>" + esc(T(t.blurb)) + "</p></section>";
        }).join("") + "</div>" : "";
      }).join("") + "</section>";
    }).join("") + "</div>";
    return out;
  }
  // ---- the tools that scan a library and do the rows you tick (tools/): Merge Duplicates, Duplicate Versions, Organize Folders…
  /** @type {Record<string, Row>} */
  const TOOL = { merge: { key: null, sel: {}, confirm: false, keep: {} }, versions: { key: null, sel: {}, confirm: false, keep: {} }, folders: { key: null, sel: {}, confirm: false }, unlink: { key: null, sel: {}, confirm: false }, sync: { key: null, sel: {}, confirm: false, keep: {} }, audiobooks: { key: null, sel: {}, confirm: false, keep: {} }, convert: { key: null, sel: {}, confirm: false }, agents: { key: null, sel: {}, confirm: false }, declared: { key: null, sel: {}, confirm: false }, split: { key: null, sel: {}, confirm: false, keep: {} },
    optimizer: { key: null, sel: {}, confirm: false, libOf: {} } };  // (the optimizer's: a file's ticks by its path, over its libraries)
  // a tool's own picks on the page (TOOL's): there for every tool there is, so one by a name the page drew is checked, never taken on trust
  /** @param {string | undefined} name @returns {Row} */
  function toolPicks(name) { const u = name === undefined ? undefined : TOOL[name]; if (!u) throw new Error("no tool " + name); return u; }
  /** @param {string} name */
  function toolState(name) { return ((ST.tools || {})[name]) || { results: [], extra: {} }; }
  // the library tabs: the ones the tool can work on
  /** @param {string} name @param {string} types */
  function toolLibs(name, types) {
    const only = toolState(name).tabs;  // (a tool that applies to some libraries alone — Sync Audiobooks' pairs — names them: tools' tabs())
    const u = toolPicks(name), libs = ((ST.library || {}).libraries || []).filter(function (/** @type {Row} */ l) { return l.kind && (!types || types.indexOf(l.type) >= 0) && (!Array.isArray(only) || only.indexOf(String(l.key)) >= 0); });
    if (!u.key || !libs.some(function (/** @type {Row} */ l) { return String(l.key) === String(u.key); })) u.key = libs.length ? String(/** @type {Row} */ (libs[0]).key) : null;
    if (!libs.length) return '<p class="muted">' + ((ST.library || {}).error ? esc(ST.library.error) : librariesPending() ? H("Reading your libraries from {server}…") : H("No library of the kind this tool works on.")) + "</p>";
    return libTabs({ tool: name, libs: libs, key: u.key, attrs: function (/** @type {Row} */ l) { return 'data-act="tool-lib" data-tool="' + name + '" data-key="' + esc(l.key) + '"'; } });
  }
  // ---- The library tabs, drawn one way on every tool's page and the check pages: a tab per library — its icon, its name,
  // and the page's count there (countOf, drawn by countChip: the number, its border turning while it's still to come, a grey
  // dash where the page doesn't apply; red while something red on the page stops part of it there: toolBad).
  // o: {tool (the page), libs, key (the library open), attrs(l) (the tab's data-act and its own)}
  /** @param {Row} o */
  function libTabs(o) {
    return '<div class="seg small strong" role="tablist" aria-label="' + H("Library") + '">' + o.libs.map(function (/** @type {Row} */ l) {
      return '<button role="tab" type="button" aria-selected="' + (String(l.key) === String(o.key)) + '" ' + o.attrs(l) + ">" + libIcon(l.key) + esc(l.title) + countChip(countOf(o.tool, l.key), toolBad(o.tool, l.key)) + "</button>";
    }).join("") + "</div>";
  }
  // whether the tool is scanning this library: said by the server, or asked for from this page and not yet answered
  // (a scan is kicked off, then the state read: the page says Scanning… across that gap too)
  /** @param {string} name @param {Row} t */
  function toolScanning(name, t) {
    const u = toolPicks(name);
    if (t.running && t.progress && t.progress.what === "scan") return true;
    if (!u.scanAt) return false;
    if ((t.error_at || 0) >= u.scanAt || (t.scan && String(t.scan.library) === String(u.key) && (t.scan.at || 0) >= u.scanAt)) { u.scanAt = 0; return false; }
    return Date.now() / 1000 - u.scanAt < 120;
  }
  // what's running: the scan (how far, where the tool counts), or the rows being done (which one, which step). ``counted``:
  // the library's count isn't in yet, so its own box (countBox) already says how far the scan has got: one bar, not two
  /** @param {Row} t @param {boolean} counted */
  function toolRun(t, counted) {
    const pg = t.progress;
    if (!t.running || !pg) return "";
    if (pg.what === "scan") {
      if (counted) return "";
      const spct = pg.total ? Math.round(100 * (pg.done || 0) / pg.total) : null;
      return '<div class="migprog"><div class="what">' + H("Scanning…") + '</div><div class="det">' + H("Reading the library from {server} (and its mirror’s, if it has one).") +
        (spct != null ? " " + H("{done} of {total} · {pct}%", { done: fmtNum(pg.done || 0), total: fmtNum(pg.total), pct: spct }) : "") + "</div>" +
        (spct != null ? '<div class="meter thin" role="progressbar" aria-label="' + esc(T("Progress")) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + spct + '"><div data-css="width:' + spct + '%"></div></div>'
          : '<div class="meter thin busy" role="progressbar" aria-label="' + esc(T("Progress")) + '" aria-busy="true"><div></div></div>') + "</div>";
    }
    if (pg.queued && !(ST.job && ST.job.kind === "tool" && ST.job.running)) return '<div class="migprog"><div class="what">' + H("Queued") + '</div><div class="det">' + H("Starts once the file job before it is done (<a href=\"/processes\" data-nav>Processes</a>).") + "</div></div>";
    return "";  // (the process's own progress is shown with Apply: toolApply)
  }
  // ---- The standard tool page. Every tool's page is one (test_tool_pages_follow_the_standard): the title with a one-line
  // blurb; the card's heading with the long explanation behind its ⓘ — never a paragraph on the page; the library tabs; the
  // options and Scan / Scan Again, with the scanning state; one line on what the last scan found; the rows — a poster and the
  // item's name first, the tool's own columns after — or, with none, a sentence saying so; Apply, with the backup plan; and
  // whatever the tool adds under it. What's in a row is fact (names, sizes, badges); an explanation goes behind a chip.
  // Every row is a comparison card (cmpRow), the tool passing what it shows (card(r, sc): see cmpRow); which rows show, and
  // which can be ticked, is the cards' checks' doing (rowSeverity) — the same in every tool.
  // spec: {name, title, help, types?, options?, read(sc) -> {n, text} (what the scan read: toolStats), units?(r) (how many of
  //        those a row is: 1), extra?(sc) -> [chips], empty, card(r, sc) -> cmpRow's spec, confirm(n), applies(sc),
  //        stale?(sc), choiceOff?(id, value, sc), after?(t, sc)}. What the scan waits for, or why it doesn't apply (Sync
  //        Libraries without a mirror), is the library's count's to say (countBox), as on every page.
  /** @param {Row} spec */
  function toolPage(spec) {
    const name = spec.name, t = toolState(name); let out = top(T(spec.title), toolBlurb(name), "");
    // the library's count (countOf): until it's done, what the tool found there isn't drawn — not its stats, its options'
    // counts nor its rows — and the placeholder says what it waits for (countBox)
    const tabs = toolLibs(name, spec.types), key = toolPicks(name).key, cnt = key ? countOf(name, key) : null, ready = !key || countDone(cnt);  // (the tabs first: they pick the library)
    let sc = toolRows(name, t); const stale = !!(sc && spec.stale && spec.stale(sc));
    if (ready) toolAutoScan(name, stale);  // (the rows of a count that's done: instant, the evaluator's analysis)
    if (stale || !ready) sc = null;  // (a scan from an older version: not shown, and scanned again by itself)
    // the rows: only those with a yellow chip (something to do) or a red one (what stops it) — a row whose issue is
    // switched off above has neither, and isn't drawn (the Library page shows every item); worked out here, from the rows
    // as found, so a switch takes effect at once
    const cards = sc ? toolCards(name, sc, spec) : null, read = sc && spec.read ? spec.read(sc) : null, units = spec.units || function () { return 1; };
    /** @param {Row[]} rows */
    const sum = function (rows) { return rows.reduce(function (/** @type {number} */ a, /** @type {Row} */ r) { return a + units(r); }, 0); };
    out += '<div class="stack">' + toolsNav(name) + '<section class="card">' + toolHead(name, T(spec.title), spec.help) +
      toolTop({ tabs: tabs, options: toolOptions(name, t, sc, spec), scan: toolScanBar(name, t) + toolRun(t, !ready),
        stats: sc && cards && { last: toolScanning(name, t), read: read && read.n, readText: read && read.text, issues: cards.shown.length,
          passNow: read && read.n - sum(cards.rows), passAll: read && read.n - sum(sc.rows), extra: spec.extra ? spec.extra(sc) : [] } });
    if (!ready) out += countBox(cnt, function (k) { return 'data-act="tool-lib" data-tool="' + name + '" data-key="' + esc(k) + '"'; });  // (what it waits for — the mirror not read yet, say — or why it doesn't apply: countBox, as every page's)
    else if (sc && cards) {   // (cards: the scan's, there wherever it is)
      if (!sc.rows.length) out += '<p class="muted toolempty">' + badge("pass", T("Nothing found")) + " " + spec.empty + "</p>";
      else if (!cards.shown.length) out += '<p class="muted toolempty">' + badge("info", T("Nothing to do")) + " " + H("What was found is about an issue switched off above.") + "</p>";
      else {
        // a page of cards at a time (cardsPer), the pages told by what's on them; All ticks every row on every page
        const u = toolPicks(name); let off = Math.max(0, Math.min(u.offset || 0, cards.shown.length - 1));
        const per = cardsPer();
        off -= off % per;
        const onPage = cards.shown.slice(off, off + per), canIds = /** @type {Row} */ ({});
        cards.can.forEach(function (r) { canIds[r.id] = true; });
        u.pageCan = onPage.filter(function (c) { return canIds[c.id]; }).map(function (c) { return c.id; });
        const pg = pager({ total: cards.shown.length, pages: pageRanges(cards.shown.map(function (c) { return c.title; }), per) }, off, per, 'data-act="tool-page" data-tool="' + name + '"');
        out += pg + onPage.map(cmpRow).join("") + pg;
        out += toolApply(name, t, cards.can, spec.confirm, spec.applies(sc));
      }
    }
    return out + "</section>" + (spec.after ? spec.after(t, sc) : "") + toolProcess(name) + toolHistory(name) + "</div>";
  }
  // The tools' options are per library (the tools settings section): a library's kind decides which it has, and each is
  // its default unless set for that library. A switch says whether rows about its issue are live; a choice is a way to do it.
  /** @type {Record<string, string>} */
  const KIND_OF_TYPE = { movie: "movie", show: "tv", artist: "audio" };
  /** @param {string} key */
  function toolKind(key) {
    const lib = ((ST.library || {}).libraries || []).filter(function (/** @type {Row} */ l) { return String(l.key) === String(key); })[0];
    return lib ? (lib.kind || KIND_OF_TYPE[lib.type] || "") : "";
  }
  /** @param {string} name @param {string} key */
  function toolEnabled(name, key) {
    const t = toolState(name); let on = (t.enabled || {})[key];
    if (on) return on;
    on = {};
    (t.options || []).forEach(function (/** @type {Row} */ o) { on[o.id] = o.default; });
    return on;
  }
  /** @param {string} name @param {string} key @param {Row} row */
  function toolLive(name, key, row) {
    const on = toolEnabled(name, key);
    return (row.issues || []).some(function (/** @type {string} */ i) { return on[i] === true; });
  }
  // A tool's rows as cards (spec.card), each with its severity, and only the ones to show — those with something to do
  // (a yellow chip) or a red chip that stops it: the ones that can be done first, then the ones stopped, each in the scan's
  // order. ``can``: the rows that can be ticked (a yellow chip and no red one: Apply, and All — every page's — toolPicks(name).can).
  /** @param {string} name @param {Row} sc @param {Row} spec */
  function toolCards(name, sc, spec) {
    /** @type {Row[]} */
    const todo = [], stopped = /** @type {Row[]} */ ([]), can = /** @type {Row[]} */ ([]); let hidden = 0; const rows = /** @type {Row[]} */ ([]);
    sc.rows.forEach(function (/** @type {Row} */ r) {
      const c = Object.assign({ tool: name, id: r.id, title: r.title }, spec.card(r, sc));
      cmpBlocks(name, sc.library, r, c);
      c.sev = rowSeverity(cmpStatuses(c));
      if (!c.sev.shown) { hidden++; return; }
      const hand = runInHand(function (/** @type {Row} */ j) { return j.kind === "tool" && j.tool === name; }, r.id);  // (its Apply at it now)
      if (hand) c.inHand = inHandBadge(hand);
      rows.push(r);
      if (c.sev.live && !c.sev.blocked) { todo.push(c); can.push(r); } else stopped.push(c);
    });
    toolPicks(name).can = can.map(function (r) { return r.id; });
    return { shown: todo.concat(stopped), can: can, hidden: hidden, rows: rows };
  }
  /** @param {string} name @param {Row} t @param {Row} sc @param {Row} spec */
  function toolOptions(name, t, sc, spec) {
    const u = toolPicks(name), key = u.key;
    if (!key) return "";
    const kind = toolKind(key), opts = (t.options || []).filter(function (/** @type {Row} */ o) { return !kind || o.kinds.indexOf(kind) >= 0; });
    if (!opts.length) return "";
    const on = toolEnabled(name, key), help = /** @type {Row} */ (TOOL_OPTION_HELP)[name] || {}, last = toolRows(name, t);  // (sc: null while the count isn't done — no counts; a choice the last scan rules out stays out)
    return optionGrid(opts.map(function (/** @type {Row} */ o) {
      const v = on[o.id], rv = v === o.default ? "" : ' <button type="button" class="revert" data-act="tool-switch-revert" data-tool="' + name + '" data-opt="' + esc(o.id) + '" data-key="' + esc(key) + '" title="' + H("Back to the default ({value})", { value: o.choices ? esc(msg((o.choices.filter(function (/** @type {Row[]} */ c) { return c[0] === o.default; })[0] || [0, o.default])[1])) : o.default ? T("on") : T("off") }) + '">↺</button>';
      const hlp = help[o.id] || richText(msg(o.help || ""));
      if (o.choices) {
        return optionRow({ help: hlp, title: msg(o.name), label: esc(msg(o.name)) + ' <select class="sel sm" data-change="tool-switch" data-tool="' + name + '" data-opt="' + esc(o.id) + '" data-key="' + esc(key) + '">' +
          o.choices.map(function (/** @type {Row[]} */ c) { return '<option value="' + esc(c[0]) + '"' + ((spec.choiceOff && last && spec.choiceOff(o.id, c[0], last)) ? " disabled" : "") + (v === c[0] ? " selected" : "") + ">" + esc(msg(c[1])) + "</option>"; }).join("") + "</select>", revert: rv });
      }
      // what the switch finds in the library, as last scanned: its rows (grey while it's off: what turning it on would show)
      const n = sc ? sc.rows.filter(function (/** @type {Row} */ r) { return (r.issues || []).indexOf(o.id) >= 0; }).length : null;
      return optionRow({ help: hlp, title: msg(o.name), label: '<input type="checkbox" data-act="tool-switch" data-tool="' + name + '" data-opt="' + esc(o.id) + '" data-key="' + esc(key) + '"' + (v ? " checked" : "") + "> " + esc(msg(o.name)), revert: rv, count: n, on: !!v });
    }));
  }
  // ---- Options, drawn one way everywhere — the File Checks' way: a row each, its ⓘ first, its box (or its choice) and its
  // name on one line, its ↺ back to the default, and on the right what it finds in the library (yellow; green 0; grey while
  // it's off) — the rows in two columns where there's room. o: {help, title, label (html: the box or choice, the name),
  // revert (html), count (n, or null: none to say), on}
  // (a check page's: sub — an option of the check above it, indented; chip — html in place of the count's, the page's own
  // word on it; more — html after it: Fix All, a choice beside the check)
  /** @param {Row} o */
  function optionRow(o) {
    const n = o.count, b = n == null ? "" : !o.on ? (n ? badge("off", fmtNum(n)) : "") : n ? badge("warn", fmtNum(n)) : badge("pass", "0");
    return '<div class="chk lhchk optrow' + (o.sub ? " lhsub" : "") + '">' + info(o.help, o.title) + "<label>" + o.label + "</label>" + (o.revert || "") + (o.chip != null ? o.chip : b) + (o.more || "") + "</div>";
  }
  /** @param {string[]} rows */
  function optionGrid(rows) { return '<div class="optgrid">' + rows.join("") + "</div>"; }
  // ---- The top of every tool's page and check page, one layout: the library tabs, and on their right what the last scan
  // found (toolStats); under them the options (optionGrid), anything the page adds there (more), and Scan / Scan Again.
  // o: {tabs, stats (toolStats'), options, more, scan} — each html but stats, any of them left out
  /** @param {Row} o */
  function toolTop(o) {
    return '<div class="lctl tooltop">' + (o.tabs || "") + toolStats(o.stats) + "</div>" + (o.options || "") + (o.more || "") + (o.scan || "");
  }
  // What the last scan found, the same chips on every page: what was read (green), the issues found — each item once,
  // however many it has — (yellow; green when none), how many pass the checks as they're set (green), how many would pass
  // every check at its strictest (grey), then what the page adds (extra: chips, statChip). Each left out when not known.
  // st: {read (n), readText, issues, passNow, passAll, extra: [html], last (a scan running: these are the last one's)}
  /** @param {Row} st */
  function toolStats(st) {
    if (!st) return "";
    /** @param {number | null} n */
    const ok = function (n) { return n != null && !isNaN(n); }; let out = [];
    if (ok(st.read)) out.push(statChip("pass", st.readText));
    if (ok(st.issues)) out.push(st.issues ? statChip("warn", P(st.issues, "{n} issue found", "{n} issues found", { n: fmtNum(st.issues) }), T("Items with something to do or something in the way, each counted once."))
      : statChip("pass", T("No issues found")));
    if (ok(st.read) && ok(st.passNow)) out.push(statChip("pass", P(Math.max(0, st.passNow), "{n} passes current tests", "{n} pass current tests", { n: fmtNum(Math.max(0, st.passNow)) }), T("Items with nothing flagged by the checks as they’re set above.")));
    if (ok(st.read) && ok(st.passAll)) out.push(statChip("grey", P(Math.max(0, st.passAll), "{n} passes all tests", "{n} pass all tests", { n: fmtNum(Math.max(0, st.passAll)) }), T("Items with nothing flagged with every check on, at its strictest.")));
    out = out.concat(st.extra || []);
    if (!out.length) return "";
    return '<div class="toolstats">' + (st.last ? '<span class="det">' + H("From the last scan:") + "</span>" : "") + out.join("") + "</div>";
  }
  // the Library page's views (Health, Caching): what they found as the tools' pages say it, chips on a row of their own
  /** @param {Row} st */
  function libStats(st) { const h = toolStats(st); return h ? '<div class="libstats">' + h + "</div>" : ""; }
  /** @param {string} status @param {string} text @param {string} [tip] */
  function statChip(status, text, tip) { return '<span class="badge b-' + esc(status) + '"' + (tip ? ' title="' + esc(unlinked(tip)) + '"' : "") + ">" + esc(text) + "</span>"; }
  // @testable: placeBlocks — pure: the standard way a check from elsewhere (another tool, Library Health) that stops a row
  // goes on its card: ``blocks`` [{check, rk?}] each on the side of its record (side.rk), else the side that stays (kind
  // keep), else the card's own chips — first among them; a side with a red one that stays is greyed (dim), as the sides
  // that go: it can't go as it is
  /** @param {Row} c @param {Row[]} blocks */
  function placeBlocks(c, blocks) {
    const sides = (c.left || []).concat(c.right || []), kept = sides.filter(function (/** @type {Row} */ sd) { return sd.kind === "keep"; })[0];
    blocks.forEach(function (/** @type {Row} */ b) {
      const sd = (b.rk != null && sides.filter(function (/** @type {Row} */ x) { return x.rk != null && String(x.rk) === String(b.rk); })[0]) || kept;
      if (!sd) { c.checks = [b.check].concat(c.checks || []); return; }
      sd.checks = [b.check].concat(sd.checks || []);
      if (b.check.status === "fail" && sd.kind === "keep") sd.dim = true;
    });
    return c;
  }
  // @end
  // What stops a tool's rows, put on every tool's cards by toolCards (placeBlocks) — the server refusing the same rows
  // (Tool.mark_stops) — and only on a row with something to do: its blocks, each a red chip on its record's side
  /** @param {string} name @param {string} key @param {Row} r @param {Row} c */
  function cmpBlocks(name, key, r, c) {
    return placeBlocks(c, toolLive(name, key, r) ? recordBlocks(name, key, r) : []);
  }
  // ---- What stops a row, said one way for every block on every tool's page (blockText). A block (row.blocks: Tool.mark_stops,
  // every one of Tool.block_ids) is a finding on one of the row's records — a Library Health check the tool is stopped by
  // (Tool.blocking_checks), a source's finding on its files (Mirror Checks' on Sync Libraries' rows: Tool.blocking_sources),
  // its record one of a film's several (Merge Duplicates': tool_merge) — gone while its check is switched off. Its red chip
  // opens to why the row is stopped (what was found, and by which page), what could go wrong if it went ahead anyway, and
  // the two ways out: put right what was found (an example of how), or Ignore it on the record — going ahead is still
  // possible, and yours to choose. Ignored (here, or on the page that found it), the chip is grey, says so, and can be
  // brought back. Every block has its words here, what could go wrong said for each tool it stops; the tests hold every
  // tool's blocks to it (test_every_block_says_why_and_both_ways_out).
  // {page (the one that found it), label, found(x) (html), risk: html, or {tool: html}, fix (html), ok (html: when it's right
  // as it is), ignored (html: what it means once ignored)}
  /** @type {Row} */
  const BLOCK_TEXT = {
    versions_named_differently: { page: "plexchecks", label: N("Dissimilar file versions"),
      found: function () { return H("A file looks attached to the wrong record: its name is dissimilar to the record’s other files."); },
      risk: {
        merge: N("Merging would join another record to one that may hold a file of a different film: the film’s metadata over the wrong file, put back only by splitting the record apart again."),
        sync: N("Its files pair it with an item on the other side: with one of them another film’s, syncing could bring the wrong item in line, and carry the wrong grouping across.") },
      fix: N("If these are different titles: <a href=\"/split\" data-nav>Split Apart</a> shows this record as it is and the records it becomes — which file goes on which — and splits it there. A show’s record: split it apart in Plex (its menu: Split Apart)."),
      ok: N("If the files are right — one film named in two languages, say — ignore it."),
      ignored: N("Its files are named dissimilarly, but that’s ignored: they’re taken as right.") },
    // Mirror Checks' findings on an item's files (mirrorhealth.BLOCKS: they aren't the same at the two sites, so the items
    // paired by them may not be one), as the last compare found them
    mirror_only_here: mirrorBlock(N("Only on disk here"), N("Let the folder sync copy the file to the other site, or delete it here if it shouldn’t be there, then press Scan Again on Mirror Checks.")),
    mirror_only_there: mirrorBlock(N("Only on disk at the other site"), N("Let the folder sync copy the file here, or delete it at the other site if it shouldn’t be there, then press Scan Again on Mirror Checks.")),
    mirror_size_differs: mirrorBlock(N("A different size at each site"), N("Let the folder sync finish copying it, or copy the right one over the other, then press Scan Again on Mirror Checks.")),
    mirror_missing_here: mirrorBlock(N("In Plex here, not on disk"), N("Put the file back, or have Plex here look at its folder (Scan Folder on Mirror Checks) so it drops what’s gone, then press Scan Again there.")),
    // a file Syncthing is still carrying (syncthing.py transit): the same finding's shape, and it goes by itself once the file is through
    mirror_syncthing_transit: mirrorBlock(N("On its way through Syncthing"), N("Nothing to do but wait: the finding goes by itself once Syncthing has carried the file across. Pausing the folder in Syncthing would only hold it longer.")),
    // the row's record one of a film's several, as Merge Duplicates last found them in this library (Tool.merge_first)
    tool_merge: { page: "merge", label: N("More than 1 Plex record"),
      found: function () { return H("This item is on more than one Plex record here."); },
      risk: N("What’s done here would be done to one record of the film only: the others stay as they were, and the film’s records drift further apart."),
      fix: N("Merge the records with <a href=\"/merge\" data-nav>Merge Duplicates</a> first: this row is free once they’re one."),
      ok: N("If they’re meant to be separate records — two films Plex matched alike, say — ignore it: this record is then done on its own."),
      ignored: N("It’s one of several Plex records, but that’s ignored: this record is done on its own.") } };
  /** @param {string} label @param {string} fix */
  function mirrorBlock(label, fix) {
    return { page: "mirrorchecks", label: label,
      /** @param {Row} x */
      found: function (x) { return H("This item’s files aren’t the same at the two sites: {what}", { what: msg(x.text) }); },
      risk: N("Its two sides are paired by their files, so syncing it now could bring the wrong item in line: the match, edits and posters of one film set on another."),
      fix: fix,
      ok: N("If it’s right as it is — a different cut kept at each site, say — ignore it."),
      ignored: N("Its files aren’t the same at the two sites, but that’s ignored: it can be synced.") };
  }
  // what every red chip drawn says, by tool and block: read by the tests (tests/render.js), as PCINFO
  /** @type {Row} */
  const BLOCKS_SAID = {};
  window.PCBLOCKS = BLOCKS_SAID;
  // a block's words, the one way: why it's stopped, what could go wrong, fix it, or ignore it (with its button); ignored,
  // what that means and Bring Back. The page that found it linked to the record there (recordLink), or to the page.
  /** @param {string} name @param {string} key @param {Row} x */
  function blockText(name, key, x) {
    const bt = BLOCK_TEXT[x.id], risk = H(typeof bt.risk === "string" ? bt.risk : bt.risk[name]);
    const onChecks = Object.keys(CHECK_PAGES).some(function (c) { return checkPage(c)[0] === bt.page; });  // (its record there: a link straight to it)
    const where = '<a href="' + esc(onChecks ? recordLink(bt.page, key, x.key) : "/" + bt.page) + '" data-nav>' + esc(toolTitle(bt.page)) + "</a>";
    /** @param {string} act @param {string} label @param {string} tip */
    const btn = function (act, label, tip) {
      return ' <button class="btn sm" type="button" data-act="' + act + '" data-key="' + esc(key) + '" data-item="' + esc(x.key) + '" data-ids="' + esc(x.id) + '"' + busyAttr(scanBusy(key, [x.id]), tip) + ">" + label + "</button>";
    };
    const out = x.ignored ?
      "<strong>" + H("Ignored:") + "</strong> " + H(bt.ignored) + " " + H("The row can go ahead. Ignored on this record, as on {page}.", { page: "\u0001" }).replace("\u0001", where) +
        btn("lh-restore", H("Bring Back"), H("Stops this row again until it’s put right or ignored.")) :
      "<strong>" + H("Why it’s stopped:") + "</strong> " + bt.found(x) + " " + H("Found by {page}.", { page: "\u0001" }).replace("\u0001", where) +
      "<br><br><strong>" + H("What could go wrong:") + "</strong> " + risk +
      "<br><br><strong>" + H("To fix it:") + "</strong> " + H(bt.fix) +
      "<br><br><strong>" + H("Or ignore it:") + "</strong> " + H(bt.ok) + " " + H("The row can then go ahead; it shows as ignored on {page} too.", { page: "\u0001" }).replace("\u0001", where) +
        btn("lh-ignore", H("Ignore"), H("Lets this row go ahead as it is. It can be brought back."));
    BLOCKS_SAID[name + ":" + x.id + (x.ignored ? ":ignored" : "")] = out;
    return out;
  }
  // a row's blocks as red chips (grey once ignored) on the side of their record
  /** @param {string} name @param {string} key @param {Row} r */
  function recordBlocks(name, key, r) {
    return (r.blocks || []).filter(function (/** @type {Row} */ x) { return x.on !== false && BLOCK_TEXT[x.id]; }).map(function (/** @type {Row} */ x) {
      return { rk: x.key, check: { id: "block:" + x.id, status: x.ignored ? "grey" : "fail", label: T(BLOCK_TEXT[x.id].label), text: blockText(name, key, x) } };
    });
  }
  // What a tool's row says about its item: chips (the Health view's kind), each a badge that opens on a click to its
  // explanation and details underneath — the one way a row carries a check (the standard the tests hold the tool pages to).
  // items: [{id, issue?, status?, label, text (html), lines: [html]}]. The colours mean the same everywhere (rowSeverity):
  // yellow (warn) is what there is to do — only the row's issue is yellow, so it's given as ``issue`` (an option id), never
  // as a status; grey (info, grey, off) says something and changes nothing; red (fail) stops the row; green (pass) is good.
  // One chip open on a card at a time ("tool:card" -> {id, pair, group}): opening another closes it. A chip may name a
  // ``pair`` (its file, the mirror, a setting): opened, the first chip of the same pair on each of the card's other sides
  // opens with it, so the two read side by side — File 1 with the file on the other side, Record destroyed on the mirror
  // with Listed there too.
  /** @type {Row} */
  const TOOL_OPEN = {};
  // a chip's colour: an item with ``issue`` is the issue the row is about — yellow while its switch is on for the library,
  // grey (off) while it isn't; the rest keep their own status
  /** @param {string} name @param {Row} c */
  function chipStatus(name, c) {
    if (!c.issue) return c.status;
    return TOOL[name] && toolEnabled(name, TOOL[name].key)[c.issue] === true ? "warn" : "off";
  }
  // @testable: chipsOpen — pure: which of a group's chips (one side's, or the card's own) are open, the card's open one
  // being ``at`` ({id, pair, group}, or none): the one itself, or on another side the first chip of its pair
  /** @param {Row} at @param {string} rowId @param {Row[]} items */
  function chipsOpen(at, rowId, items) {
    let paired = false;
    return items.map(function (/** @type {Row} */ c) {
      const id = rowId + "/" + c.id, open = !!at && (at.id === id || (!paired && !!c.pair && at.pair === c.pair && at.group !== rowId));
      if (open && at.id !== id) paired = true;  // (one of the pair to a side)
      return open;
    });
  }
  // @end
  // ``pop``: a card's own chips, on its title's line (cmpRow), which open in the ⓘ's bubble (bubble.js), over the page:
  // what they say opened under them pushed the title's line apart and the card's sides out of place
  /** @param {string} name @param {string} rowId @param {Row[]} items @param {string | null} [cardId] @param {boolean} [pop] */
  function chips(name, rowId, items, cardId, pop) {
    const p = chipParts(name, rowId, items, cardId, pop);
    return '<div class="sschips">' + p.buttons + "</div>" + p.shown;
  }
  // the chips' buttons, and what the open one says (to go under them): {buttons, shown}
  /** @param {string} name @param {string} rowId @param {Row[]} items @param {string | null} [cardId] @param {boolean} [pop] */
  function chipParts(name, rowId, items, cardId, pop) {
    cardId = cardId == null ? rowId : cardId;
    let out = "", shown = ""; const opens = pop ? [] : chipsOpen(TOOL_OPEN[name + ":" + cardId], rowId, items);
    items.forEach(function (/** @type {Row} */ c, /** @type {number} */ k) {
      const id = rowId + "/" + c.id, open = !!opens[k];
      const status = chipStatus(name, c);
      const says = (c.text || "") + (c.lines || []).map(function (/** @type {string} */ l) { return '<div class="det">' + l + "</div>"; }).join("");
      if (pop) {
        out += chipButton({ status: status, pre: 'data-info="' + infoId(says || esc(c.label)) + '"', attrs: 'aria-controls="infopop"', label: c.label });
        return;
      }
      out += chipButton({ status: status, on: open, label: c.label, attrs: 'data-act="tool-chip" data-tool="' + name + '" data-id="' + esc(id) + '" data-card="' + esc(cardId) + '" data-group="' + esc(rowId) + '"' +
        (c.pair ? ' data-pair="' + esc(c.pair) + '"' : "") });
      if (open) shown += '<div class="ssval">' + says + "</div>";
    });
    return { buttons: out, shown: shown };
  }
  // @testable: rowSeverity — pure: what a row's checks (the statuses of its chips and boxes) make of it, the one rule for
  // every tool. A yellow one (warn) makes it a row to do: it can be ticked; a red one (fail) stops it: it can't, whatever
  // else it has; grey (info, grey, off) and green (pass) change nothing. A row is shown on a tool's page only with a
  // yellow or a red one. {live, blocked, shown}
  /** @param {string[]} statuses */
  function rowSeverity(statuses) {
    const live = statuses.indexOf("warn") >= 0, failing = statuses.indexOf("fail") >= 0;
    return { live: live, blocked: failing, shown: live || failing };
  }
  // @end
  // every check a card holds — its own chips, each side's, its boxes — by colour (chipStatus)
  /** @param {Row} c */
  function cmpStatuses(c) {
    const out = /** @type {string[]} */ ([]), add = function (/** @type {Row} */ items) { (items || []).forEach(function (/** @type {Row} */ x) { out.push(chipStatus(c.tool, x)); }); };
    add(c.checks);
    (c.left || []).concat(c.right || []).forEach(function (/** @type {Row} */ sd) { add(sd.checks); });
    (c.notes || []).forEach(function (/** @type {Row} */ n) { out.push(n.status); });
    return out;
  }
  // ---- The comparison card: every tool's row is one (test_tool_rows_use_the_comparison_card), and the optimizer's
  // libraries. One item, what the tool does to it side by side: what goes framed in red and labelled (its insides greyed),
  // what stays or comes framed in green and labelled, the arrow between pointing at the green side — a button that turns
  // it where the tool lets you choose which side stays (swap), else the same box, fixed — and under them the row's boxes
  // (red: what stops it; grey: worth knowing) and its files, numbered. Above: the tick, the item's name, its checks.
  // What's inside a side is fact, never a colour of its own: only the checks (chips, boxes) carry one, so a yellow or red
  // is always one that counts (rowSeverity), and a card's insides are greyed of any other.
  // c: {tool, id, title, sev (rowSeverity), tick (false: none — the optimizer's), inHand (html: its run at it now, inHandBadge), checks: [chip items],
  //     left: [side], right: [side] (one, or several stacked), swap: null | 'data-act=…' (the arrow's button), swapTitle,
  //     notes: [{status: "fail" | "info", html, cls?}], files: [paths, numbered as the File n chips]}
  // side: {kind: "keep" | "drop", label, body (html: a card of the tool's own drawing) — or poster, what (html), lines: [html]
  //     — and checks: [chip items] (with a body: under it), dim (false: a red side not greyed inside — the optimizer's file
  //     now, its warnings to read; true: a green side greyed — one that can't go as it is: a red check from elsewhere on it, placeBlocks)}
  /** @param {Row} c */
  function cmpRow(c) {
    let n = 0;
    /** @param {Row} sd */
    const side = function (sd) {
      n += 1;
      // (a side drawn by the tool, ``body``, carries its checks among its own chips — in its slots, never greyed — or, with
      // none, under it)
      const parts = sd.body != null && sd.checks && sd.checks.length ? chipParts(c.tool, c.id + "/s" + n, sd.checks, c.id) : { buttons: "", shown: "" }; let own = "";
      let inner = sd.body != null ? cmpQuiet(sd.body) : recordCard({ poster: imgOrNone(sd.poster ? "/api/poster?path=" + encodeURIComponent(sd.poster) : "", "ssposter", sd.poster ? "" : sd.noPoster), what: sd.what || "",
        body: (sd.lines || []).map(function (/** @type {Row} */ l) { return '<div class="det">' + cmpQuiet(l) + "</div>"; }).join("") + (sd.checks && sd.checks.length ? chips(c.tool, c.id + "/s" + n, sd.checks, c.id) : "") });
      if (sd.body != null) {
        if (inner.indexOf(CHIP_SLOT) >= 0) inner = inner.replace(CHIP_SLOT, parts.buttons).replace(SHOWN_SLOT, parts.shown);
        else if (parts.buttons) own = '<div class="mgchecks"><div class="sschips">' + parts.buttons + "</div>" + parts.shown + "</div>";
      }
      return sd.kind === "keep" ? '<div class="mgkeep"><div class="mgkeeplbl">' + esc(sd.label) + "</div>" + (sd.dim === true ? '<div class="mgdim">' + inner + "</div>" : inner) + own + "</div>"
        : '<div class="mgdrop"><div class="mgdroplbl">' + esc(sd.label) + "</div>" + (sd.dim === false ? inner : '<div class="mgdim">' + inner + "</div>") + own + "</div>";
    };
    /** @param {Row[]} list */
    const stack = function (list) { const h = list.map(side); return h.length > 1 ? '<div class="ssstack">' + h.join("") + "</div>" : h[0] || ""; };
    const keepRight = (c.right || []).some(function (/** @type {Row} */ sd) { return sd.kind === "keep"; });
    // the arrow points at the one kept: as text, or (a theme's "grapes", themes.py) the Play bunch on its stem
    const arrow = '<span class="txtarrow">' + (keepRight ? "→" : "←") + "</span>" + grapeArrow(!keepRight);
    const left = stack(c.left || []), right = stack(c.right || []);
    const sev = c.sev || rowSeverity(cmpStatuses(c));
    const tick = c.tick === false ? "" : toolCheck(c.tool, { id: c.id, title: c.title }, !sev.live || sev.blocked) + " ";
    const files = pathsShown(c.files || [], libRoot());
    return '<div class="ssitem cmprow' + (sev.blocked ? " blocked" : "") + '" data-cmp="' + esc(c.tool) + '"><div class="sstop"><span class="what">' + tick + esc(c.title) + '</span><div class="sswarn">' + (c.inHand || "") +
      (c.checks && c.checks.length ? chips(c.tool, c.id, c.checks, c.id, true) : "") + "</div></div>" + left +
      (c.swap ? '<button type="button" class="ssarrow mgarrow" ' + c.swap + ' title="' + esc(c.swapTitle || "") + '">' + arrow + "</button>"
        : '<span class="ssarrow mgarrow fixed" aria-hidden="true">' + arrow + "</span>") + right +
      (c.notes || []).map(function (/** @type {Row} */ x) { return '<div class="note ' + (x.status === "fail" ? "badbox" : "greybox") + (x.cls ? " " + x.cls : "") + '">' + x.html + "</div>"; }).join("") +
      (files.length ? '<div class="ssnotes ssfilelist"><div class="ssfiles many">' + files.map(function (/** @type {string} */ f, /** @type {number} */ k) { return '<div><span class="ssfn">' + (k + 1) + "</span> " + esc(f) + "</div>"; }).join("") + "</div></div>" : "") + "</div>";
  }
  // the Play bunch on its stem (the Decorating Dionysus marks): six grapes and a leaf pointing right, or left when asked
  /** @param {boolean} left */
  function grapeArrow(left) {
    return '<svg class="grapearrow" viewBox="0 0 64 64" aria-hidden="true" focusable="false"><g' + (left ? ' transform="matrix(-1 0 0 1 64 0)"' : "") + '>' +
      '<path d="M4 32H15" fill="none" stroke="var(--leaf)" stroke-width="3" stroke-linecap="round"/><g transform="rotate(-90 32 32) translate(0 -1)">' +
      '<path d="M33 8c6-8 15-7 19-3-5 4-13 6-19 3z" fill="var(--leaf)"/>' +
      [[18, 22], [32, 22], [46, 22], [25, 36], [39, 36], [32, 50]].map(function (q) { return '<circle cx="' + q[0] + '" cy="' + q[1] + '" r="8" fill="var(--wine)"/>'; }).join("") + "</g></g></svg>";
  }
  // @testable: pathsShown — a card's files as listed under it: one file, its path without the folder every library is in
  // (``root``: mediaRoot's, /data); several, their paths without the folders they all share (/data/Movies/ on each), so
  // what tells them apart is what's shown
  /** @param {unknown[]} paths @param {string} root */
  function pathsShown(paths, root) {
    const parts = paths.map(function (p) { return String(p).split("/"); }); let k = 0;
    if (parts.length < 2) return paths.map(function (p) { return shownPath(String(p), root); });
    const first = parts[0] || [];
    while (parts.every(function (ps) { return ps.length - 1 > k && ps[k] === first[k]; })) k++;
    return parts.map(function (ps) { return ps.slice(k).join("/"); });
  }
  // @end
  // @testable: mediaRoot — pure: the folder every library's folders are in (/data, from /data/Movies and /data/TV), which a
  // path on a card leaves out: it's the same on every file, so it tells nothing apart. "" when they share none but /
  /** @param {unknown[]} locations */
  function mediaRoot(locations) {
    const dirs = locations.map(function (l) { return String(l).replace(/\/+$/, "").split("/").slice(0, -1); }).filter(function (d) { return d.length > 1; });
    if (!dirs.length || dirs.length < locations.length) return "";
    let k = 0;
    const first = dirs[0] || [];
    while (dirs.every(function (d) { return d.length > k && d[k] === first[k]; })) k++;
    return k > 1 ? first.slice(0, k).join("/") : "";
  }
  // a path as a card shows it: without ``root`` (mediaRoot's) in front
  /** @param {string} p @param {string} root */
  function shownPath(p, root) {
    p = String(p);
    return root && p.indexOf(root + "/") === 0 ? p.slice(root.length + 1) : p;
  }
  // @end
  // the folder every library here is in (mediaRoot), from the libraries as read
  function libRoot() {
    return mediaRoot([].concat.apply([], ((ST.library || {}).libraries || []).map(function (/** @type {Row} */ l) { return l.locations || []; })));
  }
  // a side's insides drawn by the tool's own code (two Plex records side by side: syncSide): its colours greyed,
  // so the only yellow or red on a card is a check's
  /** @param {Row} html */
  function cmpQuiet(html) { return String(html).replace(/\bb-(warn|fail)\b/g, "b-grey"); }
  // the Scan button (with a tool's own options before it), and what the last scan found
  // ---- The parts every tool's page and every check page draw alike, one drawer each (test_tool_and_check_pages_share_their_parts):
  // Scan / Scan Again (scanButton), a chip (chipButton), an item's card (recordCard) and a question before acting (askFirst).
  // Scan, Scan Again or Scanning…, and when the last scan was. o: {attrs (its data-act and the rest), disabled, scanning, at,
  // more (html after it on its row: the optimizer's)}
  /** @param {Row} o */
  function scanButton(o) {
    return '<div class="row s-aic-gap12-wrap"><button class="btn" type="button" ' + o.attrs + (o.disabled ? " disabled" : "") + ">" + (o.scanning ? H("Scanning…") : o.at ? H("Scan Again") : H("Scan")) + "</button>" +
      (o.at && !o.scanning ? '<span class="det">' + H("Scanned {when}", { when: ago(o.at) }) + "</span>" : "") + (o.more || "") + "</div>";
  }
  // A chip: a badge in its check's colour that opens what it says (aria-expanded; ``on``: open). o: {status, label (text),
  // on, pre (attributes before aria-expanded), attrs (after it: its data-act and the rest), title}
  /** @param {Row} o */
  function chipButton(o) {
    return '<button type="button" class="badge b-' + esc(o.status) + " sschip" + (o.on ? " on" : "") + '"' + (o.pre ? " " + o.pre : "") + ' aria-expanded="' + !!o.on + '"' + (o.attrs ? " " + o.attrs : "") +
      (o.title ? ' title="' + esc(o.title) + '"' : "") + ">" + esc(o.label) + "</button>";
  }
  // An item as a card shows it: its poster, its name, then what the caller puts under (lines, chips, buttons). o: {poster
  // (html: imgOrNone's), what (html), body (html), cls (the card's own class: "src")}
  /** @param {Row} o */
  function recordCard(o) {
    return '<div class="sscard' + (o.cls ? " " + o.cls : "") + '"><div class="ssbody">' + o.poster + '<div class="ssinfo"><div class="what">' + o.what + "</div>" + (o.body || "") + "</div></div></div>";
  }
  // Asked before acting (a tool's Apply, a check's Fix All): the question, Yes, Do It and Cancel. yes / no: their buttons' attributes
  /** @param {string} ask @param {string} yes @param {string} no */
  function askFirst(ask, yes, no) {
    return "<span>" + ask + "</span>" + '<button class="btn pri" type="button" ' + yes + ">" + H("Yes, Do It") + "</button>" + '<button class="btn" type="button" ' + no + ">" + H("Cancel") + "</button>";
  }
  /** @param {string} name @param {Row} t */
  function toolScanBar(name, t) {
    const sc = t.scan, u = toolPicks(name), mine = sc && String(sc.library) === String(u.key), scanning = toolScanning(name, t);
    return scanButton({ attrs: 'data-act="tool-scan" data-tool="' + name + '"', disabled: t.running || scanning, scanning: scanning, at: mine && sc.at }) +
      (scanning && !(t.running && t.progress) ? '<div class="migprog"><div class="meter thin busy" role="progressbar" aria-label="' + esc(T("Progress")) + '" aria-busy="true"><div></div></div></div>' : "") +
      (t.error && !scanning ? '<p class="bad">' + esc(msg(t.error)) + "</p>" : "");
  }
  // a tool scans the library opened by itself, once (Scan Again for more): what toolAutoPlan says
  /** @param {string} name @param {boolean} stale */
  function toolAutoScan(name, stale) {
    const u = toolPicks(name), t = toolState(name);
    if (!u.key) return;
    u.tried = u.tried || {};
    if (toolAutoPlan(u.key, t, u.tried, stale) === "scan") {
      u.tried[u.key] = true; u.scanAt = Date.now() / 1000;
      api("/api/tools/" + name, { action: "scan", library: u.key, refresh: false }).then(function () { void load(); }).catch(function () { u.scanAt = 0; });  // (the data as gathered: instant)
    }
  }
  // @testable: toolAutoPlan — pure: what a tool page does by itself for library `key`. "scan" when the
  // library has no scan yet (or an older library's is shown, or its own is `stale` — from an older version, which the
  // page can't draw), nothing is running, and it wasn't tried already.
  /** @param {string} key @param {Row} t @param {Row} tried @param {boolean} stale */
  function toolAutoPlan(key, t, tried, stale) {
    if (!key || t.running || tried[key]) return null;
    if (t.scan && String(t.scan.library) === String(key) && !stale) return null;
    return "scan";
  }
  // @end
  // the rows to tick, and the Apply button: a confirmation first, since the tool then acts on your library
  // Before files change: two lights — room for what's written, and a recent snapshot (or a backup you made) — both
  // green (or grey) before Apply opens. The tools that change files (peers.py FILE_TOOLS) and what each writes.
  // the tools that change only Plex's records (no files): their Apply backs the records up first, per the Backup preference
  /** @type {Record<string, boolean>} */
  const PLEX_TOOLS = { merge: true, sync: true, audiobooks: true, agents: true, declared: true, split: true };
  // Before an Apply that changes Plex's records (Merge Duplicates, Sync Libraries): what's backed up first — the records,
  // or none where you back up yourself (plexbackup.py, ST.plex_backup) — as one line, for the box above the Apply button
  function plexBackupText() { const pb = ST.plex_backup || {}; return pb.text ? links(msg(pb.text)) : ""; }
  /** @type {Row} */
  const FILE_TOOLS = { versions: function () { return 0; }, folders: function () { return 0; }, unlink: function (/** @type {Row[]} */ rows) { return rows.reduce(function (/** @type {number} */ a, /** @type {Row} */ r) { return a + (r.size || 0); }, 0); }, convert: function (/** @type {Row[]} */ rows) { return rows.reduce(function (/** @type {number} */ a, /** @type {Row} */ r) { return a + (r.size || 0); }, 0); } };
  /** @type {Row} */
  let READY = {};  // "key/needed" -> {at, data}
  // The lights before anything changes files, the same everywhere: room for what's written (and what a snapshot keeps),
  // and the backup plan — what the process does first, per the Backup preference (System → Preferences): a snapshot
  // named for the action, the copies the action keeps, or none where you back up yourself. `keeps`: the action keeps
  // copies of its own (a tool's text for them); `retained`: what a snapshot keeps of the files changed; `tool` names
  // the snapshot. A snapshot that couldn't be taken stays said until the next one is, or it's dismissed. {ready, html, label}.
  /** @param {string} key @param {string | number} needed @param {string} tool @param {string} keeps @param {number} retained */
  function readinessPanel(key, needed, tool, keeps, retained) {
    const id = key + "/" + needed + "/" + (keeps ? 1 : 0) + "/" + (retained || 0) + "/" + (tool || ""); let got = READY[id];
    if (!got || Date.now() - got.at > 20000) {
      READY[id] = got = { at: Date.now(), data: got ? got.data : null };
      api("/api/tools/readiness?key=" + encodeURIComponent(key) + "&needed=" + encodeURIComponent(needed) + (keeps ? "&keeps=1" : "") +
        (retained ? "&retained=" + encodeURIComponent(retained) : "") + "&tool=" + encodeURIComponent(tool || "")).then(function (d) { READY[id].data = d; render(); }).catch(function () {});
    }
    const d = got.data;
    if (!d) return { ready: false, label: "backup", html: loadingBar(T("Checking room and the backup plan…")) };
    const bp = d.backup || {};
    const change = "";
    const about = info(H("<strong>A snapshot</strong> is the whole dataset as it is this minute, taken through TrueNAS as the process’s first step and named for what it’s for.") + " " +
      howtoH("truenas.snapshots_list") + " " + H("The app deletes it after <strong>{n} days</strong> (the days are yours to set in <a href=\"/system#prefs\" data-nav>System → Preferences</a>); until then Revert on the <a href=\"/processes\" data-nav>Processes page</a> puts the changed files back from it, and it holds the space those files took.<br><br>" +
      "<strong>The copies an action keeps</strong> are its own: files it sets aside rather than deletes, kept for the same days and put back from its page. An action that keeps none takes a snapshot instead.<br><br>" +
      "<strong>A backup you make yourself</strong>: the process goes ahead without one, and Apply says so.<br><br>" +
      "Which it is, is set once, in <a href=\"/system#prefs\" data-nav>System → Preferences</a>, for every action that changes files.", { n: d.life_days }), T("Backup"));
    const err = d.error ? '<div class="det bad">' + links(msg(d.error.text)) + ' <button class="link" type="button" data-act="tool-backup" data-how="dismiss" data-key="' + esc(key) + '">' + H("Dismiss") + "</button></div>" : "";
    const html = '<div class="lights ready">' + light(d.space.status, T("Room for it"), msg(d.space.text), false) +
      lightInfo({ status: bp.status || "warn", text: T("Backup"), detail: msg(bp.text || "") + change + (d.snapshot && d.snapshot.status === "ok" ? " " + T("A snapshot from the last half hour is there too: {name}.", { name: d.snapshot.name }) : "") }, T("Backup"), false, about) + err + "</div>";
    return { ready: !!d.ready, label: bp.label || "backup", backup: bp.text ? links(msg(bp.text)) : "", html: html };
  }
  /** @param {string} name @param {string} key @param {Row} rows */
  function readiness(name, key, rows) {
    return readinessPanel(key, FILE_TOOLS[name](rows), name, (toolState(name) || {}).keeps, 0);
  }
  // a tool card's heading: its name, and How it works opening the long explanation under it (the Caching cards' way);
  // the short one, always shown, is the page's description above (toolBlurb)
  /** @param {string} name @param {string} title @param {string} help */
  function toolHead(name, title, help) {
    const sec = "tool-" + name;
    return '<div class="head"><h2>' + icon(name) + esc(title) + '</h2><span class="s-flex1"></span>' + guideBtn(sec) + "</div>" +
      (guides[sec] ? '<div class="guide toolguide"><div><p>' + help + "</p></div></div>" : "");
  }
  // a tool's title, from the Tools page's list
  /** @param {string} name */
  function toolTitle(name) { const t = toolOf(name); return t ? T(t.name) : name || ""; }
  // what a tool does, in a sentence or two: its card's text on the Tools page, and the description atop its own page
  // (test_tool_pages_open_with_their_card_text) — one text, so the two can't drift apart
  /** @param {string} name */
  function toolBlurb(name) { const t = toolOf(name); return t ? esc(T(t.blurb)) : ""; }
  // the process a tool's Apply became (jobs.py ToolJob): running or queued for this tool, or the last one that ended
  /** @param {string} name */
  function toolJob(name) {
    const j = ST.job;
    if (j && j.kind === "tool" && j.tool === name) return j;
    return null;
  }
  /** @type {unknown} */
  let ROLLBACK_CONFIRM = null;  // the run whose whole-snapshot rollback waits for a yes
  /** @param {Row} jobId @param {Row} bk */
  function undoButtons(jobId, bk) {
    bk = bk || {};
    const records = bk.kind === "records";  // (a run that changed only Plex's records: put back from the backup of them)
    let out = '<div class="det undo"><button class="btn sm" type="button" data-act="job-revert" data-job="' + esc(jobId) + '">' + (records ? H("Revert Plex Changes") : H("Revert Changed Files")) + "</button> " +
      '<span class="muted">' + (records ? H("Puts back the Plex records this run changed, from the backup: a merge split apart, each record with its own metadata again.")
        : bk.kind === "snapshot" ? H("Puts back only the files this run changed, from the backup.") : H("Puts back only what this run changed, by the tool’s own way back.")) + "</span></div>";
    if (bk.kind === "snapshot") {
      out += ROLLBACK_CONFIRM === jobId
        ? '<div class="det undo bad">' + H("Roll the whole dataset back to the snapshot? Everything written to it since — by anything, not only this run — is lost.") + " " +
          '<button class="btn sm" type="button" data-act="job-rollback" data-job="' + esc(jobId) + '">' + H("Yes, Roll Back") + "</button> " + '<button class="link" type="button" data-act="job-rollback-no">' + H("Cancel") + "</button></div>"
        : '<div class="det undo"><button class="btn sm" type="button" data-act="job-rollback-ask" data-job="' + esc(jobId) + '">' + H("Roll Back Whole Snapshot") + "</button> " +
          '<span class="muted">' + H("The dataset as it was at the snapshot: every change since, by anything, is lost.") + "</span></div>";
    }
    return out;
  }
  // What Apply will do, said in a box right before it — every tool's (the rule: a tool page passes applies()): what it
  // does, what it changes (and where, with a mirror), and the backup made first — the Backup preference's plan for a tool
  // that changes files, else the tool's own word. ``a``: {does, changes, backup, more, warn}, HTML.
  /** @param {Row} a @param {Row | null} gate */
  function applyBox(a, gate) {
    const backup = gate && gate.backup || a.backup;
    return '<div class="note applybox' + (a.warn ? " warnbox" : "") + '">' +
      '<div class="applydoes"><strong>' + H("What Apply does") + "</strong> " + a.does + "</div>" +
      '<div class="applychanges"><strong>' + H("What it changes") + "</strong> " + a.changes + "</div>" +
      (backup ? '<div class="applybackup"><strong>' + H("Backup") + "</strong> " + backup + "</div>" : "") +
      (a.more ? '<div class="applymore">' + a.more + "</div>" : "") + "</div>";
  }
  /** @param {string} name @param {Row} t @param {Row[]} rows @param {(n: number) => string} what @param {Row} box */
  function toolApply(name, t, rows, what, box) {  // rows: those that can be ticked (toolCards: a yellow chip, no red one)
    const u = toolPicks(name), n = rows.filter(function (/** @type {Row} */ r) { return u.sel[r.id]; }).length;
    if (!rows.length) return "";
    const all = rows.length && rows.every(function (/** @type {Row} */ r) { return u.sel[r.id]; });
    const job = toolJob(name), busy = !!(job && job.running) || (t.running && (t.progress || {}).what === "apply") || (ST.queue || []).some(function (/** @type {Row} */ q) { return q.kind === "tool" && (q.args || {}).tool === name; });
    const picked = rows.filter(function (/** @type {Row} */ r) { return u.sel[r.id]; });
    const gate = applyGate();
    let out = gate.html;
    // the process: its steps while it runs (the backup first), and how it ended until dismissed
    if (job && !job.running && (job.errors || []).length && (job.done || 0) === 0 && !busy) {
      out += '<div class="det bad">' + H("Not done — the backup couldn’t be made: {why}", { why: msg(job.errors[0].reason || "") }) + ' <button class="link" type="button" data-act="job" data-job="dismiss">' + H("Dismiss") + "</button></div>";
    }
    out += applyBox(box, FILE_TOOLS[name] || PLEX_TOOLS[name] ? gate : null);  // (right before Apply)
    const pageIds = u.pageCan || [], pageAll = pageIds.length && pageIds.every(function (/** @type {string} */ id) { return u.sel[id]; });
    out += '<div class="row s-aic-gap12-wrap-mt10"><label class="det"><input type="checkbox" data-act="tool-all" data-tool="' + name + '"' + (all ? " checked" : "") + "> " +
      (rows.length > pageIds.length ? H("All {n} (every page)", { n: fmtNum(rows.length) }) : H("All")) + "</label>" +
      (rows.length > pageIds.length ? '<label class="det"><input type="checkbox" data-act="tool-pagesel" data-tool="' + name + '"' + (pageAll ? " checked" : "") + "> " + H("This page") + "</label>" : "");
    if (!gate.ready) u.confirm = false;
    const label = gate.label === "none" ? H("Apply to {n} Selected Without Backing Up", { n: fmtNum(n) }) : FILE_TOOLS[name] || PLEX_TOOLS[name] ? H("Backup and Apply to {n} Selected", { n: fmtNum(n) }) : H("Apply to {n} Selected", { n: fmtNum(n) });
    if (u.confirm && n) {
      out += askFirst(esc(what(n)), 'data-act="tool-apply-yes" data-tool="' + name + '"', 'data-act="tool-apply-no" data-tool="' + name + '"');
    } else {
      out += '<button class="btn pri" type="button" data-act="tool-apply" data-tool="' + name + '"' + (!n || busy || !gate.ready ? " disabled" : "") + ">" + label + "</button>" +
        (!gate.ready && n ? ' <span class="det">' + H("Apply opens once both lights above are green or grey.") + "</span>" : "");
    }
    return out + "</div>";
    function applyGate() {   // what Apply waits on: the room and backup a file tool needs, the backup a Plex tool takes
      const g = FILE_TOOLS[name] ? readiness(name, u.key, picked.length ? picked : rows)  // (nothing ticked yet: the room all of them would take)
        : PLEX_TOOLS[name] ? { ready: true, html: "", label: (ST.plex_backup || {}).label || "backup", backup: plexBackupText() } : { ready: true, html: "", label: "backup" };
      return g;
    }
  }
  /** @param {string} name @param {Row} r @param {Row} off */
  function toolCheck(name, r, off) {
    return '<input type="checkbox" data-act="tool-sel" data-tool="' + name + '" data-id="' + esc(r.id) + '"' + (toolPicks(name).sel[r.id] && !off ? " checked" : "") + (off ? " disabled" : "") + ' aria-label="' + esc(r.title) + '">';
  }
  /** @param {string} name @param {Row} t */
  function toolRows(name, t) {
    const sc = t.scan;
    return sc && String(sc.library) === String(toolPicks(name).key) ? sc : null;
  }
  let MERGE_FIELD = /** @type {{row: string|undefined, id: string|undefined}|null} */ (null);  // the one chip opened: {row, id}
  // the records of one film side by side, on the comparison card: the one kept and the ones folded into it, as Sync
  // Libraries shows two servers' records — the poster, the fields each has, its files. The folded records' edits are lost.
  // The records keep their places (the tool's pick on the left); the frame and the arrow say which is kept — the tool's
  // pick, or the one chosen with the arrow (sent with Apply as keep_key)
  /** @type {Row} */
  const SWAP_KEYS = {  // what the arrow goes round, per tool that has one: the keys of a row's sides, the tool's pick first
    /** @param {Row} r */
    merge: function (r) { return [r.keep.key].concat((r.others || []).map(function (/** @type {Row} */ o) { return o.key; })); },
    /** @param {Row} r */
    versions: function (r) { return [r.keep.path].concat((r.extras || []).map(function (/** @type {Row} */ x) { return x.path; })); },
    sync: function () { return ["", "flip"]; },
    audiobooks: function () { return ["", "flip"]; },  // (the book's conflicts won as the library's choice says, or by the other side)  // (the item synced the way the library's choice says, or the other way round)
    /** @param {Row} r */
    split: function (r) { return [r.stays].concat((r.groups || []).map(function (/** @type {Row} */ g) { return g.key; }).filter(function (/** @type {number} */ k) { return k !== r.stays; })); } };  // (which film's files stay on the record)
  // what merging does to each file, on its chip: the kept record's own files stay, the others' come over as its versions
  /** @param {string} f @param {string} how */
  function mergeFileKept(f, how) {
    return how === "gains" ? H("This file isn’t attached to this item yet: it will be transferred over, as a version of the record kept.") : H("This is the existing file of the record kept: it will be kept.");
  }
  function mergeFileLost() { return H("This file will be transferred over to the record kept, as a version of it. The file itself isn’t touched; this record’s own metadata goes."); }
  /** @param {Row} r */
  function mergeCard(r) {
    let all = [r.keep].concat(r.others || []); const chosen = toolPicks("merge").keep[r.id] || r.keep.key;
    // the files by name — or by their whole path where two records' files share a name (a link or a copy in another folder)
    const names = all.reduce(function (a, x) { return a.concat(x.files || []); }, []), clash = names.some(function (/** @type {Row} */ f, /** @type {number} */ k) { return names.indexOf(f) !== k; });
    if (clash) all = all.map(function (x) { return Object.assign({}, x, { files: x.paths || x.files }); });
    const keep = all.filter(function (x) { return String(x.key) === String(chosen); })[0] || all[0], others = all.filter(function (x) { return x !== keep; }), kinds = r.kinds || [];
    const files = [keep].concat(others).reduce(function (a, x) { return a.concat(x.files || []); }, []).filter(function (/** @type {string} */ f, /** @type {number} */ k, /** @type {string[]} */ a) { return a.indexOf(f) === k; }), fidx = /** @type {Row} */ ({});
    files.forEach(function (/** @type {string} */ f, /** @type {number} */ k) { fidx[f] = k + 1; });
    const act = 'data-act="merge-field" data-id="' + esc(r.id) + '"', openId = MERGE_FIELD && MERGE_FIELD.row === r.id ? MERGE_FIELD.id : null;
    const otherFiles = others.reduce(function (a, x) { return a.concat(x.files || []); }, []);
    // the one kept shows the files it gains (greyed); one folded in is greyed inside (its files become the kept one's
    // versions; its own edits, poster and collections go)
    /** @param {Row} x */
    const side = function (x) {
      if (x === keep) return { rk: x.key, kind: "keep", label: T("Metadata kept"), body: syncSide(Object.assign({}, x, { own: true, gains: otherFiles.filter(function (/** @type {Row} */ f) { return (x.files || []).indexOf(f) < 0; }) }), others[0] || null, "", true, kinds, act, openId, null, fidx, otherFiles, mergeFileKept, true) };
      return { rk: x.key, kind: "drop", label: T("Metadata lost"), body: syncSide(x, keep, "", false, kinds, act, openId, null, fidx, keep.files || [], mergeFileLost, true) };
    };
    /** @type {Row[]} */ const checks = [{ id: "why", issue: r.why, label: r.why === "file" ? T("The same file") : r.why === "matched" ? T("Same match") : T("Named alike"),
      text: r.why === "file" ? H("The two records hold the very same file — a link, or a copy with the same size and running time.") : r.why === "matched" ? H("Plex matched both records to the same film or show; their running times agree, and they’re the same edition.") : H("Unmatched, their files are named for the same title and year, and their running times agree.") }];
    if (kinds.filter(function (/** @type {string} */ k) { return k !== "match"; }).length) checks.push({ id: "lost", status: "info", label: T("Edits lost"), text: H("A folded record has edits, a poster or collections of its own: Plex keeps only the kept record’s. Open the chips to see what goes.") });
    if ((r.linked || []).length) checks.push({ id: "linked", status: "info", label: T("Linked file"), text: H("{files}: a link (a hard link or symlink). Merging records whose files are links is risky where folders are synced — the other site holds copies, not links, and a merge there would go differently. Make each a file of its own first (Unlink Files) and let every synced library catch up.", { files: r.linked.map(function (/** @type {Row} */ l) { return l.name; }).join(", ") }) });
    /** @type {Row} */
    const pathOf = {};  // (a file's whole path, for the list under the card)
    all.forEach(function (x) { (x.files || []).forEach(function (/** @type {string} */ f, /** @type {string} */ i) { pathOf[f] = (x.paths || [])[i] || f; }); });
    return { checks: checks, left: [side(all[0])], right: all.slice(1).map(side), files: files.map(function (/** @type {string} */ f) { return pathOf[f] || f; }),
      swap: 'data-act="tool-swap" data-tool="merge" data-id="' + esc(r.id) + '"', swapTitle: T("Keep the other record’s metadata instead") };
  }
  // ---- Upgrade Agents (tools/agents.py): a title still matched by one of Plex's older agents, beside the entry of Plex's
  // own agent it becomes — found by the id its old match names it by, never by its name. The record as it is on the left,
  // as it will be on the right (its match and description the entry's; what you edited stays, put back if the match
  // changes it); a row whose entry isn't sure — not looked up yet, none or several found, none under its id, the year
  // apart — is held (red), as the server holds it (Tool.mark_stops)
  let AGENTS_FIELD = /** @type {{row: string|undefined, id: string|undefined}|null} */ (null);  // the one chip opened: {row, id}
  // an older agent's name, by its id (com.plexapp.agents.<id>); any other shows its own id
  /** @type {Row} */
  const AGENT_NAMES = { imdb: N("Plex Movie (Legacy)"), themoviedb: N("The Movie Database (Legacy)"), thetvdb: N("TheTVDB (Legacy)"),
    thetvdbdvdorder: N("TheTVDB DVD order (Legacy)"), hama: N("HAMA"), xbmcnfo: N("XBMCnfoMoviesImporter"), xbmcnfotv: N("XBMCnfoTVImporter"),
    lastfm: N("Last.fm (Legacy)"), plexmusic: N("Plex Music (Legacy)") };
  /** @type {Record<string, string>} */
  const AGENT_OF_SITE = { imdb: "imdb", tmdb: "themoviedb", tvdb: "thetvdb" };  // (the site's built-in older agent: Match Declared Ids' fallback)
  /** @type {Record<string, string>} */
  const AGENT_SITES = { imdb: "IMDb", tmdb: "TMDB", tvdb: "TheTVDB" };
  /** @type {Row} */
  const AGENT_HOLDS = {
    music: { label: N("Music: not matched here"), text: N("An older music agent named this artist by its name or a Gracenote id, and Plex’s own music agent doesn’t list either, so nothing can confirm which of its entries the artist is: it isn’t matched again here, and stays on its old match, which keeps working.") },
    noid: { label: N("No id Plex knows"), text: N("This title’s old match names it by an id Plex’s own agent doesn’t list (an AniDB id, say, or an agent’s own), so there’s nothing to match it again by. It stays on its old match, which keeps working. Match it by hand in Plex (Fix Match), or ignore it on Plex Checks.") },
    looking: { label: N("Not looked up yet"), text: N("What this title becomes with Plex’s own agent is still being looked up: a search and an entry read per title, in the background. It can be ticked once that’s in.") },
    none: { label: N("No Plex entry found"), text: N("Plex’s own agent found nothing for this title, by its id or by its name: it stays on its old match, which keeps working. If you know the entry, match it by hand in Plex (Fix Match); else ignore it on Plex Checks, and it’s no longer counted.") },
    ids: { label: N("No Plex entry under its id"), text: N("Plex’s own agent found entries by this title’s name, but none that Plex lists under the id its old match names it by — so none is surely the same title, and it isn’t matched to a guess. It stays on its old match, which keeps working. If one of them is right, match it by hand in Plex (Fix Match); else ignore it on Plex Checks.") },
    many: { label: N("Several Plex entries"), text: N("Plex lists more than one entry under this title’s id, so which one it should become can’t be told. It stays on its old match; match it by hand in Plex (Fix Match) to the right one.") },
    year: { label: N("Year differs"), text: N("The entry Plex lists under this title’s id is of another year than the record, by more than one: it may be another release or another work. It stays on its old match; if the entry is right, match it by hand in Plex (Fix Match).") },
    declared: { label: N("Its name declares another id"), text: N("This title’s folder or file name declares another id of the same site than its old match names it by, so matching it again by the old id would keep a match its name says is wrong. <a href=\"/declared\" data-nav>Match Declared Ids</a> matches it to the id declared.") },
    error: { label: N("Couldn’t be looked up"), text: N("Plex, or Plex’s metadata service, couldn’t be asked what this title becomes. It’s tried again in a few minutes.") } };
  // Match Declared Ids (tools/declared.py): the same card, of a title whose name declares an id its match isn't — what
  // holds one said in its own words (no old match stands behind it)
  /** @type {Row} */
  const DECLARED_HOLDS = {
    looking: { label: N("Not looked up yet"), text: N("What the id this title’s name declares is matched to is still being looked up: a search and an entry read per title, in the background. It can be ticked once that’s in.") },
    none: { label: N("Nothing to match it by"), text: N("Plex’s own agent has no entry under the id declared, and no older agent matches this kind of title by that site’s id (a film by its IMDb or TMDB id, a show by its TheTVDB or TMDB id). It’s left as it is: match it by hand in Plex (Fix Match), or ignore it on Plex Checks.") },
    many: { label: N("Several Plex entries"), text: N("Plex lists more than one entry under the id declared, so which one it should become can’t be told. It’s left as it is; match it by hand in Plex (Fix Match) to the right one.") },
    year: { label: N("Year differs"), text: N("The entry Plex lists under the id declared is of another year than the record, by more than one: the id in the name may be mistyped. It’s left as it is; if the entry is right, match it by hand in Plex (Fix Match).") },
    clash: { label: N("Its files declare two ids"), text: N("This title’s files declare different ids of the same site in their names, so which one it is can’t be told. It’s left as it is: nothing is renamed here.") },
    error: { label: N("Couldn’t be looked up"), text: N("Plex, or Plex’s metadata service, couldn’t be asked what this title becomes. It’s tried again in a few minutes.") } };
  DECLARED_HOLDS.ids = DECLARED_HOLDS.none;
  /** An older agent's name, by its id: its own where it's known, else the id. @param {string} id */
  function agentName(id) { return AGENT_NAMES[id] ? T(AGENT_NAMES[id]) : id; }
  /** What holds a row, said: the hold's text — an artist's with how Plex matches it again itself, a lookup that failed with why.
   * @param {any} r @param {{text: string}} hold */
  function agentHoldText(r, hold) {
    if (r.hold === "music") return H(hold.text) + " " + howtoH("plex.music_agent", { agent: T("Plex Music") });
    return H(hold.text) + (r.hold === "error" && r.why ? '<div class="det">' + esc(msg(r.why)) + "</div>" : "");
  }
  /** How a row's old match names it: by a site's id, by an id of no site Plex's own agent knows, or (an artist) by its name
   * or a Gracenote id. @param {any} r @param {string} agent @param {string} site */
  function agentOldText(r, agent, site) {
    if (r.issues[0] === "music") return H("Matched by {agent}, an older music agent, which names the artist by its name or a Gracenote id ({id}).", { agent: agent, id: r.old_id });
    return r.site ? H("Matched by {agent}, which names it by its {site} id, {id}.", { agent: agent, site: site, id: r.old_id })
      : H("Matched by {agent}, by an id that names no site Plex’s own agent knows ({id}).", { agent: agent, id: r.old_id });
  }
  /** A row's "Old agent" chip: the agent that matched it, and the id it names it by — at a site, or none Plex's own agent knows.
   * @param {any} r @param {string} agent @param {string} site @returns {Row} */
  function agentOld(r, agent, site) {
    return { id: "old", issue: r.issues[0], label: T("Old agent"),
      text: agentOldText(r, agent, site) + " " + H("Plex no longer updates such a match, a plain Refresh Metadata keeps it, and no other server’s match equals it.") };
  }
  /** A row's record as it will be: the entry's match, title, year and description — but a field you edited stays yours,
   * its poster too. @param {any} now @param {any} to @param {string[]} locked @param {string[]} art */
  function agentsAfter(now, to, locked, art) {
    /** @param {string} f */
    const mine = function (f) { return locked.indexOf(f) >= 0; };
    return Object.assign({}, now, { guid: to.guid, matched: true, type: to.type || now.type, year: mine("year") ? now.year : to.year,
      label: mine("title") ? now.label : to.title || now.label, summary_text: mine("summary") || to.legacy ? now.summary_text : to.summary || "", entry: art.length || to.legacy ? "" : to.guid });
  }
  /** @param {Row} r @param {string} [tool] */
  function agentsCard(r, tool) {
    const named = tool === "declared", toLabel = named ? T("As its name declares") : T("With Plex’s own agent");
    const act = 'data-act="agents-field" data-tool="' + (tool || "agents") + '" data-id="' + esc(r.id) + '"', openId = AGENTS_FIELD && AGENTS_FIELD.row === r.id ? AGENTS_FIELD.id : null;
    const kinds = ["match", "edits"], now = Object.assign({}, r.now, { files: [] }), to = r.to, locked = r.now.locked || [], art = r.now.art || [];
    const site = AGENT_SITES[r.site] || r.site, agent = agentName(named ? AGENT_OF_SITE[r.site] || r.site : r.agent || AGENT_OF_SITE[r.site] || "");
    /** @type {Row[]} */ const checks = [!named ? agentOld(r, agent, site)
      : r.issues[0] === "unmatched" ? { id: "named", issue: "unmatched", label: T("No match"),
        text: H("Its name declares the {site} id {id}, but Plex matched it to nothing.", { site: site, id: r.old_id }) }
      : { id: "named", issue: "differs", label: T("Other id matched"),
        text: H("Its name declares the {site} id {id}, but it’s matched to an entry whose {site} id is {has}: Plex matched it by its name, to another title.", { site: site, id: r.old_id, has: r.has }) }];
    const holds = named ? DECLARED_HOLDS : AGENT_HOLDS, hold = r.hold ? holds[r.hold] || holds.error : null;
    // (what holds it is said only on a row with something to do: its agent's switch on — as every block, cmpBlocks)
    if (hold && toolLive(tool || "agents", r.library, r)) checks.push({ id: "hold", status: "fail", label: T(hold.label), text: agentHoldText(r, hold) });
    if (to && (locked.length || art.length)) checks.push({ id: "kept", status: "info", label: T("Your edits kept"),
      text: H("What you edited on this title stays: the fields Plex has locked, and a poster or background you chose. Once matched, the record is read back, and any of them the match changed is put back as it was.") });
    if (to && to.legacy) checks.push({ id: "legacy", status: "info", label: T("Older agent"),
      text: H("Plex’s own agent has no entry under this id, so the title is matched with {agent} instead, by the id itself. If this server no longer has that agent, Plex won’t take the match: it’s then said as failed, and the record left as it was.", { agent: agent }) });
    const after = to ? agentsAfter(now, to, locked, art) : null;
    // its files, numbered on both sides as on every card (grey: nothing happens to them)
    const root = libRoot(), files = (r.now.paths || []).map(function (/** @type {string} */ f, /** @type {number} */ k) {
      return { id: "f" + (k + 1), pair: "f" + (k + 1), status: "grey", label: T("File {n}", { n: k + 1 }), text: H("The file isn’t touched: only its Plex record’s match changes."), lines: ['<span class="mono">' + esc(shownPath(f, root)) + "</span>"] };
    });
    return { checks: checks,
      left: [{ rk: r.rk, kind: "drop", label: T("Its match now"), body: syncSide(now, null, "", false, kinds, act, openId, null, null, null, null, true), checks: files }],
      right: [after ? { kind: "keep", label: toLabel, body: syncSide(after, null, "", true, kinds, act, openId, null, null, null, null, true), checks: files }
        : { kind: "keep", label: toLabel, poster: "", noPoster: T("No entry to show"), what: '<span class="muted">' + (r.hold === "looking" ? H("Being looked up…") : H("No entry it surely is")) + "</span>", lines: [], checks: [] }],
      files: r.now.paths || [] };
  }
  const AGENTS_HELP = N("Plex’s own agents — Plex Movie and Plex TV Series — have replaced the older ones: Plex Movie (Legacy), The Movie Database (Legacy) and TheTVDB (Legacy) get no more fixes, and TheTVDB no longer updates Plex; the other agents of Plex’s plug-in days, a third party’s such as HAMA or the XBMCnfo importers, are gone with them. Setting a library’s agent to Plex’s own changes only what’s added after: every title matched before keeps its old match, and a plain Refresh Metadata keeps it too. This finds those titles and matches each again with Plex’s own agent, as Fix Match does in Plex, one title at a time.<br><br>A title is never matched by its name. Its old match names it by an id — IMDb’s, TMDB’s or TheTVDB’s, whichever agent matched it — and it’s offered only the one entry that Plex itself lists under that same id, of the same year (a year either way). Plex’s own agent doesn’t have an entry for everything the older agents could match: with none under its id, several, the year apart, or an old match by an id Plex’s own agent doesn’t know (an AniDB id, say), the title is held — red, with why — and stays on its old match, which keeps working. Match such a title by hand in Plex, or ignore it on Plex Checks.<br><br>What you edited stays: once a title is matched, its record is read back, and a field you locked, a tag field, or a poster or background you chose that the match changed is put back as it was. The records are backed up first, and Revert puts each back with its old match. Only in a library whose agent is already Plex’s own, and only this server’s records: no file is touched.<br><br>Music is only listed. An artist matched by an older music agent (Last.fm, Plex Music (Legacy)) is named by its name or a Gracenote id, which Plex’s own music agent doesn’t list, so nothing can confirm which entry it is: it’s held, whatever the library’s agent, and Plex matches it again itself once the library’s agent is Plex Music.");
  function pageAgents() {
    return toolPage({ name: "agents", title: "Upgrade Agents", types: ["movie", "show", "artist"],
      help: AGENTS_HELP + "<br><br>" + H("Why: a title on an old match is one Plex has stopped looking after, and one that matches nothing else — a better file that replaces it can come in as a new, unwatched item, and the same title on a mirror or another media server is told by ids only Plex’s own agent lists for it."),
      /** @param {Row} sc */
      stale: function (sc) { return sc.rows.some(function (/** @type {Row} */ r) { return !r.now || r.agent == null; }); },
      /** @param {Row} sc */
      read: function (sc) { return sc.records == null ? null : { n: sc.records, text: P(sc.records, "{n} record read", "{n} records read", { n: fmtNum(sc.records) }) }; },
      empty: H("Every title is matched by Plex’s own agent, or not matched at all."),
      /** @param {Row} r */
      card: function (r) { return agentsCard(r); },
      /** @param {number} n */
      confirm: function (n) { return P(n, "Match {n} title again with Plex’s own agent? Its match and metadata become the entry’s; what you edited stays.", "Match {n} titles again with Plex’s own agent? Their matches and metadata become the entries’; what you edited stays.", { n: n }); },
      /** @param {Row} sc */
      applies: function (sc) {
        const m = sc.mirror;
        return { warn: false,
          does: H("Each ticked title is matched to the entry shown for it, with Plex’s own Fix Match; its record is then read back, and what you edited put back where the match changed it."),
          changes: H("Only this server’s Plex records. No file is touched, so the folder sync carries nothing.") +
            (m ? " " + H("{name}’s Plex keeps its own matches: run Upgrade Agents there too, or let <a href=\"/sync\" data-nav>Sync Libraries</a> carry the matches across.", { name: m.name }) : "") };
      } });
  }
  const MERGE_HELP = N("Plex can hold the same film on two records — one added before the other was matched, a second copy in another folder — each with its own poster, edits and watched state. Plex’s own Merge turns them into versions of one record, keeping the record’s metadata; this finds them for you. Records are the same film when they hold the very same file (a link or a copy in another folder: the same size and running time), whatever each is matched to; or when they share a match or, unmatched, when their files are named for the same title and year — and their running times agree (4% or 30 seconds, whichever is more: a different frame rate or cut of the credits; two films that merely share a title and year differ by more), and they’re the same edition (a Director’s Cut and the theatrical cut are two records on purpose), unless their files are the very same file. The record kept is the one with the most edited fields, then the most files, then the oldest. No file is touched, so a mirror isn’t affected.");
  function pageMerge() {
    return toolPage({ name: "merge", title: "Merge Duplicate Plex Records", types: ["movie", "show"],
      help: MERGE_HELP + "<br><br>" + H("Why: a film added twice — a copy in another folder, a file re-added, one matched after the other — is two records in Plex: twice in every list, two posters, and watched on one but not the other. Merging makes them one record with two versions, as Plex offers for a single pair; this finds them all. Only this server’s records: no file is touched, so a mirror isn’t affected — its own duplicates are merged there."),
      /** @param {Row} sc */
      stale: function (sc) { return !("mirror" in sc) || sc.rows.some(function (/** @type {Row} */ r) { return !r.keep || !r.keep.fields; }); },  // (no mirror said: from before the box before Apply)
      /** @param {Row} sc */
      read: function (sc) { return sc.records == null ? null : { n: sc.records, text: P(sc.records, "{n} record read", "{n} records read", { n: fmtNum(sc.records) }) }; },
      /** @param {Row} r */
      units: function (r) { return 1 + (r.others || []).length; },  // (a film's every record: none of them passes)
      empty: H("Every film is on one record."),
      /** @param {Row} r */
      card: function (r) { return mergeCard(r); },
      /** @param {number} n */
      confirm: function (n) { return P(n, "Merge the records of {n} film in Plex? Their metadata becomes the kept record’s.", "Merge the records of {n} films in Plex? Their metadata becomes the kept record’s.", { n: n }); },
      /** @param {Row} sc */
      applies: function (sc) { return mergeApplies(sc); } });
  }
  // Merging is this server's Plex only: no file moves, so the folder sync carries nothing and a mirror keeps its own records.
  // Sync Libraries is how a mirror's records follow — when it can: only from the side whose edits win to the other, and only
  // with Versions grouped differently on. Said for the mirror there is (scan: tools mirrored()) and Sync Libraries' options
  // for this library.
  /** @param {Row} sc */
  function mergeApplies(sc) {
    const m = sc.mirror, on = toolEnabled("sync", sc.library); let there = "";
    let warn = false;
    if (m && m.how === "watched") {
      if (on.source === "mirror") {
        warn = true;
        there = H("<strong>{name}’s edits win</strong> in Sync Libraries, so it can’t carry a merge from here: the film stays a difference until it’s merged there too. Merge it on {name} instead (its own Merge Duplicates, or Plex), and <a href=\"/sync\" data-nav>Sync Libraries</a> then merges it here.", { name: m.name });
      } else if (on.grouping !== false) {
        there = H("{name}’s Plex keeps its own records. To merge them there too, use <a href=\"/sync\" data-nav>Sync Libraries</a>: scanned again, each merged film shows as one item here and several there, and applying it merges them on {name}.", { name: m.name });
      } else {
        there = H("{name}’s Plex keeps its own records. <a href=\"/sync\" data-nav>Sync Libraries</a> can merge them there too once “Versions grouped differently” is on for this library.", { name: m.name });
      }
    } else if (m) {
      there = H("{name} looks like a mirror of these files, but it isn’t chosen as this library’s mirror: its Plex keeps its own records. Run Merge Duplicates there too, or choose it on the <a href=\"/mirrors\" data-nav>Mirror page</a>.", { name: m.name });
    }
    return { warn: warn,
      does: H("Each ticked film’s records become one, with Plex’s own Merge: the kept record’s metadata stays, and the others’ files become its versions."),
      changes: H("Only this server’s Plex records. No file is touched, so the folder sync carries nothing.") + (there ? " " + there : "") };  // (the backup: the Plex records', from the gate)
  }
  // ---- Split Apart (tools/split.py): a film's record holding files named for different films, as it is and as it'll be
  // after: its files grouped by the film each is named for — one film's files stay together — the group that stays on the
  // record (the tool's pick, or the one the arrow chooses: sent with Apply as keep_key) and each other group on a new
  // record of its own.
  const SPLIT_HELP = N("A film’s Plex record can end up holding another film’s file — a version merged into the wrong record, or two files Plex matched alike: the wrong poster and metadata over one of them, and Merge Duplicates and Sync Libraries stopped on it (Plex Checks: Dissimilar file versions). This finds them: films’ records whose files are named for different titles or years.<br><br>Each card shows the record as it is, and as it will be: its files grouped by the film each is named for. Files of the same film stay together, so only the films that differ are split off. One film’s files stay on this record, with its edits, poster and watched state: the film whose name matches the record’s, or the one you choose with the arrow. Each other film’s files go to a new record of their own, matched afresh by Plex.<br><br>The record is backed up first. Plex’s own Split Apart is used, then each film’s files are joined on one record again; if Plex leaves this record on another film’s file, its metadata is moved to the kept film’s record from the backup (watched state can’t move). The library is read back until each film is on a record of its own; Revert joins them all again and puts the record’s metadata back. If the files are right — one film named in two languages, say — ignore it here or on Plex Checks. Only this server’s records: no file is touched.");
  function pageSplit() {
    return toolPage({ name: "split", title: "Split Apart", types: ["movie"],
      help: SPLIT_HELP,
      /** @param {Row} sc */
      stale: function (sc) { return sc.rows.some(function (/** @type {Row} */ r) { return !r.groups || !r.stays || !r.paths; }); },
      /** @param {Row} sc */
      read: function (sc) { return sc.records == null ? null : { n: sc.records, text: P(sc.records, "{n} record read", "{n} records read", { n: fmtNum(sc.records) }) }; },
      empty: H("No film’s record holds files named for different films."),
      /** @param {Row} r */
      card: function (r) { return splitCard(r); },
      /** @param {number} n */
      confirm: function (n) { return P(n, "Split {n} record apart in Plex, as its card shows?", "Split {n} records apart in Plex, as their cards show?", { n: n }); },
      /** @param {Row} sc */
      applies: function (sc) {
        const m = sc.mirror;
        return { warn: false,
          does: H("Each ticked record keeps the files of the film its card shows staying, with its edits, poster and watched state; each other film’s files go to a new record of their own (Plex’s own Split Apart, then its Merge for files of one film). Then the library is read back until each film is on a record of its own."),
          changes: H("Only this server’s Plex records. No file is touched, so the folder sync carries nothing.") +
            (m ? " " + H("{name}’s Plex keeps its own records: split them there too, or let <a href=\"/sync\" data-nav>Sync Libraries</a> carry the grouping across.", { name: m.name }) : "") };
      } });
  }
  /** @param {Row} r */
  function splitCard(r) {
    const paths = r.paths || [], groups = r.groups || [];
    const keepKey = toolPicks("split").keep[r.id] || r.stays;
    const kept = groups.filter(function (/** @type {Row} */ g) { return g.key === keepKey; })[0] || groups[0] || { key: "", film: "", files: [] };
    const split = groups.filter(function (/** @type {string} */ g) { return g !== kept; });
    /** @param {Row} p */
    const name = function (p) { return String(p).split("/").pop(); };
    /** @param {Row} p */
    const where = function (p) {
      if (kept.files.indexOf(p) >= 0) return H("Named for {film}: it stays on this record.", { film: kept.film });
      const k = split.findIndex(function (/** @type {Row} */ g) { return g.files.indexOf(p) >= 0; });
      return H("Named for {film}: it goes to new record {n}.", { film: (split[k] || {}).film || "", n: k + 1 });
    };
    /** @param {Row} p @param {string} text */
    const fileChip = function (p, text) { const k = paths.indexOf(p); return { id: "f" + k, pair: "file" + k, status: "grey", label: T("File {n}", { n: k + 1 }), lines: ['<span class="mono">' + esc(name(p)) + "</span>"], text: text }; };
    /** @param {Row} g */
    const fileLines = function (g) { return g.files.map(function (/** @type {Row} */ p) { return '<span class="mono">' + esc(name(p)) + "</span>"; }); };
    const now = { kind: "drop", label: T("This record now"), poster: r.poster, what: esc(r.title),
      lines: [esc(P(paths.length, "{n} file on one record", "{n} files on one record", { n: fmtNum(paths.length) }))],
      checks: paths.map(function (/** @type {Row} */ p) { return fileChip(p, where(p)); }) };
    const stays = { kind: "keep", label: T("Stays on this record"), poster: r.poster, what: esc(kept.film), lines: fileLines(kept),
      checks: kept.files.map(function (/** @type {Row} */ p) { return fileChip(p, H("This file stays on this record, with its edits, poster and watched state.")); }) };
    const goes = split.map(function (/** @type {Row} */ g, /** @type {number} */ k) {
      return { kind: "keep", label: T("New record {n}", { n: k + 1 }), poster: "", noPoster: T("Matched by Plex"), what: esc(g.film), lines: fileLines(g),
        checks: g.files.map(function (/** @type {Row} */ p) { return fileChip(p, g.files.length > 1
          ? H("This file goes to new record {n} with the other {film} files, matched afresh by Plex.", { n: k + 1, film: g.film })
          : H("This file goes to new record {n}, a record of its own, matched afresh by Plex.", { n: k + 1 })); }) };
    });
    /** @type {Row[]} */ const checks = [{ id: "issue", issue: "named", label: T("Files of different films"),
      text: H("This record holds files named for {n} different films: {films}. A version added to the wrong record, most likely.", { n: fmtNum(groups.length), films: groups.map(function (/** @type {Row} */ g) { return g.film; }).join("; ") }) }];
    return { checks: checks, left: [now], right: [stays].concat(goes), files: paths,
      swap: groups.length > 1 ? 'data-act="tool-swap" data-tool="split" data-id="' + esc(r.id) + '"' : "", swapTitle: T("Keep another film’s files on this record"),
      notes: [{ status: "info", html: H("Plex’s Split Apart makes a record of every file, then the files of one film are joined again. If Plex leaves this record on another film’s file, its metadata is moved to {film}’s record from the backup; its watched state can’t move.", { film: kept.film }) }] };
  }
  const VERSIONS_HELP = N("One Plex record can hold the same file twice — a copy that slipped in, or a second path to one file (a link). This finds them: versions of one record with the same running time and size. It also finds the copies Plex doesn’t list at all — a second path to a listed file, or an identical copy of one (the same size and bytes at both ends): Plex’s scanner skips a file it already has under another path, so these only show on disk, taking space and getting cached and optimized twice. The copy kept is the one in a folder of its own, then the newest, then the first Plex lists — or the one you choose with the arrow between them; the others are set aside in the library’s own trash folder (on the same dataset: no copying) and Plex asked to scan. They’re deleted for good only once Plex here no longer lists them — and, with a mirror, once its Plex no longer does either (the synced folder carries the change there) — then after the hold below. Until then, each can be put back.<br><br><strong>Run <a href=\"/merge\" data-nav>Merge Duplicates</a> first.</strong> A film on two records isn’t one item holding its file twice yet: merging makes its files versions of one record, and only then can this tell an extra copy for sure. Rows whose record is still to be merged are marked in red. A copy that’s the only file of a Plex record here would take the record with it (its metadata and watched state): it’s marked Record destroyed, in red, and can’t be ticked until Merge Duplicates has made it a version of the record kept. One that’s the only file of a record on the mirror — where the synced folder carries the deletion — is marked Record destroyed there, in grey: it can still be done, and that record goes; merge the records there first to keep it.");
  // Duplicate Versions' rows, on the comparison card: the file kept and the files deleted, as Merge Duplicates shows a
  // film's records. Which is kept is the tool's pick (a folder of its own, then the newest) or the one chosen with the
  // arrow (sent with Apply as keep_key: its path). A file on a Plex record shows the record's poster; one on none (a copy
  // Plex doesn't list), a grey one. Each deleted file says what deleting it does to a Plex record: red when it destroys
  // one here (its record's only file — merge the records first; the row can't be ticked), grey when it destroys one on
  // the mirror (the synced folder carries the deletion there: worth knowing, and it doesn't stop the row).
  /** @param {Row} r @param {Row} sc */
  function versionsCard(r, sc) {
    const mname = (sc.mirror || {}).name || "";
    const all = [r.keep].concat(r.extras || []), chosen = toolPicks("versions").keep[r.id] || r.keep.path;
    const keep = all.filter(function (x) { return x.path === chosen; })[0] || r.keep;
    // what deleting each file does with this one kept: as the scan found it for each choice (ending), else the row's own
    const ending = (r.ending || {})[keep.path], endsHere = function (/** @type {Row} */ x) { return ending ? (ending.here || []).indexOf(x.path) >= 0 : !!x.ends_record; };
    /** @param {Row} x */
    const endsThere = function (x) { return ending ? (ending.there || []).indexOf(x.path) >= 0 : !!x.ends_record_there; };
    /** @param {Row} x */
    const linked = function (x) { return x !== keep && (keep.ino ? keep.ino === x.ino : !!x.linked); };
    const gone = all.filter(function (x) { return x !== keep; }), here = gone.filter(endsHere), there = gone.filter(endsThere);
    /** @param {Row} f @param {number} k */
    const side = function (f, k) {
      const kept = f === keep, onRecord = !f.unlisted;
      /** @type {Row[]} */ const checks = [{ id: "path", pair: "file", status: "grey", label: T("File {n}", { n: k + 1 }), lines: ['<span class="mono">' + esc(shownPath(f.path || f.name, libRoot())) + "</span>"],
        text: kept ? H("This is the existing file: it will be kept, where it is.") : H("This copy will be set aside in the library’s trash folder, and deleted for good after the hold; it can be put back until then.") }];
      if (!kept && endsHere(f)) checks.push({ id: "ends", status: "fail", label: T("Record destroyed"), text: H("This is the only file of its Plex record here: deleting it would remove the record, with its metadata and watched state. Merge the records first, so it’s a version of the record kept.") });
      // the mirror, on every side, paired: Record destroyed there in place of Listed there too, where it would be
      if (!kept && endsThere(f)) checks.push({ id: "there", pair: "mirror", status: "info", label: T("Record destroyed on {name}", { name: mname }), text: H("On {name}, this is the only file of its Plex record: the synced folder carries the deletion there, and the record goes with its metadata and watched state.", { name: mname }) });
      else if (f.there !== undefined && f.there !== null) checks.push(f.there
        ? { id: "there", pair: "mirror", status: "info", label: T("Listed on {name} too", { name: mname }), text: kept ? H("Its Plex lists this file too: it stays there, as here.") : H("Its synced folder carries the change: the copy goes there as well, and is deleted here only once its Plex no longer lists it.") }
        : { id: "there", pair: "mirror", status: "pass", label: T("Not listed on {name}", { name: mname }), text: kept ? H("Its Plex doesn’t list this file.") : H("Its Plex doesn’t list this copy: the deletion needn’t wait for it.") });
      if (!kept && linked(f)) checks.push({ id: "linked", status: "info", label: T("A link to the kept file"), text: H("A second path to the very same file: setting it aside frees nothing, but leaves the file where Plex has it and nowhere else.") });
      if (f.unlisted) checks.push({ id: "unlisted", status: "info", label: T("Not in Plex"), text: H("Plex skips a file it already has under another path: this one is only on disk, taking space and getting cached and optimized twice.") });
      return { kind: kept ? "keep" : "drop", label: kept ? T("This file kept") : T("This file deleted"), poster: onRecord ? r.poster : "", noPoster: T("Not on a Plex record"),
        what: onRecord ? esc(r.title) : '<span class="muted">' + H("No Plex record") + "</span>", lines: [esc(f.folder === "." ? T("the library folder") : f.folder) + " · " + fmtBytes(f.size)], checks: checks };
    };
    /** @type {Row[]} */ const checks = [r.unlisted
      ? { id: "issue", issue: "unlisted", label: T("Copy on disk"), text: H("A file in the library folder Plex doesn’t list, holding the same bytes as one it does: set aside with the record untouched.") }
      : { id: "issue", issue: "versions", label: T("Same file twice"), text: H("The record holds this file as two versions — the same size and running time, the same bytes at both ends: the extra copy set aside, and Plex asked to let go of it.") }];
    if (r.mirror_error) checks.push({ id: "mirror", status: "info", label: T("{name} not read", { name: mname }), text: esc(r.mirror_error) });
    const notes = [];
    if (here.length) notes.push({ status: "fail", cls: "vsblocked", html: H("Record destroyed: deleting it would destroy its Plex record here, whose only file it is. Merge the records first with <a href=\"/merge\" data-nav>Merge Duplicates</a>, so it’s a version of the record kept; then it can be deleted.") });
    if (there.length) notes.push({ status: "info", cls: "vsthere", html: H("Record destroyed on {name}: there it’s the only file of its Plex record, and the synced folder carries the deletion, so that record goes with its metadata and watched state. To keep it, merge the records there first (<a href=\"/merge\" data-nav>Merge Duplicates</a> on {name}, or Sync Libraries).", { name: mname }) });
    return { checks: checks, left: [side(all[0], 0)], right: all.slice(1).map(function (f, k) { return side(f, k + 1); }), notes: notes,
      files: all.map(function (f) { return f.path || f.name; }),
      swap: 'data-act="tool-swap" data-tool="versions" data-id="' + esc(r.id) + '"', swapTitle: T("Keep the other file instead") };
  }
  function trashList() {
    const tr = ST.trash || { items: [] }, items = tr.items || [];
    if (!items.length) return "";
    /** @param {Row} e */
    const state = function (e) {
      const mname = mirrorName(e.library);
      const here = e.here ? badge("pass", T("Gone from Plex")) : badge("info", T("Plex still lists it"));
      const there = e.there === null || e.there === undefined ? "" : " " + (e.there ? badge("pass", T("Gone from {name}", { name: mname })) : badge("info", T("{name} still lists it", { name: mname })));
      // when it goes for good: once every Plex has let go, the hold; until then, the hold hasn't started
      const when = '<div class="det">' + (e.clear_at ? H("Deleted for good {when}", { when: fmtWhen(e.clear_at + tr.hold_days * 86400) }) : H("Its {n} days start once Plex lets go of it.", { n: tr.hold_days })) + "</div>";
      return here + there + (e.stuck ? " " + badge("warn", T("Held: not deleted after {n} days", { n: 14 })) : "") + when + (e.error ? '<div class="det bad">' + esc(e.error) + "</div>" : "") + (e.note ? '<div class="det muted">' + esc(e.note) + "</div>" : "");
    };
    const act = /** @param {Row} e @param {string} a @param {string} label @param {boolean} [pri] */ function (e, a, label, pri) { return '<button class="btn sm' + (pri ? " pri" : "") + '" type="button" data-act="trash" data-trash="' + a + '" data-path="' + esc(e.path) + '">' + label + "</button> "; };
    return '<section class="card">' + heading(esc(T("Set Aside")), N("Files the tools have already taken out of the library: moved to its .plexcache-trash folder, where they’re the backup. Each waits until Plex no longer lists it (and the mirror’s Plex, where the library has one), then is kept for the backup length and deleted for good. One that Plex still lists after 14 days is said so on Health, and can then be deleted now. Until it goes, any file can be put back.")) +
      '<p class="help">' + H("Already moved out of the library, into its trash folder, as a backup. Each is deleted for good {n} days after every Plex has let go of it (the backup length in <a href=\"/system#prefs\" data-nav>System → Preferences</a>); until then, Put Back returns it.", { n: tr.hold_days }) + "</p>" +
      '<div class="tbl-wrap"><table class="tbl"><thead><tr><th scope="col">' + H("File") + '</th><th scope="col">' + H("Now") + '</th><th scope="col"><span class="sr-only">' + H("Actions") + '</span></th></tr></thead><tbody>' +
      items.map(function (/** @type {Row} */ e) {
        return "<tr><td>" + esc(e.title) + '<div class="det mono">' + esc(e.path.split("/").pop()) + '</div><div class="det">' + esc(msg(e.why)) + " · " + fmtWhen(e.at) + "</div></td><td>" + state(e) + "</td><td>" +
          act(e, "restore", H("Put Back")) + (e.stuck ? act(e, "purge", H("Delete Now")) : "") + "</td></tr>";  // (Delete Now only once it's held: said on Health)
      }).join("") + "</tbody></table></div></section>";
  }
  function pageVersions() {
    return toolPage({ name: "versions", title: "Duplicate Versions",
      help: VERSIONS_HELP + "<br><br>" + H("Why: a second copy of the same file on one record — a copy that slipped in, a file linked twice — takes space, is cached and optimized twice, and shows as two versions that are one. This sets the extra copy aside, and deletes it once every Plex has let go of it; nothing goes for good until then, and it can be put back. With a mirror, the synced folder carries the deletion there, so each copy says whether its Plex lists it."),
      /** @param {Row} sc */
      read: function (sc) { return sc.records == null ? null : { n: sc.records, text: P(sc.records, "{n} record read", "{n} records read", { n: fmtNum(sc.records) }) }; },
      /** @param {Row} sc */
      extra: function (sc) { return sc.frees ? [statChip("pass", T("{size} freed", { size: fmtBytes(sc.frees) }), T("What deleting every extra copy found frees."))] : []; },
      empty: H("No file is held twice."),
      /** @param {Row} r @param {Row} sc */
      card: function (r, sc) { return versionsCard(r, sc); },
      /** @param {number} n */
      confirm: function (n) { return P(n, "Set aside the extra copies of {n} item? Plex is asked to scan; they’re deleted for good after the hold, and can be put back until then.", "Set aside the extra copies of {n} items? Plex is asked to scan; they’re deleted for good after the hold, and can be put back until then.", { n: n }); },
      /** @param {Row} sc */
      applies: function (sc) {
        return { does: H("The extra copies of each ticked item are set aside in the library’s trash folder, and Plex asked to scan; each is deleted for good after the hold, and can be put back until then."),
          changes: H("Files in this library’s folders, and this server’s Plex records of them.") + (sc.mirror ? " " + H("{name} is watched: a file goes for good only once its Plex no longer lists it either.", { name: sc.mirror.name }) : "") };
      },
      after: function () { return trashList(); } });
  }
  const FOLDERS_HELP = N("Plex recommends each film in a folder of its own, named <code>Title (Year)</code> — with <code>{edition-…}</code> for an edition, and <code>{tmdb-…}</code> only when two films share a title and year. This moves loose files (in the library folder itself) into such folders, with their subtitles and artwork; with Clean Up, it also renames a film’s folder whose name doesn’t carry the title and year (a folder you named, with both in it, is left as it is).<br><br>Plex loses nothing: each file is first given its new path (a hard link — the same file, nothing copied), Plex asked to scan the new folder, the record it makes for it merged into the original (edits, poster and watched state kept), and only then the old path removed. With a mirror, the synced folder carries the change there and the same merge is done there once its Plex has the new path.");
  const UNLINK_HELP = N("A hard link is one file under two paths; a symlink is a path that points at another. Plex lists only one of two paths to the same bytes, so a linked copy never shows there. Syncthing can’t carry a hard link at all: the other site gets two whole, separate copies, and once either changes the two sites no longer hold the same thing. A symlink is carried as a link, and dangles on the other side when its target isn’t in the synced folder. This tool makes each linked file a file of its own under the same path — the bytes copied beside it and swapped in, the dates kept, so Plex and the folder sync see the same file. Once every site holds plain files, Merge Duplicates and Duplicate Versions can tidy the copies safely.");
  function pageFolders() {
    return toolPage({ name: "folders", title: "Organize Folders", types: ["movie", "artist"],
      help: FOLDERS_HELP + "<br><br>" + H("Why: Plex matches a film by its folder as much as by its file name, and a folder of its own is where subtitles, artwork and a second version belong. Films loose in the library folder are matched less reliably and tangle with each other; this gives each its own folder, named as Plex recommends, without Plex losing anything about it."),
      /** @param {Row} sc */
      read: function (sc) { return sc.records == null ? null : { n: sc.records, text: sc.books ? P(sc.records, "{n} book read", "{n} books read", { n: fmtNum(sc.records) }) : P(sc.records, "{n} record read", "{n} records read", { n: fmtNum(sc.records) }) }; },
      empty: H("Every film is in a folder of its own, and every book in its author’s."),
      // the comparison card, its direction fixed: the folder the film is in now, and the one it moves to, its files under
      /** @param {Row} r */
      card: function (r) {
        if (BOOK_ROWS[r.kind]) return bookCard(r);
        const media = r.moves.filter(function (/** @type {Row} */ m) { return m.media; }).length, side = r.moves.length - media;
        const from = r.kind === "loose" ? T("the library folder") : r.from_folder + "/";
        const tags = [{ id: "media", status: "grey", label: P(media, "{n} file", "{n} files", { n: media }), text: H("The film’s own files: moved with their dates, as hard links first — the same file, nothing copied.") }];
        if (side) tags.push({ id: "side", status: "grey", label: P(side, "{n} sidecar", "{n} sidecars", { n: side }), text: H("Its subtitles and artwork: they move with it.") });
        const issue = r.kind === "loose"
          ? { id: "kind", issue: "loose", label: T("Loose file"), text: H("A film in the library folder itself rather than in a folder of its own: Plex matches it less reliably, and its subtitles and artwork have nowhere to belong. It’s moved into a folder named as Plex recommends; its sidecars (subtitles, artwork) go with it.") }
          : { id: "kind", issue: "rename", label: T("Rename folder"), text: H("The film’s folder isn’t named for its title and year; it’s renamed as Plex recommends, everything in it moving along.") };
        return { checks: [],
          left: [{ kind: "drop", label: T("Original folder"), poster: r.poster, what: esc(r.title), lines: ['<span class="mono">' + esc(shownPath(from, libRoot())) + "</span>"],
            checks: /** @type {Row[]} */ ([issue]).concat(tags).concat(r.moves.map(function (/** @type {Row} */ m, /** @type {number} */ k) { return { id: "f" + (k + 1), pair: "f" + (k + 1), status: "grey", label: T("File {n}", { n: k + 1 }), lines: ['<span class="mono">' + esc(shownPath(m.from, libRoot())) + "</span>"],
              text: H("This file is here now: it will be moved to the new folder with its dates — linked there first (the same file, nothing copied), then this path removed once Plex has the new one.") }; })) }],
          right: [{ kind: "keep", label: T("Folder moved here"), poster: r.poster, what: esc(r.title), lines: ['<span class="mono">' + esc(shownPath(r.folder + "/", libRoot())) + "</span>"],
            checks: r.moves.map(function (/** @type {Row} */ m, /** @type {number} */ k) { return { id: "f" + (k + 1), pair: "f" + (k + 1), status: "grey", label: T("File {n}", { n: k + 1 }), lines: ['<span class="mono">' + esc(shownPath(m.to || r.folder + "/" + m.from.split("/").pop(), libRoot())) + "</span>"],
              text: H("This file will be here after the move: the same file, under its new path, and Plex’s record of it kept (edits, poster and watched state).") }; }) }],
          files: r.moves.map(function (/** @type {Row} */ m) { return m.from; }) };
      },
      /** @param {number} n */
      confirm: function (n) { return P(n, "Move {n} film into its own folder? Each is linked first, scanned into Plex, merged if need be, then the old path removed.", "Move {n} films into their own folders? Each is linked first, scanned into Plex, merged if need be, then the old path removed.", { n: n }); },
      /** @param {Row} sc */
      applies: function (sc) {
        return { does: H("Each ticked film is moved into a folder of its own, named as Plex recommends: linked first, scanned into Plex, merged into its record if need be, then the old path removed."),
          changes: H("Files and folders in this library, and this server’s Plex records of them (merged: edits, poster and watched state kept).") + (sc.mirror ? " " + H("{name} is watched: the synced folder carries the move there, and the same merge is made in its Plex once it lists the new folder.", { name: sc.mirror.name }) : "") };
      },
      /** @param {Row} t */
      after: function (t) {
        const pend = (t.extra || {}).pending || [];
        if (!pend.length) return "";
        const mname = mirrorName((pend[0] || {}).library);
        return '<section class="card"><h3>' + H("Waiting for {name}", { name: mname }) + "</h3>" + info(H("Its Plex hasn’t listed the new folder yet; the synced folder brings the files, and the new record there is merged into the old once it has."), T("Waiting for {name}", { name: mname })) +
          pend.map(function (/** @type {Row} */ e) { return '<div class="det">' + esc(e.title) + " → " + esc(e.folder) + "/ · " + fmtWhen(e.at) + (e.stuck ? " " + badge("warn", T("Not picked up after {n} days", { n: 3 })) : "") + (e.note ? ' <span class="muted">' + esc(e.note) + "</span>" : "") + "</div>"; }).join("") + "</section>";
      } });
  }
  // Organize Folders' audiobook rows (tools/folders.py BOOK_KINDS): each one's issue, and its folders before and after
  const BOOK_ROWS = /** @type {Record<string, Row>} */ ({
    loose_book: { issue: "books", label: N("Loose book"), text: N("A book in the library folder itself rather than in its author’s folder: Audiobookshelf reads a book’s author, series and title from its folders, and finds none here. It’s moved to a folder named from the book’s own details.") },
    layout: { issue: "books", label: N("Move book"), text: N("The book’s folders don’t name its author, series and title as Audiobookshelf reads them. The folder moves to one named from the book’s own details; Audiobookshelf follows a moved folder, keeping the book, its progress and its edits.") },
    join: { issue: "join", label: N("Join parts"), text: N("Each Part folder is a book of its own to Audiobookshelf. Renamed Disc 1, Disc 2 and so on, they’re one book in the folder above. Listening progress on the parts doesn’t carry over.") },
    separate: { issue: "separate", label: N("Separate books"), text: N("Audio files sit in this folder above other books’ folders, so Audiobookshelf takes everything under it as one book. The book’s own files move into a folder of their own, and each folder under it is a book again.") }
  });
  /** @param {Row} r */
  function bookCard(r) {
    const k = /** @type {Row} */ (BOOK_ROWS[r.kind]), root = r.root || "", at = function (/** @type {string} */ rel) { return '<span class="mono">' + esc(shownPath(rel ? root + "/" + rel + "/" : T("the library folder"), libRoot())) + "</span>"; };
    const issue = { id: "kind", issue: k.issue, label: T(k.label), text: H(k.text) };
    /** @type {Row[]} */ const was = [];
    /** @type {Row[]} */ const now = [];
    if (r.kind === "join") {
      (r.parts || []).forEach(function (/** @type {Row} */ x, /** @type {number} */ i) {
        was.push({ id: "p" + (i + 1), pair: "p" + (i + 1), status: "grey", label: T("Part {n}", { n: i + 1 }), lines: [at(x.from)], text: H("A book of its own to Audiobookshelf now: {title}", { title: x.book }) });
        now.push({ id: "p" + (i + 1), pair: "p" + (i + 1), status: "grey", label: T("Part {n}", { n: i + 1 }), lines: [at(x.to)], text: H("A disc of the one book after the move.") });
      });
    } else if (r.kind === "separate") {
      (r.subs || []).forEach(function (/** @type {string} */ x, /** @type {number} */ i) {
        was.push({ id: "s" + (i + 1), pair: "s" + (i + 1), status: "grey", label: T("Folder {n}", { n: i + 1 }), lines: [at(r.from_folder + "/" + x)], text: H("Part of this book to Audiobookshelf now, though it’s a folder of its own.") });
        now.push({ id: "s" + (i + 1), pair: "s" + (i + 1), status: "grey", label: T("Folder {n}", { n: i + 1 }), lines: [at(r.from_folder + "/" + x)], text: H("Left where it is: a book of its own again once the book’s files are out of the folder above.") });
      });
    }
    const from = r.kind === "separate" ? r.from_folder : r.kind === "join" ? "" : r.from_folder;
    return { checks: [],
      left: [{ kind: "drop", label: T("Where it is"), poster: r.poster, what: esc(r.title), lines: r.kind === "join" ? [at(r.folder)] : [r.kind === "loose_book" ? at("") : at(from)], checks: /** @type {Row[]} */ ([issue]).concat(was) }],
      right: [{ kind: "keep", label: T("Where it goes"), poster: r.poster, what: esc(r.title), lines: [at(r.folder)], checks: now }],
      files: [] };
  }
  function pageUnlink() {
    return toolPage({ name: "unlink", title: "Unlink Files",
      help: UNLINK_HELP + "<br><br>" + H("Why: a link looks like a second file to you but not to {server}, which lists one path and ignores the other — and not to the folder sync, which turns it into separate copies at the other site that drift apart. Making each a file of its own puts every site on the same footing; then the duplicate tools can remove the extra copies the same way everywhere."),
      /** @param {Row} sc */
      read: function (sc) { return sc.files == null ? null : { n: sc.files, text: P(sc.files, "{n} file read", "{n} files read", { n: fmtNum(sc.files) }) }; },
      empty: H("Every file is a file of its own."),
      // the comparison card, its direction fixed, labelled with what Apply does: the file kept (the arrow points at it),
      // and the link — deleted (the remove option: a path Plex doesn't list), or replaced with a file of its own
      /** @param {Row} r @param {Row} sc */
      card: function (r, sc) {
        const sym = r.kind === "symlink", removes = unlinkRemoves(sc) && !sym && (r.removable || []).length;
        const others = r.others || [], gone = removes ? others.filter(function (/** @type {Row} */ o) { return r.removable.indexOf(o.path) >= 0; }) : [];
        const files = [r.path].concat(others.map(function (/** @type {Row} */ o) { return o.path; })).concat(sym && r.target ? [r.target] : []), fidx = /** @type {Row} */ ({});
        files.forEach(function (f, k) { fidx[f] = k + 1; });
        /** @param {string} path @param {string} text */
        const chip = function (path, text) { return { id: "f" + fidx[path], pair: "file", status: "grey", label: T("File {n}", { n: fidx[path] }), text: text, lines: ['<span class="mono">' + esc(shownPath(path, libRoot())) + "</span>"] }; };
        /** @param {Row} o */
        const listed = function (o) { return o.listed ? { id: "l" + fidx[o.path], pair: "plex", status: "info", label: T("In {server}"), text: H("Another path to the same file that {server} lists as an item of its own: two records of one file. Made a file of its own, it’s a copy for Merge Duplicates.") }
          : { id: "l" + fidx[o.path], pair: "plex", status: "info", label: T("Not in {server}"), text: H("Another path to the same file that {server} doesn’t list: it looks like a file to you, not to {server}.") }; };
        /** @param {string} kind @param {string} label @param {string} path @param {Row} checks */
        const side = function (kind, label, path, checks) {
          return { kind: kind, label: label, poster: r.poster, what: esc(r.title), lines: ['<span class="mono">' + esc(String(path).split("/").pop()) + "</span> · " + fmtBytes(r.size)], checks: checks };
        };
        let keep, drop;
        if (removes) {  // the path Plex has (and any other it lists) kept; each path it doesn't list deleted
          keep = [side("keep", T("File kept"), r.path, [chip(r.path, H("This is the existing file, where {server} has it: it will be kept, as it is."))].concat(
            others.filter(function (/** @type {Row} */ o) { return gone.indexOf(o) < 0; }).map(function (/** @type {Row} */ o) { return chip(o.path, H("Another path to the file that {server} lists: it will be kept, as it is.")); })))];
          drop = gone.map(function (/** @type {Row} */ o) { return side("drop", T("This hardlink deleted"), o.path, [chip(o.path, H("This path to the file will be deleted: the file stays, under the path {server} has. Nothing is copied.")), listed(o)]); });
        } else if (sym) {  // the file the symlink points at kept; the symlink replaced with a copy of it
          keep = [side("keep", T("File kept"), r.target || r.path, r.target ? [chip(r.target, H("This is the existing file the symlink points at: it will be kept, as it is."))] : [])];
          drop = [side("drop", T("Symlink replaced with file"), r.path, [chip(r.path, H("This symlink will be replaced with a file of its own: the bytes it points at copied under the same path, the dates kept, so {server} and the folder sync see a file."))])];
        } else {  // the other paths keep the file; this one becomes a file of its own
          keep = [side("keep", T("File kept"), (others[0] || {}).path || r.path, others.map(function (/** @type {Row} */ o) { return chip(o.path, H("This is the existing file: it will be kept, as it is, under this path.")); }).concat(others.map(listed)))];
          drop = [side("drop", T("Hardlink replaced with file"), r.path, [chip(r.path, H("This hard link will be replaced with a file of its own: the same bytes copied under the same path, the dates kept, so {server} and the folder sync see the same file."))])];
        }
        return { checks: [sym
            ? { id: "link", issue: "symlink", label: T("Symlink"), text: H("A path that points at another file: {server} and the folder sync see the link, not the file it points at."), lines: ['<span class="mono">' + esc(r.target) + "</span>"] }
            : { id: "link", issue: "hardlink", label: T("Hard link"), text: H("One file under {n} paths. {server} lists one and ignores the others; a folder sync can’t carry the link, and makes whole copies at the other site.", { n: r.links }) }],
          left: keep, right: drop, files: files };
      },
      /** @param {number} n */
      confirm: function (n) {
        const sc = toolRows("unlink", toolState("unlink")) || {};
        return unlinkRemoves(sc) ? P(n, "Untangle {n} linked file? The paths {server} doesn’t list are removed; a link {server} lists under every path is made a file of its own.", "Untangle {n} linked files? The paths {server} doesn’t list are removed; a link {server} lists under every path is made a file of its own.", { n: n })
          : P(n, "Make {n} linked file a file of its own? Its bytes are copied under the same path; nothing else changes.", "Make {n} linked files files of their own? Their bytes are copied under the same paths; nothing else changes.", { n: n });
      },
      /** @param {Row} sc */
      applies: function (sc) {
        // the warning (the way to do it is the choice among the options above), with what Apply does
        const how = /** @type {Row} */ ({ watched: T("the mirror chosen on [the Mirror page](/mirrors)"), suspected: T("a server of your account whose files are here too — a mirror until you say otherwise on [the Mirror page](/mirrors)"), peer: T("another Dionysus sharing these folders") })[sc.mirror && sc.mirror.how];
        const out = sc.mirror
          ? navLinks(H("<strong>These files look mirrored on {name}</strong>{how}. Syncing files — Syncthing and the like — doesn’t carry a hard link: at the other site each path is a whole copy of its own. So here each link is made a file of its own, which copies the original into a duplicate; the sync then carries the same copies across. Afterwards, make sure your file sync and both Plex servers have caught up with the changes, then run <a href=\"/merge\" data-nav>Merge Duplicates</a> on each side. Removing the extra paths instead would delete the other site’s only copy, and Plex there would lose the item’s metadata.", { name: sc.mirror.name, how: how ? " (" + how + ")" : "" }))
          : H("No mirror is known: <strong>removing the extra paths</strong> is the clean way — the file stays where {server} has it and nowhere else. Making each link a file of its own, then merging, is the safer way if these files are mirrored somewhere the app can’t see: a duplicate survives a sync, a removed path doesn’t.");
        return { warn: !!sc.mirror, more: out,
          does: unlinkRemoves(sc) ? H("For each ticked file, the paths {server} doesn’t list are removed; a link whose every path {server} lists is made a file of its own instead.") : H("Each ticked link is made a file of its own: its bytes copied under the same path, the dates kept."),
          changes: H("Linked files in this library’s folders. Plex records are left as they are.") };
      },
      /** @param {string} id @param {string} value @param {Row} sc */
      choiceOff: function (id, value, sc) { return id === "remove" && value === "remove" && !!sc.mirror; } });
  }
  /** @param {Row} sc */
  function unlinkRemoves(sc) { return toolEnabled("unlink", toolPicks("unlink").key).remove === "remove" && !(sc && sc.mirror); }
  // ---- Sync Libraries (tools/sync.py): one item on this server and on its mirror, on the comparison card — the side brought
  // in line as it is now (framed red, greyed) and as it will be (green: the winning side's item, as it's made there), the
  // arrow fixed. Each side is a Plex record as syncSide draws it: the fields that differ a chip each, opening to the value
  // with the other side's beside it. Its files are chips of their own (File n, the same file opening on both sides); the
  // row's checks name each kind of difference — its option's issue — and what's worth knowing before it's applied.
  let SYNC_FIELD = /** @type {{row: string|undefined, id: string|undefined}|null} */ (null);  // the one field chip opened: {row, id}
  /** @type {Record<string, string>} */
  const SYNC_ISSUE = { missing: "scan", grouping: "grouping", match: "matches", edits: "edits", art: "art", collections: "collections", labels: "collections", editions: "editions" };
  const SYNC_HELP = N("Makes a library on this server and on its mirror the same, one way: from the side whose edits win to the other, through the other’s Plex. A file the other side’s Plex doesn’t list has its folder scanned there; versions that are one item on the winning side and several on the other are merged into one there; then the match, the fields you edited (set and locked as on the winning side — a field edited only on the other side is unlocked and given the winning side’s value), posters and backgrounds chosen by hand, collections and labels, and a film’s edition are set as on the winning side. Watched state and ratings aren’t: Plex’s own sync carries them (the <a href=\"/mirrors\" data-nav>Mirror page</a>).<br><br>Items are paired across the two servers by their files’ place in the library folder, so another title or another match doesn’t lose the pair. Nothing is deleted on either side: a file or an item only on the other side stays. What this can’t bring in line — several items on the winning side that are one on the other, files grouped another way on each side, a file that isn’t on the other site’s disk — is on <a href=\"/mirrorchecks\" data-nav>Mirror Checks</a>.<br><br>Nothing changes until you press Apply. The records it will change are backed up first, per the Backup preference, and Revert on the run puts them back.");
  /** @param {Row} sc */
  function syncNames(sc) {  // {src, dst}: the side whose edits win, and the side brought in line
    const n = sc.names || {};
    return sc.source === "mirror" ? { src: n.mirror, dst: n.this } : { src: n.this, dst: n.mirror };
  }
  /** @param {Row} r @param {Row} sc */
  function syncCard(r, sc) {
    const nm = syncNames({ names: sc.names, source: r.source }), mirrorWins = r.source === "mirror", kinds = r.kinds || [];
    const mid = (((ST.plex2 || {}).pairs || {})[r.library] || {}).server || "";  // (the mirror's posters come through this app from its server)
    const srcs = r.src_items || [], dsts = r.dst_items || [], src = srcs[0] || r.src || {}, dst = dsts[0] || {};
    const act = 'data-act="sync-field" data-id="' + esc(r.id) + '"', openId = SYNC_FIELD && SYNC_FIELD.row === r.id ? SYNC_FIELD.id : null;
    // the files, numbered over both sides (the winning side's first) by their place in the library folder (rels, from the
    // scan) — two files of one name in two folders are two files — else, from an older scan, by name; each side's path is
    // its own server's, shown without the folder every library is in
    const fidx = /** @type {Row} */ ({}), order = /** @type {string[]} */ ([]), pathOf = /** @type {Row} */ ({}), root = libRoot();
    /** @param {Row} p */
    const base = function (p) { return String(p).split("/").pop(); };
    const byPlace = srcs.concat(dsts).every(function (/** @type {Row} */ x) { return (x.rels || []).length === (x.files || []).length && (x.rels || []).every(Boolean); });
    /** @param {Row} p */
    const norm = function (p) { return String(p).normalize("NFC").toLowerCase(); };
    /** @param {Row} x @param {number} i */
    const fkey = function (x, i) { return byPlace && x.rels ? x.rels[i] : x.files[i]; };
    srcs.concat(dsts).forEach(function (/** @type {Row} */ x) {
      (x.files || []).forEach(function (/** @type {string} */ f, /** @type {number} */ i) { const k = fkey(x, i); if (!fidx[k]) { order.push(k); fidx[k] = order.length; pathOf[k] = (x.paths || [])[i] || f; } });
    });
    /** @param {Row[]} list */
    const filesOf = function (list) { return /** @type {string[]} */ ([].concat.apply([], list.map(function (/** @type {Row} */ x) { return (x.files || []).map(function (/** @type {Row} */ f, /** @type {number} */ i) { return fkey(x, i); }); }))); };
    const srcFiles = filesOf(srcs), dstFiles = filesOf(dsts);
    /** @param {Row[]} list */
    const placed = function (list) { return list.map(function (/** @type {Row} */ f) { return byPlace ? norm(f) : base(f); }); };
    const scanned = placed(r.scan_files || []), unknown = placed(r.unknown || []);
    /** @param {Row} x @param {string} f @param {number} i @param {string} text */
    const fileChip = function (x, f, i, text) {
      return { id: "f" + fidx[f], pair: "f" + fidx[f], status: "grey", label: T("File {n}", { n: fidx[f] }), text: text, lines: ['<span class="mono">' + esc(shownPath((x.paths || [])[i] || f, root)) + "</span>"] };
    };
    /** @param {string} f */
    const keepFile = function (f) {
      if (r.shape === "split") return H("An item of its own on {name} now: merged there into one item, as one of its versions.", { name: nm.dst });
      if (dstFiles.indexOf(f) >= 0) return H("Listed on {name} too: it stays as it is.", { name: nm.dst });
      if (scanned.indexOf(f) >= 0) return H("Not listed on {name}: its folder is scanned there, and Plex there adds it.", { name: nm.dst }) +
        (unknown.indexOf(f) >= 0 ? " " + H("Whether it’s on disk there can’t be told: no Dionysus answers at that site.") : "");
      return H("Not on {name}’s disk, so a scan there can’t find it: see <a href=\"/mirrorchecks\" data-nav>Mirror Checks</a>.", { name: nm.dst });
    };
    /** @param {string} f */
    const dropFile = function (f) {
      if (r.shape === "split") return H("An item of its own on {name} now: merged into one item with the others, as a version.", { name: nm.dst });
      return srcFiles.indexOf(f) >= 0 ? H("Listed on {name} now: it stays.", { name: nm.dst }) : H("Only on {name}: it stays as it is. Nothing is deleted.", { name: nm.dst });
    };
    // the side brought in line as it is now (each of its items, where the winning side's one is several there) — or, not
    // listed there at all, a side saying so; and as it will be: the winning side's item
    const left = dsts.length ? dsts.map(function (/** @type {Row} */ x) {
      return { kind: "drop", label: T("{name} now", { name: nm.dst }), body: syncSide(Object.assign({}, x, { files: [] }), src, mirrorWins ? "" : mid, false, kinds, act, openId, null, null, null, null, true),
        checks: (x.files || []).map(function (/** @type {Row} */ f, /** @type {number} */ i) { return fileChip(x, fkey(x, i), i, dropFile(fkey(x, i))); }) };
    }) : [{ kind: "drop", label: T("{name} now", { name: nm.dst }), poster: "", noPoster: T("Not listed there"), what: '<span class="muted">' + H("Not listed on {name}", { name: nm.dst }) + "</span>", lines: [], checks: [] }];
    const right = [{ kind: "keep", label: T("{name} after syncing", { name: nm.dst }), body: syncSide(Object.assign({}, src, { files: [] }), dsts[0] || null, mirrorWins ? mid : "", true, kinds, act, openId, null, null, null, null, true),
      checks: (src.files || []).map(function (/** @type {Row} */ f, /** @type {number} */ i) { return fileChip(src, fkey(src, i), i, keepFile(fkey(src, i))); }) }];
    // the row's checks: each kind of difference, yellow while its option is on — then what's worth knowing first (grey)
    /** @param {string} a @param {string} b */
    const both = function (a, b) { return [esc(nm.src) + ": " + a, esc(nm.dst) + ": " + b]; };
    const srcLocked = src.locked || [], dstLocked = dst.locked || [];
    const setNow = srcLocked.filter(function (/** @type {string} */ f) { return dstLocked.indexOf(f) < 0 || fieldValue(src, f) !== fieldValue(dst, f); });
    const undone = dstLocked.filter(function (/** @type {Row} */ f) { return srcLocked.indexOf(f) < 0; });
    const checks = [];
    kinds.forEach(function (/** @type {string} */ k) {
      const issue = SYNC_ISSUE[k];
      if (!issue) return;
      if (k === "missing") {
        const nf = (r.scan_files || []).length;
        checks.push({ id: "k-missing", issue: issue, label: P(nf, "{n} file not listed there", "{n} files not listed there", { n: nf }),
          text: H("{name}’s Plex doesn’t list it: the folder is scanned there, and Plex adds what it finds.", { name: nm.dst }), lines: (r.scan || []).map(function (/** @type {Row} */ f) { return '<span class="mono">' + esc(f) + "</span>"; }) });
      } else if (k === "grouping") {
        checks.push({ id: "k-grouping", issue: issue, label: T("Versions grouped"), text: H("One item on {src}, {n} items on {dst}: merged into one item there with Plex’s own Merge, every file a version.", { src: nm.src, dst: nm.dst, n: dsts.length }) });
      } else if (k === "match") {
        checks.push({ id: "k-match", issue: issue, label: T("Match"), text: H("Matched to another entry on {dst}, or unmatched there: matched as on {src}.", { src: nm.src, dst: nm.dst }),
          lines: both(src.matched && src.guid ? guidLink(src.guid, src.type) : esc(T("Unmatched")), dst.matched && dst.guid ? guidLink(dst.guid, dst.type) : esc(T("Unmatched"))) });
      } else if (k === "edits") {
        checks.push({ id: "k-edits", issue: issue, label: T("Edited fields"),
          text: (setNow.length ? H("Edited on {src}: set and locked the same on {dst}.", { src: nm.src, dst: nm.dst }) : "") + (setNow.length && undone.length ? " " : "") +
            (undone.length ? H("Edited only on {dst}: unlocked there, and given {src}’s value.", { src: nm.src, dst: nm.dst }) : ""),
          lines: setNow.concat(undone).map(function (/** @type {string} */ f) { return "<strong>" + esc(fieldName(f)) + "</strong> " + esc(fieldValue(src, f) || "—"); }) });
      } else if (k === "art") {
        checks.push({ id: "k-art", issue: issue, label: T("Poster chosen by hand"), text: H("The poster or background chosen by hand on {src} is uploaded to {dst} and chosen there.", { src: nm.src, dst: nm.dst }) });
      } else if (k === "collections" || k === "labels") {
        checks.push({ id: "k-" + k, issue: issue, label: k === "collections" ? T("Collections") : T("Labels"), text: H("Made the same as on {src}.", { src: nm.src }),
          lines: both(esc((src[k] || []).join(", ") || "—"), esc((dst[k] || []).join(", ") || "—")) });
      } else if (k === "editions") {
        checks.push({ id: "k-editions", issue: issue, label: T("Edition"), text: H("Set as on {src}: Plex doesn’t carry editions between servers.", { src: nm.src }), lines: both(esc(src.edition || "—"), esc(dst.edition || "—")) });
      }
    });
    if (r.warn) checks.push({ id: "empty", status: "info", label: T("Would lose metadata"), text: H("{src}’s item is unmatched with no description, while {dst}’s is filled in: check whose edits should win before applying.", { src: nm.src, dst: nm.dst }) });
    if (kinds.indexOf("edits") >= 0 && undone.length) checks.push({ id: "undone", status: "info", label: T("Edits undone there"), text: H("Edited on {dst} only, so unlocked there and given {src}’s value: {fields}.", { src: nm.src, dst: nm.dst, fields: undone.map(fieldName).join(", ") }) });
    const flagged = ((r.tags || {}).src || []).concat((r.tags || {}).dst || []).flat().filter(function (/** @type {Row} */ t) { return t.id !== "locked_empty"; });
    if (flagged.length) checks.push({ id: "flagged", status: "info", label: T("Looks wrong"), text: H("A Plex check flags a record here: its data may be wrong on that side. Check it before applying."), lines: flagged.map(function (/** @type {Row} */ t) { return esc(msg(t.text)); }) });
    return { checks: checks, left: left, right: right, files: order.map(function (f) { return pathOf[f]; }) };
  }
  /** @param {Row} sc */
  function syncApplies(sc) {
    const nm = syncNames(sc), mirrorWins = sc.source === "mirror";
    return { warn: mirrorWins,
      does: H("Each ticked item on {dst} is brought in line with {src}’s, through its Plex: the folders of files it doesn’t list scanned, versions merged, then the match, edited fields, posters, collections and the edition set as on {src}.", { src: nm.src, dst: nm.dst }),
      changes: (mirrorWins ? H("<strong>This server’s own Plex records</strong>: {src}’s edits win.", { src: nm.src }) : H("Only {dst}’s Plex records.", { dst: nm.dst })) + " " + H("No file is touched, and nothing is deleted on either server.") };
  }
  function pageSync() {
    const sc0 = toolRows("sync", toolState("sync")) || {};
    return toolPage({ name: "sync", title: "Sync Libraries",
      help: SYNC_HELP + "<br><br>" + H("Why: the folder sync carries the files, but each Plex keeps its own records — its matches, your edits, the posters you chose, collections — so the two drift apart. This brings the other side in line, a row at a time, once you’ve seen what changes."),
      /** @param {Row} sc */
      stale: function (sc) { return !sc.names || sc.rows.some(function (/** @type {Row} */ r) { return !r.kinds || !r.src_items; }); },
      /** @param {Row} sc */
      read: function (sc) { return sc.records == null ? null : { n: sc.records, text: P(sc.records, "{n} record read", "{n} records read", { n: fmtNum(sc.records) }) }; },
      /** @param {Row} sc */
      extra: function (sc) {
        const nm = syncNames(sc), out = [statChip("grey", T("{n} on {name} too", { n: fmtNum(sc.matched || 0), name: nm.dst }), T("Items found on both servers, by their files’ place in the library folder."))];
        if (sc.disk === false) out.push(statChip("grey", T("{name}’s disk not read", { name: nm.dst }), T("No Dionysus answers at that site: a file its Plex doesn’t list has its folder scanned there, on the disk or not.")));
        return out;
      },
      empty: H("Nothing to bring in line: the two servers have this library the same."),
      // each card's arrow turns its item round: synced the other way, the other side's edits winning for it alone (the
      // scan's "flips": the same records compared the other way); the library's choice above is the way each starts
      /** @param {Row} r @param {Row} sc */
      card: function (r, sc) {
        const other = (sc.flips || {})[r.id], row = toolPicks("sync").keep[r.id] === "flip" && other ? other : r, c = /** @type {Row} */ (syncCard(row, sc));
        if (other) {
          const nm = syncNames({ names: sc.names, source: row.source === "mirror" ? "this" : "mirror" });
          c.swap = 'data-act="tool-swap" data-tool="sync" data-id="' + esc(r.id) + '"';
          c.swapTitle = T("Sync this item the other way: {name}’s edits win", { name: nm.src });
        }
        return c;
      },
      /** @param {number} n */
      confirm: function (n) { return P(n, "Bring {n} item on {name} in line? Its Plex records are changed to match the other side’s.", "Bring {n} items on {name} in line? Their Plex records are changed to match the other side’s.", { n: n, name: syncNames(sc0).dst }); },
      /** @param {Row} sc */
      applies: function (sc) { return syncApplies(sc); } });
  }
  // ---- Sync Audiobooks (tools/audiobooks.py): a book on two servers over the same files, each field they differ on
  // brought in line — the card's left, each server's book as it is now; its right, the book on both after syncing; its
  // arrow turns the book's conflicts round (the scan's "flips": the other side's value winning each)
  /** @type {Record<string, string>} */
  const BOOK_FIELDS = { title: N("Title"), description: N("Description"), publisher: N("Publisher"), year: N("Year"), narrators: N("Narrators"), genres: N("Genres"), tags: N("Tags"), abridged: N("Abridged"), fiction: N("Fiction or non-fiction") };
  /** @type {Record<string, string>} */
  const BOOK_ISSUES = { details: N("Details"), narrators: N("Narrators"), tags: N("Genres and tags") };
  /** @param {string} f @param {unknown} v */
  function bookValue(f, v) {
    if (Array.isArray(v)) return v.length ? v.join(", ") : "—";
    if (f === "abridged") return v === true ? T("Abridged") : v === false ? T("Unabridged") : "—";
    if (f === "fiction") return v === "fiction" ? T("Fiction") : v === "nonfiction" ? T("Non-fiction") : "—";
    return v == null || v === "" ? "—" : String(v);
  }
  /** @param {Row} c @param {string} v */
  function bookLine(c, v) { return "<strong>" + esc(T(BOOK_FIELDS[c.field] || c.field)) + "</strong> " + esc(v.length > 160 ? v.slice(0, 160) + "…" : v); }
  /** @param {Row} r @param {Row} sc */
  function audiobooksCard(r, sc) {
    const nm = sc.names || {}, server = /** @param {string} s */ function (s) { return s === "a" ? nm.this : nm.other; }, changes = r.changes || [];
    // the files: each side's, numbered over both, the same names once (the pair's own files: nothing done to them)
    const files = /** @type {string[]} */ ([]);
    ((r.a || {}).files || []).concat((r.b || {}).files || []).forEach(function (/** @type {string} */ f) { if (files.indexOf(f) < 0) files.push(f); });
    /** @param {string} s */
    const side = function (s) {
      const x = r[s] || {};
      return { kind: "drop", label: T("{name} now", { name: server(s) }), poster: x.thumb || "", what: esc(x.title || r.title),
        lines: changes.map(function (/** @type {Row} */ c) { return bookLine(c, bookValue(c.field, c[s])); }),
        checks: (x.files || []).map(function (/** @type {string} */ f) { const n = files.indexOf(f) + 1; return { id: "f" + n, pair: "f" + n, status: "grey", label: T("File {n}", { n: n }), text: H("The audio file itself: syncing changes only what each server keeps about the book, never the file."), lines: ['<span class="mono">' + esc(f) + "</span>"] }; }) };
    };
    const title = (changes.filter(function (/** @type {Row} */ c) { return c.field === "title"; })[0] || {}).to;
    const right = [{ kind: "keep", label: T("Both after syncing"), poster: r.poster || "", what: esc(title || r.title),
      lines: changes.map(function (/** @type {Row} */ c) { return bookLine(c, bookValue(c.field, c.to)) + ' <span class="det">' + esc(T("set on {servers}", { servers: (c.set || []).map(server).join(", ") })) + "</span>"; }) }];
    // the row's checks: each kind of difference, yellow while its option is on, with what it changes; then the conflicts (grey)
    const checks = (r.issues || []).map(function (/** @type {string} */ k) {
      const mine = changes.filter(function (/** @type {Row} */ c) { return (BOOK_ISSUE_OF[c.field] || "") === k; });
      return { id: "k-" + k, issue: k, label: T(BOOK_ISSUES[k] || k), text: H("Each side given what the other has: lists merged, nothing taken off either; a field one side leaves empty given the other’s."),
        lines: mine.map(function (/** @type {Row} */ c) { return esc(server("a")) + ": " + esc(bookValue(c.field, c.a)) + " · " + esc(server("b")) + ": " + esc(bookValue(c.field, c.b)); }) };
    });
    const conflicts = changes.filter(function (/** @type {Row} */ c) { return c.conflict; });
    if (conflicts.length) checks.push({ id: "conflict", status: "info", label: P(conflicts.length, "{n} value differs", "{n} values differ", { n: conflicts.length }),
      text: H("Both servers fill these in, differently: each takes the value of the side that wins — the arrow turns it round for this book."),
      lines: conflicts.map(function (/** @type {Row} */ c) { return bookLine(c, bookValue(c.field, c.to)) + " (" + esc(server(c.winner)) + ")"; }) });
    return { checks: checks, left: [side("a"), side("b")], right: right, files: files };
  }
  /** @type {Record<string, string>} */
  const BOOK_ISSUE_OF = { title: "details", description: "details", publisher: "details", year: "details", narrators: "narrators", genres: "tags", tags: "tags", abridged: "tags", fiction: "tags" };
  function pageAudiobooks() {
    const sc0 = toolRows("audiobooks", toolState("audiobooks")) || {}, n0 = sc0.names || {};
    return toolPage({ name: "audiobooks", title: "Sync Audiobooks", types: ["artist"],
      help: H("Two libraries of audiobooks over the same folder (a Shared Folder): Plex’s and Audiobookshelf’s, say. Each book is paired with its twin by its files, and each field they differ on is listed: lists (narrators, genres, tags) are merged on both sides and nothing is taken off either; a field one side leaves empty is given the other’s; where both fill it in, differently, the side that wins gives its value — as chosen above: the one where you edited it (Plex locks a field you edit), else the other server, unless you pick a side. On Plex the narrators are the album’s Moods, and its Styles carry Abridged or Unabridged and Fiction or Non-fiction.") +
        "<br><br>" + H("Why: each server keeps its own metadata for the same files, so what you fill in on one never reaches the other. Nothing changes until you press Apply; each server is changed through its own API, never the audio files, and Revert puts both back."),
      /** @param {Row} sc */
      stale: function (sc) { return !sc.names || sc.rows.some(function (/** @type {Row} */ r) { return !r.changes || !r.a || !r.b; }); },
      /** @param {Row} sc */
      read: function (sc) { return sc.records == null ? null : { n: sc.records, text: P(sc.records, "{n} record read", "{n} records read", { n: fmtNum(sc.records) }) }; },
      /** @param {Row} sc */
      extra: function (sc) {
        const nm = sc.names || {}, out = [statChip("grey", T("{n} on {name} too", { n: fmtNum(sc.matched || 0), name: nm.other || "" }), T("Books found on both servers, by their files."))];
        if (sc.only) out.push(statChip("grey", P(sc.only, "{n} on one server only", "{n} on one server only", { n: fmtNum(sc.only) }), T("Books whose files the other library has no book for: nothing to compare.")));
        if (sc.grouped) out.push(statChip("grey", P(sc.grouped, "{n} grouped otherwise", "{n} grouped otherwise", { n: fmtNum(sc.grouped) }), T("Books whose files are one book on one server and several on the other: left as they are.")));
        return out;
      },
      empty: H("Nothing to bring in line: the two servers have these books the same."),
      // "Compare with": a choice there's no such library for, greyed (the last scan's: the pairs it found)
      /** @param {string} id @param {string} value @param {Row} sc */
      choiceOff: function (id, value, sc) { return id === "with" && Array.isArray(sc.vias) && sc.vias.indexOf(value) < 0; },
      /** @param {Row} r @param {Row} sc */
      card: function (r, sc) {
        const other = (sc.flips || {})[r.id], row = toolPicks("audiobooks").keep[r.id] === "flip" && other ? other : r, c = /** @type {Row} */ (audiobooksCard(row, sc));
        if (other) {
          c.swap = 'data-act="tool-swap" data-tool="audiobooks" data-id="' + esc(r.id) + '"';
          c.swapTitle = T("Turn this book’s differing values round: the other side’s win");
        }
        return c;
      },
      /** @param {number} n */
      confirm: function (n) { return P(n, "Bring {n} book in line on {a} and {b}?", "Bring {n} books in line on {a} and {b}?", { n: n, a: n0.this || "", b: n0.other || "" }); },
      /** @param {Row} sc */
      applies: function (sc) {
        const nm = sc.names || {};
        return { warn: false, does: H("Each ticked book is given, on {a} and on {b}, the fields listed on its card, each through its own server’s API, and read back.", { a: nm.this, b: nm.other }),
          changes: H("Only the two servers’ records of the books: this server’s Plex albums are backed up with the Plex records, and every other book’s whole record (Audiobookshelf’s, the mirror’s) is kept with the run first, for Revert. No audio file is touched, and nothing is deleted.") };
      } });
  }
  // the two check pages: Library Health's view, one category of checks at a time, over the library chosen (the same tabs)
  /** @param {string} name @param {string} only @param {string} title @param {string} help */
  function checksPage(name, only, title, help) {
    const libs = ((ST.library || {}).libraries || []).filter(function (/** @type {Row} */ l) { return l.kind; });
    if (!LIB.key || !libs.some(function (/** @type {Row} */ l) { return String(l.key) === String(LIB.key); })) LIB.key = libs.length ? String(libs[0].key) : null;
    const out = top(T(title), toolBlurb(name), "") + '<div class="stack">' + toolsNav(name) + '<section class="card">' + toolHead(name, T(title), help);
    if (!libs.length) return out + '<p class="muted">' + (librariesPending() ? H("Reading your libraries from {server}…") : H("No libraries yet.")) + "</p></section></div>";
    // the tabs, as every tool's: each with the page's count there (what its checks found, ignored items left out)
    const tabs = libTabs({ tool: name, libs: libs, key: LIB.key, attrs: function (/** @type {Row} */ l) { return 'data-act="lib-tab" data-key="' + esc(l.key) + '"'; } });
    return out + libHealthView(only, tabs) + "</section></div>";
  }
  function pageFilechecks() {
    return checksPage("filechecks", "file", "File Checks", H("Each check looks at a file’s tracks as the inspector read them: whether it has audio and subtitles, whether their languages are tagged and agree, what codecs the audio is in and whether FLAC would hold it better or play more widely. Only the items a check flags are listed (every item is on <a href=\"/library\" data-nav>the Library page</a>), each with a chip per check; a chip opens to what was found. Ignore greys an item’s findings out for good. The counts beside the switches leave ignored items out."));
  }
  function pagePlexchecks() {
    return checksPage("plexchecks", "plex", "Plex Checks", H("Each check looks at an item as Plex has it: several files on one item named for different titles or years (a version added to the wrong item), versions whose running times differ by more than a little, a field you locked that holds nothing. The locked-field check reads each item’s own page, which the data layer gathers after the records. Only the items a check flags are listed (every item is on <a href=\"/library\" data-nav>the Library page</a>), each with a chip per check."));
  }
  function pageMirrorchecks() {
    return checksPage("mirrorchecks", "mirror", "Mirror Checks", H("Each library paired with one on its mirror (<a href=\"/mirrors\" data-nav>the Mirror page</a>) is compared file by file, by each file’s place in the library folder. " +
      "<strong>The disks</strong>: through the Dionysus at the other site, its files against these — on one side only, or a different size. A file changed in the last hour is left out: it may still be syncing. " +
      "<strong>The Plexes</strong>: what the mirror’s Plex lists against what Plex here lists, and the files here that Plex doesn’t list. Scan Folder, under such a finding, asks the Plex that’s missing the file to look at its folder. " +
      "<strong>The folder sync</strong>: whether the markers and claims in the hidden .plexcache folder reach the other site. While they don’t, the two Dionysus instances could optimize the same file, so optimizing and the file tools are held in that library until the sync carries them, until you ignore the finding, or while its check is off.<br><br>" +
      "It only reads, every 6 hours and when you press Scan Again. Each finding is a chip on its item — a file Plex doesn’t list, or one only at the other site, is an item of its own. Ignore greys an item’s findings out for good."));
  }

  function pageConvert() {
    /** @type {Record<string, [string, string, string, string[], string]>} */
    const kindOf = {};
    CONVERT_TYPES.forEach(function (t) { kindOf[t[0]] = t; });
    return toolPage({ name: "convert", title: "Convert to MKV", types: ["movie", "show"],
      help: CONVERT_HELP + "<br><br>" + H("Why: MKV is the container the optimizer can lay out for caching — the index and metadata after the video, so the start of a file is all content — and it keeps every stream, chapter and subtitle the old containers hold. A converted file plays as before; it just caches better. Which kinds of file convert is ticked above, per library; a kind unticked still lists its files, grey."),
      /** @param {Row} sc */
      read: function (sc) { return sc.files == null ? null : { n: sc.files, text: P(sc.files, "{n} file read", "{n} files read", { n: fmtNum(sc.files) }) }; },
      /** @param {Row} sc */
      extra: function (sc) { return sc.waiting ? [statChip("grey", P(sc.waiting, "{n} on its way into {server}", "{n} on their way into {server}", { n: fmtNum(sc.waiting) }), T("Converted: the MKV is next to the original, waiting for {server} to list it."))] : []; },
      empty: H("Every video file is MKV already, or its MKV is on its way into {server}."),
      // the comparison card, its direction fixed: the original, deleted once Plex has the MKV, and the MKV written beside it
      /** @param {Row} r */
      card: function (r) {
        // the MKV's name as it will be written: "<name> MKV-<EXT>.mkv", or the next free one, no two rows the same (r.new_name, from the scan)
        const t = kindOf[r.kind] || [r.kind, (r.kind || "").toUpperCase(), "", [], ""], mkv = r.new_name || r.name.replace(/\.([^./]*)$/, function (/** @type {Row} */ m, /** @type {string} */ ext) { return " MKV-" + ext.toUpperCase() + ".mkv"; }), mkvPath = r.path.replace(/[^/]*$/, "") + mkv;
        /** @type {Row[]} */ const checks = [{ id: "kind", issue: r.kind, label: T(t[1]), text: H(t[2]) + (t[3].length ? "<br><strong>" + H("What MKV wouldn’t keep") + "</strong>" : ""), lines: t[3].map(function (x) { return H(x); }).concat(t[4] ? ["<strong>" + H("How converting handles it") + "</strong> " + H(t[4])] : []) }];
        if (r.skipped) checks.push({ id: "skip", status: "info", label: T("Left as it is"), text: H("Converting would lose something, so the file was left as it is last time: {why}. It isn’t tried again while it stays as it is — untick it, or leave it ticked to try once more.", { why: msg(r.skipped) }) });
        return { checks: checks,
          left: [{ kind: "drop", label: T("Original file deleted"), poster: r.poster, what: esc(r.title), lines: ['<span class="mono">' + esc(r.name) + "</span>"],
            checks: [{ id: "file", pair: "file", status: "grey", label: T("File {n}", { n: 1 }), text: H("This is the original file: it will be deleted once {server} has the new MKV as a version of the same item."), lines: ['<span class="mono">' + esc(shownPath(r.path, libRoot())) + "</span>"] },
              { id: "box", pair: "box", status: "grey", label: T(t[1]), text: H(t[2]) }, { id: "size", status: "grey", label: fmtBytes(r.size), text: H("Its size now: the MKV comes out about the same.") }] }],
          right: [{ kind: "keep", label: T("New MKV created"), poster: r.poster, what: esc(r.title), lines: ['<span class="mono">' + esc(mkv) + "</span>"],
            checks: [{ id: "file", pair: "file", status: "grey", label: T("File {n}", { n: 2 }), text: H("This MKV will be written next to the original, and {server} adds it as a version of the same item: the item keeps its metadata and watched state."), lines: ['<span class="mono">' + esc(shownPath(mkvPath, libRoot())) + "</span>"] },
              { id: "box", pair: "box", status: "grey", label: "MKV", text: H("Every stream, chapter and subtitle kept, checked against the original, then optimized like any MKV.") }] }],
          files: [r.path, mkvPath] };
      },
      /** @param {number} n */
      confirm: function (n) { return P(n, "Convert {n} file to MKV? The MKV is written next to it and seen into {server}; the original goes once {server} has the MKV.", "Convert {n} files to MKV? Each MKV is written next to its original and seen into {server}; the originals go once {server} has the MKVs.", { n: n }); },
      /** @param {Row} sc */
      applies: function (sc) {
        return { does: H("Each ticked file is converted to MKV, written next to it and seen into {server}; the original goes once {server} has the MKV."),
          changes: H("Files in this library’s folders, and this server’s Plex records of them.") + (sc.mirror ? " " + H("{name} is watched: an original goes only once its Plex has the MKV too.", { name: sc.mirror.name }) : "") };
      },
      /** @param {Row} t */
      after: function (t) { return convertWaiting(t); } });
  }
  function pageDataset() {
    return top(T("Convert Folder to Child Dataset"), toolBlurb("dataset"), "") +
      '<div class="stack">' + toolsNav("dataset") + migrationCard() + "</div>";
  }
  /** @type {Record<string, string>} */
  const ALIAS = { features: "caching", settings: "system", mirror: "mirrorchecks" };  // pages before 0.15 (and Mirror Checks, once Mirror Health at /mirror)

  // The side menu folds down to its icons (remembered in this browser); folded, each item's
  // name shows on hover instead.
  /** @param {boolean} [on] */
  function setSideCollapsed(on) {
    const shell = sole(".shell"), btn = sole("#sidetoggle");
    shell.classList.toggle("collapsed", on);
    btn.setAttribute("aria-expanded", String(!on));
    const label = on ? T("Expand menu") : T("Collapse menu");
    btn.title = label;
    sole(".lbl", btn).textContent = label;
    document.querySelectorAll(".side .nav").forEach(function (a) {
      if (on) a.title = sole(".lbl", a).textContent; else a.removeAttribute("title");
    });
  }
  // (the header's Update now: the page's one click handler runs it, action's updates-apply, as System's Update Now)
  sole("#sidetoggle").addEventListener("click", function () {
    const on = !sole(".shell").classList.contains("collapsed");
    setSideCollapsed(on);
    try { localStorage.setItem("pc-side", on ? "collapsed" : "open"); } catch { /* storage unavailable */ }
  });
  try {
    if (localStorage.getItem("pc-side") === "collapsed") {
      setSideCollapsed(true);
      void PCI18N.ready.then(function () { setSideCollapsed(true); });  // again once the names are translated
    }
  } catch { /* storage unavailable */ }

  // A tall poster's width from its height (2:3): browsers don't take it from a height that's stretched
  function fitPosters() {
    document.querySelectorAll(".posterbig").forEach(function (el) { el.style.width = Math.round(el.offsetHeight * 2 / 3) + "px"; });
  }
  window.addEventListener("resize", fitPosters);
  // The count beside Tools in the menu: what the tools have found to do, over every page (the state's "tools" count, as
  // countChip draws one) — its border turning while any page's is still to come (around what's been found so far, coloured as
  // countChip colours it: partialTone), a red ! where one couldn't be worked out, red
  // while something red on a tool's page stops part of it (shown even at 0: bad), nothing at 0
  /** @param {Field | null} el @param {Row} c @param {boolean} bad */
  function menuCount(el, c, bad) {
    if (!el) return;
    const busy = c.s === "pending", html = busy ? (c.partial ? fmtNum(c.partial) : "…") : c.s === "failed" ? "!" : c.s === "done" && (c.n || bad) ? fmtNum(c.n) : "";
    if (el.dataset.html !== html) { el.dataset.html = html; setHtml(el, html); }
    el.hidden = !html;
    const tone = partialTone(c, bad), failNow = tone === "fail" || (!busy && (bad || c.s === "failed"));
    el.classList.toggle("busy", busy);
    el.classList.toggle("spinning", busy);  // (its border turns while the count is still to come)
    el.classList.toggle("warn", tone === "warn" || (!busy && !failNow && c.s === "done" && !!c.n));
    el.classList.toggle("fail", failNow);
    const why = busy || c.s === "failed" ? countWhy(c) : "";
    // (what it is while it says why — a spinning … or a ! — is a sign, named by why: a plain span can't carry a name)
    if (why) { el.setAttribute("title", why); el.setAttribute("role", "img"); el.setAttribute("aria-label", why); } else { el.removeAttribute("title"); el.removeAttribute("role"); el.removeAttribute("aria-label"); }
  }
  // a redraw that leaves the page where it is: what opens or closes under a click doesn't move what's on the screen
  // — and the button clicked stays where it was under the pointer: what opens or shuts above it, or beside it (a chip's
  // words pushing its row onto a new line), scrolls the page by as much, the other way
  let CLICKED = /** @type {HTMLElement | null} */ (null);
  let CLICKED_AT = 0;
  document.addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) { CLICKED = e.target.closest ? e.target.closest("button, a, summary, [role=button]") : null; CLICKED_AT = Date.now(); }, true);
  /** @param {HTMLElement} el @param {number} [nth] */
  function sameAs(el, nth) {  // the element drawn anew in its place: the same tag and data- attributes (the nth of those)
    const sel = el.tagName.toLowerCase() + Object.keys(el.dataset).map(function (k) {
      return "[data-" + k.replace(/[A-Z]/g, function (c) { return "-" + c.toLowerCase(); }) + '="' + String(el.dataset[k] || "").replace(/["\\]/g, "\\$&") + '"]';
    }).join("");
    try { return Object.keys(el.dataset).length ? main.querySelectorAll(sel)[nth || 0] || null : el.id ? document.getElementById(el.id) : null; } catch { return null; }  // (a selector this browser can't read: left where the redraw puts it)
  }
  // what you're at, held where it is over a redraw: what changes above it (a stream starting, a figure growing a line)
  // doesn't move it (the browser's own scroll anchoring can't: the page is drawn anew). The button clicked a moment ago
  // while it's on the screen, else what's in the middle of the window.
  // Its answer: {at: where it is now, again(): it, drawn anew}, or null.
  function middle() {
    // (the button clicked is held at the top of the page too: what grows above it there would push it down)
    if (CLICKED && main.contains(CLICKED) && Date.now() - CLICKED_AT < 15000) {
      const r = CLICKED.getBoundingClientRect(), was = CLICKED;
      let nth = 0;
      while (sameAs(was, nth) && sameAs(was, nth) !== was) nth++;
      if (sameAs(was, nth) === was && r.bottom > 0 && r.top < window.innerHeight) return { at: r.top, clicked: true, again: function () { return sameAs(was, nth); } };
    }
    return middleMark();
  }
  // what's in the middle of the window (middle): {at, tag, words, nth: the smallest thing there that says something, found
  // again by its tag and words and which of those it is — saidAgain}, or null. Kept over a reload too (scrollBack).
  /** @param {Element} x */
  const saidOf = function (x) { return (x.textContent || "").replace(/\s+/g, " ").trim().slice(0, 200); };
  /** @param {Row} m */
  function saidAgain(m) {
    return Array.prototype.filter.call(main.getElementsByTagName(m.tag), function (/** @type {Element} */ x) { return saidOf(x) === m.words; })[m.nth] || null;
  }
  function middleMark() {
    if (!window.scrollY || !document.elementFromPoint) return null;
    let el = /** @type {HTMLElement | null} */ (document.elementFromPoint(window.innerWidth / 2, window.innerHeight / 2));
    while (el && el !== main && !saidOf(el)) el = el.parentElement;
    if (!el || el === main || !main.contains(el)) return null;
    const tag = el.tagName, words = saidOf(el);
    const nth = Array.prototype.filter.call(main.getElementsByTagName(tag), function (/** @type {Element} */ x) { return saidOf(x) === words; }).indexOf(el);
    const m = { at: el.getBoundingClientRect().top, tag: tag, words: words, nth: nth, again: function () { return saidAgain(m); } };
    return m;
  }
  function renderStill() {
    const y = window.scrollY, el = CLICKED && main.contains(CLICKED) ? CLICKED : null, was = el ? el.getBoundingClientRect().top : 0;
    render();
    window.scrollTo(window.scrollX, y);
    const now = el && sameAs(el);
    if (now) window.scrollBy(0, now.getBoundingClientRect().top - was);
  }
  // the page's own refresh (load), when it can't keep the button clicked a moment ago where it was: what changed above it
  // is more than the page can scroll back by (its top, or its end, in the way), so the redraw waits — the page as it was,
  // until the next refresh after HOLD_BACK, or one that can keep the button still. A click's own redraw always goes ahead.
  const HOLD_BACK = 3000;  // ms after a click
  // A setting's field being typed in, as it was before the page is drawn again (typingNow); then its focus and cursor put
  // back on that field, or on the same setting's field drawn anew (keepTyping), whose value is the drawer's draft. Any
  // other control with the focus (a button, a link reached by Tab) is found again as the same kind of element saying the
  // same words, and which of those it was, so a person using the keyboard isn't sent back to the top of the page each
  // time it's drawn anew (the page checks' focus_holds)
  /** @param {Element} el */
  function sayingOf(el) { return el.tagName + "|" + (el.getAttribute("aria-label") || el.textContent || "").replace(/\s+/g, " ").trim(); }
  function typingNow() {
    const el = /** @type {Field | null} */ (document.activeElement), key = el && main.contains(el) ? el.getAttribute("data-set-field") : null;
    if (!el || el === main || !main.contains(el)) return null;
    /** @type {(number | null)[] | null} */
    /** @type {[number | null, number | null] | null} */
    let caret = null;
    try { caret = [el.selectionStart, el.selectionEnd]; } catch { /* (a number field has no cursor to read) */ }
    const said = sayingOf(el), nth = Array.prototype.filter.call(main.querySelectorAll(el.tagName), function (/** @type {Element} */ x) { return sayingOf(x) === said; }).indexOf(el);
    return { el: el, key: key || "", caret: caret, said: said, nth: nth };
  }
  /** @param {{el: Field, key: string, caret: [number | null, number | null] | null, said: string, nth: number} | null} t */
  function keepTyping(t) {
    if (!t || (document.activeElement === t.el && main.contains(t.el))) return;
    if (!t.key) {
      const same = /** @type {Field | undefined} */ (Array.prototype.filter.call(main.querySelectorAll(t.el.tagName), function (/** @type {Element} */ x) { return sayingOf(x) === t.said; })[t.nth]);
      if (same && document.activeElement !== same) same.focus({ preventScroll: true });
      return;
    }
    const f = main.contains(t.el) ? t.el : /** @type {Field | null} */ (Array.prototype.find.call(main.querySelectorAll("[data-set-field]"), function (/** @type {Element} */ x) { return x.getAttribute("data-set-field") === t.key; }) || null);
    if (!f) return;
    f.focus({ preventScroll: true });
    try { if (t.caret && t.caret[0] !== null && t.caret[1] !== null) f.setSelectionRange(t.caret[0], t.caret[1]); } catch { /* (a number field has none to put back) */ }
  }
  /** @param {boolean} [refresh] */
  function render(refresh) {
    if (!ST) return;
    drawMenu();
    drawVersion();
    drawUserbar();
    applyTheme();
    const held = /** @type {Row | null} */ (middle());
    const y = window.scrollY, keep = refresh && held && held.clicked && Date.now() - CLICKED_AT < HOLD_BACK ? Array.prototype.slice.call(main.childNodes) : null;
    // (System → Access held over the page's own refresh while a step of it is open: accessHeld — the card as it is, put
    // back in place of the one drawn now)
    const heldCard = refresh && accessHeld() ? main.querySelector("#access") : null;
    const heldAt = heldCard ? { parent: heldCard.parentNode, next: heldCard.nextSibling } : null;
    const typing = typingNow();   // (a setting's field being typed in: drawn anew, it keeps the focus and the cursor)
    setHtml(main, PAGES[page]());
    const fresh = heldCard && main.querySelector("#access");
    if (fresh) fresh.replaceWith(heldCard);
    fillRows(main);
    keepTyping(typing);
    fitBars();
    fitPosters();
    reattachInfo();
    stickHeights();
    comets();
    if (window.PCDECOR) window.PCDECOR.paint(main);  // the theme's decorations (decor.js): vines round the cards, film under the title
    const again = held && held.again();
    if (again) window.scrollBy(0, again.getBoundingClientRect().top - held.at);
    if (keep && again && Math.abs(again.getBoundingClientRect().top - held.at) > 1) {  // (couldn't be kept still: as it was, for now)
      if (fresh && heldAt && heldAt.parent) heldAt.parent.insertBefore(heldCard, heldAt.next);   // (the held card back in the page as it was)
      main.replaceChildren.apply(main, keep);
      keepTyping(typing);   // (the field typed in is back: so is its focus)
      window.scrollTo(window.scrollX, y);
      reattachInfo();
      if (window.PCDECOR) window.PCDECOR.paint(main);
      return;
    }
    if (CLICKED && !main.contains(CLICKED) && document.body.contains(main)) CLICKED = held && held.clicked ? again : sameAs(CLICKED);  // (the button clicked, as it's drawn now)
    function drawMenu() {   // the menu: the page open, the tools under Tools, the health dot, the identity
      document.querySelectorAll(".nav").forEach(function (a) {
        const on = a.dataset.page === page || (a.dataset.page === "tools" && !!TOOL_PAGES[page]);
        if (a.classList.contains("on") !== on) a.classList.toggle("on", on);
        if (on && a.getAttribute("aria-current") !== "page") a.setAttribute("aria-current", "page");
        else if (!on && a.hasAttribute("aria-current")) a.removeAttribute("aria-current");
      });
      // the tools, under Tools in the menu while one of their pages is open
      const sub = document.getElementById("toolsub");
      if (sub) {
        const onTools = page === "tools" || !!TOOL_PAGES[page];
        if (sub.hidden !== !onTools) sub.hidden = !onTools;
        if (onTools && sub.dataset.for !== page) {
          sub.dataset.for = page;
          setHtml(sub, TOOL_GROUPS.map(function (g) {
            return '<div class="grp">' + esc(T(g.name)) + "</div>" + groupTools(g).map(function (t) { return '<a class="subnav' + (page === t.page ? " on" : "") + '" href="/' + t.page + '" data-nav' + (page === t.page ? ' aria-current="page"' : "") + ">" + icon(t.page) + esc(T(t.short || t.name)) + "</a>"; }).join("");
          }).join(""));
        }
      }
      const dot = sole("#dot-health");
      const c = ST.health ? ST.health.counts : null;
      dot.className = "dot " + (!c ? "" : c.fail ? "fail" : c.warn ? "warn" : "ok");
      menuCount(document.getElementById("count-tools"), countOf("tools"), TOOLS.some(function (t) { return toolBad(t.page); }));
      const bfp = document.getElementById("brandfp"), ownId = (((ST.peer || {}).own || {}).identity || {}).id || ((ST.peer || {}).own || {}).fingerprint || "";
      if (bfp && bfp.dataset.fp !== ownId) { bfp.dataset.fp = ownId; setHtml(bfp, ownId ? identicon(ownId, "menu") : ""); bfp.title = ownId ? T("{name} identity", { name: ((ST.peer || {}).own || {}).name || T("This Dionysus") }) + " " + ownId : ""; }
    }
    function drawVersion() {   // the version, and an update: being made, looked for, or to have
      const ver = document.getElementById("version"), up = ST.updates || {};
      // the stages: updating (asked of TrueNAS, until this page comes back on the new build), checking (just started, GitHub not
      // asked yet), an update to have (a button when TrueNAS can do it, else a link), or nothing to say
      const stage = updateStage(up);
      // (drawn anew only when it changed: redrawn on every refresh, the version link Tab reached would lose the focus)
      const html = '<a class="verlink" href="/system#updates" data-nav title="' + H("Updates") + '">v' + esc(ST.version) + "</a>" +  // (to System's Updates card)
        (stage === "updating" ? '<span class="update quiet">' + H("Updating…") + "</span>"
          : stage === "checking" ? '<span class="update quiet">' + H("checking…") + "</span>"
          : stage === "button" ? '<button type="button" class="update" data-act="updates-apply">' + H("Update now") + "</button>"
          : stage === "needkey" ? '<a class="update" href="/system#updates" data-nav>' + H("Update available") + "</a>"
          : stage === "link" ? '<a class="update" href="' + esc(up.repo) + (up.channel === "dev" ? "/commits/dev" : "/releases") + '" target="_blank" rel="noopener">' +
            (up.latest && up.latest !== ST.version.replace(/-dev$/, "") ? H("v{version} available ↗", { version: up.latest }) : H("newer dev build ↗")) + "</a>" : "");
      if (ver && ver.dataset.html !== html) { ver.dataset.html = html; setHtml(ver, html); }
    }
    function drawUserbar() {   // top right, made once: the language menu and the sign-out button
      let bar = /** @type {HTMLElement | null} */ (document.getElementById("userbar"));
      if (!bar) {
        // Top right: the language menu and the sign-out button.
        bar = document.createElement("div");
        bar.id = "userbar";
        bar.className = "userbar";
        bar.appendChild(PCI18N.picker());
        if (ST.auth && ST.auth.enabled) {
          const who = document.createElement("span");
          setHtml(who, '<button type="button" class="signout" title="' + H("Sign Out") + '" aria-label="' + H("Sign Out") + '">' +
            '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path fill="currentColor" d="M17 7l-1.41 1.41L18.17 11H8v2h10.17l-2.58 2.58L17 17l5-5zM4 5h8V3H4c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h8v-2H4V5z"/></svg></button>');
          who.className = "whobox";
          sole("button", who).addEventListener("click", function () { void api("/logout", {}).then(function () { location.reload(); }).catch(function (e) { toast(e.message, true); }); });
          bar.appendChild(who);
        }
        sole(".shell").appendChild(bar);
      }
    }
  }
  // Library Health's legend stays at the top of the window, and the table's column names just under it
  function stickHeights() {
    const ls = main.querySelector(".lstick");
    if (ls) main.style.setProperty("--lstick", ls.offsetHeight + "px");
  }
  window.addEventListener("resize", stickHeights);

  // Scroll to a part of a page — once it's there: a page whose data is still loading draws it a little later
  // @testable: recordId — the anchor of a Plex record on any page that lists records (Plex Checks, File Checks, the Library's
  // Health view): rec-<library>-<rating key>. recordLink(page, library, key) is the link to it — /plexchecks#rec-1-190: the
  // page opens on that library, on the page of its list that holds the record, scrolled to it and marked a moment (REVEAL)
  /** @param {string} lib @param {unknown} rk */
  function recordId(lib, rk) { return "rec-" + String(lib).replace(/[^\w]/g, "_") + "-" + String(rk).replace(/[^\w]/g, "_"); }
  /** @param {string} pageName @param {string} lib @param {unknown} rk */
  function recordLink(pageName, lib, rk) { return "/" + pageName + "#" + recordId(lib, rk); }
  // @end
  let REVEAL = /** @type {{lib: string, rk: string, id: string}|null} */ (null);  // the record a link asked for: {lib, rk, id}, until it's been scrolled to
  /** @param {string} hash */
  function reveal(hash) {
    const m = /^rec-(\w+?)-(\w+)$/.exec(hash || ""), lib = m && m[1], rk = m && m[2];
    if (!lib || !rk) return false;
    REVEAL = { lib: lib, rk: rk, id: hash };
    LIB.key = lib; LIB.healthOffset = 0;
    return true;
  }
  /** @param {string} id @param {number} [tries] */
  function scrollToSoon(id, tries) {
    const target = document.getElementById(id);
    if (target) { if (REVEAL && REVEAL.id === id) setTimeout(function () { REVEAL = null; }, 2500); unfold(target); target.scrollIntoView({ block: "start" }); return; }
    if ((tries || 0) < 30) setTimeout(function () { scrollToSoon(id, (tries || 0) + 1); }, 100);
  }
  // A click under way (the button pressed, not yet released — and a moment after, while its click lands): redrawing
  // then would swap the element out from under the pointer and lose the click, so the refresh waits
  let POINTER_AT = 0;
  document.addEventListener("pointerdown", function () { POINTER_AT = Date.now() + 1e9; }, true);
  document.addEventListener("pointerup", function () { POINTER_AT = Date.now(); }, true);
  document.addEventListener("pointercancel", function () { POINTER_AT = Date.now(); }, true);
  function interacting() { return Date.now() - POINTER_AT < 400; }
  // Text selected on the page (to copy): redrawing would lose it, so the refresh waits until it's gone — or until it's
  // copied: then it has done its work, and a selection left behind (a pairing code copied to the other Dionysus, say)
  // doesn't hold the page still for good
  let COPIED = false;
  document.addEventListener("copy", function () { COPIED = true; }, true);
  document.addEventListener("selectionchange", function () { COPIED = false; });
  function selecting() {
    const sel = window.getSelection && window.getSelection();
    if (COPIED || !sel || sel.isCollapsed || !sel.rangeCount) return false;
    const node = sel.getRangeAt(0).commonAncestorContainer;
    return main.contains(node);
  }
  function editing() {
    if (main.querySelector(".pick.open")) return true;  // a dropdown is open
    const a = /** @type {Field | null} */ (document.activeElement);
    // Typing or picking in a field holds re-drawing off; a ticked box doesn't.
    return a && main.contains(a) && /INPUT|SELECT|TEXTAREA/.test(a.tagName) && a.type !== "checkbox" && a.type !== "radio";
  }

  /** @type {string | null} */
  let build = null;  // the server's fingerprint of these files (server.py BUILD)
  // the page open, and the library open on it, told with every state the page asks for: the server works out what they
  // show first (evaluate.py: Evaluator.focus) — and the inspector reads that library's files first
  function focusQuery() {
    if (!TOOL_PAGES[page] && !HEALTH_PAGES[page]) return "";
    const tu = TOOL[page], key = tu ? tu.key : HEALTH_PAGES[page] ? LIB.key : "";
    return "?focus=" + encodeURIComponent(page + ":" + (key || ""));
  }
  // (the page's own refresh asks only once the last answer is in: a slow server's answers aren't stacked up, each drawn
  // in turn once they all come in — but one that never comes doesn't stop it: after LOAD_WAIT it asks again)
  let loadAsked = 0, loadNo = 0, loadFloor = 0;
  const LOAD_WAIT = 30000;
  // (an answer is drawn only if it's newer than the last one drawn and than the last save: answers can come back out of
  // order on a busy server, and one asked before a save would put back what was there before it — what was just typed)
  function saved() { loadFloor = loadNo + 1; }
  function load() {
    const no = ++loadNo;
    loadAsked = Date.now();
    return api("/api/state" + focusQuery()).finally(function () { if (no === loadNo) loadAsked = 0; }).then(function (st) {
      if (no < loadFloor) return;
      loadFloor = no;
      // A new version of the web UI (after an update or devtools): reload so this tab runs it.
      // Unsaved changes are sent first; the next refresh reloads.
      if (build && st.build && st.build !== build && !Object.keys(pending).length) { location.reload(); return; }
      build = build || st.build;
      ST = st;
      retriesChanged(st);
      jobEnded(st);
      itemMoved(st);
      if (!Object.keys(pending).length) S = st.settings;
      if (!editing() && !selecting() && !interacting()) render(true);
      lookIfDue();
    }).catch(function () {
      if (!ST) setHtml(main, '<p class="muted">' + H("Can’t reach the Dionysus service. Retrying…") + "</p>");
      else if (UPDATING || (ST.updates || {}).updating) render();  // (away while it restarts: still "Updating…")
    });
  }

  /** @param {string} p @param {boolean} push */
  function go(p, push) {
    p = ALIAS[p] || p;
    page = PAGES[p] ? p : "health";
    if (page === "ssd") EST = {};  // the what-if sliders start from your settings every time
    if (push) history.pushState({}, "", "/" + page);
    else if (location.pathname !== "/" + page && location.pathname !== "/") history.replaceState({}, "", "/" + page + location.hash);
    document.title = "Dionysus – " + ({ health: T("Health"), caching: T("Caching"), ssd: T("SSD Cache"), library: T("Library"), tools: T("Tools"), processes: T("Processes"), mirrors: T("Mirror"), activity: T("Metrics"), system: T("System") }[page] ||
      (toolOf(page) || { name: page }).name);
    render();
    window.scrollTo(0, 0);
    if (!editing()) main.focus({ preventScroll: true });   // (a field being typed in keeps the focus)
    lookIfDue();
  }
  // The Mirror page open: a look for mirrors by itself (sync.py discover, which also compares each mirror chosen) — when
  // there's never been one, a library the last one didn't score, or an hour since; at most every 10 minutes from this tab,
  // and only while looking by itself is on (sync.discover) and there's a sign-in to list the servers from.
  let LOOKED = 0;
  function lookIfDue() {
    if (!ST || page !== "mirrors") return;
    const sy = ST.sync || {}, p2 = ST.plex2 || {}, libs = ((ST.library || {}).libraries || []).filter(function (/** @type {Row} */ l) { return l.kind; });
    if (sy.running || !p2.signed_in || !(S.sync || {}).discover || Date.now() - LOOKED < 600000) return;
    const compared = sy.compared || [], now = Date.now() / 1000;
    if (sy.discovered_at && now - sy.discovered_at < 3600 && !libs.some(function (/** @type {Row} */ l) { return compared.indexOf(String(l.key)) < 0; })) return;
    LOOKED = Date.now();
    try { api("/api/sync/discover", {}).then(function () { void load(); }).catch(function () {}); } catch { /* (the page drawn offline: nothing to ask) */ }
  }

  // --------------------------------------------------------------- events
  document.addEventListener("mouseover", /** @param {On<MouseEvent>} e */ function (e) {
    const hit = e.target.closest && e.target.closest("[data-tip]");
    const wrap = hit && hit.closest(".chartwrap");
    document.querySelectorAll(".chart-tip").forEach(function (t) { if (!wrap || !wrap.contains(t)) t.hidden = true; });
    if (!wrap) return;
    const tip = sole(".chart-tip", wrap), box = wrap.getBoundingClientRect(), r = hit.getBoundingClientRect();
    tip.textContent = /** @type {string} */ (hit.dataset.tip);
    tip.hidden = false;
    const left = r.left - box.left + r.width / 2 - tip.offsetWidth / 2;
    tip.style.left = Math.max(0, Math.min(box.width - tip.offsetWidth, left)) + "px";
    tip.style.top = "0px";
  });

  // ---- the ⓘ's bubble (bubble.js), its message to translate said and its HTML put in the app's own way
  PCBubble.use({ words: esc, set: setHtml });
  function reattachInfo() { PCBubble.reattach(); }
  document.addEventListener("keydown", /** @param {On<KeyboardEvent>} e */ function (e) {
    // Tiles that open a detailed view work from the keyboard too
    if ((e.key === "Enter" || e.key === " ") && e.target.matches && e.target.matches("[data-goto]")) { e.preventDefault(); e.target.click(); }
  });

  document.addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) {
    // ↺ on the Optimizer page and the second server's pairs: back to the default
    const orv = e.target.closest("[data-optlib-revert], [data-p2lib-revert], [data-peerurl-revert], [data-stfolder-revert], [data-lhcheck-revert], [data-lhlang-revert], [data-lhquality-revert]");
    if (orv) {
      revertClick(e, orv);
      return;
    }
    const sr = e.target.closest("[data-libsec-revert]");
    if (sr) {
      e.preventDefault();
      saveLibSeconds(sr.dataset.libsecRevert || "", null);
      render();
      return;
    }
    if (PCBubble.click(e)) return;   // (an ⓘ: its bubble, and nothing more)
    const goTile = e.target.closest("[data-goto]");  // (not "go": that's the page switcher, used below)
    if (goTile && !e.target.closest(".info")) {
      tileClick(goTile);
      return;
    }
    const cv = e.target.closest("[data-cov-lib], [data-cov-mode], [data-cov-by]");
    if (cv) {
      coverageClick(cv);
      return;
    }
    const mu = e.target.closest("[data-map-use]");
    if (mu) { saveMapping(mu.dataset.mapServer || "plex", /** @type {string} */ (mu.dataset.mapUse), /** @type {string} */ (mu.dataset.mapLocal)); return; }   // (a server card's or Health's Use: a library's folder mapped where TrueNAS mounts it or its files were found)
    const sl = e.target.closest("[data-skips-lib]");
    if (sl) { skipsLib = /** @type {string} */ (sl.dataset.skipsLib); render(); return; }
    const lr = e.target.closest("[data-lasts-range]");
    if (lr) {
      lastsRange = /** @type {string} */ (lr.dataset.lastsRange);
      try { localStorage.setItem("pc-lasts-range", lastsRange); } catch { /* storage unavailable */ }
      render();
      return;
    }
    const lf = e.target.closest("[data-lasts-first]");
    if (lf) {
      lastsFirst = !lastsFirst;
      try { localStorage.setItem("pc-lasts-first", lastsFirst ? "show" : "hide"); } catch { /* storage unavailable */ }
      lastsFreshUpdate(null);
      return;
    }
    const lb = e.target.closest("[data-lasts-view], [data-lasts-tier]");
    if (lb) {
      if (lb.dataset.lastsView) lastsView = lb.dataset.lastsView; else lastsTier = /** @type {string} */ (lb.dataset.lastsTier);
      try { localStorage.setItem("pc-lasts-view", lastsView); localStorage.setItem("pc-lasts-tier", lastsTier); } catch { /* storage unavailable */ }
      render();
      return;
    }
    const seg = e.target.closest("[data-period], [data-chart]");
    if (seg) {
      if (seg.dataset.period) actPeriod = seg.dataset.period; else chartMetric = /** @type {string} */ (seg.dataset.chart);
      try { localStorage.setItem("pc-period", actPeriod); localStorage.setItem("pc-chart", chartMetric); } catch { /* storage unavailable */ }
      render();
      return;
    }
    const a = e.target.closest("a.nav, a[data-nav]");
    if (a && !e.metaKey && !e.ctrlKey) {
      navClick(e, a);
      return;
    }
    // (proving who you are in a step, prove.js's buttons: another way picked, or a passkey's)
    const pv = e.target.closest("#access [data-prove-passkey]");
    if (pv) { action("prove-passkey", pv); return; }
    const t = e.target.closest("[data-toggle],[data-guide],[data-act],[data-copy]");
    if (!t) return;
    if (t.dataset.toggle) {
      if (t.disabled || !SWITCHES[t.dataset.toggle]) return;
      const sec = t.dataset.toggle;   // (Now Playing Cache's switch, in its card's heading: the setting nowplaying_enabled)
      saveSetting(SWITCHES[sec] || "", null, !S[sec].enabled).catch(function (err) { toast(T("Not saved: {why}", { why: err.message })); });
      render();
    } else if (t.dataset.guide) {
      guides[t.dataset.guide] = !guides[t.dataset.guide];
      renderStill();
    } else if (t.dataset.copy) {
      copyText(t.dataset.copy);
    } else {
      action(t.dataset.act || "", t);
    }
  });
  /** @param {On<MouseEvent>} e @param {Field} orv */
  function revertClick(e, orv) {   // ↺ pressed: the setting back to its default
    e.preventDefault();
    if (orv.dataset.lhlangRevert !== undefined) {
      saveSetting("library_health_subtitle_language", null, undefined).catch(function (err) { toast(T("Not saved: {why}", { why: err.message })); });   // (back to its default)
      LIB.health = {};
    } else if (orv.dataset.lhqualityRevert !== undefined) {
      saveSetting("library_health_audio_quality", null, undefined).catch(function (err) { toast(T("Not saved: {why}", { why: err.message })); });   // (back to its default)
      LIB.health = {};
    } else if (orv.dataset.optlibRevert !== undefined) {
      const libs = JSON.parse(JSON.stringify((S.optimizer || {}).libraries || {}));
      const lib = libs[orv.dataset.optlibRevert] = /** @type {Row} */ (optChoices(orv.dataset.optlibRevert));
      const field = orv.dataset.field || "";
      lib[field] = ((ST.optimizer_defaults || {}).library || {})[field];
      queueSave("optimizer", "libraries", libs, true);
    } else if (orv.dataset.lhcheckRevert !== undefined) {
      const lh = JSON.parse(JSON.stringify((S.library_health || {}).checks || {}));
      delete lh[orv.dataset.lhcheckRevert];
      queueSave("library_health", "checks", lh, true);
    } else if (orv.dataset.stfolderRevert !== undefined) {  // (a library's Syncthing folder: found by itself again)
      const sfl = Object.assign({}, (S.syncthing || {}).folders || {});
      delete sfl[orv.dataset.stfolderRevert];
      queueSave("syncthing", "folders", sfl, true);
    } else if (orv.dataset.peerurlRevert !== undefined) {  // (the other Dionysus's address: found by itself again)
      const svs = JSON.parse(JSON.stringify((S.peer || {}).servers || {}));
      delete svs[orv.dataset.peerurlRevert];
      queueSave("peer", "servers", svs, true);
    } else {
      void mirrorChoose(orv.dataset.p2libRevert || "", "unset");  // (the Mirror page's row: back to not decided)
    }
    render();
  }
  /** @param {Field} goTile */
  function tileClick(goTile) {   // a tile that opens a detailed view: scrolled to it
    const where = (goTile.dataset.goto || "").split(":");
    if (where[0] === "lasts" && where[1]) {
      lastsView = where[1];
      try { localStorage.setItem("pc-lasts-view", lastsView); } catch { /* storage unavailable */ }
      render();
    }
    const el = document.getElementById(where[0] || "");
    if (el) el.scrollIntoView({ block: "start" });  // (a smooth scroll would be cut short by the next refresh)
  }
  /** @param {Field} cv */
  function coverageClick(cv) {   // the coverage chart's library, mode or grouping picked
    if (cv.dataset.covLib) covLib = cv.dataset.covLib;
    else if (cv.dataset.covMode) covMode = cv.dataset.covMode;
    else covBy = Number(cv.dataset.covBy);
    try { localStorage.setItem("pc-cov-mode", covMode); localStorage.setItem("pc-cov-by", String(covBy)); } catch { /* storage unavailable */ }
    covHover = null;
    render();
  }
  /** @param {On<MouseEvent>} e @param {Field} a */
  function navClick(e, a) {   // a link to another page of the app: opened here, scrolled to the part it names
    e.preventDefault();
    const parts = (a.getAttribute("href") || "").split("#");
    const toRecord = reveal(parts[1] || "");
    go((parts[0] || "").replace("/", ""), true);
    if (parts[1]) { if (toRecord) history.replaceState({}, "", location.pathname + "#" + parts[1]); scrollToSoon(parts[1], toRecord ? -70 : 0); }  // (a record: up to 10 s, for its list to come in)
  }

  const ACTIONS = {   // each data-act (or data-change) and what it does
    "theme-download": actThemeDownload,
    "theme-upload": actThemeUpload,
    "theme-remove": actThemeRemove,
    "recheck": actRecheck,
    "optimize-sel": actOptimizeSel,
    "opt-all": actOptAll,
    "opt-page": actOptAll,
    "optimizer-survey": actOptimizerSurvey,
    "opt-adopt": actOptAdopt,
    "opt-retry": actOptRetry,
    "opt-page-go": actOptPageGo,
    "optimize-cancel": actOptimizeCancel,
    "optimizer-check": actOptimizerCheck,
    "updates-apply": actUpdatesApply,
    "updates-check": actUpdatesCheck,
    "tool-lib": actToolLib,
    "tool-swap": actToolSwap,
    "poster-zoom": actPosterZoom,
    "merge-field": actMergeField,
    "sync-field": actSyncField,
    "agents-field": actAgentsField,
    "tool-switch": actToolSwitch,
    "tool-switch-revert": actToolSwitch,
    "tool-sel": actToolSel,
    "lh-retry": actLhRetry,
    "lh-scan": actLhScan,
    "lh-action": actLhAction,
    "lh-fix-all": actLhFixAll,
    "lh-fix-all-yes": actLhFixAllYes,
    "lh-fix-all-no": actLhFixAllNo,
    "lh-show": actLhShow,
    "tool-page": actToolPage,
    "tool-pagesel": actToolPagesel,
    "tool-all": actToolAll,
    "tool-scan": actToolScan,
    "tool-apply": actToolApply,
    "tool-backup": actToolBackup,
    "job-revert": actJobRevert,
    "plex-revert": actPlexRevert,
    "job-rollback-ask": actJobRollbackAsk,
    "job-rollback-no": actJobRollbackNo,
    "job-rollback": actJobRollback,
    "tool-chip": actToolChip,
    "tool-history": actToolHistory,
    "tool-apply-no": actToolApplyNo,
    "tool-apply-yes": actToolApplyYes,
    "trash": actTrash,
    "conv": actConv,
    "optimize-covers": actOptimizeCovers,
    "mig": actMig,
    "queue-remove": actQueueRemove,
    "mig-nodelete": actMigNodelete,
    "mig-apple": actMigApple,
    "proc-open": actProcOpen,
    "proc-failed": actProcFailed,
    "proc-retry": actProcRetry,
    "proc-chart": actProcChart,
    "trust-steps": actTrustSteps,
    "file-toggle": actFileToggle,
    "lib-view": actLibView,
    "lh-open": actLhOpen,
    "lh-ignore": actLhIgnore,
    "lh-restore": actLhIgnore,
    "sync-discover": actSyncDiscover,
    "mirror-set": actMirrorSet,
    "lib-tab": actLibTab,
    "lib-page": actLibPage,
    "lh-page": actLhPage,
    "lib-block": actLibBlock,
    "lib-open": actLibOpen,
    "lib-survey": actLibSurvey,
    "proc-sort": actProcSort,
    "proc-page": actProcPage,
    "job": actJob,
    "benchmark": actBenchmark,
    "warmup-run": actWarmupRun,
    "lasts-reset": actLastsReset,
    "warmup-stop": actWarmupStop,
    "mqtt-retry": actMqttRetry,
    "https-add": actHttpsAdd,
    "https-remake": actHttpsRemake,
    "acct-step": actAcctStep,
    "acct-cancel": actAcctCancel,
    "prove-passkey": actProvePasskey,
    "password-set": actPasswordSet,
    "account-remove": actPasswordSet,
    "recovery-new": actPasswordSet,
    "recovery-remove": actPasswordSet,
    "totp-off": actPasswordSet,
    "passkey-remove": actPasswordSet,
    "passkeys-remove": actPasswordSet,
    "totp-setup": actTotpSetup,
    "totp-finish": actTotpFinish,
    "passkey-add": actPasskeyAdd,
    "totp-cancel": actTotpCancel,
    "recovery-next": actRecoveryNext,
    "recovery-back": actRecoveryBack,
    "recovery-cancel": actRecoveryCancel,
    "recovery-keep": actRecoveryKeep,
    "recovery-download": actRecoveryDownload,
    "retest": actRetest,
    "plex-signin": actPlexSignin,
    "plex-lan": actPlexLan,
    "plex-iface": actPlexIface,
    "plex-urls": actPlexUrls,
    "syncthing-address": actSyncthingAddress,
    "plex2-signin": actPlex2Signin,
    "plex2-address": actPlex2Address,
    "fold-all": actFoldAll,
    "server-add-open": actServerAddOpen,
    "server-add": actServerAdd,
    "server-remove": actServerRemove,
    "tls-trust": actTlsTrust,
    "syncthing-test": actSyncthingTest,
    "peer-pair": actPeerPair,
    "peer-unpair": actPeerPair,
    "peer-test": actPeerPair
  };
  /** @param {string} act @param {Field} el */
  function action(act, el) {
    const run = Object.prototype.hasOwnProperty.call(ACTIONS, act) ? /** @type {Row} */ (ACTIONS)[act] : null;
    if (run) run(el, act);
  }
  /** @param {Row} el */
  function actThemeDownload(el) {
    location.href = "/api/themes/download?id=" + encodeURIComponent(el.dataset.id);
  }
  function actThemeUpload() {
    const tf = document.getElementById("theme-file"); if (tf) tf.click();
  }
  /** @param {Row} el */
  function actThemeRemove(el) {
    api("/api/themes/remove", { id: el.dataset.id }).then(function (r) { S = r.settings; if (ST) ST.settings = S; toast(T("Removed")); return load(); }).catch(function (e) { toast(e.message, true); });
  }
  function actRecheck() {
    api("/api/checks", { rescan: true }).then(function () { toast(T("Checking…")); ST.checking = true; render(); }).catch(function (e) { toast(e.message, true); });
  }
  /** @param {Row} el */
  function actOptimizeSel(el) {
    // the files ticked in one library — every one of them (All): the whole library, its conflict copies too
    const ok = el.dataset.key, ou = toolPicks("optimizer"), opaths = (optState(ok).data || {}).paths || [];
    const picked = opaths.filter(function (/** @type {string} */ p) { return ou.sel[p]; });
    if (!picked.length) return;
    // ZFS settings not right yet: ask first (each file would be written now and again after the change)
    const zs = ((((ST.optimizer || {}).libraries || {})[ok] || {}).zfs || {}).status;
    if (zs === "warn" && optChoices(ok).sync && !el.dataset.confirmed) { OPT_CONFIRM = ok; render(); return; }
    OPT_CONFIRM = null;
    el.disabled = true;
    api("/api/optimize/library", picked.length === opaths.length ? { library: ok } : { library: ok, files: picked }).then(function (r) {
      picked.forEach(function (/** @type {string} */ p) { delete ou.sel[p]; });
      toast(r.started ? T("Optimizing…") : r.queued ? T("Added to the queue") : T("Already queued, or the optimizer isn’t set up"));
      optState(ok).at = 0; void load();
    }).catch(function (e) { toast(e.message, true); render(); });
  }
  /** @param {Row} el @param {string} act */
  function actOptAll(el, act) {  // every file of the library to optimize, on every page — or the page open
    const ak = el.dataset.key, ad = optState(ak).data || {}, asel = toolPicks("optimizer").sel;
    (act === "opt-all" ? ad.paths || [] : (ad.files || []).map(function (/** @type {Row} */ f) { return f.path; })).forEach(function (/** @type {string} */ p) { if (el.checked) asel[p] = true; else delete asel[p]; });
    OPT_CONFIRM = null; render();
  }
  /** @param {Row} el */
  function actOptimizerSurvey(el) {
    el.disabled = true; api("/api/optimizer/survey", {}).then(function () { ST.optimizer.surveying = true; render(); setTimeout(load, 1500); }).catch(function (e) { toast(e.message, true); });
  }
  /** @param {Row} el */
  function actOptAdopt(el) {  // another Dionysus's optimizer choices copied to this library here (peers.adopt_choices)
    el.disabled = true;
    api("/api/optimize/adopt", { library: el.dataset.key, instance: el.dataset.instance }).then(function (r) {
      S = r.settings; if (ST) ST.settings = S;
      toast(r.changed.length ? T("The choices are the same as the other side’s now") : T("Already the same"));
      return load();
    }).catch(function (e) { toast(e.message, true); render(); });
  }
  /** @param {Row} el */
  function actOptRetry(el) {
    const ro = optState(el.dataset.key); ro.error = null; ro.asked = null; render();
  }
  /** @param {Row} el */
  function actOptPageGo(el) {
    optState(el.dataset.key).offset = Number(el.dataset.offset) || 0; render();
  }
  function actOptimizeCancel() {
    OPT_CONFIRM = null; render();
  }
  /** @param {Row} el */
  function actOptimizerCheck(el) {
    el.disabled = true;
    api("/api/optimizer/check", {}).then(function () { void load(); }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actUpdatesApply(el) {
    el.disabled = true;
    api("/api/updates/apply", {}).then(function () { UPDATING = true; render(); })
      .catch(function (e) { toast(e.message); el.disabled = false; });
  }
  /** @param {Row} el */
  function actUpdatesCheck(el) {
    el.disabled = true; api("/api/updates/check", {}).then(function () { setTimeout(load, 1500); }).catch(function (e) { toast(e.message); });
  }
  /** @param {Row} el */
  function actToolLib(el) {  // (load: the library opened is worked out first)
    OPT_CONFIRM = null; toolPicks(el.dataset.tool).key = el.dataset.key; toolPicks(el.dataset.tool).sel = {}; toolPicks(el.dataset.tool).confirm = false; toolPicks(el.dataset.tool).offset = 0; render(); void load();
  }
  /** @param {Row} el */
  function actToolSwap(el) {  // the comparison card's arrow: the next side of the row kept instead (round and round)
    const wt = el.dataset.tool, wrow = (((toolState(wt).scan || {}).rows) || []).filter(function (/** @type {Row} */ r) { return r.id === el.dataset.id; })[0];
    if (wrow) {
      const keys = SWAP_KEYS[wt](wrow), kept = toolPicks(wt).keep[el.dataset.id] || keys[0];
      toolPicks(wt).keep[el.dataset.id] = keys[(keys.indexOf(kept) + 1) % keys.length];
      toolPicks(wt).confirm = false;
      // turned round, the row is ticked: the way chosen is the one Apply is to take — unless, drawn turned, it can't be
      // ticked (a red chip: toolCards' can), when it's left unticked
      toolPicks(wt).sel[el.dataset.id] = true;
      render();
      if ((toolPicks(wt).can || []).indexOf(el.dataset.id) < 0) delete toolPicks(wt).sel[el.dataset.id];
    }
  }
  /** @param {Row} el */
  function actMergeField(el) {
    MERGE_FIELD = MERGE_FIELD && MERGE_FIELD.row === el.dataset.id && MERGE_FIELD.id === el.dataset.f ? null : { row: el.dataset.id, id: el.dataset.f }; delete TOOL_OPEN["merge:" + el.dataset.id]; renderStill();
  }
  /** @param {Row} el */
  function actAgentsField(el) {
    AGENTS_FIELD = AGENTS_FIELD && AGENTS_FIELD.row === el.dataset.id && AGENTS_FIELD.id === el.dataset.f ? null : { row: el.dataset.id, id: el.dataset.f }; delete TOOL_OPEN[(el.dataset.tool || "agents") + ":" + el.dataset.id]; renderStill();
  }
  /** @param {Row} el */
  function actSyncField(el) {
    SYNC_FIELD = SYNC_FIELD && SYNC_FIELD.row === el.dataset.id && SYNC_FIELD.id === el.dataset.f ? null : { row: el.dataset.id, id: el.dataset.f }; delete TOOL_OPEN["sync:" + el.dataset.id]; renderStill();
  }
  /** @param {Row} el @param {string} act */
  function actToolSwitch(el, act) {
    // a tool's option for this library: saved under tools.<tool>.<library>, and the page redrawn at once from the rows it has
    const sname = el.dataset.tool, skey = el.dataset.key, sopt = el.dataset.opt, st2 = toolState(sname);
    const decl = (st2.options || []).filter(function (/** @type {Row} */ o) { return o.id === sopt; })[0] || {};
    const sval = act === "tool-switch-revert" ? decl.default : el.tagName === "SELECT" ? el.value : el.checked;
    const all = JSON.parse(JSON.stringify((S.tools || {})[sname] || {}));
    all[skey] = Object.assign({}, all[skey] || {});
    if (act === "tool-switch-revert") delete all[skey][sopt]; else all[skey][sopt] = sval;
    if (!Object.keys(all[skey]).length) delete all[skey];
    queueSave("tools", sname, all, true);
    st2.enabled = st2.enabled || {}; st2.enabled[skey] = Object.assign({}, st2.enabled[skey] || {}); st2.enabled[skey][sopt] = sval;
    toolPicks(sname).sel = {}; toolPicks(sname).confirm = false;
    renderStill();
  }
  /** @param {Row} el */
  function actToolSel(el) {
    toolPicks(el.dataset.tool).sel[el.dataset.id] = el.checked; toolPicks(el.dataset.tool).confirm = false; render();
  }
  function actLhRetry() {
    delete LIB.health[LIB.key || ""]; render();
  }
  /** @param {Row} el */
  function actLhScan(el) {  // Scan Again on a check page whose findings are worked out in the background (Mirror Checks)
    el.disabled = true;
    api("/api/library/health/scan", { library: el.dataset.key, category: el.dataset.cat }).then(function (r) { if (!r.started) toast(T("Already running")); void load(); })
      .catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actLhAction(el) {  // a finding's action, under its chip (Mirror Checks' Scan Folder, a check's Fix)
    el.disabled = true;
    api("/api/library/health/action", { library: el.dataset.key, item: el.dataset.item, check: el.dataset.check }).then(function (r) { toast(msg(r.said)); void load(); })
      .catch(function (e) { toast(e.message, true); render(); });
  }
  /** @param {Row} el */
  function actLhFixAll(el) {  // Fix all N on a check: asked first
    LH_FIX_CONFIRM = el.dataset.key + ":" + el.dataset.check; render();
  }
  function actLhFixAllNo() {
    LH_FIX_CONFIRM = null; render();
  }
  /** @param {Row} el */
  function actLhFixAllYes(el) {  // every live finding of the check fixed, as one process (the same route as each finding's Fix)
    el.disabled = true; LH_FIX_CONFIRM = null;
    api("/api/library/health/action", { library: el.dataset.key, check: el.dataset.check, all: true }).then(function (r) { toast(msg(r.said)); void load(); })
      .catch(function (e) { toast(e.message, true); render(); });
  }
  /** @param {Row} el */
  function actLhShow(el) {  // a tool's chips on the Library page shown or hidden: the view only, kept as the tools' switches are
    const shown = JSON.parse(JSON.stringify((S.library_health || {}).checks || {}));
    shown[el.dataset.id] = el.dataset.on === "1";
    queueSave("library_health", "checks", shown, true);
    render();
  }
  /** @param {Row} el */
  function actToolPage(el) {
    toolPicks(el.dataset.tool).offset = Number(el.dataset.offset) || 0; render();
  }
  /** @param {Row} el */
  function actToolPagesel(el) {  // the rows on the page open that can be ticked
    const pu = toolPicks(el.dataset.tool);
    (pu.pageCan || []).forEach(function (/** @type {string} */ id) { if (el.checked) pu.sel[id] = true; else delete pu.sel[id]; });
    pu.confirm = false; render();
  }
  /** @param {Row} el */
  function actToolAll(el) {
    const tu = toolPicks(el.dataset.tool);  // (the rows that can be ticked, as last drawn: toolCards)
    tu.sel = {}; if (el.checked) (tu.can || []).forEach(function (/** @type {string} */ id) { tu.sel[id] = true; });
    tu.confirm = false; render();
  }
  /** @param {Row} el */
  function actToolScan(el) {
    el.disabled = true;
    const su = toolPicks(el.dataset.tool);
    su.sel = {}; su.confirm = false; (su.tried = su.tried || {})[su.key] = true; su.scanAt = Date.now() / 1000;
    render();
    api("/api/tools/" + el.dataset.tool, { action: "scan", library: su.key, refresh: true }).then(function () { void load(); }).catch(function (e) { su.scanAt = 0; toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actToolApply(el) {
    toolPicks(el.dataset.tool).confirm = true; render();
  }
  /** @param {Row} el */
  function actToolBackup(el) {  // a snapshot taken, a backup you say you've made, or the last error dismissed
    const how = el.dataset.how;
    el.disabled = true;
    if (how === "snapshot") el.textContent = T("Taking the snapshot…");
    api("/api/tools/snapshot", { library: el.dataset.key, action: how === "snapshot" ? "take" : how === "dismiss" ? "dismiss" : "ack", how: how, tool: el.dataset.tool })
      .then(function () { READY = {}; render(); }).catch(function (e) { READY = {}; toast(e.message, true); render(); });
  }
  /** @param {Row} el */
  function actJobRevert(el) {  // a tool's run undone from its backup: the files it changed put back
    el.disabled = true; el.textContent = T("Reverting…");
    api("/api/job", { action: "revert", job: el.dataset.job }).then(function (r) { toast(T("Reverted: {ok} put back, {failed} not", { ok: r.reverted, failed: r.failed })); PROC = null; void load(); })
      .catch(function (e) { toast(e.message, true); PROC = null; void load(); });
  }
  /** @param {Row} el */
  function actPlexRevert(el) {  // Plex's records put back from a backup of them (plexbackup.py)
    el.disabled = true; el.textContent = T("Reverting…");
    api("/api/job", { action: "plex_revert", id: el.dataset.id }).then(function (r) { toast(T("Put back: {ok} records, {failed} not", { ok: r.restored, failed: r.failed })); PROC = null; void load(); })
      .catch(function (e) { toast(e.message, true); PROC = null; void load(); });
  }
  /** @param {Row} el */
  function actJobRollbackAsk(el) {
    ROLLBACK_CONFIRM = el.dataset.job; render();
  }
  function actJobRollbackNo() {
    ROLLBACK_CONFIRM = null; render();
  }
  /** @param {Row} el */
  function actJobRollback(el) {  // the whole dataset rolled back to the run's snapshot
    el.disabled = true; el.textContent = T("Rolling back…"); ROLLBACK_CONFIRM = null;
    api("/api/job", { action: "rollback", job: el.dataset.job }).then(function (r) { toast(T("Rolled back to {names}", { names: (r.rolled_back || []).join(", ") })); PROC = null; void load(); })
      .catch(function (e) { toast(e.message, true); PROC = null; void load(); });
  }
  /** @param {Row} el */
  function actToolChip(el) {  // the one chip open on its card (and its pair on the other sides): another closes it
    const ck = el.dataset.tool + ":" + el.dataset.card, cur = TOOL_OPEN[ck];
    TOOL_OPEN[ck] = cur && cur.id === el.dataset.id ? null : { id: el.dataset.id, pair: el.dataset.pair || "", group: el.dataset.group };
    if (MERGE_FIELD && MERGE_FIELD.row === el.dataset.card) MERGE_FIELD = null;
    if (SYNC_FIELD && SYNC_FIELD.row === el.dataset.card) SYNC_FIELD = null;
    if (AGENTS_FIELD && AGENTS_FIELD.row === el.dataset.card) AGENTS_FIELD = null;
    renderStill();
  }
  /** @param {Row} el */
  function actToolHistory(el) {
    const th = toolPicks(el.dataset.tool), open = th.history !== undefined ? th.history : true; th.history = !open; renderStill();
  }
  /** @param {Row} el */
  function actToolApplyNo(el) {
    toolPicks(el.dataset.tool).confirm = false; render();
  }
  /** @param {Row} el */
  function actToolApplyYes(el) {
    el.disabled = true;
    const au = toolPicks(el.dataset.tool), ids = Object.keys(au.sel).filter(function (k) { return au.sel[k]; }), choices = /** @type {Row} */ ({});
    ids.forEach(function (id) { if (au.keep && au.keep[id]) choices[id] = { keep_key: au.keep[id] }; });
    au.sel = {}; au.confirm = false; au.history = true; au.openLatest = true;
    api("/api/tools/" + el.dataset.tool, { action: "apply", ids: ids, choices: choices }).then(function () { PROC = null; void load(); }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actTrash(el) {
    // a file a tool set aside: put back, or (once held) deleted now (trash.py)
    el.disabled = true;
    api("/api/trash", { path: el.dataset.path, action: el.dataset.trash }).then(function () { void load(); }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actConv(el) {
    // a converted file's original: delete now, keep both, or ask Plex again (converting.py)
    el.disabled = true;
    api("/api/conversions", { original: el.dataset.orig, action: el.dataset.conv }).then(function () { void load(); })
      .catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actOptimizeCovers(el) {
    api("/api/optimize/library", { library: el.dataset.key, mode: "covers" }).then(function (r) {
      toast(r.started ? T("Syncing cover art…") : r.queued ? T("Added to the queue") : T("Already queued, or the optimizer isn’t set up")); void load();
    }).catch(function (e) { toast(e.message, true); });
  }
  /** @param {Row} el */
  function actMig(el) {
    // the folder-to-dataset steps (migrating.py)
    const m = el.dataset.mig;
    if (m === "ask_delete") { MIG_CONFIRM_DELETE = true; render(); return; }
    MIG_CONFIRM_DELETE = false;
    el.disabled = true;
    if (m === "check") { MIG_CHECKING = true; render(); }
    else if (m !== "plan" && m !== "dismiss") { MIG_BUSY = m; render(); }  // (its button turning, pressed no more, till the answer is in)
    const checked = function () { if (m === "check") MIG_CHECKING = false; if (MIG_BUSY === m) MIG_BUSY = ""; render(); };
    api("/api/migration", { action: m, library: el.dataset.lib, folder: el.dataset.folder, scope: el.dataset.scope })
      .then(function (r) { if (m === "cancel" && r && r.cancelled) toast(T("Conversion cancelled: the folder is as it was")); return load(); }).catch(function (e) { toast(e.message, true); return load(); }).then(checked, checked);
  }
  /** @param {Row} el */
  function actQueueRemove(el) {
    el.disabled = true;
    api("/api/job", { action: "remove", id: el.dataset.id }).then(function () { toast(T("Removed from the queue")); void load(); procFetch(true); }).catch(function (e) { toast(e.message, true); });
  }
  function actMigNodelete() {
    MIG_CONFIRM_DELETE = false; render();
  }
  /** @param {Row} el */
  function actMigApple(el) {  // (its folder to open; none to close)
    MIG_APPLE = el.dataset.folder || ""; render();
  }
  /** @param {Row} el */
  function actProcOpen(el) {
    const pj = el.dataset.job;
    procOpen = procOpen === pj ? null : pj;
    if (procOpen) procFilesFetch(pj, 0);
    renderStill();
    if (!procOpen) { const pr = document.getElementById("proc-" + pj); if (pr && pr.getBoundingClientRect().top < 0) pr.scrollIntoView({ block: "start" }); }
  }
  /** @param {Row} el */
  function actProcFailed(el) {
    // from a job's failures (Optimizer, Health, Processes): its files on the Processes page, failed first
    const fj = el.dataset.job;
    procOpen = fj; procSort[fj] = "result"; procFiles[fj] = null;
    procFilesFetch(fj, 0); procFetch(true);
    go("processes", true);
    setTimeout(function () { const x = document.getElementById("proc-" + fj); if (x) x.scrollIntoView({ block: "start" }); }, 600);
  }
  /** @param {Row} el */
  function actProcRetry(el) {
    el.disabled = true;
    api("/api/job", { action: "retry", job: el.dataset.job, file: el.dataset.file }).then(function (r) {
      toast(r.ok ? T("It’s tried again after the file in hand") : T("Already waiting to be tried again")); void load(); procFetch(true);
    }).catch(function (e) { toast(e.message); el.disabled = false; });
  }
  /** @param {Row} el */
  function actProcChart(el) {
    procChart[el.dataset.key] = !procChart[el.dataset.key]; renderStill();
  }
  function actTrustSteps() {  // (System → Access: How to trust it)
    trustSteps = !trustSteps; renderStill();
  }
  /** @param {Row} el */
  function actFileToggle(el) {
    SHOWFILE[el.dataset.file] = !SHOWFILE[el.dataset.file]; renderStill();
  }
  /** @param {Row} el */
  function actLibView(el) {
    LIB.view = el.dataset.view; LIB_DRIVE.at = 0; if (LIB.view === "caching") libFetch(true); render();
  }
  /** @param {Row} el */
  function actLhOpen(el) {
    const lk = el.dataset.key + ":" + el.dataset.id; LH_OPEN[lk] = !LH_OPEN[lk]; renderStill();
  }
  /** @param {Row} el @param {string} act */
  function actLhIgnore(el, act) {
    el.disabled = true;
    api("/api/library/health/ignore", { library: el.dataset.key, item: el.dataset.item, action: act === "lh-ignore" ? "ignore" : "restore", ids: (el.dataset.ids || "").split(",").filter(Boolean) })
      .then(function () { LIB.health = {}; render(); void load(); }).catch(function (e) { toast(e.message); });  // (a tool's rows freed or stopped at once: the state again)
  }
  /** @param {Row} el */
  function actSyncDiscover(el) {
    el.disabled = true;
    api("/api/sync/discover", {}).then(function () { void load(); }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actMirrorSet(el) {
    // a library's mirror (the dataset page's buttons): a library of a server, or none — plex2.choose, as the Mirror page's list
    el.disabled = true;
    void mirrorChoose(el.dataset.key, el.dataset.state, el.dataset.server || "", el.dataset.their || "");
  }
  /** @param {Row} el */
  function actLibTab(el) {
    // the library opened is worked out first — its counts, and the inspector reads its files first (focusQuery: load)
    LIB.key = el.dataset.key; LIB.offset = 0; LIB.healthOffset = 0; LIB.open = null; LIB.data = null; LIB.hold.inspect[LIB.key || ""] = false;
    libFetch(true); render(); void load();
  }
  /** @param {Row} el */
  function actLibPage(el) {
    LIB.offset = Number(el.dataset.offset) || 0; LIB.open = null; libFetch(true);
  }
  /** @param {Row} el */
  function actLhPage(el) {
    LIB.healthOffset = Number(el.dataset.offset) || 0; render(); window.scrollTo(0, 0);
  }
  /** @param {Row} el */
  function actLibBlock(el) {
    const bn = el.dataset.n === "video" ? "video" : Number(el.dataset.n);
    LIB.block[el.dataset.file] = LIB.block[el.dataset.file] === bn ? null : bn;
    render();
  }
  /** @param {Row} el */
  function actLibOpen(el) {
    const lf = el.dataset.file, before = el.getBoundingClientRect().top;
    LIB.open = LIB.open === lf ? null : lf;
    if (LIB.open) libDetailFetch(lf);
    render();
    const row = Array.prototype.find.call(main.querySelectorAll("tr.lrow"), function (r) { return r.dataset.file === lf; });
    if (row) window.scrollBy(0, row.getBoundingClientRect().top - before);  // (one above closing doesn't move it)
  }
  /** @param {Row} el */
  function actLibSurvey(el) {
    el.disabled = true;
    const ask = el.dataset.how;
    LIB.hold.inspect[LIB.key || ""] = ask === "pause";  // (paused by hand: not started again by itself until Resume)
    api("/api/library/survey", ask === "pause" ? { library: LIB.key, pause: true } : { library: LIB.key, force: ask === "again" }).then(function () { void load(); }).catch(function (e) { toast(e.message, true); });
  }
  /** @param {Row} el */
  function actProcSort(el) {
    const sj = el.dataset.job, sk = el.dataset.key; procSort[sj] = procSort[sj] === sk ? null : sk; procFilesFetch(sj, 0);
  }
  /** @param {Row} el */
  function actProcPage(el) {
    procFilesFetch(el.dataset.job, Number(el.dataset.offset) || 0);
  }
  /** @param {Row} el */
  function actJob(el) {
    // the file job running now: pause, resume or cancel (jobs.py)
    const ja = el.dataset.job;
    api("/api/job", { action: ja }).then(function () {
      if (ja !== "dismiss") toast(/** @type {Row} */ ({ pause: T("Pausing"), resume: T("Resuming"), cancel: T("Cancelling") })[ja]); void load();
    }).catch(function (e) { toast(e.message, true); });
  }
  function actBenchmark() {
    api("/api/benchmark", {}).then(function () { toast(T("Measuring disk speed…")); ST.benchmark.running = true; render(); }).catch(function (e) { toast(e.message, true); });
  }
  function actWarmupRun() {
    api("/api/warmup/run", {}).then(function (r) { toast(r.started ? T("Warm-up started") : T("Already running")); void load(); }).catch(function (e) { toast(e.message, true); });
  }
  function actLastsReset() {
    api("/api/cachelog/reset", {}).then(function () { toast(T("Started again")); void load(); }).catch(function (e) { toast(e.message, true); });
  }
  function actWarmupStop() {
    api("/api/warmup/stop", {}).then(function () { toast(T("Stopping…")); }).catch(function (e) { toast(e.message, true); });
  }
  function actMqttRetry() {
    flush().then(function () { return api("/api/mqtt/reconnect", {}); }).then(function () {
      ST.mqtt = Object.assign({}, ST.mqtt, { state: "connecting", next_retry: null }); render(); setTimeout(load, 1500);
    }).catch(function (e) { toast(e.message, true); });
  }
  /** @param {Row} el */
  function actHttpsAdd(el) {
    // System → Access's Ways in: Add — a way in this authority already signs for, put in the certificate (nothing to
    // trust again, so this page stays)
    el.disabled = true;
    api("/api/https/remake", { name: el.dataset.name || "" }).then(function (r) {
      if (!r.ok) toast(T("The certificate couldn’t be made for {name}.", { name: el.dataset.name || "" }), true);
      void load();
    }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actHttpsRemake(el) {
    // System → Access: Use {name} — a new authority for the NAS's name on the network's domain; this browser doesn't
    // trust it yet, so it's sent to the trust page at that name (plain HTTP), which helps it trust it and sends it on
    el.disabled = true;
    api("/api/https/remake", { name: el.dataset.name || "" }).then(function (r) {
      const name = el.dataset.name || "";
      if (r.ok && name) location.href = "http://" + name + (location.port ? ":" + location.port : "") + "/system#access";
      else { toast(T("A new certificate authority couldn’t be made for {name}.", { name: name }), true); void load(); }
    }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actAcctStep(el) {
    // System → Access: a step opened (STEP), another one shut, and its first field ready to type in (or be filled)
    STEP = el.dataset.step || ""; STEP_ID = el.dataset.id || ""; PROVED = false;
    ACCT = Object.assign(ACCT, { new_password: "", proof_current: "", proof_code: "", proof_key: "" });
    render();
    const first = ["acct-new", PROOF_IDS.password, PROOF_IDS.code, PROOF_IDS.recovery].map(function (f) { return document.getElementById(f); }).find(Boolean);
    if (first) first.focus();
  }
  function actAcctCancel() {
    STEP = ""; STEP_ID = ""; PROVED = false;
    ACCT = Object.assign(ACCT, { new_password: "", proof_current: "", proof_code: "", proof_key: "" });
    render();
  }
  /** @param {Row} el */
  function actProvePasskey(el) {
    // (Use a Passkey in a step: the browser's box straight from the press, its challenge fetched ahead; its answer the proof)
    const o = proofAsk && Date.now() - proofAt < 240000 ? proofAsk : null;
    proofAsk = null; proofAt = 0;
    if (!o) { toast(T("Can’t reach Dionysus."), true); void proofReady(); return; }
    el.disabled = true;
    const step = STEP, id = STEP_ID;
    // (adding a passkey opens a box of its own: the proof given first, held by the server for its press)
    /** @param {Row} said */
    const done = function (said) {
      if (step !== "passkey-add") return stepDo(step, id, said);
      return api("/api/account/passkey/prove", { passkey: said }).then(function () { PROVED = true; render(); });
    };
    PCPROVE.passkey(o).then(done).catch(function (/** @type {Row} */ e) {
      if (!e || (e.name !== "NotAllowedError" && e.name !== "AbortError")) toast(String(e && e.message || e), true);
      el.disabled = false;
      void proofReady();
    });
  }
  /** @param {Row} el @param {string} act */
  function actPasswordSet(el, act) {
    if (!proofGiven(ST.auth || {}, ST.https || {}, act)) { toast(proofAsked(), true); return; }
    el.disabled = true;
    stepDo(act, el.dataset.id || "").catch(function () { el.disabled = false; });
  }
  /** @param {Row} el @param {string} act */
  function actTotpSetup(el, act) {
    // the authenticator's setup (or set up again): any one proof, then its code alone turns it on
    const au = ST.auth || {};
    if (!proofGiven(au, ST.https || {}, act)) { toast(proofAsked(), true); return; }
    el.disabled = true;
    api("/api/account/totp/setup", proofSent(au, ST.https || {}, act)).then(function (got) {
      ACCT = Object.assign(ACCT, { proof_current: "", proof_code: "", proof_key: "" });
      STEP = "";
      TOTP = { secret: got.secret, uri: got.uri };
      return load().then(function () { render(); });
    }).catch(function (e) { toast(e.message, true); el.disabled = false; });
  }
  /** @param {Row} el */
  function actTotpFinish(el) {
    if (!(TOTP)) return;
    // its code, which turns it on
    const code = PCPROVE.digits(ACCT.proof_code);
    if (code.length !== PCPROVE.LEN) { toast(T("Type the 6-digit code your authenticator app shows."), true); return; }
    el.disabled = true;
    api("/api/account/totp/finish", { code: code }).then(function () {
      TOTP = null;
      ACCT = Object.assign(ACCT, { proof_current: "", proof_code: "", proof_key: "" });
      toast(T("Authenticator on: sign in with a code from it."));
      return load().then(function () { render(); });
    }).catch(function (e) { toast(e.message, true); el.disabled = false; });
  }
  /** @param {Row} el @param {string} act */
  function actPasskeyAdd(el, act) {
    // System → Access: Add a Passkey — the proof asked for first, so the box isn't opened for nothing; then the
    // browser's box (the challenge fetched ahead, so it opens straight from the press), and what it made sent with it
    const au = ST.auth || {}, tls = ST.https || {};
    if (!proofGiven(au, tls, act)) { toast(proofAsked(), true); return; }
    el.disabled = true;
    const fresh = passkeyAsk && Date.now() - passkeyAt < 240000 ? passkeyAsk : null;
    passkeyAsk = null;
    passkeyAt = 0;
    /** @param {Row} o */
    const make = function (o) {
      if (!o) throw new Error(T("Can’t reach Dionysus."));
      return PCPROVE.create(o);
    };
    (fresh ? Promise.resolve(make(fresh)) : passkeyReady().then(make)).then(function (made) {
      return api("/api/account/passkey/add", Object.assign(proofSent(au, tls, act), made));
    }).then(function () {
      ACCT = Object.assign(ACCT, { proof_current: "", proof_code: "", proof_key: "" });
      STEP = ""; STEP_ID = ""; PROVED = false;
      toast(T("Passkey added: sign in with your fingerprint or Face ID."));
      return load().then(function () { render(); });
    }).catch(function (e) {
      // (the box closed without a fingerprint or face, NotAllowedError, says nothing; InvalidStateError: this device's is added already)
      if (e && e.name === "InvalidStateError") toast(T("This device’s passkey is added already."), true);
      else if (!e || (e.name !== "NotAllowedError" && e.name !== "AbortError")) toast(String(e && e.message || e), true);
      el.disabled = false;
      render();
    });
  }
  function actTotpCancel() {
    // (the setup forgotten, here and on the server: nothing was turned on)
    if (TOTP) api("/api/account/totp/cancel", {}).catch(function () { return null; });
    TOTP = null; STEP = ""; ACCT = Object.assign(ACCT, { proof_current: "", proof_code: "", proof_key: "" }); render();
  }
  function actRecoveryNext() {
    if (!(RKEY)) return;
    // the new key's own page: its first four characters asked for, the key not shown
    RKEY.back = true; render();
    const f = document.getElementById("acct-key");
    if (f) f.focus();
  }
  function actRecoveryBack() {
    if (!(RKEY)) return;
    RKEY.back = false; render();
  }
  function actRecoveryCancel() {  // (the old key, if any, still works)
    RKEY = null; ACCT.key_typed = ""; render();
  }
  /** @param {Row} el */
  function actRecoveryKeep(el) {
    if (!(RKEY)) return;
    // its first four characters typed back: kept in the old one's place (too many wrong: shown again, to look)
    el.disabled = true;
    api("/api/account/recovery/confirm", { key: ACCT.key_typed }).then(function () {
      RKEY = null; ACCT.key_typed = "";
      toast(T("Recovery key kept."));
      return load().then(function () { render(); });
    }).catch(function (e) {
      toast(e.message, true);
      if (e.again && RKEY) { RKEY.back = false; ACCT.key_typed = ""; render(); } else el.disabled = false;
    });
  }
  function actRecoveryDownload() {
    if (!(RKEY)) return;
    PCI18N.save(new Blob([T("Dionysus recovery key: if you forget your password or lose your phone, type it on the sign-in page to sign in, once.") + "\n\n" + RKEY.key + "\n"], { type: "text/plain" }), "dionysus-recovery-key.txt");
  }
  function actRetest() {
    flush().then(function () { return api("/api/test", {}); }).then(function () { ST.testing = true; render(); void load(); }).catch(function (e) { toast(e.message, true); });
  }
  /** @param {Row} el */
  function actPlexSignin(el) {  // (the first Plex's, or an added Plex's own)
    signIn(el.dataset.server ? "server:" + el.dataset.server : undefined);
  }
  /** @param {Row} el */
  function actPlexLan(el) {  // System → Plex: Add Subnets to Plex LAN — the networks Plex answers on into its LAN Networks
    el.disabled = true;
    api("/api/plex/lan", {}).then(function () { ST.testing = true; render(); setTimeout(load, 1500); }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actPlexIface(el) {  // System → Plex: Answer on All Networks — Plex's Preferred network interface set to any
    el.disabled = true;
    api("/api/plex/interface", {}).then(function () { ST.testing = true; render(); setTimeout(load, 1500); }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actPlexUrls(el) {  // System → Plex: Add URLs to Plex — this NAS's tailnet address among the custom access URLs
    el.disabled = true;
    api("/api/plex/urls", {}).then(function () { ST.testing = true; render(); setTimeout(load, 1500); }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actSyncthingAddress(el) {  // System → Syncthing: Add Its Address — the mirror's host on its device
    el.disabled = true;
    api("/api/syncthing/address", { device: el.dataset.device }).then(function () { if (ST.syncthing) ST.syncthing.busy = true; render(); setTimeout(load, 2500); }).catch(function (e) { toast(e.message, true); void load(); });
  }
  function actPlex2Signin() {
    signIn("plex2");
  }
  /** @param {Row} el */
  function actPlex2Address(el) {  // an address for a mirror this NAS can reach, by hand
    const inp = document.querySelector('[data-p2addr="' + el.dataset.server + '"]');
    el.disabled = true;
    api("/api/plex2/address", { server: el.dataset.server, url: inp ? inp.value.trim() : "" }).then(function () { void load(); }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actFoldAll(el) {  // System → Connections: every card opened or folded
    const on = el.dataset.open === "1";
    document.querySelectorAll(".card.fold>details").forEach(function (d) { openDetails[d.dataset.key || ""] = on; });
    render();
  }
  function actServerAddOpen() {  // System → Media Servers: the kinds to add, shown or put away
    addOpen = !addOpen; render();
  }
  // a media server's card on System: the first one added is #server (where a check's fix links), the others carry their id
  /** @param {string} sid */
  function serverCardId(sid) { return Object.keys(S.servers || {}).indexOf(sid) > 0 ? "server-" + sid : "server"; }
  /** @param {Row} el */
  function actServerAdd(el) {  // a server of that kind added: its card opened, to be filled in (the first Plex: the Plex card itself)
    addOpen = false;
    if (el.dataset.kind === "plex" && !(ST.servers || []).some(function (/** @type {Row} */ x) { return x.id === "plex"; })) { addPlex = true; render(); scrollToSoon("plex"); return; }
    el.disabled = true;
    api("/api/servers/add", { kind: el.dataset.kind || "" }).then(function (r) {
      S = r.settings; if (ST) ST.settings = S;
      const card = serverCardId(r.id);
      return Promise.all([load(), loadCatalog()]).then(function () { scrollToSoon(card); });
    }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actServerRemove(el) {  // its card's Remove: the server, its key and its pin out of the settings (the first Plex too)
    el.disabled = true;
    if (el.dataset.server === "plex") addPlex = false;
    api("/api/servers/remove", { id: el.dataset.server || "" }).then(function (r) {
      S = r.settings; if (ST) ST.settings = S;
      toast(T("Removed"));
      return Promise.all([load(), loadCatalog()]);
    }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actTlsTrust(el) {  // a service's new certificate pinned in the old one's place (tlspin.py)
    el.disabled = true;
    api("/api/tls/trust", { service: el.dataset.service, fingerprint: el.dataset.fp || "" }).then(function (got) {
      if (got.error) { toast(msg(got.error), true); void load(); return; }
      toast(T("New certificate trusted"));
      ST.testing = true; render(); setTimeout(load, 1500);
    }).catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el */
  function actSyncthingTest(el) {  // System → Syncthing: asked again now
    el.disabled = true;
    flush().then(function () { return api("/api/syncthing/test", {}); }).then(function () { (ST.syncthing || {}).busy = true; render(); setTimeout(load, 2500); })
      .catch(function (e) { toast(e.message, true); void load(); });
  }
  /** @param {Row} el @param {string} act */
  function actPeerPair(el, act) {  // System → Mirror Dionysus, per mirror's server
    el.disabled = true;
    const codeInp = act === "peer-pair" ? document.querySelector('[data-paircode="' + (el.dataset.server || "") + '"]') : null;  // (the code read off the other side's page, if typed)
    flush().then(function () { return api("/api/peer/" + act.slice(5), { server: el.dataset.server || "", code: codeInp ? codeInp.value.trim() : "" }); }).then(function (got) { ST.peer = got; render(); setTimeout(load, 2000); })
      .catch(function (e) { toast(e.message, true); void load(); });
  }

  // navigator.clipboard only works on https:// or localhost; this app is usually
  // opened as http://<nas-ip>, so fall back to the older copy command.
  /** @param {string} text */
  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () { toast(T("Copied")); }, function () { legacyCopy(text); });
    } else {
      legacyCopy(text);
    }
  }
  /** @param {string} text */
  function legacyCopy(text) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed"; ta.style.top = "-1000px"; ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select(); ta.setSelectionRange(0, text.length);
    let ok;
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    document.body.removeChild(ta);
    toast(ok ? T("Copied") : T("Couldn’t copy — select the command and copy it by hand"));
  }

  // a server's folder mapped (System's server cards, Health's Use): its row for that server replaced — a row from before
  // that names no server is left for the others — or taken out to use the server's own path
  /** @param {string} server @param {string} plexPath @param {string} local */
  function saveMapping(server, plexPath, local) {
    const sid = server || "plex";
    const pm = (S.general.path_map || []).filter(function (/** @type {Row} */ r) { return !(r.plex === plexPath && r.server === sid); });
    if (local) pm.push({ server: sid, plex: plexPath, local: local });
    mapPending[mapKey(sid, plexPath)] = Date.now() / 1000;
    queueSave("general", "path_map", pm, true);
    render();
  }

  // Keep <details> boxes open across the automatic refreshes ("toggle" doesn't bubble, so capture it).
  document.addEventListener("toggle", /** @param {On<Event>} e */ function (e) {
    const d = e.target;
    // Only remember a choice: the box opening itself by default isn't one.
    if (d.tagName === "DETAILS" && d.dataset.key && (d.dataset.key in openDetails || d.open !== (d.dataset.def === "1"))) openDetails[d.dataset.key] = d.open;
  }, true);
  // Typing in a box is a choice to have it open: a box only open by default (a card open while its light is red) stays
  // open when its light changes (the address just typed being checked), on the refreshes and after a reload (KEPT).
  document.addEventListener("input", /** @param {On<Event>} e */ function (e) {
    for (let d = e.target.closest ? e.target.closest("details[data-key]") : null; d; d = d.parentElement && d.parentElement.closest("details[data-key]")) {
      if (d.open) openDetails[d.dataset.key || ""] = true;
    }
  }, true);

  /** @param {string} [target] */
  function signIn(target) {
    const base = target === "plex2" ? "/api/plex2/pin" : "/api/plex/pin";  // (the second server's sign-in keeps its own token)
    const asked = String(target || "").indexOf("server:") === 0 ? { server: String(target).slice(7) } : {};   // (a Plex added beside the first: its card's token)
    const win = window.open("about:blank", "plexauth", "width=800,height=720");
    api(base, {}).then(function (pin) {
      if (win) win.location = pin.auth_url; else window.open(pin.auth_url, "_blank");
      let tries = 0;
      const timer = setInterval(function () {
        if (++tries > 90) { clearInterval(timer); toast(T("Sign-in timed out")); return; }
        api(base + "/" + pin.id, asked).then(function (r) {
          if (r.done) {
            clearInterval(timer);
            if (win) try { win.close(); } catch { /* ignore */ }   // (one still on a page of the app's: at plex.tv it closes itself, as above)
            toast(T("Signed in with Plex")); void load();
          }
        }).catch(function () { /* keep polling */ });
      }, 2000);
    }).catch(function (e) { if (win) win.close(); toast(T("Couldn’t start sign-in: {why}", { why: e.message })); });
  }

  /** @param {string} sec @param {string} key @param {Field} el */
  function parseVal(sec, key, el) {
    const cur = S[sec][key];
    if (typeof cur === "number") return Number(el.value);
    return el.value;
  }

  // Library cached over time: hover (or touch) a point in time to read that hour
  main.addEventListener("pointermove", /** @param {On<PointerEvent>} e */ function (e) {
    const hit = e.target.closest && e.target.closest(".covhit");
    if (!hit) return;
    const box = hit.getBoundingClientRect(), n = Number(hit.dataset.covN);
    const i = Math.max(0, Math.min(n - 1, Math.round((e.clientX - box.left) / box.width * (n - 1))));
    if (i === covHover) return;
    covHover = i;
    const body = main.querySelector("#cov-body");
    if (body) setHtml(body, covBody());
  });
  main.addEventListener("pointerleave", function () {
    if (covHover == null) return;
    covHover = null;
    const body = main.querySelector("#cov-body");
    if (body) setHtml(body, covBody());
  }, true);

  main.addEventListener("input", /** @param {On<Event>} e */ function (e) {
    const el = e.target;
    const acct = { "acct-new": "new_password", "acct-proof-pw": "proof_current", "acct-proof-code": "proof_code", "acct-proof-key": "proof_key", "acct-key": "key_typed" }[el.id];
    if (acct) { /** @type {Record<string, string>} */ (ACCT)[acct] = el.value; return; }   // (System → Access's password form: kept while the page is drawn again)
    if (el.dataset.lastsStale !== undefined) { lastsFreshUpdate(Number(el.value)); return; }
    if (el.dataset.covRange !== undefined) {
      covRange = Number(el.value);
      covHover = null;
      const cc = main.querySelector("#coverage");
      if (cc) setHtml(cc, coverageCard(), "outer");
      const sl2 = main.querySelector("#cov-range");
      if (sl2) sl2.focus();
    }
  });

  main.addEventListener("change", /** @param {On<Event>} e */ function (e) {
    const el = e.target;
    if (el.id === "theme-file") {  // a theme file to add (System → Themes)
      const file = el.files && el.files[0];
      el.value = "";
      if (!file) return;
      file.text().then(function (txt) {
        let theme;
        try { theme = JSON.parse(txt); } catch (err) { throw new Error(T("That file isn’t a theme: it isn’t JSON"), { cause: err }); }
        return api("/api/themes/upload", { theme: theme });
      }).then(function (r) { S = r.settings; if (ST) ST.settings = S; toast(T("Theme added")); return load(); }).catch(function (err) { toast(err.message, true); });
      return;
    }
    if (el.dataset.own && window.PCTHEME) {  // this device's own theme or mode (System → Themes → This device)
      const mine = window.PCTHEME.own() || {};
      if (el.value) mine[el.dataset.own] = el.value; else delete mine[el.dataset.own];
      window.PCTHEME.setOwn(Object.keys(mine).length ? mine : null);
      toast(T("Saved on this device"));
      return;
    }
    if (el.dataset.lib) {
      /** @type {string[]} */
      const keys = [];
      // Greyed-out boxes (folder not found yet) stay wanted: they're cached once the folder is fixed.
      main.querySelectorAll("[data-lib]").forEach(function (cb) { if (!cb.checked && !cb.disabled) keys.push(cb.dataset.lib || ""); });
      queueSave("general", "excluded_libraries", keys, true);
    } else if (el.dataset.map !== undefined) {
      const plexPath = el.dataset.map, server = el.dataset.mapServer || "plex";
      if (el.value === "__other__") { otherOpen[mapKey(server, plexPath)] = true; render(); return; }
      otherOpen[mapKey(server, plexPath)] = false;
      saveMapping(server, plexPath, el.value);
    } else if (el.dataset.speed !== undefined) {
      const sp = JSON.parse(JSON.stringify(S.general.disk_speeds || {}));
      const v = parseInt(el.value, 10);
      if (!(v >= 10 && v <= 20000)) { toast(T("Speed must be between {min} and {max} MB/s", { min: 10, max: 20000 })); return; }
      sp[el.dataset.speed] = { mb_s: v, measured_at: null };
      queueSave("general", "disk_speeds", sp, true);
    } else if (el.dataset.mapOther !== undefined) {
      const path = el.value.trim();
      if (path && path.charAt(0) !== "/") { toast(T("Enter a full path starting with /")); return; }
      saveMapping(el.dataset.mapServer || "plex", el.dataset.mapOther, path);
    }
  });

  // A library's seconds (null: back to its kind's default).
  /** @param {string} key @param {number | null} value */
  function saveLibSeconds(key, value) {
    const libs = JSON.parse(JSON.stringify(S.warmup.libraries || {}));
    libs[key] = libs[key] || {};
    if (value == null) delete libs[key].seconds; else libs[key].seconds = value;
    if (!Object.keys(libs[key]).length) delete libs[key];
    queueSave("warmup", "libraries", libs, false);
  }
  document.addEventListener("input", /** @param {On<Event>} e */ function (e) {
    const el = e.target;
    if (!el.dataset || el.dataset.libsec === undefined) return;
    const v = document.querySelector('[data-val="' + el.id + '"]');
    if (v) v.textContent = secText(el.value, el.dataset.unit);
  });
  // Mirror: a library's mirror chosen from its row's list — not decided, no mirror, or "<server>:<its library there>"
  document.addEventListener("change", /** @param {On<Event>} e */ function (e) {
    const el = e.target;
    if (el.dataset && el.dataset.stfolder !== undefined) {  // the Syncthing folder of a library, chosen by hand (or found by itself again)
      const fl = Object.assign({}, (S.syncthing || {}).folders || {});
      if (el.value) fl[el.dataset.stfolder] = { folder: el.value }; else delete fl[el.dataset.stfolder];
      queueSave("syncthing", "folders", fl, true);
      return;
    }
    if (!el.dataset || el.dataset.p2lib === undefined) return;
    const v = el.value, i = v.indexOf(":");
    el.disabled = true;
    if (i < 0) void mirrorChoose(el.dataset.p2lib, v); else void mirrorChoose(el.dataset.p2lib, "mirror", v.slice(0, i), v.slice(i + 1));
  });
  // System → Mirror Dionysus: the other Dionysus's address by hand, per mirror's server (peer.servers)
  document.addEventListener("change", /** @param {On<Event>} e */ function (e) {
    const el = e.target;
    if (!el.dataset || el.dataset.peerurl === undefined) return;
    const svs = JSON.parse(JSON.stringify((S.peer || {}).servers || {}));
    svs[el.dataset.peerurl] = { url: el.value.trim() };
    queueSave("peer", "servers", svs, true);
  });
  // Library → Health: each check's switch
  document.addEventListener("change", /** @param {On<Event>} e */ function (e) {
    const el = e.target;
    if (!el.dataset) return;
    if (el.dataset.lhlang !== undefined) {  // the subtitle language wanted: the check runs again with it
      saveSetting("library_health_subtitle_language", null, el.value).catch(function (err) { toast(T("Not saved: {why}", { why: err.message })); });
      LIB.health = {};
      return;
    }
    if (el.dataset.change && el.tagName === "SELECT") { action(el.dataset.change, el); return; }  // (a choice acts when changed — data-change, never data-act: a click only opens it)
    if (el.dataset.lhquality !== undefined) {  // the audio quality level: the floors move, so the checks run again
      saveSetting("library_health_audio_quality", null, el.value).catch(function (err) { toast(T("Not saved: {why}", { why: err.message })); });
      LIB.health = {};
      return;
    }
    if (el.dataset.lhcheck === undefined) return;
    const checks = JSON.parse(JSON.stringify((S.library_health || {}).checks || {}));
    checks[el.dataset.lhcheck] = el.checked;
    queueSave("library_health", "checks", checks, true);
    render();  // (the findings are all there: the view follows the switch at once)
  });
  // The Optimizer page: each library's choices (sync, mkv: checkboxes; images: the cover art select)
  document.addEventListener("change", /** @param {On<Event>} e */ function (e) {
    const el = e.target;
    if (!el.dataset || el.dataset.optlib === undefined) return;
    const libs = JSON.parse(JSON.stringify((S.optimizer || {}).libraries || {}));
    const lib = libs[el.dataset.optlib] = /** @type {Row} */ (optChoices(el.dataset.optlib));
    lib[el.dataset.optkey || ""] = el.type === "checkbox" ? el.checked : el.value;
    queueSave("optimizer", "libraries", libs, true);
  });
  document.addEventListener("change", /** @param {On<Event>} e */ function (e) {
    const el = e.target;
    if (!el.dataset || el.dataset.libsec === undefined) return;
    saveLibSeconds(el.dataset.libsec, Number(el.value));
    render();  // shows (or hides) its ↺ straight away
  });

  // ---- the mark-carrying dropdown (pickHtml): open, move, choose, close
  /** @type {Row} */
  const PICK_ACTIONS = {
    /** @param {string} arg @param {string} value */
    set: function (arg, value) { const sk = arg.split("."); queueSave(sk[0] || "", sk[1] || "", value, true); },
    /** @param {string} key @param {string} value */
    warm: function (key, value) {  // a library's warm-up schedule
      const libs = JSON.parse(JSON.stringify(S.warmup.libraries || {}));
      libs[key] = libs[key] || {};
      libs[key].schedule = value;
      queueSave("warmup", "libraries", libs, true);
    },
    /** @param {string} arg @param {string} value */
    lib: function (arg, value) {  // "<library key>.<start|end|end_at>"
      const at = arg.lastIndexOf("."), key = arg.slice(0, at), field = arg.slice(at + 1);
      const libs = JSON.parse(JSON.stringify(S.nextepisode.libraries || {}));
      libs[key] = libs[key] || {};
      libs[key][field] = value;
      queueSave("nextepisode", "libraries", libs, true);
    }
  };
  /** @param {Field | null} pk */
  function pickOpen(pk) {
    if (!pk) return;
    document.querySelectorAll(".pick.open").forEach(function (o) { if (o !== pk) pickClose(o, false); });
    pk.classList.add("open");
    sole(".pick-btn", pk).setAttribute("aria-expanded", "true");
    const list = sole(".pick-list", pk);
    list.hidden = false;
    (list.querySelector(".sel") || sole("li", list)).focus();
  }
  /** @param {Field | null} pk @param {boolean} focusBtn */
  function pickClose(pk, focusBtn) {
    if (!pk) return;
    pk.classList.remove("open");
    sole(".pick-btn", pk).setAttribute("aria-expanded", "false");
    sole(".pick-list", pk).hidden = true;
    if (focusBtn) sole(".pick-btn", pk).focus();
  }
  /** @param {Field} li */
  function pickChoose(li) {
    const pk = /** @type {Field} */ (li.closest(".pick")), on = pk.dataset.on || "", at = on.indexOf(":");
    pickClose(pk, true);
    if (li.getAttribute("aria-selected") === "true") return;
    PICK_ACTIONS[on.slice(0, at)](on.slice(at + 1), li.dataset.value);
    render();
  }
  document.addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) {
    const back = e.target.closest && e.target.closest("[data-pick-revert]");
    if (back) {
      const on = /** @type {string} */ (back.dataset.pickRevert), at = on.indexOf(":");
      PICK_ACTIONS[on.slice(0, at)](on.slice(at + 1), back.dataset.pickDefault);
      render();
      return;
    }
    const btn = e.target.closest && e.target.closest(".pick-btn");
    if (btn) { const pk = /** @type {Field} */ (btn.closest(".pick")); if (pk.classList.contains("open")) pickClose(pk, true); else pickOpen(pk); return; }
    const li = e.target.closest && e.target.closest(".pick-list li");
    if (li) { pickChoose(li); return; }
    document.querySelectorAll(".pick.open").forEach(function (o) { pickClose(o, false); });
  });
  document.addEventListener("keydown", /** @param {On<KeyboardEvent>} e */ function (e) {
    const btn = e.target.closest && e.target.closest(".pick-btn");
    if (btn && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); pickOpen(btn.closest(".pick")); return; }
    const li = e.target.closest && e.target.closest(".pick-list li");
    if (!li) return;
    const items = Array.prototype.slice.call(/** @type {ParentNode} */ (li.parentNode).children), i = items.indexOf(li);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); items[Math.max(0, Math.min(items.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))].focus(); }
    else if (e.key === "Home" || e.key === "End") { e.preventDefault(); items[e.key === "Home" ? 0 : items.length - 1].focus(); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pickChoose(li); }
    else if (e.key === "Escape") { e.preventDefault(); pickClose(li.closest(".pick"), true); }
    else if (e.key === "Tab") pickClose(li.closest(".pick"), false);
  });

  window.addEventListener("popstate", function () { go(location.pathname.replace("/", "") || "health", false); });

  // ---- A reload brings the page back as it was: what's opened on it, the library picked and the place scrolled to are
  // kept for this tab (sessionStorage, as the page goes), and a setting typed but not saved yet (its field still in use:
  // it saves as you leave it) is sent then too, so nothing typed is lost.
  /** @type {Row} */
  const KEPT = { guides: guides, openDetails: openDetails, SHOWFILE: SHOWFILE, procChart: procChart, LH_OPEN: LH_OPEN, TOOL_OPEN: TOOL_OPEN, FOLD_DEF: FOLD_DEF };
  let keptScroll = /** @type {Row} */ ({}), keptMark = /** @type {Row} */ ({});
  try {
    const k = JSON.parse(sessionStorage.getItem("pc-kept") || "{}");
    Object.keys(KEPT).forEach(function (n) { if (k.open && k.open[n]) Object.assign(KEPT[n], k.open[n]); });
    if (k.lib && k.lib.key) { LIB.key = k.lib.key; LIB.view = k.lib.view || LIB.view; }
    Object.keys(k.tools || {}).forEach(function (n) { if (TOOL[n] && k.tools[n]) TOOL[n].key = k.tools[n]; });  // each tool's library
    keptScroll = k.scroll || {};
    keptMark = k.mark || {};
  } catch { /* storage unavailable, or what it held isn't ours */ }
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";  // (the page puts it back itself, once it's drawn)
  window.addEventListener("pagehide", function () {
    const a = /** @type {Field | null} */ (document.activeElement);
    if (a && main.contains(a) && a.dataset && a.dataset.set && a.value !== "" && /INPUT|TEXTAREA/.test(a.tagName) && a.checkValidity()) {
      const [sec, key] = a.dataset.set.split(".");
      if (sec !== undefined && key !== undefined && S && S[sec] && parseVal(sec, key, a) !== S[sec][key]) { pending[sec] = pending[sec] || {}; pending[sec][key] = parseVal(sec, key, a); }
    }
    if (Object.keys(pending).length) {
      clearTimeout(saveTimer);
      try { void fetch("/api/settings", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify(pending) }); } catch { /* (gone with the page) */ }
      pending = {};
    }
    try {
      keptScroll[page] = window.scrollY;
      const mid = middleMark();
      keptMark[page] = mid ? { at: mid.at, tag: mid.tag, words: mid.words, nth: mid.nth } : null;
      /** @type {Row} */
      const tools = {};
      Object.keys(TOOL).forEach(function (n) { if (TOOL[n] && TOOL[n].key) tools[n] = TOOL[n].key; });
      sessionStorage.setItem("pc-kept", JSON.stringify({ open: KEPT, lib: { key: LIB.key, view: LIB.view }, tools: tools, scroll: keptScroll, mark: keptMark }));
    } catch { /* storage unavailable */ }
  });
  // the place scrolled to, once the page is long enough to have it (a list still coming in draws it a little later, and
  // on a busy computer far later: waited for up to SCROLL_BACK_MOST, by the clock, not a count of tries a slow computer
  // runs through before the page is drawn); a scroll, key or touch of your own first, and it's left where you put it.
  // What was in the middle of the window (mid: middleMark) is put back where it was, where it's drawn: what's above it
  // still being worked out (a light being checked, shorter for now) doesn't move it, and once that's in, the redraw
  // holds it still (middle) — the place again.
  const SCROLL_BACK_MOST = 30000;   // ms
  /** @param {number} y @param {Row} mid */
  function scrollBack(y, mid) {
    let until = Date.now() + SCROLL_BACK_MOST;
    const stop = function () { until = 0; };
    ["wheel", "touchstart", "keydown", "pointerdown"].forEach(function (ev) { window.addEventListener(ev, stop, { once: true, passive: true }); });
    (function tryIt() {
      if (Date.now() > until) return;
      const el = mid && saidAgain(mid), to = el ? Math.round(window.scrollY + el.getBoundingClientRect().top - mid.at) : y;
      if ((document.scrollingElement || document.documentElement).scrollHeight - window.innerHeight >= to) { window.scrollTo(0, to); return; }
      setTimeout(tryIt, 100);
    })();
  }

  page = location.pathname.replace("/", "") || "health";
  // The first draw waits for the settings' rows too (asked for at once, beside the state), so a page that's reloaded comes
  // back as it was, its fields there to hold what was typed; a catalog that's slow (3 s) or fails holds nothing up: its
  // rows are drawn when it comes
  const catalogIn = loadCatalog().catch(function () {});
  void Promise.all([load(), Promise.race([catalogIn, new Promise(function (ok) { setTimeout(ok, 3000); })])]).then(function () {
    go(page, false);
    // (a reload goes back to the place scrolled to, #card or not; only a visit goes to the card)
    const nav = /** @type {PerformanceNavigationTiming | undefined} */ (window.performance ? performance.getEntriesByType("navigation")[0] : undefined);
    const back = keptScroll[page] > 0 && (!location.hash || (!!nav && nav.type === "reload"));
    if (back) scrollBack(keptScroll[page], keptMark[page]);
    // A link straight to a card (/ssd#l2arc-settings)
    else if (reveal(location.hash.slice(1))) { render(); scrollToSoon(location.hash.slice(1), -70); }  // (a record: once its list is in)
    const target = !back && location.hash && document.getElementById(location.hash.slice(1));
    if (target) { unfold(target); target.scrollIntoView({ block: "start" }); }
  });
  setInterval(function () { if (!document.hidden && (!loadAsked || Date.now() - loadAsked > LOAD_WAIT)) void load(); }, 4000);
});

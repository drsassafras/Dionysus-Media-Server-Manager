/* Dionysus translations — shared by the app and the sign-in page.
 *
 * T("Text {name}", {name: x})        plain text in the chosen language
 * H("<b>Text</b> {name}", {name: x}) HTML: the template is trusted, the values are escaped
 * P(n, "{n} file", "{n} files", {})  plural, plain text   (PH: the HTML version)
 * msg(v)                             a message from the server ({_t, _p, _one}) as plain text
 * N("Text")                          marks text for translation without translating it yet
 * howto("truenas.update_image", {app: x}) an instruction in other software (dionysus/howto.py), plain text, for the version
 *                                        there (howtoH: the HTML version); a message from the server that is one says the same
 *
 * Catalogs (static/i18n/<code>.json) are keyed by the English text; see dionysus/i18n.py.
 * The language follows the browser unless one is picked from the menu next to Sign out.
 *
 * Pseudo-localization, for testing: localStorage.setItem("pc-lang", "qps-ploc") in the browser's console (qps-ploc is
 * BCP 47's private-use tag for it; picking a language from the menu ends it). Every text through these helpers shows as
 * accented English a third longer, in ⟦ ⟧: plain English left on the page never went through them, and a ⟦ without its
 * ⟧ is text the layout cuts short.
 */
(function () {
  "use strict";

  /** @type {Array<[string, string]>} */
  const LANGUAGES = [
    ["en", "English (Canada)"], ["en-US", "English (US)"], ["en-GB", "English (UK)"],
    ["es", "Español"], ["fr", "Français"], ["de", "Deutsch"], ["pt-BR", "Português (Brasil)"],
    ["it", "Italiano"], ["nl", "Nederlands"], ["pl", "Polski"], ["ru", "Русский"],
    ["ja", "日本語"], ["zh-CN", "简体中文"], ["ko", "한국어"], ["zh-TW", "繁體中文"],
    ["tr", "Türkçe"], ["sv", "Svenska"], ["uk", "Українська"]
  ];
  const CODES = LANGUAGES.map(function (l) { return l[0]; });
  // The languages offered as a preview: still in progress, partly translated (dionysus/i18n.py's PREVIEW, the same).
  const PREVIEW = ["es", "fr", "de", "pt-BR", "it", "nl", "pl", "ru", "ja", "zh-CN", "ko", "zh-TW", "tr", "sv", "uk"];
  const KEY = "pc-lang";
  const PSEUDO = "qps-ploc";
  const REPO = "https://github.com/drsassafras/Dionysus-Media-Server-Manager";

  // English with UK spelling: the UK and the countries that follow it.
  const UK = ["GB", "UK", "IE", "AU", "NZ", "ZA", "IN", "SG", "HK", "MT"];

  // A browser language tag ("de-AT", "zh-Hant-HK", "en-AU") -> one of CODES, or null.
  /** @param {string | null | undefined} tag */
  function match(tag) {
    if (!tag) return null;
    const parts = String(tag).replace(/_/g, "-").split("-"), base = (parts[0] || "").toLowerCase();
    const rest = parts.slice(1).map(function (p) { return p.toUpperCase(); });
    if (base === "en") {
      if (rest.indexOf("CA") >= 0) return "en";  // the original text is Canadian English
      if (rest.some(function (r) { return UK.indexOf(r) >= 0; })) return "en-GB";
      return "en-US";
    }
    if (base === "zh") return rest.some(function (r) { return r === "HANT" || r === "TW" || r === "HK" || r === "MO"; }) ? "zh-TW" : "zh-CN";
    if (base === "pt") return "pt-BR";
    for (const code of CODES) if (code.toLowerCase() === base) return code;
    return null;
  }

  function browserLang() {
    const tags = (navigator.languages && navigator.languages.length) ? navigator.languages : [navigator.language];
    for (let i = 0; i < tags.length; i++) { const m = match(tags[i]); if (m) return m; }
    return "en";
  }

  let choice = "auto";
  try { choice = localStorage.getItem(KEY) || "auto"; } catch { /* storage unavailable */ }
  if (choice !== "auto" && choice !== PSEUDO && CODES.indexOf(choice) < 0) choice = "auto";
  const pseudoloc = choice === PSEUDO;
  const lang = pseudoloc ? "en" : choice === "auto" ? browserLang() : choice;
  const locale = lang === "en" ? "en-CA" : lang;
  /** @type {Row} */
  let cat = {};
  const plural = (window.Intl && Intl.PluralRules) ? new Intl.PluralRules(locale) : null;

  /** @param {unknown} v */
  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
      return /** @type {Record<string, string>} */ ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] || c;
    });
  }

  // Every bit of HTML a script of the app's hands the page goes through this one Trusted Types policy: the page's
  // Content-Security-Policy names it and lets a string in no other way (dionysus/server.py SOURCES), so the places that
  // do are found by one name: here (apply, picker) and app.js's setHtml (PCI18N.html). A browser without Trusted Types
  // takes the string as it is.
  // What the policy lets through is the shared standard's one createHTML, word for word (secureheaders.STRICT_HTML):
  // it refuses HTML that could run a script, and the secure headers' tests hold it to that (policies_strict).
  function strictHTML(/** @type {string} */ s) {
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
  }
  const policy = window.trustedTypes && window.trustedTypes.createPolicy
    ? window.trustedTypes.createPolicy("dionysus", { createHTML: strictHTML }) : null;
  /** @param {unknown} html */
  function trusted(html) { const s = howtoLabels(String(html)); return policy ? policy.createHTML(s) : s; }
  /** @param {number} v */
  function num(v) {
    try { return v.toLocaleString(locale, { maximumFractionDigits: 2 }); } catch { return String(v); }
  }
  // (a message from the server: its template, its values, its English singular, an instruction in other software's id)
  /** @typedef {{_t: string, _p?: Row, _one?: string | null, _g?: {id: string}}} Msg */
  /** @param {unknown} v @returns {string} */
  function value(v) {
    if (v == null) return "";
    if (typeof v === "number") return num(v);
    if (Array.isArray(v)) return v.map(value).join(/^(ja|zh)/.test(lang) ? "、" : ", ");
    if (typeof v === "object" && "_t" in v && typeof v._t === "string") return msg(v);
    return String(v);
  }
  /** @type {Record<string, string>} */
  const ACCENTED = {};
  "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ".split("").forEach(function (c, i) {
    ACCENTED[c] = "áƀçðéƒĝĥíĵķļɱñóþǫŕšţúṽŵẋýžÅƁÇÐÉƑĜĤÍĴĶĻṀÑÓÞǪŔŠŢÚṼŴẊÝŽ".charAt(i);
  });
  // A template pseudo-localized (only under qps-ploc): its letters accented, a third longer, in ⟦ ⟧; its {placeholders},
  // tags and entities as they are.
  /** @param {string} text */
  function pseudo(text) {
    if (!pseudoloc) return text;
    let letters = 0;
    const out = String(text).split(/(<[^>]*>|&#?\w+;|\{\w+\})/).map(function (part, i) {
      return i % 2 ? part : part.replace(/[A-Za-z]/g, function (c) { letters++; return ACCENTED[c] || c; });
    }).join("");
    return "⟦" + out + (letters ? " " + "~".repeat(Math.ceil(letters / 3)) : "") + "⟧";
  }
  // The names a message may leave to stand (dionysus/i18n.py STANDING): a placeholder it isn't given a value for is
  // filled from here, as things are when it's said. One today, {server}: the media servers something applies to, named —
  // the ones set up here (the app gives what it says once it knows: app.js), Plex until then and with none set up.
  /** @type {Record<string, () => string>} */
  const standing = { server: function () { return "Plex"; } };
  /** @param {string} text @param {Row | null | undefined} vars @param {boolean} escape */
  function fill(text, vars, escape) {
    const given = vars || {}, stands = standing;
    return text.replace(/\{(\w+)\}/g, function (all, k) {
      const say = Object.prototype.hasOwnProperty.call(stands, k) ? stands[k] : undefined;
      if (!(k in given) && !say) return all;
      const s = value(k in given ? given[k] : say ? say() : "");
      return escape ? esc(s) : s;
    });
  }
  /** @param {unknown} n */
  function category(n) {
    if (plural && typeof n === "number") return plural.select(n);
    return n === 1 ? "one" : "other";
  }
  /** @param {string} other @param {string | null | undefined} one @param {unknown} n */
  function pick(other, one, n) {
    const e = cat[other];
    if (e && typeof e === "object" && (e[category(n)] || e.other)) return e[category(n)] || e.other;
    if (typeof e === "string") return e;
    return n === 1 && one != null ? one : other;
  }
  /** @param {string} s @param {Row | null} [vars] */
  function T(s, vars) { const e = cat[s]; return fill(pseudo(typeof e === "string" ? e : s), vars, false); }
  /** @param {string} s @param {Row | null} [vars] */
  function H(s, vars) { const e = cat[s]; return fill(pseudo(typeof e === "string" ? e : s), vars, true); }
  /** @param {number} n @param {string} one @param {string} other @param {Row | null} [vars] */
  function P(n, one, other, vars) { vars = Object.assign({ n: n }, vars || {}); return fill(pseudo(pick(other, one, n)), vars, false); }
  /** @param {number} n @param {string} one @param {string} other @param {Row | null} [vars] */
  function PH(n, one, other, vars) { vars = Object.assign({ n: n }, vars || {}); return fill(pseudo(pick(other, one, n)), vars, true); }
  /** @param {string} s */
  function N(s) { return s; }
  // A message from the server: plain text, or {_t: template, _p: values, _one: English singular, _g: an instruction in
  // other software, said here for the version there or the one picked (howto)}.
  /** @param {unknown} v @returns {string} */
  function msg(v) {
    if (v == null) return "";
    if (typeof v !== "object" || !("_t" in v) || typeof v._t !== "string") return String(v);
    const m = /** @type {Msg} */ (v), p = m._p || {};
    if (m._one != null) return P(p.n, m._one, m._t, p);
    return T((m._g && howtoTemplate(m._g.id)) || m._t, p) + (m._g ? howtoMark(m._g.id) : "");
  }

  // ---- instructions in other software (dionysus/howto.py): the table each page is served with (its data block,
  // #howto), each instruction's texts by the first version of its software they're right for. The one said is the newest
  // at or below the version there: the one read from the software (seen, signed in only), or else the one picked here
  // (kept in this browser: pc-howto), or else the newest. Never an error: a version no text names gets the closest.
  const HOWTO_KEY = "pc-howto";
  /** @type {Row} */
  let howtoData = { software: {}, guides: {} };
  try {
    const block = document.getElementById("howto");
    if (block) howtoData = JSON.parse(block.textContent || "{}");
  } catch { /* no table: each instruction is said as the server sent it */ }
  /** @type {Record<string, string>} */
  let howtoPicked = {};
  try { howtoPicked = JSON.parse(localStorage.getItem(HOWTO_KEY) || "{}") || {}; } catch { howtoPicked = {}; }
  // A version as numbers to compare (as howto.version_key): "TrueNAS-SCALE-24.10.2" → [24, 10, 2], "2026-12" → [2026, 12]
  /** @param {unknown} v */
  function versionKey(v) {
    const m = String(v || "").replace(/^(\d{4})-(\d{2})(?:-(\d{2}))?$/, "$1.$2.$3").match(/\d+(?:\.\d+)*/);
    return m ? m[0].split(".").filter(function (x) { return x !== ""; }).map(Number) : [];
  }
  /** @param {string} a @param {string} b */
  function versionCmp(a, b) {
    const x = versionKey(a), y = versionKey(b);
    for (let i = 0; i < Math.max(x.length, y.length); i++) {
      const xi = x[i], yi = y[i];
      if (xi === undefined) return -1;
      if (yi === undefined) return 1;
      if (xi !== yi) return xi < yi ? -1 : 1;
    }
    return 0;
  }
  // The version a software's instructions are said for here ("": none known, the newest)
  /** @param {string} software */
  function howtoVersion(software) {
    const s = (howtoData.software || {})[software] || {};
    return s.seen || howtoPicked[software] || "";
  }
  // The template of an instruction for the version there ("" for one the table hasn't)
  /** @param {string} id @returns {string} */
  function howtoTemplate(id) {
    const g = (howtoData.guides || {})[id];
    if (!g || !g.texts) return "";
    const keys = Object.keys(g.texts).sort(versionCmp), have = howtoVersion(g.software);
    const oldest = keys[0], newest = keys[keys.length - 1];
    if (oldest === undefined || newest === undefined) return "";
    if (!versionKey(have).length) return g.texts[newest];
    const under = keys.filter(function (k) { return versionCmp(k, have) <= 0; }), at = under[under.length - 1];
    return g.texts[at === undefined ? oldest : at];
  }
  /** @param {string} id @param {Row | null} [vars] */
  function howto(id, vars) { const t = howtoTemplate(id); return t ? T(t, vars) + howtoMark(id) : ""; }
  // Which system's instructions are this device's (how to trust the certificate: the sign-in page's How to trust it,
  // System → Access's): ios, android, mac, windows or other — an iPad says it's a Mac, but has a touch screen — and
  // whether it's Firefox, which keeps a list of its own (not on iOS, where it's Safari's)
  function system() {
    const ua = navigator.userAgent || "";
    const os = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1) ? "ios"
      : /Android/.test(ua) ? "android" : /Macintosh/.test(ua) ? "mac" : /Windows/.test(ua) ? "windows" : /Linux|X11/.test(ua) && !/CrOS/.test(ua) ? "linux" : "other";
    return { os: os, firefox: /Firefox\//.test(ua) && os !== "ios" };
  }
  // The certificate's Download (a[data-fetch-download]: the sign-in page's How to trust it, System → Access), on a page
  // over HTTPS: fetched by the page itself and saved from what came back (a blob: link, clicked, then let go). A browser
  // that warned about the page refuses a plain link's download from it (Chromium: "Check internet connection"), but not
  // what the page fetches once it's gone on past the warning. Its href stays the link, for a page that can't do this.
  if (typeof document.addEventListener === "function") document.addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) {
    const a = e.target && e.target.closest ? e.target.closest("a[data-fetch-download]") : null;
    if (!a || location.protocol !== "https:" || typeof URL.createObjectURL !== "function") return;
    e.preventDefault();
    const href = a.getAttribute("href") || "", name = a.getAttribute("download") || "";
    fetch(href, { credentials: "same-origin", cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.blob(); })
      .then(function (b) { save(b, name); })
      .catch(function () { location.assign(href); });   // (not fetched: the link as it is)
  });
  // A file the page has (a blob) saved as ``name``: a blob: link, clicked, then let go (the certificate's Download above,
  // System → Access's recovery key)
  /** @param {Blob} blob @param {string} name */
  function save(blob, name) {
    const url = URL.createObjectURL(blob), link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.hidden = true;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 10000);
  }
  /** @param {string} id @param {Row | null} [vars] */
  function howtoH(id, vars) { const t = howtoTemplate(id); return t ? H(t, vars) + howtoMark(id) : ""; }
  // Each instruction carries a mark that can't be seen (U+2060 around its number in base 4, U+2061–2064): where the
  // page draws it as HTML (trusted, below), the mark becomes what's said beside it — the version it's for; anywhere else
  // (a tooltip, plain text) it's nothing at all
  const HOWTO_IDS = Object.keys(howtoData.guides || {}).sort();
  /** @param {string} id */
  function howtoMark(id) {
    const i = HOWTO_IDS.indexOf(id);
    if (i < 0) return "";
    return "\u2060" + i.toString(4).split("").map(function (d) { return String.fromCharCode(0x2061 + Number(d)); }).join("") + "\u2060";
  }
  const HOWTO_MARKS = /\u2060([\u2061-\u2064]+)\u2060/g;
  // What's said beside a software's instructions: "your version" where the version read is one they were checked on; the
  // closest checked where it isn't; and for software the app can't read, the version they're written for, a button to
  // pick your own where its versions' steps differ (the newest, until someone picks)
  /** @param {string} id */
  function howtoLabel(id) {
    const g = (howtoData.guides || {})[id];
    const s = g ? (howtoData.software || {})[g.software] : null;
    if (!g || !s) return "";
    if (s.seen && s.basis === "yours") return '<span class="howto-v">' + esc(T("your version")) + "</span>";
    const v = s.seen ? s.version : howtoPicked[g.software] || s.version;
    const said = !v ? s.name : v === "0" ? T("an earlier {name}", { name: s.name }) : s.dated ? T("{name} as of {month}", { name: s.name, month: howtoMonth(v) }) : T("{name} {version}", { name: s.name, version: v });
    if (s.seen || (g.choices || []).length < 2)
      return '<span class="howto-v">' + esc(s.seen ? said : T("in {what}", { what: said })) + "</span>";
    return '<span class="howto-pick"><button type="button" class="howto-v" aria-haspopup="true" aria-expanded="false" data-howto-pick="' + esc(id) + '" title="' +
      esc(T("Steps for another version")) + '">' + esc(T("in {what}", { what: said })) + "</button></span>";
  }
  /** @param {string} v */
  function howtoMonth(v) {
    const m = /^(\d{4})-(\d{2})$/.exec(v);
    if (!m) return v;
    try { return new Date(Number(m[1]), Number(m[2]) - 1, 1).toLocaleDateString(locale, { year: "numeric", month: "long" }); } catch { return v; }
  }
  // Each mark in a piece of HTML: in a tag (an attribute's value) taken away; in its text, the label — once for each
  // software in one piece, so a list of one software's steps says its version once
  /** @param {string} html */
  function howtoLabels(html) {
    if (html.indexOf("\u2060") < 0) return html;
    /** @type {Record<string, boolean>} */
    const said = {};
    return html.split(/(<[^>]*>)/).map(function (part) {
      if (part.charAt(0) === "<") return part.replace(HOWTO_MARKS, "");
      return part.replace(HOWTO_MARKS, function (/** @type {string} */ all, /** @type {string} */ digits) {
        const id = HOWTO_IDS[parseInt(digits.split("").map(function (c) { return String(c.charCodeAt(0) - 0x2061); }).join(""), 4)];
        const g = id && (howtoData.guides || {})[id];
        if (!g || said[g.software]) return "";
        said[g.software] = true;
        return " " + howtoLabel(id);
      });
    }).join("");
  }
  // The version picker: the versions whose steps differ, newest first ("earlier": before the oldest checked); the one
  // picked is kept in this browser, and the page is drawn again with its steps
  /** @param {Element} btn */
  function howtoMenu(btn) {
    const id = btn.getAttribute("data-howto-pick") || "", g = (howtoData.guides || {})[id];
    if (!g) return;
    const s = (howtoData.software || {})[g.software] || {}, now = howtoPicked[g.software] || "";
    const wrap = /** @type {HTMLElement} */ (btn.parentNode);
    const old = wrap.querySelector(".langmenu");
    if (old) { old.remove(); btn.setAttribute("aria-expanded", "false"); return; }
    /** @param {string} v @param {string} label */
    const item = function (v, label) {
      return '<li role="none"><button type="button" role="menuitemradio" aria-checked="' + (v === now) + '" data-howto-version="' + esc(v) + '">' + esc(label) + "</button></li>";
    };
    const menu = /** @type {HTMLElement} */ (document.createElement("div"));
    menu.className = "langmenu";
    menu.innerHTML = trusted('<ul role="menu" aria-label="' + esc(T("Which {name} do you have?", { name: s.name })) + '">' +
      item("", T("The newest ({version})", { version: s.dated ? howtoMonth(s.version) : s.version })) +
      g.choices.slice(1).map(function (/** @type {string} */ v) { return item(v || "0", v ? (s.dated ? howtoMonth(v) : s.name + " " + v) : T("Earlier")); }).join("") + "</ul>");
    wrap.appendChild(menu);
    btn.setAttribute("aria-expanded", "true");
    menu.addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) {
      const b = e.target.closest("[data-howto-version]");
      if (!b) return;
      howtoPick(g.software, b.getAttribute("data-howto-version") || "");
      location.reload();
    });
  }
  // (a page without a full document, such as the test runner's, has nothing to pick)
  if (typeof document.addEventListener === "function") document.addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) {
    const b = e.target.closest && e.target.closest("[data-howto-pick]");
    if (b) { e.preventDefault(); howtoMenu(b); return; }
    document.querySelectorAll(".howto-pick .langmenu").forEach(function (m) {
      const host = /** @type {ParentNode & Node} */ (m.parentNode);   // (the menu is drawn inside its picker)
      if (!host.contains(e.target)) { m.remove(); const pb = host.querySelector("[data-howto-pick]"); if (pb) pb.setAttribute("aria-expanded", "false"); }
    });
  });
  // Someone's own version of a software the app can't read, kept in this browser ("": back to the newest)
  /** @param {string} software @param {string} version */
  function howtoPick(software, version) {
    if (version) howtoPicked[software] = version; else delete howtoPicked[software];
    try { localStorage.setItem(HOWTO_KEY, JSON.stringify(howtoPicked)); } catch { /* storage unavailable: for this page only */ }
  }

  // Static text in the HTML pages: data-i18n (text) and data-i18n-html (trusted markup),
  // data-i18n-title / -label / -placeholder for attributes.
  /** @param {ParentNode} root */
  function apply(root) {
    // (an instruction in other software, by its id: its text for the version there, in the language — howto)
    root.querySelectorAll("[data-howto]").forEach(function (el) { el.innerHTML = trusted(howtoH(el.getAttribute("data-howto") || "")); });
    root.querySelectorAll("[data-i18n]").forEach(function (el) { el.textContent = T(el.textContent.trim().replace(/\s+/g, " ")); });
    root.querySelectorAll("[data-i18n-html]").forEach(function (el) { el.innerHTML = trusted(T(el.innerHTML.trim().replace(/\s+/g, " "))); });
    ["title", "aria-label", "placeholder"].forEach(function (a) {
      root.querySelectorAll("[data-i18n-" + a + "]").forEach(function (el) { el.setAttribute(a, T(el.getAttribute(a) || "")); });
    });
    document.documentElement.lang = lang;
  }

  // ---- the language menu (next to Sign out, and on the sign-in page)
  const GLOBE = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M12 2a10 10 0 100 20 10 10 0 000-20zm6.93 6h-2.95a15.7 15.7 0 00-1.38-3.56A8.03 8.03 0 0118.93 8zM12 4.04c.83 1.2 1.48 2.53 1.91 3.96h-3.82c.43-1.43 1.08-2.76 1.91-3.96zM4.26 14a8.2 8.2 0 010-4h3.38a16.5 16.5 0 000 4H4.26zm.81 2h2.95c.32 1.25.78 2.45 1.38 3.56A7.99 7.99 0 015.07 16zm2.95-8H5.07a7.99 7.99 0 014.33-3.56A15.7 15.7 0 008.02 8zM12 19.96c-.83-1.2-1.48-2.53-1.91-3.96h3.82c-.43 1.43-1.08 2.76-1.91 3.96zM14.34 14H9.66a14.7 14.7 0 010-4h4.68a14.7 14.7 0 010 4zm.25 5.56c.6-1.11 1.06-2.31 1.38-3.56h2.95a8.03 8.03 0 01-4.33 3.56zM16.36 14a16.5 16.5 0 000-4h3.38a8.2 8.2 0 010 4h-3.38z"/></svg>';

  /** @param {string} code */
  function nameOf(code) { for (const l of LANGUAGES) if (l[0] === code) return l[1]; return code; }

  /** @param {string} c */
  function setChoice(c) {
    try { if (c === "auto") localStorage.removeItem(KEY); else localStorage.setItem(KEY, c); } catch { /* storage unavailable */ }
    location.reload();
  }

  function picker() {
    const wrap = document.createElement("div");
    wrap.className = "langpick";
    const short = (lang.split("-")[0] || "").toUpperCase() + (lang === "en-US" ? "·US" : lang === "en-GB" ? "·UK" : lang === "zh-TW" ? "·TW" : "");
    /** @param {string} code @param {string} label @param {string} [extra] */
    const item = function (code, label, extra) {
      const on = code === choice;
      return '<li role="none"><button type="button" role="menuitemradio" aria-checked="' + on + '" data-lang="' + code + '"' +
        (code !== "auto" ? ' lang="' + code + '"' : "") + ">" + label + (extra || "") + "</button></li>";
    };
    const html = '<button type="button" class="langbtn" aria-haspopup="true" aria-expanded="false" title="' + esc(T("Language")) +
      '" aria-label="' + esc(short + " · " + T("Language: {name}", { name: nameOf(lang) })) + '">' + GLOBE + '<span class="code">' + short + "</span></button>" +
      '<div class="langmenu" hidden><ul role="menu" aria-label="' + esc(T("Language")) + '">' +
      item("auto", esc(T("Automatic (browser)")), ' <span class="muted">· ' + esc(nameOf(browserLang())) + "</span>") +
      '<li role="none" class="orig"><div class="orig-head">' + esc(T("Original")) + "</div><ul role=\"group\">" +
      LANGUAGES.slice(0, 3).map(function (l) { return item(l[0], esc(l[1])); }).join("") + "</ul></li>" +
      LANGUAGES.slice(3).filter(function (l) { return PREVIEW.indexOf(l[0]) < 0; }).map(function (l) { return item(l[0], esc(l[1])); }).join("") +
      '<li role="none"><div class="orig-head">' + esc(T("In progress")) + '</div><ul role="group">' +
      LANGUAGES.filter(function (l) { return PREVIEW.indexOf(l[0]) >= 0; }).map(function (l) { return item(l[0], esc(l[1])); }).join("") + "</ul></li>" +
      '</ul><p class="langnote">' + esc(T("Languages in progress are partly translated, with AI, and may contain mistakes.")) +
      ' <a href="' + REPO + '/issues" target="_blank" rel="noopener">' + esc(T("Suggest a fix")) + "</a></p></div>";
    wrap.innerHTML = trusted(html);
    const btn = /** @type {Field} */ (wrap.querySelector(".langbtn")), menu = /** @type {Field} */ (wrap.querySelector(".langmenu"));   // (both just drawn, above)
    /** @param {boolean} show */
    function open(show) {
      menu.hidden = !show;
      btn.setAttribute("aria-expanded", show ? "true" : "false");
      if (show) { const cur = menu.querySelector('[aria-checked="true"]'); if (cur) cur.focus(); }
    }
    btn.addEventListener("click", function () { open(!!menu.hidden); });
    menu.addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) {
      const b = e.target.closest("[data-lang]");
      if (b) setChoice(b.dataset.lang || "auto");
    });
    menu.addEventListener("keydown", /** @param {On<KeyboardEvent>} e */ function (e) {
      const items = Array.prototype.slice.call(menu.querySelectorAll("[data-lang]")), i = items.indexOf(document.activeElement);
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        items[(i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length].focus();
      } else if (e.key === "Escape") { open(false); btn.focus(); }
    });
    document.addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) { if (!wrap.contains(e.target)) open(false); });
    return wrap;
  }

  // The page loads this file as i18n.js?v=<build>: ask for the translations of the same version
  const BUILD_QS = (((/** @type {HTMLScriptElement | null} */ (document.currentScript) || { src: "" }).src || "").match(/\?v=[0-9a-f]+/) || [""])[0];
  const ready = (lang === "en" ? Promise.resolve() :
    fetch("/static/i18n/" + lang + ".json" + BUILD_QS, { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : {}; })
      .then(function (c) { cat = c || {}; })
      .catch(function () { cat = {}; }))
    .then(function () { apply(document); });

  window.PCI18N = {
    T: T, H: H, P: P, PH: PH, N: N, msg: msg, standing: standing, esc: esc, lang: lang, locale: locale, choice: choice,
    ready: ready, picker: picker, match: match, LANGUAGES: LANGUAGES, PREVIEW: PREVIEW, html: trusted,
    howto: howto, howtoH: howtoH, howtoData: howtoData, howtoVersion: howtoVersion, howtoPick: howtoPick, versionCmp: versionCmp, system: system, save: save
  };
})();

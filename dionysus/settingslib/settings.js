// The settings format's drawer (a shared library from MyStandards: settingslib; the format is MyStandards' SETTINGS.md).
// One script, the same copy in every project: given a setting's id (and its member, for one in a set) it makes the
// setting's row — its info button, its label and summary, the field its kind gets, each sub-setting's field, the unit,
// the revert button. No setting can be drawn without its info button: it's made here, with the row, from the info the
// format makes every setting have (a sub-setting's is said in its parent's bubble, under its own label). The structure
// is the same everywhere; each app's stylesheet says how it looks (opts.classes names the app's own classes for each
// part). A copy of the template, kept in step with it: never edit it here.
//
//   const S = SettingsLib.make({
//     catalog,                    // what the reader's page() gave: {groups, sets, settings, states}
//     change(id, member, value),  // a value changed (undefined: reverted to its default). The app drafts it (or saves it)
//     save(id, member, value),    // optional: save on change. The drawer calls it (a promise) once a row's value is whole and
//                                 // valid: a choice or switch at once, typing after a pause or on leaving the field or Enter,
//                                 // a revert at once. A value that's wrong or missing is never given it: its row says why and
//                                 // that it isn't saved. A rejected save says its message on the row, and is tried again next change
//     value(id, member),          // optional: the value as the app holds it now (a draft); else the catalog's state
//     state(id, member),          // optional: {default, choices, shown, set} where the app knows better than the catalog
//     classes: {row: "row", …},   // optional: the app's own class for a part (CLASSES names them all)
//                                 // (field: may be (setting) => "its classes", for a field sized by its kind)
//     t(text),                    // optional: the app's translation of a word of the page
//     readOnly,                   // optional: true, or (id, member) => true: drawn, and can't be changed
//     tag(setting, member),       // optional: a tag of the app's (a pill), drawn between the description and the field.
//                                 // Give it the attribute data-set-opens and it opens the row's own bubble when pointed at or focused
//     extra(setting, member),     // optional: paragraphs of the app's in the bubble, before "Saved as": [[label, ...words]]
//     savedSays(setting, member), // optional: how "Saved as" is said (a node or text) where the app has its own way
//   });
//   S.draw("tour_host")           // the row, an element (null where the setting isn't shown now). Anywhere, any number
//   S.draw("server_url", "nas1")  // of times: every copy of one setting shows a change made in another at once
//   S.group("tour")               // each of a group's settings in the file's order: [rows]
//   S.refresh()                   // every row on the page brought up to what value() says now
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else if (root) root.SettingsLib = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  const CLASSES = {
    row: "set-row", info: "set-info", text: "set-text", label: "set-label", summary: "set-summary", fields: "set-fields",
    field: "set-field", sub: "set-sub", sublabel: "set-sub-label", unit: "set-unit", revert: "set-revert", error: "set-error",
    onoff: "set-onoff", tag: "set-tag", pop: "set-pop", para: "set-para", paralabel: "set-para-label", saved: "set-saved",
  };
  const SHARED = "*";
  // (the catalog — its groups, sets, settings and states — is the reader's JSON: each setting read field by field as its kind needs;
  // a member: none, one, or a set's several, as the app gives it; a value: whatever the setting keeps)
  /** @typedef {Record<string, any>} Setting */
  /** @typedef {{ groups: Record<string, any>, sets: Record<string, any>, settings: Record<string, Setting>, states?: Record<string, any> }} Catalog */
  /** @typedef {string | string[] | null | undefined} Member */
  /** @param {string} tag @param {Record<string, any> | null} attrs @param {...any} kids
   * @returns {HTMLElement & Record<string, any>} (a field's own, such as checked or disabled, read as the field it is) */
  const el = (tag, attrs, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v === true ? "" : String(v));
    }
    for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false && k !== "") e.append(k.nodeType ? k : document.createTextNode(String(k)));
    return e;
  };
  const isPairs = (/** @type {any} */ v) => !!v && typeof v === "object" && !Array.isArray(v) && !v.nodeType;   // (a pairs setting's value: {name: text})
  const pairsSaid = (/** @type {Record<string, unknown>} */ v, /** @type {string} */ sep) => Object.entries(v).map(([k, x]) => k + "=" + x).join(sep);
  const PAIR_NAME = /^[A-Za-z0-9_][A-Za-z0-9_.-]*$/;
  const members = (/** @type {Member} */ m) => m === undefined || m === null || m === "" ? [] : Array.isArray(m) ? m.map(String) : [String(m)];
  const sentence = (/** @type {unknown} */ t) => { const s = String(t || "").trim(); return s ? s.charAt(0).toUpperCase() + s.slice(1) + (/[.!?)]$/.test(s) ? "" : ".") : s; };

  // (the one bubble, and which button has it open: the page's, whichever drawer made the button)
  let pop = /** @type {HTMLElement|null} */ (null), popFor = "", popPinned = false;
  let chain = Promise.resolve();   // (saves one after another, in the order made, whichever row made them)
  /** @type {Map<string, Set<string>>} */
  const pending = new Map();       // (each row's changes not saved yet, by its setting and member)
  /** @type {Set<string>} */
  const touched = new Set();       // (the rows changed, or tried saving: only they say a value is missing — a new one doesn't start red)
  // (what's been typed and not saved yet, by field: shown and saved from here, not from what the app holds, which a save of
  // another row or the page loading again brings back to what's saved; kept through a reload of the page, so what's typed —
  // a value that can't be saved as it stands too — is still there to finish; a secret's only while the page is open)
  const DRAFTS = "settingslib-drafts";
  /** @type {Map<string, { v: any, secret?: boolean }>} */
  const drafts = new Map((() => { try { return JSON.parse(sessionStorage.getItem(DRAFTS) || "[]"); } catch { return []; } })());
  const keepDrafts = () => { try { sessionStorage.setItem(DRAFTS, JSON.stringify([...drafts].filter(([, d]) => !d.secret))); } catch { /* (no storage: kept while the page is open) */ } };
  /** @type {Set<string>} */
  const saving = new Set();        // (the fields whose drafts are being saved now)
  const sameValue = (/** @type {unknown} */ a, /** @type {unknown} */ b) => JSON.stringify(a === undefined ? null : a) === JSON.stringify(b === undefined ? null : b);

  let listening = false;   // (the page's own listeners for every drawer's ⓘ: added once, by the first drawer made)
  /** @param {Record<string, any>} [given] */
  function make(given) {
    const opts = given || {};
    /** @type {Record<string, any>} */
    const C = Object.assign({}, CLASSES, opts.classes || {});
    /** @type {(s: string) => string} */
    const t = opts.t || ((s) => s);
    /** @type {Catalog} */
    let catalog = opts.catalog || {groups: {}, sets: {}, settings: {}, states: {}};
    const def = (/** @type {string} */ id) => { const s = catalog.settings[id]; if (!s) throw new Error("no setting \"" + id + "\" in the settings file"); return s; };
    const keyOf = (/** @type {string} */ id, /** @type {Member} */ m) => [id, ...members(m)].join("|");
    /** @param {string} id @param {Member} m @returns {Record<string, any>} */
    const stateOf = (id, m) => Object.assign({}, (catalog.states || {})[keyOf(id, m)] || {}, opts.state ? opts.state(id, m) || {} : {});
    /** @param {string} id @param {Member} m @returns {any} */
    const valueOf = (id, m) => { const k = keyOf(id, m), d = drafts.get(k); if (d) return d.v; const v = opts.value ? opts.value(id, m) : undefined; return v !== undefined ? v : stateOf(id, m).value; };
    const has = (/** @type {unknown} */ v) => !(v === undefined || v === null || v === "" || (Array.isArray(v) && !v.length) || (isPairs(v) && !Object.keys(v).length));
    const ro = (/** @type {string} */ id, /** @type {Member} */ m) => typeof opts.readOnly === "function" ? !!opts.readOnly(id, m) : !!opts.readOnly;
    /** @param {Setting} s @param {Member} m @returns {[unknown, string][]} */
    const choicesOf = (s, m) => stateOf(s.id, m).choices || s.choices || [];
    const shownNow = (/** @type {Setting} */ s, /** @type {Member} */ m) => {
      const when = s.shown_when;
      if (!when || when.feature) return stateOf(s.id, m).shown !== false;
      const other = def(when.setting), v = valueOf(when.setting, other.each.length ? m : null);
      return (has(v) ? v : (stateOf(when.setting, other.each.length ? m : null).default || {}).value) === when.is;
    };
    // what a value is called on the page (a choice's label, on and off, a list with commas)
    /** @param {Setting} s @param {any} v @param {Member} m */
    const said = (s, v, m) => {
      if (!has(v) && v !== false) return "";
      if (s.kind === "switch") return v ? t("on") : t("off");
      if (s.kind === "choice") { const c = choicesOf(s, m).find(c => c[0] === v); return c ? t(c[1]) : String(v); }
      return (Array.isArray(v) ? v.join(", ") : isPairs(v) ? pairsSaid(v, ", ") : String(v)) + (s.unit ? " " + s.unit : "");
    };
    const backTo = (/** @type {Setting} */ s, /** @type {Member} */ m) => {
      const d = stateOf(s.id, m).default || {};
      if (d.how === "required") return t("nothing: it must be given");
      const now = said(s, d.value, m);
      return d.says ? t(d.says) + (now ? " (" + t("now") + " " + now + ")" : "") : now || t("blank");
    };

    // ---- the one bubble every info button opens: a popover of the browser's where it has them
    /** @returns {HTMLElement} */
    const bubble = () => {
      if (pop && pop.isConnected) return pop;
      const p = document.getElementById("set-pop") || el("div", {class: C.pop, id: "set-pop", role: "tooltip"});
      pop = p;
      if (p.isConnected) return p;
      if (typeof p.showPopover === "function") p.setAttribute("popover", "manual"); else p.hidden = true;
      document.body.append(p);
      return p;
    };
    const para = (/** @type {string} */ label, /** @type {any[]} */ ...words) => el("p", {class: C.para}, el("b", {class: C.paralabel}, label + ":"), " ", ...words);
    const paras = (/** @type {Setting} */ s, /** @type {string[]} */ m) => {
      // (its info's three parts, each a paragraph under its own label; a sub-setting's, in one under its name)
      const part = (/** @type {Setting} */ x, /** @type {string} */ k) => (x.info || {})[k] ? sentence(t(x.info[k])) : "";
      const out = [["does", "What it does"], ["when", "When to use it"], ["config", "Configuration"]].filter(([k = ""]) => part(s, k)).map(([k = "", label = ""]) => para(t(label), part(s, k)));
      for (const id of /** @type {string[]} */ (s.subs || [])) { const sub = def(id); out.push(para(sentence(t(sub.label)).replace(/\.$/, ""), ["does", "when", "config"].map(k => part(sub, k)).filter(Boolean).join(" "))); }
      // (what it goes back to: its default as it stands, a sub-setting's after it — what the revert button does, said here too)
      out.push(para(t("Default"), sentence([s, ...(s.subs || []).map(def)].map((x, i) => (i ? t(x.label) + " " : "") + backTo(x, m)).join("; "))));
      for (const p of (opts.extra ? opts.extra(s, m) || [] : [])) if (Array.isArray(p) && p.length > 1) out.push(para(p[0], ...p.slice(1)));
      const where = opts.savedSays ? opts.savedSays(s, m) : null, ss = (s.saved_says_shared && (m || []).every(x => x === SHARED) ? s.saved_says_shared : s.saved_says) || {};
      out.push(para(t("Saved as"), ...(where ? [where] : [el("code", {class: C.saved}, ss.key || ""), ss.file ? " " + t("in") + " " + ss.file : ""])));
      return out;
    };
    const place = (/** @type {Element} */ b) => {
      const p = bubble(), r = b.getBoundingClientRect();
      p.style.position = "fixed"; p.style.margin = "0"; p.style.inset = "auto";
      const w = p.offsetWidth, hgt = p.offsetHeight, vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
      p.style.left = Math.max(8, Math.min(r.left, vw - w - 8)) + "px";
      p.style.top = (r.bottom + 6 + hgt > vh && r.top - 6 - hgt > 0 ? r.top - 6 - hgt : r.bottom + 6) + "px";
    };
    const hide = () => {
      if (!popFor) return;
      for (const b of document.querySelectorAll("[data-set-info]")) b.setAttribute("aria-expanded", "false");
      const p = bubble();
      if (p.hasAttribute("popover")) { try { p.hidePopover(); } catch (e) { /* not open */ } } else p.hidden = true;
      popFor = ""; popPinned = false;
    };
    /** @param {Element} b @param {boolean} [pinned] */
    const show = (b, pinned) => {   // (b: the info button, or something of the row's that opens its bubble: the bubble goes by it)
      const key = b.getAttribute("data-set-info") || b.getAttribute("data-set-opens") || "", [id = "", ...m] = key.split("|");
      if (popFor && popFor !== key) hide();
      const p = bubble();
      p.replaceChildren(...paras(def(id), m));
      if (p.hasAttribute("popover")) { try { if (!p.matches(":popover-open")) p.showPopover(); } catch (e) { /* shown already */ } } else p.hidden = false;
      popFor = key; popPinned = !!pinned;
      for (const x of document.querySelectorAll("[data-set-info]")) x.setAttribute("aria-expanded", String(x.getAttribute("data-set-info") === key));
      place(b);
    };
    // (the bubble is in the page from the first info button on: what the button controls is there to see, a tooltip)
    const infoButton = (/** @type {Setting} */ s, /** @type {string[]} */ m) => (bubble(), el("button", {type: "button", class: C.info, "aria-label": t("About {what}").replace("{what}", t(s.label)), "aria-expanded": String(popFor === keyOf(s.id, m)),
      "aria-controls": "set-pop", "data-set-info": keyOf(s.id, m),
      onclick: (/** @type {On<MouseEvent>} */ ev) => { ev.preventDefault(); ev.stopPropagation(); const b = ev.currentTarget; if (popFor === b.getAttribute("data-set-info") && popPinned) hide(); else show(b, true); }}, "i"));
    if (typeof document !== "undefined" && !listening) {
      listening = true;
      const btn = (/** @type {Event} */ ev) => ev.target instanceof Element ? ev.target.closest("[data-set-info], [data-set-opens]") : null;
      const hovers = typeof matchMedia === "function" && matchMedia("(hover: hover)").matches;
      document.addEventListener("mouseover", (ev) => { const b = hovers && btn(ev); if (b && b.__setShow) b.__setShow(false); });
      document.addEventListener("mouseout", (ev) => { const b = hovers && btn(ev); if (b && b.__setHide && !(ev.relatedTarget instanceof Node && b.contains(ev.relatedTarget))) b.__setHide(false); });
      document.addEventListener("focusin", (ev) => { const b = btn(ev); if (b && b.__setShow) b.__setShow(false); });
      document.addEventListener("focusout", (ev) => { const b = btn(ev); if (b && b.__setHide) b.__setHide(false); });
      document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") for (const b of document.querySelectorAll("[data-set-info]")) if (b.__setHide) { b.__setHide(true); break; } });
      document.addEventListener("click", /** @param {MouseEvent & {target: Element}} ev */ (ev) => { if (!(ev.target.closest && ev.target.closest("[data-set-info], #set-pop"))) { const b = document.querySelector("[data-set-info]"); if (b && b.__setHide) b.__setHide(true); } });
    }

    // ---- a field, by its setting's kind: its value on the page, and what's typed read back as the setting keeps it
    /** @param {Setting} s @param {string[]} m @param {(v: any, now?: boolean) => void} changed
     * @returns {{ node: HTMLElement & Record<string, any>, input: HTMLElement & Record<string, any>, read: () => any, place: () => void }} */
    const field = (s, m, changed) => {
      const v = valueOf(s.id, m), off = ro(s.id, m) ? true : null, name = t(s.label);
      const dv = () => (stateOf(s.id, m).default || {}).value;   // (its default as it stands now: another setting's value may be what it goes back to)
      const common = {class: typeof C.field === "function" ? C.field(s) : C.field, "aria-label": name, disabled: off, "data-set-field": keyOf(s.id, m)};
      // (in a blank field: the default, what holds then — or how it's worked out, where that isn't known yet)
      const phNow = (/** @type {boolean} */ lines) => { const dflt = stateOf(s.id, m).default || {}, d = dflt.value; return has(d) ? (Array.isArray(d) ? d.join(lines ? "\n" : ", ") : isPairs(d) ? pairsSaid(d, "\n") : String(d)) : dflt.how === "worked_out" ? t(dflt.says || "") : ""; };
      const ph = phNow(s.kind === "lines" || s.kind === "pairs");
      /** @type {HTMLElement & Record<string, any>} */
      let f;
      /** @type {() => any} */
      let read;
      /** @type {(x?: any) => void} */
      let write;
      if (s.kind === "switch") {
        const box = el("input", Object.assign({type: "checkbox"}, common)), word = el("span", {});
        f = el("label", {class: C.onoff}, box, word);
        write = (x) => { box.checked = has(x) || x === false ? !!x : !!dv(); word.textContent = box.checked ? t("on") : t("off"); };
        read = () => box.checked;
        box.addEventListener("change", () => { word.textContent = box.checked ? t("on") : t("off"); changed(read(), true); });
      } else if (s.kind === "choice") {
        const list = choicesOf(s, m);
        f = el("select", common, ...list.map((c, i) => el("option", {value: String(i)}, t(c[1]))));
        write = (x) => { const want = has(x) || x === false ? x : dv(), i = list.findIndex(c => c[0] === want); f.value = i < 0 ? "" : String(i); };
        read = () => { const c = list[Number(f.value)]; return c ? c[0] : undefined; };
        f.addEventListener("change", () => changed(read(), true));
      } else if (s.kind === "number" || s.kind === "slider") {
        f = el("input", Object.assign({type: s.kind === "slider" ? "range" : "number", min: s.min, max: s.max, step: s.step === undefined ? "any" : s.step, placeholder: s.kind === "slider" ? null : ph}, common));   // (a slider has no placeholder: it shows the default itself)
        // (a slider says its value beside it, in its unit's place: a bar alone doesn't say where it is)
        const own = f;
        own.__out = () => { if (own.__unit) own.__unit.textContent = s.kind === "slider" ? [own.value, s.unit].filter(Boolean).join(" ") : s.unit || ""; };
        write = (x) => { own.value = has(x) ? String(x) : s.kind === "slider" && has(dv()) ? String(dv()) : ""; own.__out(); };
        read = () => own.value === "" ? undefined : Number(own.value);
        own.addEventListener("input", () => { own.__out(); changed(read()); });
      } else if (s.kind === "lines") {
        f = el("textarea", Object.assign({rows: "4", placeholder: ph}, common));
        write = (x) => { f.value = Array.isArray(x) ? x.join("\n") : ""; };
        read = () => { const got = f.value.split("\n").map((/** @type {string} */ x) => x.trim()).filter(Boolean); return got.length ? got : undefined; };
        f.addEventListener("input", () => changed(read()));
      } else if (s.kind === "pairs") {   // (names, each with its text: a line each, NAME=text, as an env file says them)
        f = el("textarea", Object.assign({rows: "3", placeholder: ph || "NAME=value"}, common));
        write = (x) => { f.value = isPairs(x) ? pairsSaid(x, "\n") : ""; };
        read = () => {
          /** @type {Record<string, string>} */
          const got = {};
          for (const line of f.value.split("\n")) { const l = line.trim(), i = l.indexOf("="); if (l) got[(i < 0 ? l : l.slice(0, i)).trim()] = i < 0 ? "" : l.slice(i + 1).trim(); }
          return Object.keys(got).length ? got : undefined;
        };
        f.addEventListener("input", () => changed(read()));
      } else if (s.kind === "list") {
        f = el("input", Object.assign({type: "text", placeholder: ph}, common));
        write = (x) => { f.value = Array.isArray(x) ? x.join(", ") : has(x) ? String(x) : ""; };   // (one item said alone is shown as it is)
        read = () => { const got = f.value.split(",").map((/** @type {string} */ x) => x.trim()).filter(Boolean); return got.length ? got : undefined; };
        f.addEventListener("input", () => changed(read()));
      } else if (s.kind === "secret") {
        f = el("input", Object.assign({type: "password", autocomplete: "new-password", placeholder: stateOf(s.id, m).set ? t("set (type to replace it)") : t("not set")}, common));
        // (new-password: browsers ignore "off" on a password field and would fill in a saved sign-in password here)
        write = () => {};   // (a secret's value is never on the page)
        read = () => f.value === "" ? undefined : f.value;
        f.addEventListener("change", () => changed(read(), true));
      } else {
        const port = s.type === "port";
        f = el("input", Object.assign({type: "text", inputmode: port ? "numeric" : null, placeholder: ph, pattern: s.pattern || null}, common));
        write = (x) => { f.value = has(x) ? String(x) : ""; };
        read = () => { const x = f.value.trim(); return x === "" ? undefined : port && /^\d+$/.test(x) ? Number(x) : x; };
        f.addEventListener("input", () => changed(read()));
      }
      write(v);
      const input = /** @type {HTMLElement & Record<string, any>} */ (f.matches("input, select, textarea") ? f : f.querySelector("input"));   // (a switch's label holds its box)
      input.__setWrite = write;
      // (what a blank field shows, brought up to its default now; a switch, a choice and a slider show the default itself)
      const place = () => { if (s.kind === "secret") return; if (input.hasAttribute("placeholder")) input.setAttribute("placeholder", phNow(s.kind === "lines" || s.kind === "pairs") || (s.kind === "pairs" ? "NAME=value" : "")); else if (!has(valueOf(s.id, m)) && valueOf(s.id, m) !== false && input !== document.activeElement) write(valueOf(s.id, m)); };
      return {node: f, input, read, place};
    };
    // what's wrong with a value as typed, "" for nothing: said beside the field, and the app is still told
    /** @param {Setting} s @param {any} v */
    const wrong = (s, v) => {
      if (!has(v) && v !== false) return "";
      if ((s.kind === "number" || s.kind === "slider") && (Number.isNaN(v) || (s.min !== undefined && v < s.min) || (s.max !== undefined && v > s.max))) return t("From {min} to {max}").replace("{min}", s.min).replace("{max}", s.max);
      if (s.kind === "text" && s.pattern && !(new RegExp("^(?:" + s.pattern + ")$")).test(String(v))) return t(s.pattern_says || "");
      if (s.kind === "pairs" && isPairs(v) && Object.keys(v).some(k => !PAIR_NAME.test(k))) return t("Each line is a name, =, then its text: a name is letters, digits, _, - and .");
      if (s.type === "port" && !(Number(v) > 0 && Number(v) < 65536)) return t("A port: a number from 1 to 65535");
      return "";
    };

    /** @param {string} id @param {Member} [member] @returns {HTMLElement | null} */
    function draw(id, member) {
      let s = def(id);
      if (s.under) s = def(s.under);   // (a sub-setting is never drawn alone: its parent's row)
      const m = members(member), key = keyOf(s.id, m);
      if (!shownNow(s, m)) return null;
      /** @type {Setting[]} */
      const all = [s, ...(s.subs || []).map(def)];
      const error = el("div", {class: C.error, role: "alert", hidden: true});
      const revert = s.revert === false ? null : el("button", {type: "button", class: C.revert, "aria-label": t("Revert {what}").replace("{what}", t(s.label)), "data-set-revert": key}, "↺");
      const problem = (/** @type {boolean} */ said = false) => {   // (said: as the row says it — a missing value only once the row's been touched, or a save tried)
        const missing = all.find(x => (stateOf(x.id, m).default || {}).how === "required" && !has(valueOf(x.id, m)) && !(x.kind === "secret" && stateOf(x.id, m).set));
        return all.map(x => wrong(x, valueOf(x.id, m))).find(Boolean) || (missing && !(said && !touched.has(key)) ? t("{what} must be given").replace("{what}", sentence(t(missing.label)).replace(/\.$/, "")) : "");
      };
      // (saving on change: what's waiting to be saved, the save under way, and a save that failed, said until the next one)
      const mem = m.length > 1 ? m : m[0] === undefined ? null : m[0];
      let waiting = pending.get(key);
      if (!waiting) pending.set(key, waiting = new Set());   // (kept for the setting, through the row drawn anew)
      let timer = /** @type {ReturnType<typeof setTimeout>|undefined} */ (undefined), failed = "";
      const flush = () => {
        clearTimeout(timer); timer = undefined;
        touched.add(key);
        if (!opts.save || !waiting.size || problem()) { tidy(); return; }
        const ids = [...waiting], vals = ids.map(id => valueOf(id, m)); waiting.clear();   // (the values as typed now: by the time it's their turn, a save before them may have brought the app's back)
        const done = () => { for (const [i, id] of ids.entries()) { const k = keyOf(id, m), d = drafts.get(k); if (d && sameValue(d.v, vals[i])) drafts.delete(k); } keepDrafts(); };
        for (const id of ids) saving.add(keyOf(id, m));
        chain = chain.then(() => Promise.all(ids.map((id, i) => opts.save(id, mem, vals[i]))))
          .then(() => { failed = ""; done(); }, (/** @type {unknown} */ err) => { failed = String((err instanceof Error && err.message) || err || t("Couldn't save")); for (const id of ids) waiting.add(id); })
          .then(() => { for (const id of ids) saving.delete(keyOf(id, m)); tidy(); });
      };
      const soon = (/** @type {boolean} */ now = false) => { if (!opts.save) return; clearTimeout(timer); timer = now ? undefined : setTimeout(flush, 800); if (now) flush(); };
      const tidy = () => {
        const set = all.some(x => { const v = valueOf(x.id, m); return has(v) || v === false || (x.kind === "secret" && stateOf(x.id, m).set); });
        const bad = problem(true) || failed;
        const unsaved = !!opts.save && waiting.size > 0 && !!bad;
        error.textContent = bad && unsaved ? bad + " " + t("(not saved)") : bad; error.hidden = !bad;
        if (row) row.toggleAttribute("data-set-unsaved", unsaved);
        for (const f of made) f.place();
        if (revert) {
          revert.disabled = !set || ro(s.id, m);
          revert.title = t("Back to: {what}").replace("{what}", all.map((x, i) => (i ? t(x.label) + " " : "") + backTo(x, m)).join("; "));
        }
      };
      let row = /** @type {HTMLElement|null} */ (null);
      const made = all.map(x => field(x, m, (v, now) => {
        drafts.set(keyOf(x.id, m), x.kind === "secret" ? {v, secret: true} : {v}); keepDrafts();
        if (opts.change) opts.change(x.id, mem, v);
        waiting.add(x.id); touched.add(key);
        sync(x.id, m, document.activeElement);
        for (const r of document.querySelectorAll("[data-setting]")) if (r.__setTidy) r.__setTidy();
        soon(!!now);
      }));
      for (const f of made) {   // (typing is saved on leaving the field, or Enter, without waiting for the pause)
        f.input.addEventListener("blur", () => { if (timer) flush(); });
        f.input.addEventListener("keydown", (/** @type {KeyboardEvent} */ ev) => { if (ev.key === "Enter" && f.input.tagName !== "TEXTAREA" && timer) flush(); });
      }
      /** @param {Setting} x @param {{ input: HTMLElement & Record<string, any> }} f */
      const unitOf = (x, f) => {
        if (!(x.unit && x.kind !== "switch") && x.kind !== "slider") return null;
        const u = el("span", {class: C.unit}, x.unit);
        if (f.input.__out) { f.input.__unit = u; f.input.__out(); }
        return u;
      };
      const own = made[0];   // (the setting's own field, its sub-settings' after it)
      if (!own) throw new Error("no field for " + s.id);
      const fields = el("div", {class: C.fields}, own.node, unitOf(s, own),
        // (a sub-setting's name labels its field; a switch's own label already holds its box, and a label can't hold a label)
        ...made.slice(1).map((f, i) => { const x = /** @type {Setting} */ (all[i + 1]); return el(f.node.tagName === "LABEL" ? "div" : "label", {class: C.sub}, el("span", {class: C.sublabel}, t(x.label)), f.node, unitOf(x, f)); }));   // (made and all go together)
      if (revert) revert.addEventListener("click", () => {
        for (const x of all) { drafts.set(keyOf(x.id, m), {v: undefined}); if (opts.change) opts.change(x.id, mem, undefined); waiting.add(x.id); }
        keepDrafts();
        for (const x of all) sync(x.id, m, null);
        for (const r of document.querySelectorAll("[data-setting]")) if (r.__setTidy) r.__setTidy();
        soon(true);
      });
      const info = infoButton(s, m);
      info.__setShow = (/** @type {boolean} */ pinned) => { if (!popPinned || pinned) show(info, pinned); };
      info.__setHide = (/** @type {boolean} */ pinned) => { if (pinned || !popPinned) hide(); };
      const tag = opts.tag ? opts.tag(s, m) : null;   // (the app's tag sits after the words, by the field it's about)
      row = el("div", {class: C.row, "data-setting": s.id, "data-member": m.join("|") || null},
        info,
        el("div", {class: C.text}, el("div", {class: C.label}, t(s.label)), s.summary ? el("div", {class: C.summary}, t(s.summary)) : null),
        tag ? el("div", {class: C.tag}, tag) : null,
        fields, revert, error);
      row.__setTidy = tidy;
      // (a pill of the app's on the row opens the row's one bubble, as its info button does: by pointing or focus, never a tooltip of its own)
      for (const o of row.querySelectorAll("[data-set-opens]")) {
        o.setAttribute("data-set-opens", key); o.removeAttribute("title");
        if (!o.hasAttribute("tabindex")) o.setAttribute("tabindex", "0");
        o.setAttribute("aria-describedby", "set-pop");
        o.__setShow = (/** @type {boolean} */ pinned) => { if (!popPinned || pinned) show(o, pinned); };
        o.__setHide = (/** @type {boolean} */ pinned) => { if (pinned || !popPinned) hide(); };
      }
      // (typed before the page was loaded again, and not saved: the app's told, as if typed now, and it's saved as it would
      // have been — or the row says why it can't be; a draft that's what's saved by now is done with)
      const back = all.filter(x => { const k = keyOf(x.id, m); const d = drafts.get(k); if (!d || waiting.has(x.id) || saving.has(k)) return false; const app = opts.value ? opts.value(x.id, m) : undefined; if (app !== undefined && sameValue(app, d.v)) { drafts.delete(k); keepDrafts(); return false; } return true; });
      if (back.length) {
        for (const x of back) { waiting.add(x.id); touched.add(key); }
        Promise.resolve().then(() => { if (opts.change) for (const x of back) opts.change(x.id, mem, valueOf(x.id, m)); soon(); });
      }
      tidy();
      if (popFor === key) Promise.resolve().then(() => { if (info.isConnected && popFor === key) show(info, popPinned); });   // (drawn again while its bubble is open: the bubble stays, on the new button)
      return row;
    }
    // every copy of one setting on the page, brought up to its value now (but the field being typed in)
    /** @param {string} id @param {string[]} m @param {Element | null} but */
    function sync(id, m, but) {
      const key = keyOf(id, m);
      for (const f of document.querySelectorAll("[data-set-field]")) if (f.getAttribute("data-set-field") === key && f !== but && f.__setWrite) f.__setWrite(valueOf(id, m));
    }
    /** @param {Catalog} [next] */
    function refresh(next) {
      if (next) catalog = next;
      for (const f of document.querySelectorAll("[data-set-field]")) if (f !== document.activeElement && f.__setWrite) { const [id, ...m] = (f.getAttribute("data-set-field") || "").split("|"); if (id && catalog.settings[id]) f.__setWrite(valueOf(id, m)); }
      for (const r of document.querySelectorAll("[data-setting]")) if (r.__setTidy) r.__setTidy();
    }
    /** @param {string} gid @param {Member} [member] */
    function group(gid, member) {
      if (!catalog.groups[gid]) throw new Error("no group \"" + gid + "\" in the settings file");
      return Object.values(catalog.settings).filter(s => s.group === gid && !s.under).map(s => draw(s.id, member)).filter(Boolean);
    }
    return {draw, drawSetting: draw, group, drawGroup: group, refresh, hide, shared: SHARED, get catalog() { return catalog; }};
  }
  return {make, CLASSES, SHARED: "*"};
});

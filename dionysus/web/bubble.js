// The ⓘ's bubble, one way on every page that has one (the app's, app.js, and the sign-in page's, login.js): longer
// explanations sit behind a small "i" next to what they explain. Hover or focus shows them; a click (or tap) pins them
// open until you click elsewhere. Each ⓘ is a button.info whose data-info names what it says in PCBubble.INFO; any other
// button with a data-info (a tool card's own chips, app.js chipParts) opens the same bubble the same way, in its own look.
(function () {
  "use strict";
  const T = PCI18N.T, esc = PCI18N.esc;
  /** @type {Record<string, unknown>} */
  const INFO = {};
  window.PCINFO = INFO;  // (what's behind every ⓘ drawn: read by the tests, tests/render.js)

  // What a bubble says, each part a paragraph of its own led by its label in bold with a colon after it (the page checks'
  // info_paragraphs, as every project's bubbles): a part is what's between blank lines (<br><br>), or ends at a list,
  // which stays under its paragraph. A part that starts with its own bold label (<strong>What it checks</strong>: …) keeps
  // it (a label run on after a sentence starts a part of its own); the first one without is the Content, the ones after
  // it a Note, and a paragraph of its own (a link to read more) is More. The words are as written (and translated): only
  // their paragraphs, the colon and a sentence's capital are added here.
  function paras(/** @type {unknown} */ html) {
    if (!html) return "";
    /** @typedef {{body: string, list: string, more?: boolean}} Part */
    /** @type {Part[]} */
    const parts = [];
    /** @type {Part} */
    let cur = { body: "", list: "" };
    // (a part that runs the next one on — "… the recommended size. Pass: the second best …" — is two: split where a
    // sentence ends and a label of a word or two and its colon begins)
    const runOn = /([.!?])\s+((?:<(?:strong|b)>)?[A-Z][A-Za-z]*(?: [a-z]+)?(?::<\/(?:strong|b)>|<\/(?:strong|b)>:|:)\s)/g;
    String(html).replace(runOn, "$1<br><br>$2").split(/(<br\s*\/?>\s*<br\s*\/?>|<(?:ul|ol)\b[\s\S]*?<\/(?:ul|ol)>|<p\b[^>]*>[\s\S]*?<\/p>)/).forEach(function (bit, i) {
      if (i % 2 === 0) { cur.body += bit; return; }
      if (/^<(ul|ol)/.test(bit)) cur.list += bit;
      parts.push(cur); cur = { body: "", list: "" };
      if (/^<p\b/.test(bit)) { parts.push({ body: bit.replace(/^<p\b[^>]*>|<\/p>$/g, ""), list: "", more: true }); }
    });
    parts.push(cur);
    let seen = false;
    return parts.map(function (pt) {
      let body = pt.body.replace(/^(\s|<br\s*\/?>)+|(\s|<br\s*\/?>)+$/g, ""), label = "";
      // (its label: bold, with its colon inside or after it — after a word in brackets too, "Remove the extra paths (no
      // mirror):" — or on a line of its own)
      const m = /^<(strong|b)>([^<]+?)(:?)<\/\1>(?:\s*\(([^)<]*)\))?/.exec(body), after = m ? body.slice(m[0].length) : "";
      if (m && (m[3] || /^\s*(:|<br\s*\/?>|$)/.test(after))) { label = (m[2] || "").trim() + (m[4] ? " (" + m[4].trim() + ")" : ""); body = after.replace(/^\s*:?(\s|<br\s*\/?>)*/, ""); }
      const plain = !label && /^([A-Z][\p{L}’']*(?: [\p{Ll}’']+)?):\s+/u.exec(body);   // (one in plain words: "Kept: its title…")
      if (plain) { label = plain[1] || ""; body = body.slice(plain[0].length); }
      if (!body && !pt.list) return "";
      if (!label) label = pt.more ? T("More") : seen ? T("Note") : T("Content");
      seen = true;
      body = body.replace(/^([^<\p{L}]*)(\p{Ll})/u, function (/** @type {string} */ _, /** @type {string} */ lead, /** @type {string} */ c) { return lead + c.toUpperCase(); });   // (a sentence: its capital)
      return '<p class="ipara"><b class="ilabel">' + esc(label) + ":</b>" + (body ? " " + body : "") + "</p>" + pt.list;
    }).join("");
  }

  // One shared bubble, placed under whichever "i" is active. Where the browser has popovers, the bubble is one (a manual
  // one: opened and closed here), so it's shown in the top layer, above everything: no card, scroll box, menu or dialog
  // covers or clips it. Without them, it's the page's own bubble.
  // (words: what turns a message to translate, {_t, _p}, into its words — the app's esc; set: how the bubble's HTML goes
  // in — the app's setHtml; by default through the page's one Trusted Types policy, PCI18N.html)
  let words = function (/** @type {unknown} */ v) { return typeof v === "object" ? esc(PCI18N.msg(v)) : v; };
  let set = function (/** @type {HTMLElement} */ el, /** @type {string} */ html) { el.innerHTML = PCI18N.html(html); };
  // (the page's own, where it has one — written in it, so a control that names it as written names something — else made)
  const pop = document.getElementById("infopop") || document.createElement("div");
  /** @type {string | null | undefined} */
  let popFor = null;
  let popPinned = false;
  pop.id = "infopop"; pop.className = "infopop"; pop.setAttribute("role", "tooltip"); pop.hidden = true;
  const topLayer = typeof pop.showPopover === "function"; let popUp = false;
  if (topLayer) pop.setAttribute("popover", "manual");
  if (!pop.parentNode) document.body.appendChild(pop);
  function said(/** @type {string} */ id) { const h = INFO[id]; return paras(h && typeof h === "object" ? words(h) : h); }
  function show(/** @type {Field} */ btn, /** @type {boolean} */ pinned) {
    if (popFor && popFor !== btn.dataset.info) document.querySelectorAll('[data-info][aria-expanded="true"]').forEach(function (b) { b.setAttribute("aria-expanded", "false"); });
    popFor = btn.dataset.info; popPinned = !!pinned;
    set(pop, said(popFor || ""));
    pop.hidden = false;
    if (topLayer && !popUp) { pop.showPopover(); popUp = true; }
    btn.setAttribute("aria-expanded", "true");
    btn.setAttribute("aria-describedby", "infopop");
    place(btn);
  }
  function place(/** @type {Element} */ btn) {
    const y = window.scrollY, r = btn.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
    const left = Math.max(8, Math.min(document.documentElement.clientWidth - w - 8, r.left + r.width / 2 - w / 2));
    let below = r.bottom + 8 + h < window.innerHeight || r.top < h + 16;
    // (never past the end of the page, where it fits above: a bubble that made the page longer took that away again as it
    // closed, or as a shorter one opened, and the page jumped under the button just clicked; the page's own length is
    // read with the bubble at its top, where it adds none)
    pop.style.top = "0px";
    if (below && r.bottom + 8 + h + y > document.documentElement.scrollHeight && r.top - h - 8 + y >= 8) below = false;
    pop.style.left = (left + window.scrollX) + "px";
    pop.style.top = ((below ? r.bottom + 8 : r.top - h - 8) + y) + "px";
    // (where the open bubble had made the page longer and it was scrolled into that, reading its own length shortened it
    // for a moment and the browser scrolled it back: put where it was, before anything is drawn — a redraw under an open
    // bubble, or another bubble opened, never moves the page)
    if (window.scrollY !== y) window.scrollTo(window.scrollX, y);
  }
  function hide() {
    if (!popFor) return;
    document.querySelectorAll('[data-info="' + popFor + '"]').forEach(function (b) { b.setAttribute("aria-expanded", "false"); b.removeAttribute("aria-describedby"); });
    popFor = null; popPinned = false; pop.hidden = true;
    if (popUp) { pop.hidePopover(); popUp = false; }
  }
  // A page drawn again: an open bubble kept on its (new) button.
  function reattach() {
    if (!popFor) return;
    const b = document.querySelector('[data-info="' + popFor + '"]');
    if (!b) { hide(); return; }
    b.setAttribute("aria-expanded", "true");
    b.setAttribute("aria-describedby", "infopop");
    set(pop, said(popFor));
    place(b);
  }
  const hoverable = window.matchMedia && window.matchMedia("(hover: hover)").matches;
  // (only the page's own ⓘ and chips, data-info: a setting's ⓘ, data-set-info, opens the settings drawer's bubble, never this one —
  // opened for one, this bubble came up empty under it, a white dot, and stayed, since it had nothing to close by)
  const own = function (/** @type {Field | null} */ t) { return t && t.closest ? t.closest("button[data-info]") : null; };
  document.addEventListener("mouseover", /** @param {On<MouseEvent>} e */ function (e) {
    if (!hoverable || popPinned) return;
    const b = own(e.target);
    if (b) show(b, false);
  });
  document.addEventListener("mouseout", /** @param {On<MouseEvent>} e */ function (e) {
    if (!hoverable || popPinned) return;
    const b = own(e.target);
    if (b && !(e.relatedTarget && b.contains(e.relatedTarget))) hide();
  });
  document.addEventListener("focusin", /** @param {On<FocusEvent>} e */ function (e) {
    const b = own(e.target);
    if (b && !popPinned) show(b, false);
  });
  document.addEventListener("focusout", /** @param {On<FocusEvent>} e */ function (e) {
    const b = own(e.target);
    if (b && !popPinned && !(e.relatedTarget && own(e.relatedTarget) === b)) hide();
  });
  document.addEventListener("keydown", /** @param {On<KeyboardEvent>} e */ function (e) {
    if (e.key === "Escape") hide();
  });
  window.addEventListener("resize", function () { if (popFor) reattach(); });
  // A click: on an ⓘ, its bubble pinned open (or shut, where it was); anywhere else, a pinned bubble shut. Whether it was
  // an ⓘ's: the page then does nothing more with it. A page with a click handler of its own calls this first (app.js);
  // one without has it called here (listen).
  function click(/** @type {On<MouseEvent>} */ e) {
    const ib = own(e.target);
    if (ib) {
      e.preventDefault();  // inside a <label>, don't also toggle its checkbox
      if (popFor === ib.dataset.info && popPinned) hide(); else show(ib, true);
      return true;
    }
    if (popPinned && !e.target.closest(".infopop")) hide();
    return false;
  }
  // a page with no click handler of its own: the bubble's clicks taken here
  function listen() { document.addEventListener("click", click); }
  // (the app's own ways: its esc for a message to translate, its setHtml)
  function use(/** @type {{words?: typeof words, set?: typeof set}} */ how) { if (how.words) words = how.words; if (how.set) set = how.set; }

  window.PCBubble = { INFO: INFO, paras: paras, click: click, listen: listen, reattach: reattach, use: use };
})();

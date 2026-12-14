// The sign-in form (kept out of login.html so the page can forbid inline scripts).
(function () {
  "use strict";
  const T = PCI18N.T, N = PCI18N.N;
  // (a registration refused for the certificate: the script couldn't be fetched — Chromium says "An unknown error
  // occurred when fetching the script" or "An SSL certificate error…", Firefox "The operation is insecure" — and not
  // for an answer the server gave, which says its HTTP response)
  function refused(e) {
    const said = String(e && e.message || "");
    return /SSL|certificate|insecure|fetching the script/i.test(said) && !/HTTP response|MIME/i.test(said);
  }
  // The ⓘ's bubble (bubble.js): this page has no click handler of its own, so the bubble takes its clicks itself
  PCBubble.listen();
  // A disclosure: a link that opens a box under it, its words saying which way it goes ("How to trust it" / "Hide how to
  // trust it"), as every page's (app.js guideBtn)
  function disclose(btn, box, open, words) {
    document.getElementById(box).hidden = !open;
    const b = document.getElementById(btn);
    b.setAttribute("aria-expanded", open ? "true" : "false");
    b.textContent = T(open ? words[1] : words[0]);
  }
  const HOW = [N("How to trust it"), N("Hide how to trust it")];
  // How to trust the certificate, in a box on this page (it came over HTTPS, so the certificate is fetched over it too):
  // this device's steps (PCI18N.system), and the authority's fingerprint to compare
  function trustSteps() {
    const sys = PCI18N.system();
    document.querySelectorAll("#trust-steps [data-os]").forEach(function (el) {
      const said = el.getAttribute("data-os");
      el.hidden = !(said === sys.os || (said === "firefox" && sys.firefox));
    });
    if (sys.os === "ios") {
      const link = document.getElementById("download");
      link.setAttribute("href", "/authority.mobileconfig");
      link.setAttribute("download", "dionysus-authority.mobileconfig");
      link.removeAttribute("data-fetch-download");   // (opened as a link: iOS offers a profile only from Safari's own download)
      PCI18N.ready.then(function () { link.textContent = T("Download the Profile"); });
    }
    // (the fingerprint as the trust page's probe answers it: no probe of its own, so no word asked after)
    fingerprint().then(function (fp) {
      document.getElementById("fingerprint").textContent = fp;
      // (a new authority since this browser last trusted one: said first, and the steps opened)
      let was = "";
      try { was = localStorage.getItem(TRUSTED_CA) || ""; } catch { /* storage unavailable */ }
      if (was && fp && was !== fp) {
        document.getElementById("trust-changed").hidden = false;
        disclose("trust-btn", "trust-steps", true, HOW);
      }
    });
  }
  // The authority's fingerprint, as the trust page's probe answers it (no probe of its own, so no word asked after): ""
  // where it can't be had. The one this browser last showed it trusts is kept (TRUSTED_CA, as app.js keeps it), so a new
  // authority made since is said here.
  const TRUSTED_CA = "pc-trusted-ca";
  function fingerprint() {
    return fetch("/trust/seen?n=", { cache: "no-store" }).then(function (r) { return r.json(); })
      .then(function (said) { return String(said.fingerprint || ""); }).catch(function () { return ""; });
  }
  document.getElementById("trust-btn").addEventListener("click", function () {
    disclose("trust-btn", "trust-steps", document.getElementById("trust-steps").hidden, HOW);
  });
  // Over HTTPS, whether this browser trusts the certificate this page came with (as app.js's trustsThisPage: a service
  // worker registered and taken away again, which a browser refuses on a page it warned about, even one gone on past the
  // warning): unless it registers, it's said before anything is typed (why behind its ⓘ), with How to trust it — open
  // already where the trust page sent this browser here for its steps (#steps). Where the browser can't tell (no
  // service workers, as in Brave with some Shields settings, or a refusal it words some other way), it's said too:
  // only the test passing says it trusts it (as Access's Trusted HTTPS light, app.js's wayIn).
  function untrusted(sure) {
    document.getElementById("untrusted").hidden = false;
    trusted = false;
    Promise.resolve().then(draw);   // (once the script has run: this can be said before the form's state is set up)
    unsure = !sure;
    PCI18N.ready.then(info);
    trustSteps();
    if (location.hash === "#steps") disclose("trust-btn", "trust-steps", true, HOW);
  }
  let unsure = false;
  // (whether the test above passed: a passkey signs in only where the browser trusts the page — null while it's asked)
  let trusted = location.protocol === "https:" ? /** @type {boolean | null} */ (null) : false;
  // (what the notice's ⓘ says: a warning there was, or a test that couldn't be made)
  function info() {
    PCBubble.INFO.untrusted = unsure ? PCI18N.esc(T("This browser doesn’t let this page test whether it trusts Dionysus’s certificate (some browsers, or their privacy settings, turn off what the test uses), so it can’t be confirmed. If it warned you before this page, trust Dionysus’s certificate once (How to trust it).")) : PCI18N.esc(T("It warned you before this page. Trust Dionysus’s certificate once (How to trust it), then quit the browser completely and open this page again. Trusted it and restarted the browser already? Then the certificate isn’t made for this address yet: sign in by the NAS’s IP address and press Use under System → Access."));
  }
  if (location.protocol === "https:") {
    let url = "/trust/sw.js";
    try {
      if (!navigator.serviceWorker) throw new Error("no service workers");
      if (window.trustedTypes) url = window.trustedTypes.createPolicy("dionysus-trust", { createScriptURL: function () { return "/trust/sw.js"; } }).createScriptURL("/trust/sw.js");
      navigator.serviceWorker.register(url, { scope: "/trust/" }).then(function (reg) {
        trusted = true; draw(); passkeyReady();
        fingerprint().then(function (fp) { if (fp) try { localStorage.setItem(TRUSTED_CA, fp); } catch { /* storage unavailable */ } });
        return reg.unregister().catch(function () { return null; });
      },
        function (e) { untrusted(refused(e)); }).catch(function () { return null; });
    } catch { untrusted(false); }   // (no service workers, or no Trusted Types policy for one: it can't be told)
  }
  PCI18N.ready.then(function () {
    document.title = T("Dionysus – Sign In");
    info();
    disclose("trust-btn", "trust-steps", !document.getElementById("trust-steps").hidden, HOW);
    document.getElementById("langslot").appendChild(PCI18N.picker());
  });
  // How to get back in (every way that signs in, the recovery key's step, where the temporary password is set): Can’t
  // sign in?, at the foot of the form, opens it under the link and shuts it again
  let helpOpen = false;
  function showHelp(open) {
    helpOpen = open;
    document.getElementById("help").hidden = !open;
    document.getElementById("help-btn").setAttribute("aria-expanded", open ? "true" : "false");
  }
  // How the sign-in stands, as the server said it with the page (its signin block): password, one is chosen; temporary,
  // the settings' temporary one is waiting; private, a password may be typed here (HTTPS, or this computer); lan, the
  // temporary one may be used here (private, or a device on the local network); code, a code signs in here on its own;
  // recovery, a recovery key is kept and may be typed here; passkey, a passkey may sign in here; passkeys, one is kept
  // (usable here or not); away, the temporary one waits but isn't taken here (outside the local network); https, the
  // https:// address where what isn't taken here would be ("" where none is known, or this is it). Where there's no
  // block, a password to sign in with.
  let cfg = { password: true, temporary: false, "private": true, lan: true, code: false, recovery: false, passkey: false, passkeys: false,
    away: false, https: "" };
  try { cfg = Object.assign(cfg, JSON.parse((document.getElementById("signin") || {}).textContent || "{}")); } catch { /* as above */ }
  // One password field: the password, or the settings' temporary one. Typed there over HTTPS (or on this computer),
  // the temporary one opens the new-password field (the server answers "choose"), kept here and sent again with the
  // password chosen. Over plain HTTP only the temporary one signs in, for that visit, and nothing is chosen.
  let temporary = "";   // (the temporary password, while a new one is chosen with it)
  // The recovery key, typed in the password's field (Password or recovery key) or its own over HTTPS (the server answers "recover", no session, nothing spent):
  // kept here, and sent again with each part of its step — a new password, the authenticator set up again (recover
  // "totp": its setup, prove.js's, as System → Access has it), a passkey made on this device ("passkey-options", then
  // "passkey", the box opened straight from the press), at least one of them, on the step's first page ("ways"; with the
  // authenticator set up, its code taken there, ahead: "totp-code"); then the new recovery key (asked for at once: "key")
  // shown on a page of its own ("key": Copy, Download); then its first four characters typed back on another, the key
  // not shown ("type": Back shows it again; too many wrong and the server sends it back to "key"). All is kept at once
  // at the end ("done"), which spends the old key and signs in.
  let recovering = "", recoverKey = "", recoverSecret = false, recoverPasskey = /** @type {any} */ (null), recoverAdded = "";
  let recoverCoded = "", recoverPage = "ways", recoverTotp = false;   // (the code taken ahead; the page shown; the authenticator on)
  const REC_IDS = { password: "", passwordFld: "", code: "rc", codeFld: "fld-rc" };
  function recover(extra) {
    return fetch("/login", { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "same-origin",
      body: JSON.stringify(Object.assign({ password: recovering }, extra)) }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (got) {
        if (!r.ok) throw new Error(got.error ? PCI18N.msg(got.error) : T("Couldn’t sign in ({status}).", { status: r.status }));
        return got;
      });
    });
  }
  function checked(id) { return /** @type {HTMLInputElement} */ (document.getElementById(id)).checked; }
  // Every way that signs in here is offered at once, each its own field with an OR between (prove.js's "all", as System →
  // Access's steps have them), and a passkey its own button: any one of them signs in, the first filled in sent. A code
  // from the authenticator signs in on its own (cfg.code: where the server takes one here, over HTTPS or plain HTTP on the
  // local network). Where the server asks for the code after the password instead (it answers "code", no session yet:
  // server.py's CODE_ALONE off), the password is kept here and sent again with the code, its field alone.
  let pending = "", totp = false;   // (pending: the password, while its code is asked for; totp: on, or a passkey kept, said by "choose")
  // (plain HTTP from outside the local network: nothing signs in here, so no field is offered)
  const wan = !cfg["private"] && !cfg.lan;
  function show(id, on) { document.getElementById(id).hidden = !on; }
  // (the secure address the server named, as a link: only an https:// one)
  const httpsAt = /^https:\/\/[^/?#\s]+$/.test(String(cfg.https || "")) ? String(cfg.https) : "";
  if (httpsAt) {
    const link = document.getElementById("https-link");
    link.setAttribute("href", httpsAt + "/");
    link.textContent = httpsAt.slice("https://".length);
  }
  // (what was typed to sign in, once it's kept for the step after: the password's field, or the recovery key's)
  function clear() {
    ["p", "k"].forEach(function (id) { const el = /** @type {HTMLInputElement | null} */ (document.getElementById(id)); if (el) el.value = ""; });
  }
  // The password's field and the code's are the shared ones (prove.js, as System → Access's steps have them), drawn
  // into the form only where what's asked changes: a field typed or filled in stays the very one.
  const IDS = { password: "p", passwordFld: "fld-password", code: "c", codeFld: "fld-code", recovery: "k", recoveryFld: "fld-key" };
  // The ways that sign in here, as the server's block says, each offered as it is wherever it's asked (prove.js): the
  // password's field (the password chosen, or the YAML's temporary one: never presumed — over plain HTTP only the
  // temporary one), the authenticator's code, the recovery key, and a passkey. The password and the recovery key share
  // one field, Password or recovery key (the server tries what's typed as each: server.py _login); the recovery key alone
  // has its own, Recovery key. None of them while a step of the sign-in's own is open (a new password chosen, the code
  // after the password, the recovery key's step). keyToo: the password's field takes the recovery key too.
  function waysNow() {
    const busy = !!temporary || !!pending || !!recovering;
    const typed = !busy && !wan && (cfg["private"] ? !!(cfg.password || cfg.temporary) : !!(cfg.lan && cfg.temporary));
    const key = !busy && !!cfg["private"] && !!cfg.recovery;
    return { password: typed, code: !!pending || (!busy && !wan && !!cfg.code), recovery: key && !typed, keyToo: typed && key,
      passkey: !busy && passkeyOk() };
  }
  // (nothing that signs in can be used here: the page says how to get back in, in place of the form. A passkey still
  // being asked whether it can — the browser's trust tested — isn't nothing yet)
  function noWays(ways) {
    if (temporary || pending || recovering || ways.password || ways.code || ways.recovery || ways.passkey) return false;
    return !(cfg.passkey && trusted === null);
  }
  let drawn = false;
  function draw() {
    const choosing = !!temporary, coding = !!pending, inStep = !!recovering;
    const ways = waysNow(), none = noWays(ways);
    const fresh = PCPROVE.mount(document.getElementById("proof"), { ids: IDS, ways: ways, mode: coding ? "code" : "all",
      labels: { password: PCI18N.H(ways.keyToo ? "Password or recovery key" : "Password") } });
    const p = document.getElementById("p"), c = document.getElementById("c"), k = document.getElementById("k");
    const first = p || c || k;
    if (fresh && !drawn && first) first.focus();   // (the page opened: the field shown ready, as autofocus had it)
    if (first) drawn = true;
    // (no way in here: how to get back in, open, in place of the form — the temporary password's steps, or with the
    // recovery key kept, it first; nothing of it from outside the local network over plain HTTP, where neither signs in)
    show("help", (none && !wan) || (helpOpen && !none));
    // (Can’t sign in?, at the foot of the form: where something signs in here, and no step of the sign-in's own is open)
    show("help-row", !none && !wan && !coding && !choosing && !inStep);
    show("help-ways", !none);
    show("help-key", !!cfg.recovery && !!cfg["private"]);
    show("help-temp", !(cfg.recovery && cfg["private"]));
    show("hint-none", none && !wan);
    show("hint-passkeys", !inStep && !choosing && !coding && !!cfg.passkeys && !ways.passkey && !(cfg.passkey && trusted === null));
    const onWays = inStep && recoverPage === "ways", keeping = inStep && recoverPage === "key", typing = inStep && recoverPage === "type";
    drawRecovery();
    show("fld-new", choosing);
    show("fld-totp-off", choosing && totp);
    document.querySelector("#login button[type=submit]").textContent = typing ? T("Finish and Sign In") : keeping ? T("I’ve Saved It") : inStep ? T("Next") : T("Sign In");
    drawHints();
    // (a field required only where it's the one way to type: with several, any one of them is enough)
    const one = [p, c, k].filter(Boolean).length === 1;
    [p, c, k].forEach(function (f) { if (f) /** @type {HTMLInputElement} */ (f).required = one; });
    document.getElementById("n").required = choosing;
    document.querySelector("#login button[type=submit]").disabled = wan;
    // (a passkey alone: its own button, no Sign In — hidden by its slot, a plain div, as a .btn's display outranks [hidden])
    show("go", ways.password || ways.code || ways.recovery || choosing || coding || inStep);
    const slot = document.getElementById("proof-passkey");
    if (!slot.firstChild) slot.innerHTML = PCI18N.html('<div id="passkey-or">' + PCPROVE.or() + "</div>" + PCPROVE.passkeyButton({ id: "passkey-btn", label: "", shown: false }));
    show("passkey-or", ways.password || ways.code || ways.recovery);   // (an OR before it, where a field is offered too)
    const pk = document.getElementById("passkey-btn");
    pk.textContent = T("Sign In with a Passkey (Fingerprint or Face ID)");
    pk.hidden = !ways.passkey;
    slot.hidden = pk.hidden;   // (a .btn's display outranks [hidden]: the slot, a plain div, hides it)
    function drawRecovery() {   // the recovery step's pages: the ways set anew, the key kept, the key typed
      show("fld-recover", inStep);
      show("fld-rn", inStep && checked("rec-pw"));
      show("rec-choose", onWays);
      show("rec-totp-setup", onWays && checked("rec-totp") && recoverSecret);
      show("rec-totp-again", recoverTotp);
      show("rec-totp-new", !recoverTotp);
      show("rec-keep", keeping);
      show("fld-rk", typing);
      show("rec-typing", typing);
      show("rec-back-row", typing);
      show("rec-pk-row", inStep && !!cfgRecoverPasskey && trusted === true && !!window.PublicKeyCredential && !!navigator.credentials);
      show("rec-pk-step", inStep && checked("rec-pk"));
      document.getElementById("rec-key").innerHTML = PCI18N.html(PCPROVE.keyHtml(recoverKey));
      document.getElementById("rk").required = typing;
      document.getElementById("rn").required = onWays && checked("rec-pw");
      const rc = document.getElementById("rc");
      if (rc) rc.required = onWays && checked("rec-totp");
    }
    function drawHints() {   // the hints under the form: what's set up, and what can't be done from here
      show("hint-setup", !choosing && !cfg.password && !!cfg["private"] && ways.password);
      show("hint-choose", choosing);
      show("hint-code", coding);
      show("hint-codes-paused", !choosing && cfg.codes === "paused");
      show("hint-codes-stopped", !choosing && cfg.codes === "stopped");
      show("hint-plain", !cfg["private"] && !wan && !cfg.code);
      show("hint-plain-code", !cfg["private"] && !wan && !!cfg.code);
      show("hint-wan", wan);
      show("hint-away", !inStep && !choosing && !coding && !!cfg.away);
      // (the secure address, where this page can't take the password, or a passkey kept can't be used here)
      show("hint-https", !inStep && !choosing && !coding && !wan && httpsAt !== "" && (!cfg["private"] || (!!cfg.passkeys && !ways.passkey)));
    }
  }
  // A passkey (fingerprint or Face ID, through the browser's own box): offered where the server says one may sign in here
  // (there's one, and this is HTTPS at Dionysus's name), the browser has WebAuthn, and it trusts this page. Its challenge
  // is fetched ahead (passkeyReady), so pressing the button opens the box at once (Safari opens it only straight from a
  // press); one older than four minutes is fetched again first.
  let passkeyAsk = /** @type {{challenge: string, rpId: string, timeout: number} | null} */ (null), passkeyAt = 0;
  function passkeyOk() {
    return !!cfg.passkey && trusted === true && !!window.PublicKeyCredential && !!navigator.credentials;
  }
  function passkeyReady() {
    if (!passkeyOk()) return Promise.resolve(null);
    return fetch("/login/passkey/options", { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "same-origin", body: "{}" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (o) { passkeyAsk = o; passkeyAt = Date.now(); return o; })
      .catch(function () { return null; });
  }
  // (the form's own buttons: Can’t sign in? at its foot, and the passkey's)
  document.getElementById("login").addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) {
    const t = e.target.closest ? e.target.closest("#help-btn, [data-prove-passkey]") : null;
    if (!t) return;
    if (t.id === "help-btn") { showHelp(document.getElementById("help").hidden); return; }
    signInWithPasskey();
  });
  function signInWithPasskey() {
    const btn = document.getElementById("passkey-btn"), err = document.getElementById("err");
    err.hidden = true;
    btn.disabled = true;
    const ask = function (o) {
      if (!o) throw new Error(T("Can’t reach Dionysus."));
      return PCPROVE.passkey(o);
    };
    const fresh = passkeyAsk && Date.now() - passkeyAt < 240000 ? passkeyAsk : null;
    passkeyAsk = null;
    (fresh ? Promise.resolve(ask(fresh)) : passkeyReady().then(ask)).then(function (said) {
      return fetch("/login/passkey", { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "same-origin", body: JSON.stringify(said) })
        .then(function (r) {
          if (r.ok) { if (location.pathname === "/login") location.replace("/"); else location.reload(); return null; }
          return r.json().catch(function () { return {}; }).then(function (data) {
            throw new Error(data.error ? PCI18N.msg(data.error) : T("Couldn’t sign in ({status}).", { status: r.status }));
          });
        });
    }).catch(function (e) {
      // (the box closed without a fingerprint or face — NotAllowedError, AbortError — says nothing: the password's still there)
      if (!e || (e.name !== "NotAllowedError" && e.name !== "AbortError")) { err.textContent = String(e && e.message || e); err.hidden = false; }
      btn.disabled = false;
      passkeyReady();
    });
  }
  PCI18N.ready.then(draw);
  draw();
  // (the recovery step's own: its choices redraw it; the authenticator's set up anew asks for its setup once, a
  // passkey's for its challenge, ahead of the press; Copy puts the new key, or the authenticator's, on the clipboard)
  let cfgRecoverPasskey = false;
  function fail(e) { const err = document.getElementById("err"); err.textContent = String(e && e.message || e); err.hidden = false; }
  ["rec-pw", "rec-totp", "rec-pk", "rec-pk-others"].forEach(function (id) {
    document.getElementById(id).addEventListener("change", function () { document.getElementById("err").hidden = true; });
  });
  ["rec-pw", "rec-pk", "rec-pk-others"].forEach(function (id) { document.getElementById(id).addEventListener("change", draw); });
  document.getElementById("rec-totp").addEventListener("change", function () {
    draw();
    if (!checked("rec-totp") || recoverSecret) return;
    recover({ recover: "totp" }).then(function (got) {
      recoverSecret = true;
      recoverCoded = "";
      document.getElementById("rec-totp-setup").innerHTML = PCI18N.html(PCPROVE.setup({ secret: got.secret, uri: got.uri, ids: REC_IDS, code: "" }));
      draw();
      const rc = document.getElementById("rc");
      if (rc) rc.focus();
    }).catch(fail);
  });
  document.getElementById("rec-pk").addEventListener("change", function () {
    if (checked("rec-pk") && !recoverPasskey) recover({ recover: "passkey-options" }).then(function (o) { recoverPasskey = o; }).catch(fail);
  });
  document.getElementById("rec-pk-btn").addEventListener("click", function () {
    const o = recoverPasskey;
    recoverPasskey = null;
    if (!o) { fail(new Error(T("Can’t reach Dionysus."))); return; }
    PCPROVE.create(o).then(function (made) { return recover(Object.assign({ recover: "passkey" }, made)); }).then(function (got) {
      recoverAdded = got.passkey || "";
      const done = document.getElementById("rec-pk-done");
      done.textContent = T("Passkey made: {name}. It’s kept when you finish.", { name: recoverAdded });
      done.hidden = false;
    }).catch(function (e) {
      if (!e || (e.name !== "NotAllowedError" && e.name !== "AbortError")) fail(e);
    }).then(function () { return recover({ recover: "passkey-options" }).then(function (next) { recoverPasskey = next; }); }).catch(function () { return null; });
  });
  document.getElementById("rec-back").addEventListener("click", function () {
    recoverPage = "key";
    document.getElementById("err").hidden = true;
    draw();
  });
  document.getElementById("login").addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) {
    const save = e.target.closest ? e.target.closest("#rec-download") : null;
    if (save && recoverKey) {
      PCI18N.save(new Blob([T("Dionysus recovery key: if you forget your password or lose your phone, type it on the sign-in page to sign in, once.") + "\n\n" + recoverKey + "\n"], { type: "text/plain" }), "dionysus-recovery-key.txt");
      return;
    }
    const t = e.target.closest ? e.target.closest("#rec-copy, #rec-totp-setup [data-copy]") : null;
    if (!t || !navigator.clipboard) return;
    navigator.clipboard.writeText(t.id === "rec-copy" ? recoverKey : t.getAttribute("data-copy") || "").catch(function () { return null; });
  });
  document.getElementById("login").addEventListener("submit", /** @param {On<Event>} e */ function (e) {
    e.preventDefault();
    const btn = e.target.querySelector("button[type=submit]"), err = document.getElementById("err");
    btn.disabled = true;
    err.hidden = true;
    const rc = /** @type {HTMLInputElement | null} */ (document.getElementById("rc"));
    if (recovering && recoverPage === "ways" && !(checked("rec-pw") || (checked("rec-totp") && rc && rc.value) || (checked("rec-pk") && recoverAdded))) {
      // (nothing set anew: the step can't end with every way in as it was)
      err.textContent = T("Set at least one way to sign in anew: a new password, the authenticator, or a passkey.");
      err.hidden = false;
      btn.disabled = false;
      return;
    }
    const code = rc ? PCPROVE.digits(rc.value) : "";
    if (recovering && recoverPage === "ways") {
      // the ways set anew (the authenticator's code taken first, once: back with the same code, it isn't sent again),
      // then the new recovery key on its own page
      const next = function () {
        recoverCoded = checked("rec-totp") && recoverSecret ? code : "";
        recoverPage = "key";
        btn.disabled = false;
        draw();
      };
      if (!checked("rec-totp") || !recoverSecret || (recoverCoded && recoverCoded === code)) { next(); return; }
      recover({ recover: "totp-code", code: code }).then(next).catch(function (x) { fail(x); btn.disabled = false; });
      return;
    }
    if (recovering && recoverPage === "key") {
      // the key kept: its first four characters asked for, the key not shown
      recoverPage = "type";
      btn.disabled = false;
      draw();
      document.getElementById("rk").focus();
      return;
    }
    // (the sign-in itself: the first way filled in, of those offered — nothing filled in, said, and nothing sent)
    const typed = !recovering && !temporary && !pending ? PCPROVE.given(IDS) : null;
    if (!recovering && !temporary && !pending && !typed) {
      err.textContent = T("Type your password, a code from your authenticator app or your recovery key, or use a passkey.");
      err.hidden = false;
      btn.disabled = false;
      return;
    }
    const coded = recovering && checked("rec-totp") && !!recoverCoded && recoverCoded === code;
    const body = signInBody();
    fetch("/login", { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "same-origin", body: JSON.stringify(body) })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (data) {
          if (r.ok && data.code) {
            // the right password, with the authenticator on: kept for the next step, and the code's field opened
            pending = body.password || "";
            clear();
            btn.disabled = false;
            draw();
            document.getElementById("c").focus();
            return;
          }
          if (r.ok && data.recover) {
            // the recovery key: kept for the steps after, and a new key asked for to show (recover "key")
            if (!recovering) {
              recovering = body.password;
              cfgRecoverPasskey = !!data.passkey;
              recoverTotp = !!data.totp;
              recoverPage = "ways";
              clear();
              recover({ recover: "key" }).then(function (got) {
                recoverKey = got.key || "";
                btn.disabled = false;
                draw();
                document.getElementById("rec-pw").focus();
              }, function (why) {   // (the server's own reason, where it gave one: not "can't reach" for a key it refused)
                err.textContent = why instanceof TypeError ? T("Can’t reach Dionysus.") : why.message; err.hidden = false; btn.disabled = false;
              });
              return;
            }
          }
          if (r.ok && data.choose) {
            // the temporary password: kept for the next step, and the new-password field opened
            totp = !!data.totp || !!data.passkeys;
            temporary = body.password;
            clear();
            btn.disabled = false;
            draw();
            document.getElementById("n").focus();
            return;
          }
          if (r.ok) { if (location.pathname === "/login") location.replace("/"); else location.reload(); return; }
          if (recovering && (r.status !== 400 || !data.recover)) {
            // (refused meanwhile, or the new key run out: back to the one field)
            recovering = ""; recoverKey = ""; recoverSecret = false; recoverPasskey = null; recoverAdded = ""; recoverCoded = ""; recoverPage = "ways";
            document.getElementById("rec-totp-setup").replaceChildren();
            ["rec-pw", "rec-totp", "rec-pk", "rec-pk-others"].forEach(function (id) { /** @type {HTMLInputElement} */ (document.getElementById(id)).checked = false; });
            draw();
          }
          if (recovering && data.recover && (data.again || data.at === "ways")) {
            // (the key's first four wrong too often: the key shown again, to look; or what's set anew refused: its page)
            recoverPage = data.again ? "key" : "ways";
            /** @type {HTMLInputElement} */ (document.getElementById("rk")).value = "";
            draw();
          }
          if (r.status !== 400 && temporary) {
            // (used up or refused meanwhile: back to the one field)
            temporary = "";
            document.getElementById("n").value = "";
            draw();
          }
          if (pending && !data.code) {
            // (refused for something else than the code — locked out meanwhile: back to the password)
            pending = "";
            draw();
          }
          const c = document.getElementById("c");
          if (c) c.value = "";
          if (r.status === 429 && body.code !== undefined && !pending) {
            // (codes paused or stopped meanwhile: said, and the fields drawn again without the code's)
            cfg.code = false;
            draw();
          }
          err.textContent = r.status === 401 && !pending && body.code === undefined ? (typed && typed.way === "recovery" ? T("That recovery key isn’t right.")
              : waysNow().keyToo ? T("That password or recovery key isn’t right.") : T("That password isn’t right.")) :
            data.error ? PCI18N.msg(data.error) : T("Couldn’t sign in ({status}).", { status: r.status });
          err.hidden = false;
          btn.disabled = false;
          if (r.status === 403) showHelp(true);
        });
      })
      .catch(function () { err.textContent = T("Can’t reach Dionysus."); err.hidden = false; btn.disabled = false; });
    function signInBody() {   // what the sign-in sends: the recovery step, a new password, a code, or the way typed
      const sent = recovering ? { password: recovering, recover: "done", key: document.getElementById("rk").value,
        new_password: checked("rec-pw") ? document.getElementById("rn").value : "", code: checked("rec-totp") && rc && !coded ? rc.value : "", coded: coded,
        others_out: checked("rec-pk") && !!recoverAdded && checked("rec-pk-others") }
        : temporary ? { password: temporary, new_password: document.getElementById("n").value, totp_off: totp && document.getElementById("totp-off").checked }
        : pending ? { password: pending, code: document.getElementById("c").value }
          : typed && typed.way === "code" ? { code: typed.value } : { password: typed ? typed.value : "" };
      return sent;
    }
  });
})();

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
    fetch("/trust/seen?n=", { cache: "no-store" }).then(function (r) { return r.json(); })
      .then(function (said) { document.getElementById("fingerprint").textContent = said.fingerprint || ""; }).catch(function () { return null; });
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
    PCBubble.INFO.untrusted = unsure ? PCI18N.esc(T("This browser doesn’t let this page test whether it trusts Dionysus’s certificate (some browsers, or their privacy settings, turn off what the test uses), so it can’t be confirmed. If it warned you before this page, trust Dionysus’s certificate once (How to trust it).")) : PCI18N.esc(T("It warned you before this page. Trust Dionysus’s certificate once (How to trust it), then open this page again. Trusted it already? Then the certificate isn’t made for this address yet: sign in by the NAS’s IP address and press Use under System → Access."));
  }
  if (location.protocol === "https:") {
    let url = "/trust/sw.js";
    try {
      if (!navigator.serviceWorker) throw new Error("no service workers");
      if (window.trustedTypes) url = window.trustedTypes.createPolicy("dionysus-trust", { createScriptURL: function () { return "/trust/sw.js"; } }).createScriptURL("/trust/sw.js");
      navigator.serviceWorker.register(url, { scope: "/trust/" }).then(function (reg) { trusted = true; draw(); passkeyReady(); return reg.unregister().catch(function () { return null; }); },
        function (e) { untrusted(refused(e)); }).catch(function () { return null; });
    } catch { untrusted(false); }   // (no service workers, or no Trusted Types policy for one: it can't be told)
  }
  PCI18N.ready.then(function () {
    document.title = T("Dionysus – Sign In");
    info();
    disclose("trust-btn", "trust-steps", !document.getElementById("trust-steps").hidden, HOW);
    document.getElementById("langslot").appendChild(PCI18N.picker());
  });
  // The help with the password (where the temporary one is set): Forgot password?, beside the field's label, opens
  // it under the field and shuts it again
  let helpOpen = false;
  function showHelp(open) {
    helpOpen = open;
    document.getElementById("help").hidden = !open;
    const btn = document.getElementById("help-btn");
    if (btn) btn.setAttribute("aria-expanded", open ? "true" : "false");
  }
  // How the sign-in stands, as the server said it with the page (its signin block): password, one is chosen; temporary,
  // the settings' temporary one is waiting; private, a password may be typed here (HTTPS, or this computer); lan, the
  // temporary one may be used here (private, or a device on the local network). Where there's no block, a password to
  // sign in with.
  let cfg = { password: true, temporary: false, "private": true, lan: true };
  try { cfg = Object.assign(cfg, JSON.parse((document.getElementById("signin") || {}).textContent || "{}")); } catch { /* as above */ }
  // One password field: the password, or the settings' temporary one. Typed there over HTTPS (or on this computer),
  // the temporary one opens the new-password field (the server answers "choose"), kept here and sent again with the
  // password chosen. Over plain HTTP only the temporary one signs in, for that visit, and nothing is chosen.
  let temporary = "";   // (the temporary password, while a new one is chosen with it)
  // The recovery key, typed in the password's field over HTTPS (the server answers "recover", no session, nothing spent):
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
  // With the authenticator on, a code from it signs in in place of the password (cfg.code: where the server takes one
  // here, over HTTPS or plain HTTP on the local network): Use an authenticator code swaps the password's field for the
  // code's. The recovery key is typed in the password's field. Where the server asks for the code after the password instead (it answers "code", no
  // session yet: server.py's CODE_ALONE off), the password is kept here and sent again with the code.
  let pending = "", totp = false;   // (pending: the password, while its code is asked for; totp: on, or a passkey kept, said by "choose")
  let mode = "password";   // (the field shown: the "password" (or the recovery key), or the authenticator's "code")
  // (plain HTTP from outside the local network: nothing signs in here, so no field is offered)
  const wan = !cfg["private"] && !cfg.lan;
  function show(id, on) { document.getElementById(id).hidden = !on; }
  // The password's field and the code's are the shared ones (prove.js, as System → Access's steps have them), drawn
  // into the form only where what's asked changes: a field typed or filled in stays the very one.
  const IDS = { password: "p", passwordFld: "fld-password", code: "c", codeFld: "fld-code" };
  let drawn = false;
  function draw() {
    const choosing = !!temporary, coding = !!pending, inStep = !!recovering;
    const aside = '<button type="button" class="link" id="help-btn" aria-expanded="' + helpOpen + '" aria-controls="help">' + PCI18N.H("Forgot password?") + "</button>";
    const codes = coding || (!!cfg.code && !choosing && !wan);
    const ways = { password: !choosing && !coding && !inStep && !wan, code: codes && !inStep };
    const fresh = PCPROVE.mount(document.getElementById("proof"), { ids: IDS, ways: ways, mode: shown(),
      labels: { password: PCI18N.H("Password") }, aside: aside, others: !coding && !choosing && !inStep });
    const p = document.getElementById("p"), c = document.getElementById("c");
    if (fresh && !drawn && p) p.focus();   // (the page opened: the password's field ready, as autofocus had it)
    drawn = true;
    show("fld-recover", inStep);
    show("fld-rn", inStep && checked("rec-pw"));
    const onWays = inStep && recoverPage === "ways", keeping = inStep && recoverPage === "key", typing = inStep && recoverPage === "type";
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
    show("fld-new", choosing);
    show("fld-totp-off", choosing && totp);
    document.querySelector("#login button[type=submit]").textContent = typing ? T("Finish and Sign In") : keeping ? T("I’ve Saved It") : inStep ? T("Next") : T("Sign In");
    show("hint-setup", !choosing && !cfg.password && cfg["private"]);
    show("hint-choose", choosing);
    show("hint-code", coding);
    show("hint-codes-paused", !choosing && cfg.codes === "paused");
    show("hint-codes-stopped", !choosing && cfg.codes === "stopped");
    show("hint-plain", !cfg["private"] && !wan && !cfg.code);
    show("hint-plain-code", !cfg["private"] && !wan && !!cfg.code);
    show("hint-wan", wan);
    if (c) c.required = true;
    if (p) p.required = true;
    document.getElementById("n").required = choosing;
    document.querySelector("#login button[type=submit]").disabled = wan;
    const slot = document.getElementById("proof-passkey");
    if (!slot.firstChild) slot.innerHTML = PCI18N.html(PCPROVE.passkeyButton({ id: "passkey-btn", label: "", shown: false }));
    const pk = document.getElementById("passkey-btn");
    pk.textContent = T("Sign In with a Passkey (Fingerprint or Face ID)");
    pk.hidden = !(passkeyOk() && !choosing && !coding && !inStep);
    slot.hidden = pk.hidden;   // (a .btn's display outranks [hidden]: the slot, a plain div, hides it)
  }
  // (the field shown: the code's where it's asked for after the password, or picked where a code signs in alone)
  function shown() {
    if (pending) return "code";
    return cfg.code && !temporary && mode !== "password" ? mode : "password";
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
  // (the form's own buttons drawn by prove.js: Forgot password?, the switch between the password and the code, and
  // the passkey's)
  document.getElementById("login").addEventListener("click", /** @param {On<MouseEvent>} e */ function (e) {
    const t = e.target.closest ? e.target.closest("#help-btn, [data-prove], [data-prove-passkey]") : null;
    if (!t) return;
    if (t.id === "help-btn") { showHelp(document.getElementById("help").hidden); return; }
    if (t.hasAttribute("data-prove")) {
      mode = t.getAttribute("data-prove") || "password";
      document.getElementById("err").hidden = true;
      draw();
      const f = document.getElementById(shown() === "password" ? "p" : "c");
      if (f) f.focus();
      return;
    }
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
      PCI18N.save(new Blob([T("Dionysus recovery key: if you forget your password or lose your phone, type it in the password’s field to sign in, once.") + "\n\n" + recoverKey + "\n"], { type: "text/plain" }), "dionysus-recovery-key.txt");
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
    const coded = recovering && checked("rec-totp") && !!recoverCoded && recoverCoded === code;
    const body = recovering ? { password: recovering, recover: "done", key: document.getElementById("rk").value,
      new_password: checked("rec-pw") ? document.getElementById("rn").value : "", code: checked("rec-totp") && rc && !coded ? rc.value : "", coded: coded,
      others_out: checked("rec-pk") && !!recoverAdded && checked("rec-pk-others") }
      : temporary ? { password: temporary, new_password: document.getElementById("n").value, totp_off: totp && document.getElementById("totp-off").checked }
      : pending ? { password: pending, code: document.getElementById("c").value }
        : shown() !== "password" ? { code: document.getElementById("c").value }
          : { password: document.getElementById("p").value };
    fetch("/login", { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "same-origin", body: JSON.stringify(body) })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (data) {
          if (r.ok && data.code) {
            // the right password, with the authenticator on: kept for the next step, and the code's field opened
            pending = body.password || "";
            document.getElementById("p").value = "";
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
              document.getElementById("p").value = "";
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
            document.getElementById("p").value = "";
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
            // (codes paused or stopped meanwhile: said, and the password's field back)
            mode = "password";
            draw();
          }
          err.textContent = r.status === 401 && !pending && body.code === undefined ? T("That password isn’t right.") :
            data.error ? PCI18N.msg(data.error) : T("Couldn’t sign in ({status}).", { status: r.status });
          err.hidden = false;
          btn.disabled = false;
          if (r.status === 403) showHelp(true);
        });
      })
      .catch(function () { err.textContent = T("Can’t reach Dionysus."); err.hidden = false; btn.disabled = false; });
  });
})();

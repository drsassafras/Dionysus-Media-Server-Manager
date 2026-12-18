// Proving who you are, one way on every page that asks: the sign-in page (login.js) and System → Access's steps
// (app.js). It draws the ways the server says may be used there (ways): the password (or the recovery key, typed in its
// field), the authenticator's code and a passkey, each the same wherever it's asked for; the page using it keeps its own
// state, sends what's typed, and the server decides what's enough (server.py _proof, and the sign-in's steps).
(function () {
  "use strict";
  const H = PCI18N.H;
  // The authenticator's code: one field, six figures (as the authenticator app shows them), drawn as six places
  // (class otp). It stays one real field so a password manager fills it (autocomplete one-time-code) and a paste
  // lands whole: a code pasted with spaces or dashes in it ("123 456", "123-456") is cleaned to its figures as it's
  // typed, so it has no maxlength to cut a paste short.
  const LEN = 6;
  function digits(/** @type {unknown} */ text) { return String(text == null ? "" : text).replace(/\D/g, "").slice(0, LEN); }
  document.addEventListener("input", /** @param {On<Event>} e */ function (e) {
    const el = e.target;
    if (!el || !el.classList || !el.classList.contains("otp")) return;
    const v = digits(el.value);
    if (v !== el.value) el.value = v;
  }, true);   // (first: the page's own listeners read the cleaned code)
  function esc(/** @type {unknown} */ v) { return PCI18N.esc(v == null ? "" : String(v)); }
  // The fields, as HTML. o: {ids: {password, passwordFld, code, codeFld, recovery, recoveryFld} (the fields' ids, and
  // their boxes'), ways: {password, code, recovery} (what may be used here, each on its own: none presumed, not the
  // password either), mode: "all" (every way that may be used, each its own field, an OR between them: any one of them is
  // enough — a step's proof, and the sign-in), or "password", "code" or "recovery" (that field alone: the sign-in's own
  // steps, such as the code the server asks for after the password), values: {password, code, recovery}, labels:
  // {password, code (the code's own, where it isn't "Authenticator code")}, aside: HTML beside the first field's label
  // (the sign-in page's Forgot password?)}.
  function fields(/** @type {Row} */ o) {
    const ids = o.ids, ways = o.ways || {}, vals = o.values || {}, mode = o.mode;
    let aside = o.aside || "";
    const labelled = function (/** @type {string} */ id, /** @type {string} */ words) {
      const label = '<label for="' + id + '">' + words + "</label>", by = aside;
      aside = "";
      return by ? '<div class="fopts login-label">' + label + by + "</div>" : label;
    };
    /** @type {Record<string, () => string>} */
    const drawn = {
      password: function () {
        return '<div class="fld" id="' + ids.passwordFld + '">' + labelled(ids.password, (o.labels || {}).password || H("Password")) +
          '<input id="' + ids.password + '" name="password" type="password" autocomplete="current-password" value="' + esc(vals.password) + '"></div>';
      },
      code: function () {
        return '<div class="fld" id="' + ids.codeFld + '">' + labelled(ids.code, (o.labels || {}).code || H("Authenticator code")) +
          '<input id="' + ids.code + '" class="otp" name="one-time-code" type="text" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]*" value="' + esc(digits(vals.code)) + '"></div>';
      },
      recovery: function () {
        return '<div class="fld" id="' + ids.recoveryFld + '">' + labelled(ids.recovery, H("Recovery key")) +
          '<input id="' + ids.recovery + '" name="recovery-key" type="text" autocomplete="off" spellcheck="false" autocapitalize="characters" value="' + esc(vals.recovery) + '"></div>';
      }
    };
    return ["password", "code", "recovery"].filter(function (w) { return ways[w] && (mode === "all" || mode === w); })
      .map(function (w) { return (drawn[w] || String)(); }).join('<p class="or-split">' + H("or") + "</p>");
  }
  // The way given in fields drawn "all" (ids: the fields' ids): the first filled in of the password, the code and the
  // recovery key — {way, value} — or null where none is. One is sent: a request is one guess.
  function given(/** @type {Row} */ ids) {
    const at = function (/** @type {string | undefined} */ id) { const el = /** @type {HTMLInputElement | null} */ (id ? document.getElementById(id) : null); return el ? el.value : ""; };
    const way = ["password", "code", "recovery"].find(function (w) { return !!at(ids[w]); });
    return way ? { way: way, value: way === "code" ? digits(at(ids.code)) : at(ids[way]) } : null;
  }
  // The fields drawn into ``slot`` (the sign-in page's): only where they'd change — a field already there stays the
  // very one, with what was typed or filled in it, while the page around it is drawn again. Whether it drew them.
  function mount(/** @type {Element} */ slot, /** @type {Row} */ o) {
    const plain = fields(Object.assign({}, o, { values: {} }));
    if (slot.getAttribute("data-drawn") === plain) return false;
    const now = function (/** @type {string} */ id) { const el = /** @type {HTMLInputElement | null} */ (document.getElementById(id)); return el ? el.value : undefined; };
    const kept = { password: now(o.ids.password), code: slot.getAttribute("data-mode") === o.mode ? now(o.ids.code) : undefined,
      recovery: o.ids.recovery ? now(o.ids.recovery) : undefined };
    const vals = Object.assign({}, o.values || {});
    if (kept.password !== undefined && vals.password === undefined) vals.password = kept.password;
    if (kept.code !== undefined && vals.code === undefined) vals.code = kept.code;
    if (kept.recovery !== undefined && vals.recovery === undefined) vals.recovery = kept.recovery;
    slot.innerHTML = PCI18N.html(fields(Object.assign({}, o, { values: vals })));
    slot.setAttribute("data-drawn", plain);
    slot.setAttribute("data-mode", o.mode);
    return true;
  }
  // The recovery key, escaped, with a line break allowed after each dash: on a narrow screen it wraps between its groups
  // of four, never inside one (the <wbr> isn't copied: Copy and a selection give the key as it is). Shown by System →
  // Access's Recovery Key and by the sign-in with the recovery key, the only places it appears.
  function keyHtml(/** @type {unknown} */ key) {
    return esc(String(key || "")).replace(/-/g, "-<wbr>");
  }
  // The authenticator's setup, the same wherever it's set up (System → Access, and again at a sign-in with the recovery
  // key): Launch the app (its setup opened in the authenticator app) or Enter it manually (its key typed in by hand),
  // with a large OR between them, then the code it shows. o: {secret, uri, ids, code (its value)}.
  function setup(/** @type {Row} */ o) {
    return '<div class="acts"><a class="btn" href="' + esc(o.uri) + '">' + H("Launch the app") + "</a></div>" +
      '<div class="help muted s-fs13-mt6">' + H("Opens your authenticator app on this device (Apple’s Passwords on a Mac, iPhone or iPad).") + "</div>" +
      '<p class="or-split">' + H("or") + "</p>" +
      '<p class="way-h">' + H("Enter it manually") + "</p>" +
      '<div class="cmd"><code>' + esc(String(o.secret).replace(/(.{4})(?=.)/g, "$1 ")) + '</code><button class="btn" type="button" data-copy="' + esc(o.secret) + '">' + H("Copy") + "</button></div>" +
      '<div class="s-maxw420">' + fields({ ids: o.ids, ways: { code: true }, mode: "code", values: { code: o.code }, labels: { code: H("Authenticator code") } }) + "</div>";
  }
  // A passkey's button: Sign In with a Passkey, or Use a Passkey in a step (data-prove-passkey); hidden where no passkey
  // can be used here (o.shown false).
  function passkeyButton(/** @type {Row} */ o) {
    return '<button class="btn" type="button" id="' + o.id + '" data-prove-passkey' + (o.shown ? "" : " hidden") + ">" + o.label + "</button>";
  }
  function b64url(/** @type {ArrayBuffer} */ buf) {
    const bytes = new Uint8Array(buf);
    let text = "";
    for (const byte of bytes) text += String.fromCharCode(byte);
    return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function unb64url(/** @type {unknown} */ text) {
    const raw = atob(String(text).replace(/-/g, "+").replace(/_/g, "/") + "===".slice((String(text).length + 3) % 4));
    const out = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }
  // (what a new passkey is called at first: this device and browser, as they're named — not words to translate)
  function passkeyName() {
    const ua = navigator.userAgent || "", sys = PCI18N.system();
    const where = /** @type {Record<string, string>} */ ({ ios: "iPhone or iPad", android: "Android", mac: "Mac", windows: "Windows" })[sys.os] || "";
    const browser = /** @type {any} */ (navigator).brave ? "Brave" : /Edg\//.test(ua) ? "Edge" : /Firefox\/|FxiOS/.test(ua) ? "Firefox"
      : /Chrome\/|CriOS/.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "";
    return where && browser ? where + " (" + browser + ")" : where || browser || "Passkey";
  }
  // A new passkey made in the browser's box (o: the server's options, fetched ahead, so the box opens straight from the
  // press), as the server takes it: {client, attestation, name}.
  function create(/** @type {Row} */ o) {
    return navigator.credentials.create({ publicKey: {
      challenge: unb64url(o.challenge), rp: o.rp, timeout: o.timeout, attestation: "none",
      user: { id: unb64url(o.user.id), name: o.user.name, displayName: o.user.displayName },
      pubKeyCredParams: o.algs.map(function (/** @type {number} */ a) { return { type: "public-key", alg: a }; }),
      authenticatorSelection: { residentKey: "required", requireResidentKey: true, userVerification: "required" },
      excludeCredentials: o.exclude.map(function (/** @type {string} */ id) { return { type: "public-key", id: unb64url(id) }; }) } }).then(function (got) {
      const res = /** @type {AuthenticatorAttestationResponse} */ (/** @type {PublicKeyCredential} */ (got).response);
      return { client: b64url(res.clientDataJSON), attestation: b64url(res.attestationObject), name: passkeyName() };
    });
  }
  // A passkey's answer to the server's challenge (o: {challenge, rpId, timeout}, fetched ahead: the browser's box is
  // opened here, straight from the press, as Safari asks), as the server takes it: {id, client, auth, signature, user}.
  function passkey(/** @type {Row} */ o) {
    return navigator.credentials.get({ publicKey: { challenge: unb64url(o.challenge), rpId: o.rpId, timeout: o.timeout, userVerification: "required", allowCredentials: [] } })
      .then(function (got) {
        const cred = /** @type {PublicKeyCredential} */ (got), res = /** @type {AuthenticatorAssertionResponse} */ (cred.response);
        return { id: b64url(cred.rawId), client: b64url(res.clientDataJSON), auth: b64url(res.authenticatorData), signature: b64url(res.signature), user: res.userHandle ? b64url(res.userHandle) : "" };
      });
  }
  // (the OR between two ways, as the fields have it: before a passkey's button, after the fields)
  function or() { return '<p class="or-split">' + H("or") + "</p>"; }
  window.PCPROVE = { or: or, fields: fields, given: given, keyHtml: keyHtml, mount: mount, setup: setup, passkeyButton: passkeyButton, passkey: passkey, create: create, passkeyName: passkeyName, digits: digits, b64url: b64url, unb64url: unb64url, LEN: LEN };
})();

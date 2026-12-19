// The trust page (server.py's PLAIN_FILES): what plain HTTP shows in place of every page where Dionysus answers HTTPS of
// its own. It asks for a probe over HTTPS (/trust/probe), which arrives only where this device's browser trusts the app's
// certificate, then asks over plain HTTP whether it arrived (/trust/seen): where it did, the device is sent on to the same
// address over HTTPS, with no warning; where it didn't, it's sent to the sign-in page over HTTPS for the steps to trust the
// app's authority, once (#steps: they're there, with the certificate, fetched over HTTPS — never over this plain page).
// Before that it shows the app the name or address it was opened by (/trust/name), so the certificate is for it too.
(function () {
  "use strict";
  const T = PCI18N.T;
  // an element the page always has (trust.html's): found, or an error that names it
  /** @param {string} id @returns {Field} */
  function byId(id) { const el = document.getElementById(id); if (!el) throw new Error("the page has no #" + id); return el; }
  const target = "https://" + location.host + location.pathname + location.search + location.hash;
  const checking = byId("checking"), setup = byId("setup");
  void PCI18N.ready.then(function () {
    document.title = T("Dionysus – Secure Connection");
    byId("langslot").appendChild(PCI18N.picker());
  });
  byId("go").setAttribute("href", target);
  byId("secure").setAttribute("href", "https://" + location.host + "/login#steps");

  function word() {
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    return Array.prototype.map.call(bytes, function (b) { return (b < 16 ? "0" : "") + b.toString(16); }).join("");
  }
  function show(/** @type {string} */ state) {
    checking.hidden = state !== "checking";
    setup.hidden = state !== "setup";
  }
  // One probe: asked for over HTTPS, then asked after over plain HTTP — what /trust/seen says ({seen, fingerprint}).
  function probe() {
    const n = word(), stop = new AbortController(), timer = setTimeout(function () { stop.abort(); }, 6000);
    return fetch("https://" + location.host + "/trust/probe?n=" + n, { mode: "no-cors", cache: "no-store", credentials: "omit", signal: stop.signal })
      .catch(function () { return null; })   // (an untrusted certificate: the browser drops the connection)
      .then(function () {
        clearTimeout(timer);
        return fetch("/trust/seen?n=" + n, { cache: "no-store" });
      })
      .then(function (r) { return r.json(); });
  }
  // On to HTTPS, where the probe arrived. (It says nothing to the page there: a browser gone on past a warning sends a
  // no-cors probe too, so only that page's own test, a service worker registered, says it trusts the certificate.)
  function onward() {
    location.replace(target);
  }
  // asked: the person pressed Check Again (it still failing then says what's usually missing: the trust step)
  function check(/** @type {boolean} */ asked) {
    show("checking");
    probe()
      .then(function (said) {
        if (said.seen) {
          onward();
          return;
        }
        byId("still").hidden = asked !== true;
        show("setup");
      })
      .catch(function () { show("setup"); });
  }
  // While the steps show, it looks again by itself every few seconds (and as soon as this tab is back in front, as it
  // is after trusting the certificate elsewhere), and moves on once the device trusts it: no reload needed.
  let looking = false;
  function lookAgain() {
    if (looking || setup.hidden || document.hidden) return;
    looking = true;
    void probe()
      .then(function (said) { if (said.seen) onward(); })
      .catch(function () { return null; })
      .then(function () { looking = false; });
  }
  setInterval(lookAgain, 5000);
  document.addEventListener("visibilitychange", lookAgain);
  window.addEventListener("focus", lookAgain);
  byId("again").addEventListener("click", function () { check(true); });
  // Opened by a name the certificate isn't for (truenas.starlit, before System → Access's Use truenas.starlit): every
  // browser warns there, one that trusts the authority too, so it's said so in place of the steps to trust it.
  function notCovered() {
    const host = location.hostname;
    byId("notcovered-why").textContent = T("Dionysus’s certificate isn’t made for {name} yet, so every browser warns here, even one that trusts Dionysus. Open Dionysus by its address, sign in, and press Use {name} under System → Access.", { name: host });
    byId("notcovered").hidden = false;
    ["untrusted", "secure-why", "secure", "again"].forEach(function (id) { byId(id).hidden = true; });
  }
  void fetch("/trust/name", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
    .then(function (r) { return r.json(); })
    .then(function (said) {
      // (a name, not an address, that the certificate isn't for and can't be made for unasked)
      if (said && said.signable === false && !/^[0-9.]+$|:/.test(location.hostname)) notCovered();
    })
    .catch(function () { return null; })
    .then(function () { check(false); });
})();

// Screenshots for the README, taken from the demo app (invented library, no real data).
//
// Start two demos first (from the project folder):
//   DEMO_SHOWCASE=1 DEMO_ROOT=/mnt/tank/plexfiles python3 tests/demo.py 8650
//   DEMO_SHOWCASE=1 DEMO_NO_L2ARC=1 python3 tests/demo.py 8651     # a pool without an SSD cache
// then:
//   NODE_PATH=$(npm root -g) node dev/screenshots.js      # needs: npm ci --prefix dev && npx --prefix dev playwright install chromium
//   (CHROME=/path/to/chrome uses that browser instead of Playwright's own Chromium)
//
// The demo runs its fake Plex and TrueNAS on 127.0.0.1; the pictures show a typical home
// address instead (192.168.1.10), like a real install would.
require("./cli.js").front(process.argv.slice(2), "node dev/screenshots.js", "Screenshots for the README, taken from the demo app (two demos started first: see the top of this file).",
  ["node dev/screenshots.js     # into docs/screenshots (MAIN and NO_L2: the demos' addresses, http://127.0.0.1:8650 and :8651)"]);
const { chromium } = require("playwright");
const path = require("path");
const { SHOT, fontsFirst, settle } = require("./still.js");   // (taken still: the same picture each time, dev/style-sample.js too)

const OUT = path.join(__dirname, "..", "docs", "screenshots");
const MAIN = process.env.MAIN || "http://127.0.0.1:8650";
const NO_L2 = process.env.NO_L2 || "http://127.0.0.1:8651";

async function tidy(page) {
  await page.evaluate(async () => {
    const st = await (await fetch("/api/state")).json();
    const port = (u) => (u.match(/:(\d+)/) || [])[1];
    const swaps = [
      [new RegExp("https?://127\\.0\\.0\\.1:" + port(st.settings.plex.url), "g"), "http://192.168.1.10:32400"],
      [new RegExp("https://127\\.0\\.0\\.1:" + port(st.settings.truenas.url), "g"), "https://192.168.1.10"],
      [new RegExp("http://127\\.0\\.0\\.1:" + location.port, "g"), "http://192.168.1.10:8642"],
      [/Test Server/g, "Home NAS"],
    ];
    const fix = (s) => swaps.reduce((t, [re, to]) => t.replace(re, to), s);
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = walk.nextNode());) n.nodeValue = fix(n.nodeValue);
    document.querySelectorAll("input").forEach((i) => { i.value = fix(i.value); });
  });
}

// The demo has no posters: each is drawn as a plain frame in the theme's wine, so a card's poster doesn't show as a
// broken image in the pictures.
const POSTER = '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="300"><defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">' +
  '<stop offset="0" stop-color="#8B3A62"/><stop offset="1" stop-color="#3B1A2C"/></linearGradient></defs><rect width="200" height="300" fill="url(#g)"/></svg>';

// theme, mode: this device's own choice (System → Themes, localStorage "pc-theme"), so a picture shows that theme and
// mode whatever the demo's settings say (Dionysus, light, as a new install starts).
// full: the whole page, taken with the window made as tall as the page (not Playwright's fullPage, which photographs past
// the window: the menu, fixed to the window, would stop at the window's height and leave the rest of the side blank).
async function shot(browser, { url, name, scheme = "light", theme = "dionysus", mode = scheme, height = 1000, full = false, element, clip, before }) {
  const page = await browser.newPage({ viewport: { width: 1280, height }, deviceScaleFactor: 2, colorScheme: scheme });
  await page.addInitScript((own) => { localStorage.setItem("pc-theme", JSON.stringify(own)); }, { theme, mode });
  await page.route(/\/api\/poster\?/, (route) => route.fulfill({ contentType: "image/svg+xml", body: POSTER }));
  await fontsFirst(page);
  await page.goto(url);
  await page.waitForTimeout(2500);
  if (before) await before(page);
  await tidy(page);
  if (full) {
    const tall = await page.evaluate(() => document.documentElement.scrollHeight);
    await page.setViewportSize({ width: 1280, height: Math.max(height, tall) });
    await page.waitForTimeout(400);
  }
  await settle(page);
  const file = path.join(OUT, name + ".png");
  if (element) {
    const el = await element(page);
    if (clip) {
      const box = await el.boundingBox();
      await page.screenshot({ ...SHOT, path: file, fullPage: true, clip: { x: box.x, y: box.y, width: box.width, height: Math.min(box.height, clip) } });
    } else {
      await el.screenshot({ ...SHOT, path: file });
    }
  } else {
    await page.screenshot({ ...SHOT, path: file });
  }
  console.log("saved", file);
  await page.close();
}

const card = (title) => async (page) => {
  for (const s of await page.$$("section.card")) if ((await s.innerText()).startsWith(title)) return s;
  throw new Error("no card " + title);
};

(async () => {
  const b = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
  // the Tools page whole, both groups of tools, in each theme and mode
  await shot(b, { url: MAIN + "/tools", name: "tools", full: true });
  await shot(b, { url: MAIN + "/tools", name: "tools-dark", scheme: "dark", full: true });
  await shot(b, { url: MAIN + "/tools", name: "tools-classic", theme: "classic", full: true });
  await shot(b, { url: MAIN + "/tools", name: "tools-classic-dark", theme: "classic", scheme: "dark", full: true });
  await shot(b, { url: MAIN + "/health", name: "health", height: 1500 });
  await shot(b, { url: MAIN + "/library", name: "library", full: true });
  await shot(b, { url: MAIN + "/caching", name: "features", full: true });
  await shot(b, { url: MAIN + "/activity", name: "activity", height: 1600 });
  await shot(b, { url: MAIN + "/filechecks", name: "file-checks", element: card("File Checks"), clip: 1000 });
  await shot(b, { url: MAIN + "/versions", name: "duplicate-versions", element: card("Duplicate Versions"), clip: 1000 });
  await shot(b, { url: MAIN + "/merge", name: "merge-duplicates", element: card("Merge Duplicate Plex Records") });
  await shot(b, { url: MAIN + "/split", name: "split-apart", element: card("Split Apart") });
  await shot(b, { url: MAIN + "/system", name: "media-mappings", element: card("Media Mappings") });
  await shot(b, { url: NO_L2 + "/ssd", name: "l2arc-sizing", element: async (p) => (await p.$$("section.card"))[1] });
  await shot(b, {
    url: MAIN + "/activity", name: "activity-chart", element: card("Over Time"),
    before: async (p) => { await p.click('[data-period="month"]'); await p.waitForTimeout(400); },
  });
  await b.close();
})();

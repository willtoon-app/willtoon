// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the bottom bar and its boxes (web/about.js, about_i18n.js, about.css), on your own PC:
//   the words: every language in ABOUT_I18N has English's keys and {placeholders}; every word the code asks for exists;
//     no "…" but the browser's own menu name; no comic-site word; the tools' links are their official pages only (the
//     general-purpose open-source tools, no comic-site names);
//   (2) the app on your own PC (tests/e2e/stand_in_server.py: the real server, no model): E-mail us + "Write to:" from
//     [about] contact (none for an empty or malformed one); without the repository's
//     address no GitHub and no licence line, with it Licence (AGPL-3.0) · Security policy at HEAD; its own notice;
//   at 320, 390 and 430 px (and 1200): the buttons two by two on a phone (one row on a wide screen), every button and
//   small link at least 40 px high on a phone, no word cut ("…" / ellipsis), nothing wider than its box or the screen.
//   No CSP violation, no page error, no request to any outside address.
// Usage: node tests/ui_about.js   (Playwright from ~/node_modules; UI_ABOUT_SHOTS=<folder> saves screenshots)
const fs = require("fs");
const os = require("os");
const vm = require("vm");
const net = require("net");
const path = require("path");
const { spawn, spawnSync } = require("child_process");
const { chromium, webkit } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const REPO = path.join(__dirname, "..");
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } };
const skip = (msg) => log("SKIP:", msg);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SHOTS = process.env.UI_ABOUT_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const REPO_URL = "https://github.com/example-org/willtoon";   // a made-up address, written in as a release writes it
const WIDTHS = [320, 390, 430];
// the tools' official pages: nothing else may be linked from the tools box
const TOOL_LINKS = ["https://support.google.com/chrome/answer/7343019", "https://addons.mozilla.org/firefox/addon/image-picka/",
  "https://addons.mozilla.org/firefox/addon/save-all-images-webextension/",
  "https://chromewebstore.google.com/detail/nnffbdeachhbpfapjklmpnmjcgamcdmm", "https://www.httrack.com/",
  "https://codeberg.org/mikf/gallery-dl", "https://www.gnu.org/software/wget/"];
// no comic-site name, no comic-site framing ("Willtoon" itself is the app's name)
const COMIC = /manga|manhwa|manhua|webtoon|comic|\braws?\b|scanlat|naver|kakao|piccoma|lezhin|tachiyomi|mihon|mangadex|pixiv|tapas|toomics/i;

// ---------------------------------------------------------------- the words, read as the browser reads them
const AB = new vm.Script(fs.readFileSync(path.join(REPO, "web", "about_i18n.js"), "utf8") + "\n;ABOUT_I18N").runInNewContext({ document: {} });
const W = (k, v = {}) => AB.en[k].replace(/\{(\w+)\}/g, (m, x) => (x in v ? String(v[x]) : m));
{
  const en = Object.keys(AB.en).sort();
  const ph = (s) => (s.match(/\{\w+\}/g) || []).sort().join(",");
  for (const l of Object.keys(AB)) {
    const keys = Object.keys(AB[l]).sort();
    check(JSON.stringify(keys) === JSON.stringify(en), `${l}: the same ${en.length} keys as English`);
    check(keys.every((k) => typeof AB[l][k] === "string" && AB[l][k].trim()), `${l}: no empty word`);
    check(keys.every((k) => ph(AB[l][k]) === ph(AB.en[k])), `${l}: the same {placeholders} per key`);
    check(keys.every((k) => k.startsWith("t.browser.") || (!AB[l][k].includes("…") && !AB[l][k].includes("..."))),
      `${l}: no "…" in any word (only the browser's own menu name, Save page as…)`);
    check(keys.every((k) => !COMIC.test(AB[l][k])), `${l}: no comic-site name or comic word in the bar's words`);
  }
  const src = fs.readFileSync(path.join(REPO, "web", "about.js"), "utf8"), html = fs.readFileSync(path.join(REPO, "web", "index.html"), "utf8");
  const used = new Set([...src.matchAll(/abT\("([^"]+)"/g)].map((m) => m[1]));
  for (const m of src.matchAll(/\b(?:q|lede|h|kind|line|fact|name): "([a-zA-Z]+\.[A-Za-z0-9.]+)"/g)) used.add(m[1]);
  for (const m of src.matchAll(/"((?:a|m|t)\.[A-Za-z0-9.]+)"/g)) used.add(m[1]);
  for (const m of html.matchAll(/data-ab(?:-html|-own|-aria)?="([^"]+)"/g)) used.add(m[1]);
  const missing = [...used].filter((k) => !Object.hasOwn(AB.en, k));
  check(used.size > 30 && missing.length === 0, `every word web/about.js and index.html ask for exists (${used.size})` + (missing.length ? ": " + missing.join(", ") : ""));
  const links = [...src.matchAll(/"(https:\/\/[^"]+)"/g)].map((m) => m[1]);
  check(links.every((u) => TOOL_LINKS.includes(u)) && TOOL_LINKS.every((u) => links.includes(u)), "about.js links only the tools' official pages: " + links.filter((u) => !TOOL_LINKS.includes(u)).join(" "));
  check(W("tools.rights") === "For files you have the right to use." && /not connected with them/.test(W("tools.notice")) && /don't recommend any/.test(W("tools.notice"))
    && /get nothing for them/.test(W("tools.notice")) && /your responsibility/.test(W("tools.notice")) && /No tool here pays us/.test(W("tools.checked")),
    "the tools box: the rights line, the notice (no affiliation, no endorsement, nothing received, the user is responsible), no money either way");
}

// ---------------------------------------------------------------- helpers
const scratch = [];
function scratchDir(prefix) {
  const base = process.env.TRANSAPP_TEST_TMP || os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const d = fs.mkdtempSync(path.join(base, prefix)); scratch.push(d); return d;
}
process.on("exit", (code) => {
  if (code !== 0 || process.env.TRANSAPP_KEEP_TMP === "1") return;
  for (const d of scratch) { try { fs.rmSync(d, { recursive: true, force: true, maxRetries: 5 }); } catch (e) { /* left for the next clean-up */ } }
});
const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}

// what a person sees of the bar and the box (runs in the page)
const FREE = ["/en/tools/translate-comic-page", "/en/tools/empty-bubbles", "/en/tools/cut-join-webtoons", "/en/tools/text-into-bubbles", "/en/tools/convert-comic-files"];   // our own free tools: first in the window "Useful tools" of the hosted site
const BAR = () => {
  const vis = (el) => !!el && el.getClientRects().length > 0;
  const top = [...document.querySelectorAll("#legal-foot .ab-top > *")].filter(vis);
  return {
    shown: !document.querySelector("#legal-foot").hidden,
    own: document.querySelector("#legal-foot").classList.contains("ab-own"),
    top: top.map((e) => ({ id: e.id, text: e.textContent.trim(), href: e.getAttribute("href"), y: Math.round(e.getBoundingClientRect().top),
      h: Math.round(e.getBoundingClientRect().height) })),
    mail: vis(document.querySelector("#ab-mail-line")) ? document.querySelector("#ab-mail-line").textContent.replace(/\s+/g, " ").trim() : null,
    mailHref: document.querySelector("#ab-mail").getAttribute("href"),
    low: [...document.querySelectorAll("#legal-foot .ab-low")].filter(vis).flatMap((d) => [...d.querySelectorAll("a, button")].filter(vis)
      .map((e) => ({ id: e.id, text: e.textContent.trim(), href: e.getAttribute("href"), h: Math.round(e.getBoundingClientRect().height) }))),
  };
};
// cut words or anything wider than its box or the screen, in the bar, the box and the hint (runs in the page)
const CUTS = () => {
  const vw = document.documentElement.clientWidth, out = [];
  const box = document.querySelector("#ab-box .ab-box");
  if (!document.querySelector("#ab-box").hidden) { const r = box.getBoundingClientRect(); if (r.left < -0.5 || r.right > vw + 0.5) out.push(`the box ${Math.round(r.left)}..${Math.round(r.right)} of ${vw}`); }
  for (const e of document.querySelectorAll("#legal-foot, #legal-foot *, #ab-box .ab-box *, #ab-hint, #ab-hint *")) {
    if (!e.getClientRects().length || e.closest("svg")) continue;
    const cs = getComputedStyle(e);
    if (cs.textOverflow === "ellipsis") out.push(`${e.id || e.className || e.tagName} text-overflow ellipsis`);
    if (e.clientWidth > 0 && e.scrollWidth > e.clientWidth + 1) out.push(`${e.id || e.className || e.tagName} ${e.scrollWidth} > ${e.clientWidth}`);
    const r = e.getBoundingClientRect();
    if (r.right > vw + 0.5 || r.left < -0.5) out.push(`${e.id || e.className || e.tagName} at ${Math.round(r.left)}..${Math.round(r.right)} of ${vw}`);
  }
  return out;
};
// the open tools box: its title, groups, rows, links (runs in the page)
const BOX = () => {
  const b = document.querySelector("#ab-box");
  return {
    open: !b.hidden, h: document.querySelector("#ab-h2").textContent,
    text: document.querySelector("#ab-body").textContent.replace(/\s+/g, " "),
    links: [...b.querySelectorAll("#ab-body a")].map((a) => ({ href: a.getAttribute("href"), target: a.getAttribute("target"), rel: a.getAttribute("rel"), text: a.textContent })),
    groups: [...b.querySelectorAll("h3.ab-sec")].map((h) => h.textContent), rows: [...b.querySelectorAll("li.ab-tool .ab-t-name")].map((n) => n.textContent),
    focus: document.activeElement ? (document.activeElement.id || document.activeElement.tagName) : "",
  };
};

// the two-by-two check on a phone, one row on a wide screen
function rowsOf(top) { const ys = [...new Set(top.map((t) => t.y))].sort((a, b) => a - b); return ys.map((y) => top.filter((t) => t.y === y).length); }


// ---------------------------------------------------------------- (2) the app on your own PC
async function partOwn(browser) {
  const py = appPython();
  if (!py) { skip("own PC: no Python 3.11+ with aiohttp and Pillow (set TRANSAPP_PYTHON)"); return; }
  const port = await freePort(), data = scratchDir("ui_about_");
  const local = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", "0.2"], { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
  local.stdout.on("data", () => {}); local.stderr.on("data", () => {});
  const BASE = `http://127.0.0.1:${port}`;
  const errors = [], outside = [];
  const shot = async (p, name, full = true) => { if (SHOTS) await p.screenshot({ path: path.join(SHOTS, "own-" + name + ".png"), fullPage: full }); };
  try {
    for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    const info = await (await fetch(BASE + "/api/info")).json();
    check(JSON.stringify(info.features.about) === JSON.stringify({ contact: "contact@willtoon.com" }), "own PC: GET /api/info names [about] contact (the default address)");
    for (const filled of [false, true]) {
      const ctx = await browser.newContext({ viewport: { width: 1200, height: 900 }, locale: "en-US" });
      // the page as served may carry the address make_oss.py --repo-url wrote in: its blank goes back first, so both cases are tested
      await ctx.route((u) => u.pathname === "/", async (route) => { const r = await route.fetch(); const html = (await r.text()).replace(/(<a id="ab-git" href=")[^"]*"/, '$1{{REPO_URL}}"'); await route.fulfill({ response: r, body: filled ? html.replaceAll("{{REPO_URL}}", REPO_URL) : html }); });
      ctx.on("request", (r) => { if (/^https?:/.test(r.url()) && new URL(r.url()).origin !== BASE) outside.push(r.url()); });
      const page = await ctx.newPage();
      page.on("pageerror", (e) => errors.push(e.message));
      await page.goto(BASE + "/?lang=en");
      await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && !document.querySelector("#legal-foot").hidden, null, { timeout: 20000 });
      const tag = filled ? "own PC, address written" : "own PC";
      const bar = await page.evaluate(BAR);
      const wantTop = filled ? "ab-why,ab-howto,ab-tools,ab-git,ab-mail-pill" : "ab-why,ab-howto,ab-tools,ab-mail-pill";
      check(bar.own && bar.top.map((t) => t.id).join() === wantTop && bar.top.at(-1).href === "mailto:contact@willtoon.com" && bar.top.at(-1).text === W("bar.mailUs")
        && bar.mail === `${W("bar.write")} contact@willtoon.com`,
        `${tag}: ${wantTop.replaceAll(",", " · ")}, 'Write to:' the address; no Contact us ` + JSON.stringify(bar.top.map((t) => t.id)));
      const guide = await page.evaluate(() => document.querySelector("#ab-howto").getAttribute("href"));
      check(guide === "/static/howto/en.html" && (await ctx.request.get(BASE + guide)).status() === 200, `${tag}: How to use is this app's own page and it opens ` + guide);
      check(await page.evaluate(() => { const a = document.querySelector("#ab-lang-ask"); return !a || (a.hidden && a.getClientRects().length === 0); }),
        `${tag}: no 'Missing your language?' line`);
      check(filled ? bar.low.map((l) => l.href).join() === `${REPO_URL}/blob/HEAD/LICENSE,${REPO_URL}/blob/HEAD/SECURITY.md` && bar.low[0].text === W("bar.licence") && bar.low[1].text === W("bar.secpol")
        : bar.low.length === 0, `${tag}: ` + (filled ? "Licence (AGPL-3.0) · Security policy at HEAD" : "no GitHub and no licence line without the repository's address") + " " + JSON.stringify(bar.low));
      if (!filled) {
        // the address is checked: empty or not a plain address = none
        const st = await page.evaluate(() => { const out = {}; for (const c of ["", "a?subject=x@b.example", "x@y"]) { APP.info.features.about.contact = c; barRender();
          out[c] = !document.querySelector("#ab-mail-pill").hidden || !document.querySelector("#ab-mail-line").hidden; }
          APP.info.features.about.contact = "contact@willtoon.com"; barRender(); return out; });
        check(Object.values(st).every((v) => v === false), "own PC: an empty or malformed [about] contact shows no E-mail us and no address " + JSON.stringify(st));
        await page.setViewportSize({ width: 1200, height: 900 }); await sleep(150);
        await page.click("#ab-tools");
        const tb = await page.evaluate(BOX);
        check(tb.text.includes("these tools are not part of it") && !tb.text.includes("does not fetch anything for you") && tb.rows.length === 8
          && tb.rows.indexOf("gallery-dl") === tb.rows.indexOf("GNU Wget") - 1 && tb.links.some((l) => l.href === "https://codeberg.org/mikf/gallery-dl"),
          "own PC tools box: its own notice (this app reads links itself), all eight rows (gallery-dl with its link, before GNU Wget)");
        await page.keyboard.press("Escape");
      }
      for (const w of WIDTHS) {
        await page.setViewportSize({ width: w, height: 800 }); await sleep(150);
        const b = await page.evaluate(BAR);
        const rows = rowsOf(b.top);
        check(rows.every((n) => n <= 2) && rows.length === Math.ceil(b.top.length / 2) && b.top.every((t) => t.h >= 40) && b.low.every((l) => l.h >= 40),
          `${tag} ${w} px: the buttons two by two, 40 px high ` + JSON.stringify({ rows, low: b.low.map((l) => l.h) }));
        for (const which of ["#ab-tools"]) {
          await page.click(which); await page.waitForFunction(() => !document.querySelector("#ab-box").hidden);
          const cuts = await page.evaluate(CUTS);
          check(cuts.length === 0, `${tag} ${w} px: ${which.slice(4)} box and the bar, nothing cut ` + cuts.slice(0, 4).join(" | "));
          await page.keyboard.press("Escape");
        }
        if (w === 390) { await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await shot(page, (filled ? "filled-" : "") + "390-bar", false); }
      }
      await ctx.close();
    }
    check(errors.length === 0, "own PC: no page errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
    check(outside.length === 0, "own PC: no request to an outside address " + outside.slice(0, 3).join(" "));
  } finally {
    local.kill("SIGTERM");
  }
}

(async () => {
  const browser = await chromium.launch();
  try {
    await partOwn(browser);
  } catch (e) {
    check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.stack || e.message);
  } finally {
    await browser.close();
    fails.forEach((f) => log("  failed:", f));
    log(`${pass} / ${pass + fails.length} passed`);
    process.exit(fails.length ? 1 : 0);
  }
})();

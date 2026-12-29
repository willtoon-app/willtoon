// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the logo in the top bar (web/newproject.js homeGo): a click leads to the start of the app ("Add a project"
// beside the library, from the top of the page), at 1280 and 390 px, by mouse and by keyboard. Nothing is loaded anew: a
// changed line stays, and "Close" leads back to the open project.
//   1. The own PC: the real server with the stand-in worker (tests/ui_find.js localProject; made-up pages, no model, no GPU).
// Usage: [SHOTS=<dir>] node tests/ui_logo_home.js [chromium|firefox|webkit]   (Playwright from ~/node_modules;
// TRANSAPP_PYTHON = the Python that runs the app)
"use strict";
const fs = require("fs");
const path = require("path");
const playwright = require(path.join(process.env.HOME, "node_modules", "playwright"));
const F = require("./ui_find.js");
const { sleep, log } = F;
const KIND = process.argv[2] || "chromium", SHOTS = KIND === "webkit" ? "" : process.env.SHOTS || "";   // (a picture in WebKit adds a style the policy reports)
let pass = 0; const fails = [];
const check = (ok, msg, more) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg, more === undefined ? "" : JSON.stringify(more).slice(0, 700)); } };

async function scenes(at, page) {
  const ev = (f, a) => page.evaluate(f, a);
  const until = (f, a, ms = 8000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
  const state = () => ev(() => { const seen = (s) => !!document.querySelector(s)?.getClientRects().length, h = document.querySelector("body > header").getBoundingClientRect(), b = document.querySelector("#logo-home").getBoundingClientRect();
    return { start: seen("#nc-screen"), viewer: seen("#mg-viewer"), y: Math.round(scrollY), same: window.__same === 1, job: MG.job?.id || "", dirty: MG.dirty.size, wide: document.documentElement.scrollWidth <= innerWidth, tall: b.height >= 28 && b.height <= h.height, box: OV.open || "" }; });
  await ev(() => { window.__same = 1; });
  check(await ev(() => { const a = document.querySelector("#logo-home"); return a.tagName === "A" && new URL(a.href).pathname === "/"; }), `${at}: the logo is a link to the app`);
  const jid = (await state()).job;
  for (const w of [1280, 390]) {
    await page.setViewportSize({ width: w, height: 844 }); await sleep(200);
    await ev(async (id) => { await mgOpen(id); window.mgToViewer?.(); scrollTo(0, 400); }, jid);
    const before = await state();
    await page.click("#logo-home"); await sleep(300);
    let s = await state();
    check(before.viewer && s.start && !s.viewer && s.y === 0 && s.same && s.job === jid && s.wide && s.tall, `${at}, ${w} px: from an open project the logo leads to the start, from the top, nothing loaded anew`, { before, s });
    if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `${at.replace(/\W+/g, "_")}_${w}.png`) }); }
    await page.click("#logo-home"); await sleep(150); s = await state();
    check(s.start && s.y === 0 && s.same, `${at}, ${w} px: pressed again there it stays there`, s);
    await page.click("#nc-close"); await sleep(200); s = await state();
    check(s.viewer && !s.start && s.job === jid, `${at}, ${w} px: Close leads back to the project`, s);
  }
  await page.setViewportSize({ width: 1280, height: 844 }); await sleep(200);
  // an edit that is not saved yet stays
  await ev(() => { MG.dirty.add(0); });
  await page.focus("#logo-home"); await page.keyboard.press("Enter"); await sleep(300);
  let s = await state();
  check(s.start && s.dirty === 1 && s.same, `${at}: Enter on the logo does the same; an edit not saved yet stays`, s);
  await ev(() => { MG.dirty.clear(); document.querySelector("#nc-close").click(); });
  // with a key held: a tab of its own, this one stays as it is
  const [tab] = await Promise.all([page.context().waitForEvent("page", { timeout: 6000 }).catch(() => null), page.click("#logo-home", { modifiers: ["ControlOrMeta"] })]);
  s = await state();
  check(!!tab && s.viewer && !s.start, `${at}: with Ctrl the app opens in a tab of its own, this one stays`, s);
  await tab?.close();
  // the welcome window (Why Willtoon?) has the logo too: it closes, the start stands there
  await page.click("#ab-why"); await page.waitForSelector("#ww-h", { state: "visible", timeout: 15000 }); await sleep(300);   // (its files come when it first opens)
  const why = (await state()).box, hit = await ev(() => { const r = document.querySelector("#ww-home").getBoundingClientRect(); return r.width < 200 && r.height >= 24; });
  await page.click("#ww-home"); await sleep(300); s = await state();
  check(why === "why-box" && hit && !s.box && s.start && !s.viewer && s.y === 0 && s.same, `${at}: the logo of the welcome window closes it and leads to the start`, { why, hit, s });
  await ev(() => document.querySelector("#nc-close").click());
  return { ev, until, state, jid };
}

(async () => {
  const browser = await playwright[KIND].launch();
  let L = null, H = null;
  try {
    L = await F.localProject(browser, "ui_logo_home");
    if (!L) { log("SKIP: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); process.exit(0); }
    await scenes("own PC", L.page);
    check(!L.errors.length && !L.csp.length, "own PC: no page error, no CSP violation", [L.errors, L.csp]);
  } catch (e) { fails.push("stopped: " + e.message); log("FAIL:", e.stack); }
  try { L?.proc?.kill(); } catch (e) { /* gone */ }
  try { H?.stand?.kill(); } catch (e) { /* gone */ }
  await browser.close();
  log(`${pass} passed, ${fails.length} failed`);
  process.exit(fails.length ? 1 : 0);
})();

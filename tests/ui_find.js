// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of 🔍 Find and replace over a project (web/find.js, find_i18n.js, find.css, find_worker.mjs),
// under the site's Content-Security-Policy (web/_headers).
//   1. The local app: the real server (tests/e2e/stand_in_server.py: the stand-in worker and translator model, no model,
//      no GPU) with three made-up pages whose lines are set through the page's own edit call. Ctrl + F
//      opens the bar under the project's head and a second one is left to the browser; the three switches and their keys;
//      a pattern (in the search worker) and a broken one; the results under the bar: groups, rows side by side, marks,
//      neighbours, the kept line; going to a hit (its page, its row, its place outlined and flashing, the results folded
//      away); Replace on a row, on a page and all: changes not applied yet, nothing sent, Undo all; 💾 Apply sends them
//      together, one undo step per page; the states (nothing typed, no hit, in the original, a line typed and not applied, the
//      project at work); a phone (the bar
//      in two rows, Replace in ⋯); light and dark screenshots (UI_FIND_SHOTS=<folder>).
// Also used as a module by tests/ui_names.js (the same made-up project).
// Usage: node tests/ui_find.js [chromium | firefox | webkit]   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_FIND_LOCAL=1 leaves the hosted part out)
const fs = require("fs");
const os = require("os");
const net = require("net");
const path = require("path");
const { spawn, spawnSync } = require("child_process");
const { [process.argv[2] || "chromium"]: chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const REPO = path.join(__dirname, "..");
const scratch = [];
function scratchDir(prefix) {
  const base = process.env.TRANSAPP_TEST_TMP || os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const d = fs.mkdtempSync(path.join(base, prefix));
  scratch.push(d);
  return d;
}
process.on("exit", (code) => {
  if (code !== 0 || process.env.TRANSAPP_KEEP_TMP === "1") return;
  for (const d of scratch) { try { fs.rmSync(d, { recursive: true, force: true, maxRetries: 5 }); } catch (e) { /* left for the next clean-up */ } }
});
// a start that fails stops the servers it had begun: its caller has nothing to stop, and a test would hang on them
const begun = [];
const orStop = (start) => async (...a) => {
  const n = begun.length;
  try { return await start(...a); } catch (e) { begun.splice(n).forEach((p) => p.kill("SIGTERM")); throw e; }
};
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
const CSP0 = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim();
// the made-up project: three pages, the lines of each (the stand-in worker finds three boxes per page; the third is a
// sound effect, kept as drawn)
const LINES = [
  [{ id: 1, src: "タロウが来た", tr: "Taro is here." }, { id: 2, src: "ハナコはどこ？", tr: "Where is Hanako?" }],
  [{ id: 1, src: "タロウ、待って", tr: "Taro, wait. TARO!" }, { id: 2, src: "空は青い", tr: "The sky is blue." }, { id: 3, src: "タロウ", tr: "taro sign", keep: true }],
  [{ id: 1, src: "ハナコとタロウ", tr: "Hanako and Taro went home." }, { id: 2, src: "おやすみ", tr: "Good night." }],
];
/** The local app with one made-up project of three pages, opened in a page under the site's policy.
 *  -> {ctx, page, ev, proc, BASE, jid, errors, csp, dialogs, posts} (null without a Python for the app). */
async function localProject(browser, name, { delay = 0, ...opts } = {}) {
  const py = appPython(); if (!py) return null;
  const { makePage } = await import(path.join(REPO, "tests", "e2e", "png.mjs"));
  const port = await freePort(), data = scratchDir(name + "_"), BASE = `http://127.0.0.1:${port}`;
  const proc = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", String(delay)], { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
  begun.push(proc);
  proc.stdout.on("data", () => {}); proc.stderr.on("data", (d) => { if (process.env.UI_FIND_VERBOSE) process.stderr.write("[local] " + d); });
  for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
  const CSP_L = CSP0.replace(/\{\{[A-Z_]+\}\}/g, "").replace(/;\s*upgrade-insecure-requests/, "");
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, locale: "en-US", ...opts });
  await ctx.route(BASE + "/", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP_L } }); });
  const errors = [], csp = [], dialogs = [], posts = [];
  await ctx.exposeBinding("__cspSeen", (src, v) => { csp.push("local: " + v); });
  await ctx.addInitScript(() => document.addEventListener("securitypolicyviolation", (e) => window.__cspSeen(e.violatedDirective + " " + e.blockedURI)));
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push("local: " + e.message));
  page.on("dialog", (d) => { dialogs.push(d.message()); d.accept(); });
  page.on("request", (r) => { if (r.method() === "POST" && /\/api\/projects\/[^/]+\/edits$/.test(r.url())) { try { posts.push(JSON.parse(r.postData())); } catch (e) { posts.push(null); } } });
  const ev = (f, a) => page.evaluate(f, a);
  await page.goto(BASE + "/");
  await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof FD !== "undefined" && !!FD.core, null, { timeout: 20000 });
  const pics = [1, 2, 3].map((n) => makePage(800, 1100, [236, 232, 220], n).toString("base64"));
  await ev(async (list) => {
    const fd = new FormData();
    fd.append("urls", ""); fd.append("title", "ZZ find test project"); fd.append("options", JSON.stringify({ ...mgFormOptions(), src: "ja", dst: "en" }));
    list.forEach((b64, i) => { const n = `00${i + 1}.png`; fd.append("pages", new File([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], n, { type: "image/png" }), n); });
    const r = await apiUpload("/api/projects", fd);
    await mgLoad(); await mgOpen(r.id);
  }, pics);
  await page.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages.length === 3 && MG.job.pages.every((p) => p.done) && document.querySelector("#mg-units .mg-unit"), null, { timeout: 90000 });
  // the lines, set the way 💾 Apply sends them (a corrected source with its translation: no model work)
  await ev(async (lines) => {
    for (let i = 0; i < lines.length; i++) await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/edit`, { page: MG.job.pages[i].name, units: lines[i] });
    await mgLoad(); await mgOpen(MG.job.id, true);
  }, LINES);
  await page.waitForFunction(() => MG.job.state === "done" && MG.job.pages[2].units.find((u) => u.id === 1)?.tr === "Hanako and Taro went home.", null, { timeout: 30000 });
  return { ctx, page, ev, proc, BASE, jid: await ev(() => MG.job.id), errors, csp, dialogs, posts };
}
module.exports = { localProject: orStop(localProject), LINES, REPO, CSP0, sleep, log };
if (require.main !== module) return;

let pass = 0; const fails = [], skips = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } };
const skip = (msg) => { skips.push(msg); log("SKIP:", msg); };
const SHOTS = process.env.UI_FIND_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });

(async () => {
  const browser = await chromium.launch();
  let L = null, stand = null;
  const errors = [], csp = [];
  try {
    // ================================================================ 1. the local app
    L = await orStop(localProject)(browser, "ui_find");
    if (!L) { skip("the local part: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); }
    else {
      const { page, ev, posts, dialogs } = L;
      const shot = async (name) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, name + ".png") }); };
      const state = () => ev(() => ({ open: FD.open, tab: FD.tab, total: FD.res?.total ?? null, pages: FD.res?.pages ?? null, status: document.querySelector("#fd-status")?.textContent || "",
        groups: document.querySelectorAll("#fd-results .fd-group").length, hits: document.querySelectorAll("#fd-results .fd-hit").length, marks: document.querySelectorAll("#fd-results mark").length,
        ctx: document.querySelectorAll("#fd-results .fd-ctx").length, ticks: document.querySelectorAll("#fd-results .fd-tick").length, noticks: document.querySelectorAll("#fd-results .fd-notick").length,
        news: document.querySelectorAll("#fd-results .fd-new").length, all: document.querySelector("#fd-rep-all")?.textContent || "", allOff: !!document.querySelector("#fd-rep-all")?.disabled,
        note: document.querySelector("#fd-rep-note")?.hidden ? "" : document.querySelector("#fd-rep-note")?.textContent || "", after: document.querySelector("#fd-after")?.hidden ? "" : document.querySelector("#fd-after")?.textContent || "" }));
      const settled = (q) => page.waitForFunction((x) => !FD.timer && FD.q === x && (FD.res !== null || FD.err || !x), q, { timeout: 8000 });
      const find = async (q) => { await page.fill("#fd-q", q); await settled(q); await sleep(60); return state(); };
      // ---- the buttons (🔍 Find is a tool of ✎ Edit mode: on its rail, above Lines)
      await page.click("#rd-edit"); await sleep(300);
      const head = await ev(() => { const b = document.querySelector("#fd-open"), n = document.querySelector("#nm-open");
        let x = b.nextElementSibling; while (x && x.hidden) x = x.nextElementSibling;
        return { find: !b.hidden && !b.disabled && b.getClientRects().length > 0 && b.textContent.trim(), names: !!n && !n.hidden, title: b.title, rail: !!b.closest("#ed-tools") && x?.id === "ed-lines-btn" }; });
      check(head.find === "Find" && head.names === false && head.title.includes("Ctrl + F") && head.rail, `✎ Edit mode's rail: one Find button (the proper nouns are in its bar), above Lines (${JSON.stringify(head)})`);
      await page.click("#ed-close"); await sleep(200);
      // ---- Ctrl + F (on the project screen: ✎ Edit mode opens with the bar)
      await page.focus("#mg-pageno").catch(() => {}); await page.keyboard.press("Control+f");
      await page.waitForFunction(() => FD.open && ED.open && document.activeElement?.id === "fd-q", null, { timeout: 5000 });
      const second = await ev(() => { const e = new KeyboardEvent("keydown", { key: "f", code: "KeyF", ctrlKey: true, bubbles: true, cancelable: true }); document.activeElement.dispatchEvent(e); return e.defaultPrevented; });
      const first = await ev(() => { document.querySelector("#fd-mc").focus(); const e = new KeyboardEvent("keydown", { key: "f", code: "KeyF", ctrlKey: true, bubbles: true, cancelable: true }); document.activeElement.dispatchEvent(e); return e.defaultPrevented && document.activeElement.id === "fd-q"; });
      check(second === false && first === true, "Ctrl + F opens ✎ Edit mode and the bar, the focus in the field; a second one there is left to the browser");
      // (measured once the drop's short slide-in has ended: it starts 6 px higher)
      await ev(() => Promise.all(document.querySelector("#fd-drop").getAnimations().map((a) => a.finished.catch(() => {}))));
      const bar = await ev(() => { const fd = document.querySelector("#fd"), r = fd.getBoundingClientRect(), d = document.querySelector("#fd-drop").getBoundingClientRect(), top = document.querySelector("#ed-top").getBoundingClientRect();
        return { after: fd.previousElementSibling?.id === "ed-tools", over: getComputedStyle(fd).position === "absolute" && Math.abs(r.top - top.bottom) <= 1 && Math.abs(r.right - innerWidth) <= 1,
          role: fd.getAttribute("role"), label: fd.getAttribute("aria-label"), under: d.top >= r.bottom - 1 && Math.abs(d.left - r.left) <= 1,
          open: document.querySelector("#fd-open").getAttribute("aria-expanded"), noDrawer: !document.querySelector("#fd-title, .fd-tabs") && !document.querySelector("main").inert }; });
      check(bar.after && bar.over && bar.role === "search" && bar.label === "Find in this project" && bar.under && bar.open === "true" && bar.noDrawer,
        `the bar: over the lines column under Edit mode's top row (the page keeps its size and place), the results drop down under it; no side panel (${JSON.stringify(bar)})`);
      let s = await state();
      check(s.status === "Type a word or phrase. Spaces and capitals count as you set them.", "nothing typed: the hint");
      // ---- the search
      const want = await ev(() => { let n = 0, p = 0; for (const pg of MG.job.pages) { let k = 0; for (const u of pg.units) k += (String(u.tr || "").match(/taro/gi) || []).length; n += k; if (k) p++; } return { n, p }; });
      s = await find("taro");
      check(s.total === want.n && want.n === 5 && s.status === `${want.n} hits · ${want.p} pages` && s.groups === 3 && s.marks === 5 && s.hits === 4, `"taro": ${s.status}, a group per page, every hit marked (${JSON.stringify(s)})`);
      const rows = await ev(() => { const g = document.querySelectorAll("#fd-results .fd-group")[1]; return { head: g.querySelector(".fd-gfold").textContent, ctx: g.querySelectorAll(".fd-ctx").length,
        chip: g.querySelector(".fd-chip")?.textContent, cols: [...document.querySelectorAll(".fd-cols span")].map((x) => x.textContent).join("|"),
        src: g.querySelector(".fd-hit .fd-src").textContent, tr: g.querySelector(".fd-hit .fd-tr").textContent, two: g.querySelector(".fd-hit .fd-src").getBoundingClientRect().right <= g.querySelector(".fd-hit .fd-tr").getBoundingClientRect().left + 1 }; });
      check(rows.head === "Page 2 · 3 hits" && rows.ctx === 1 && rows.chip === "Kept" && rows.cols === "|Original|Translation" && rows.src === "タロウ、待って" && rows.tr === "Taro, wait. TARO!" && rows.two,
        `a group: its page and hits, original and translation side by side, a neighbour line, the kept line's chip (${JSON.stringify(rows)})`);
      await page.keyboard.press("Alt+c"); await sleep(150); s = await state();
      check(s.total === 1 && s.status === "1 hit · 1 page", "Alt + C = Match case: only the line written small");
      s = await find("tarO");
      check(s.total === 0 && /^No hit for “tarO”\. Spaces count/.test(s.status), "no hit: said with the hint");
      s = await find("Taro");
      check(s.total === 3, "Match case: 3 hits for Taro");
      await page.keyboard.press("Alt+c"); await page.keyboard.press("Alt+w"); s = await find("Tar");
      check(s.total === 0 && await ev(() => document.querySelector("#fd-ww").getAttribute("aria-pressed") === "true"), "Alt + W = Whole word: Tar is no word");
      await page.keyboard.press("Alt+w"); await page.keyboard.press("Alt+r"); s = await find("t[a-z]ro\\b");
      check(s.total === 5 && await ev(() => FD.re && document.querySelector("#fd-re").classList.contains("on")), "Alt + R = Pattern: found in the search worker");
      s = await find("(");
      check(s.total === null && s.status.startsWith("This pattern cannot be used:") && await ev(() => document.querySelector("#fd-q").getAttribute("aria-invalid") === "true") && s.groups === 0, "a broken pattern: the field marked, the engine's message, no results");
      // (one line is 40 letters for a moment: WebKit gives the pattern up there after about 1 s, before the bar's 3 s)
      const was = await ev(() => { const u = MG.job.pages[2].units[1], tr = u.tr; u.tr = "a".repeat(40) + "!"; return tr; });
      s = await find("(a+)+$");
      await ev((tr) => { MG.job.pages[2].units[1].tr = tr; }, was);
      check(s.total === null && s.status === "This pattern takes too long. Make it simpler." && s.groups === 0, `a pattern that runs away: said so, also where the browser's engine gives it up by itself, never "no hit" (${s.total}, ${s.status})`);
      await page.keyboard.press("Alt+r");
      // ---- going to a hit
      s = await find("taro");
      await page.click('#fd-results .fd-group[data-g="2"] .fd-go');
      await page.waitForFunction(() => MG.page === 2 && document.querySelector('#mg-units .mg-unit[data-u="1"].sel') && document.querySelector("#mg-stage .fd-flash"), null, { timeout: 5000 });
      check(await ev(() => document.activeElement?.matches?.('#mg-units .mg-unit[data-u="1"]') && FD.open), "a click on a hit: its page, its row in the lines table (focused), its place flashed on the page");
      // (the outline is scrolled into view a frame later, smoothly: under the bar, inside the window)
      // (✎ Edit mode: inside the page area, not under the bar, which lies over the lines column)
      await page.waitForFunction(() => { const f = document.querySelector("#mg-stage .fd-flash")?.getBoundingClientRect(), b = document.querySelector("#fd").getBoundingClientRect();
        const ep = (window.edOn?.() ? document.querySelector("#ed-page") : document.documentElement).getBoundingClientRect(), cov = f && f.left < b.right && b.left < f.right && f.top < b.bottom && b.top < f.bottom; return f && !cov && f.top >= ep.top - 1 && f.bottom <= Math.min(ep.bottom, innerHeight) + 1; }, null, { timeout: 4000 }).catch(() => {});
      const lit = await ev(() => { const fl = document.querySelector("#mg-stage .fd-flash"), f = fl.getBoundingClientRect(), b = document.querySelector("#fd").getBoundingClientRect();
        const ep = (window.edOn?.() ? document.querySelector("#ed-page") : document.documentElement).getBoundingClientRect(), cov = f && f.left < b.right && b.left < f.right && f.top < b.bottom && b.top < f.bottom; 
        return { side: !!fl.closest(".mg-tr"), n: document.querySelectorAll("#mg-stage .fd-flash").length, anim: getComputedStyle(fl).animationName,
          seen: !cov && f.top >= ep.top - 1 && f.bottom <= Math.min(ep.bottom, innerHeight) + 1,
          folded: FD.fold && document.querySelector("#fd-drop").hidden && document.querySelector("#fd-list-sw").getAttribute("aria-expanded") === "false", pos: document.querySelector("#fd-pos").textContent,
          cur: document.querySelector('#fd-results .fd-group[data-g="2"] .fd-hit.cur')?.dataset.line }; });
      check(lit.side && lit.n === 1 && lit.anim === "fd-glow" && lit.seen && lit.folded && lit.pos === "5 of 5" && lit.cur === "1",
        `the hit's place: one outline on the translated side, flashing, in view under the bar; the results folded away, "5 of 5" in the field, the hit's row marked (${JSON.stringify(lit)})`);
      await page.click("#fd-list-sw");
      check(await ev(() => !FD.fold && !document.querySelector("#fd-drop").hidden && document.querySelectorAll("#fd-results .fd-hit").length === 4), "≡ brings the results back");
      await page.focus("#fd-q"); await page.keyboard.press("Enter"); await sleep(200);
      const step = await ev(() => ({ cur: FD.cur, page: MG.page, focus: document.activeElement.id, row: !!document.querySelector("#fd-results .fd-hit.cur mark.cur") }));
      await page.keyboard.press("Shift+Enter"); await sleep(200);
      check(step.focus === "fd-q" && step.row && await ev((c) => FD.cur !== c && document.activeElement.id === "fd-q", step.cur), `Enter = next hit, Shift + Enter = previous; the focus stays in the field (${JSON.stringify(step)})`);
      await page.focus("#fd-q"); await page.keyboard.press("ArrowDown"); await page.keyboard.press("ArrowDown");
      check(await ev(() => document.activeElement.classList.contains("fd-go") && document.activeElement.closest(".fd-hit").dataset.line === "1" && document.activeElement.closest(".fd-group").dataset.g === "1"), "↓ from the field and between the rows");
      // ---- replace
      await page.keyboard.press("Control+Shift+H"); await page.waitForFunction(() => FD.showRep && document.activeElement?.id === "fd-rep", null, { timeout: 3000 });
      await page.fill("#fd-rep", "Jiro"); await page.waitForFunction(() => !FD.timer && FD.plan && FD.rep === "Jiro" && document.querySelector("#fd-results .fd-new"), null, { timeout: 5000 });
      s = await state();
      check(s.ticks === 3 && s.noticks === 1 && s.news === 3 && s.all === "Replace all (4)" && !s.allOff, `the Replace row: a tick box per line that can change, old → new shown, the kept line without one (${JSON.stringify({ t: s.ticks, n: s.noticks, a: s.all })})`);
      const lay = await ev(() => { const r = document.querySelector("#fd-results .fd-hit.fd-rep"), go = r.querySelector(".fd-go").getBoundingClientRect(), b = r.querySelector(".fd-rep1").getBoundingClientRect();
        const trs = [...document.querySelectorAll("#fd-results .fd-hit .fd-trc, #fd-results .fd-ctx .fd-tr")].map((x) => Math.round(x.getBoundingClientRect().left));
        const kept = document.querySelector("#fd-results .fd-notick").closest(".fd-hit");
        return { beside: b.left >= go.right - 1 && b.top < go.bottom && b.bottom > go.top, inLine: new Set(trs).size === 1, head: Math.abs(document.querySelectorAll(".fd-cols span")[2].getBoundingClientRect().left - trs[0]) <= 1,
          chip: !!kept.querySelector(".fd-trc .fd-chip") && !kept.querySelector(".fd-rep1"), dash: [...document.querySelectorAll("#fd-results .fd-chip")].some((c) => c.textContent.trim() === "–") }; });
      check(lay.beside && lay.inLine && lay.head && lay.chip && !lay.dash, `a hit's own Replace at the right end of its row; the translations in one line under their head; the kept line's chip under its text (${JSON.stringify(lay)})`);
      await shot("find_desk_light");
      // ---- ✎ Edit mode: a Replace is a change like a typed one; nothing is sent before 💾 Apply, which takes them all
      const sent = []; page.on("request", (r) => { if (r.method() === "POST" && /\/api\/projects\/[^/]+\/edits?$/.test(r.url())) { try { sent.push(JSON.parse(r.postData())); } catch (e) { sent.push(null); } } });
      const saved = () => ev(() => MG.job.pages.map((p) => p.units[0].tr).join(" | "));
      const now = () => ev(() => kpLines().pages.map((p) => p.units[0].tr).join(" | "));   // (with the changes not applied yet)
      const dirtyPages = () => ev(() => [...MG.dirty].sort().join());
      const NOT = "Not applied yet.", was0 = await saved();
      const said = (re, n) => page.waitForFunction(([r, k]) => !FD.busy && !FD.timer && FD.after && new RegExp(r).test(document.querySelector("#fd-after").textContent) && (k == null || FD.res?.total === k), [re, n], { timeout: 8000 }).then(() => true, () => false);
      const apply = async () => { await page.click("#mg-apply"); await page.waitForFunction(() => !MG.applyRun && !MG.dirty.size && MG.job.state === "done", null, { timeout: 60000 }).catch(() => {}); await sleep(400); };
      await page.click('#fd-results .fd-group[data-g="2"] .fd-rep1');
      await said("^Replaced 1 on 1 page\\.", 4); s = await state();
      check(!sent.length && s.after.includes(NOT) && s.total === 4 && await saved() === was0 && (await now()).endsWith("Hanako and Jiro went home.") && await dirtyPages() === "2" && await ev(() => !document.querySelector("#mg-apply").disabled),
        `Replace on a row: a change not applied yet, nothing sent; the search counts the lines as they stand (${JSON.stringify({ after: s.after, total: s.total })})`);
      await page.click("#fd-undo-all"); await said("Undone on 1 page\\.", 5);
      check(await now() === was0 && await dirtyPages() === "" && await ev(() => document.querySelector("#mg-apply").disabled && !document.querySelector("#fd-undo-all")) && !sent.length, "Undo all: the line reads as before, nothing is left to apply");
      await page.waitForFunction(() => document.querySelector("#fd-rep-all").textContent === "Replace all (4)", null, { timeout: 8000 });
      // a tick taken out, the page button, then all
      await page.uncheck('#fd-results .fd-group[data-g="0"] .fd-tick');
      check(await ev(() => document.querySelector("#fd-rep-all").textContent === "Replace all (3)" && document.querySelector('#fd-results .fd-group[data-g="0"] .fd-rep-page').disabled), "a tick taken out: the counts follow");
      await page.check('#fd-results .fd-group[data-g="0"] .fd-tick');
      await page.click('#fd-results .fd-group[data-g="1"] .fd-rep-page'); await said("^Replaced 2 on 1 page\\."); s = await state();
      check(!sent.length && /1 line was not changed/.test(s.after) && (await now()).includes("Jiro, wait. Jiro!") && await dirtyPages() === "1", `Replace on this page (2): the kept line listed as not changed (${s.after.slice(0, 80)})`);
      await page.waitForFunction(() => !FD.timer && document.querySelector("#fd-rep-all").textContent === "Replace all (2)", null, { timeout: 8000 });
      await page.focus("#fd-rep"); await page.keyboard.press("Control+Enter"); await said("^Replaced 2 on 2 pages\\."); s = await state();
      check(!sent.length && !dialogs.length && s.after.includes(NOT) && await dirtyPages() === "0,1,2" && await now() === "Jiro is here. | Jiro, wait. Jiro! | Hanako and Jiro went home." && await saved() === was0,
        `Ctrl + Enter = Replace all: no question, nothing sent (${s.after.slice(0, 60)})`);
      await page.click("#fd-undo-all"); await said("Undone on 2 pages\\.");
      check(await now() === "Taro is here. | Jiro, wait. Jiro! | Hanako and Taro went home." && await dirtyPages() === "1", "Undo all undoes the last replace only (the page replaced before stays)");
      await page.waitForFunction(() => !FD.timer && document.querySelector("#fd-rep-all").textContent === "Replace all (2)", null, { timeout: 8000 });
      await page.focus("#fd-rep"); await page.keyboard.press("Control+Enter"); await said("^Replaced 2 on 2 pages\\.");
      const says = await ev(() => document.querySelector("#mg-apply").textContent.trim()); await apply(); s = await state();
      const hist = await ev(async () => Promise.all(MG.job.pages.map(async (p) => { const h = await api(`/api/projects/${encodeURIComponent(MG.job.id)}/history/${encodeURIComponent(p.name)}`); const st = h.steps.filter((x) => !x.undone).pop(); return `${st.what}:${st.n}:${st.who}`; })));
      check(says === "Apply · 3 pages" && sent.length === 1 && sent[0]?.what === "edit" && sent[0].pages.length === 3 && sent[0].pages.every((p) => p.units.length === 1 && p.units[0].was && p.units[0].tr.includes("Jiro"))
        && await saved() === "Jiro is here. | Jiro, wait. Jiro! | Hanako and Jiro went home." && hist.length === 3 && hist.every((x) => /^edit:1:user$/.test(x)) && !dialogs.length,
        `"${says}": one request for the three pages, every line saved, one undo step per page (${hist.join()}; ${sent.length} sent)`);
      check(!s.after.includes(NOT) && await ev(() => !document.querySelector("#fd-undo-all")), `applied: the bar no longer says "${NOT}" and offers no Undo all (${s.after.slice(0, 60)})`);
      check(await ev(() => t("hist.what.replace1") === "find and replace: 1 line" && histWhat({ what: "replace", n: 2 }) === "find and replace: 2 lines" && histWhat({ what: "names", n: 1 }) === "proper noun change: 1 line"), "the history names the steps of an earlier find and replace");
      // Enter in the Replace field: the current hit, then the next
      s = await find("Jiro");
      await page.fill("#fd-rep", "Taro"); await page.waitForFunction(() => !FD.timer && FD.plan && FD.rep === "Taro", null, { timeout: 5000 });
      await page.click('#fd-results .fd-group[data-g="0"] .fd-rep-page'); await said("^Replaced 1 on 1 page\\.", 3);
      await page.click('#fd-results .fd-group[data-g="1"] .fd-rep-page'); await said("^Replaced 1 on 1 page\\.", 2);
      await page.focus("#fd-rep"); await page.keyboard.press("Enter"); await sleep(300);
      await page.focus("#fd-rep"); await page.keyboard.press("Enter"); await said("^Replaced 1 on 1 page\\.", 1);
      check(await now() === "Taro is here. | Taro, wait. Jiro! | Hanako and Taro went home." && await ev(() => MG.page === 1 && document.querySelector('#mg-units textarea[data-tr="1"]').value === "Taro, wait. Jiro!"), `Enter in the Replace field: the current hit only (one of the line's two), then the next; the open page's field shows it (${await now()})`, await state());
      // ---- the list folded (a hit gone to, a press on the page): what the next change came to is said over the page
      await page.click("#fd-next"); await page.waitForFunction(() => FD.fold && document.querySelector("#fd-drop").hidden, null, { timeout: 5000 });
      const wipe = () => ev(() => document.querySelectorAll("#toast section > div").forEach((d) => d.remove())); await wipe();
      await page.click("#fd-rep-all");
      const told = await page.waitForFunction(() => { const el = [...document.querySelectorAll("#toast section > div")].find((d) => /^Replaced 1 on 1 page\./.test(d.textContent)); if (!el) return false;
        const r = el.getBoundingClientRect(), at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return r.height > 0 && r.bottom <= innerHeight && el.contains(at) ? { text: el.textContent, fold: FD.fold } : false; }, null, { timeout: 15000 }).then((h) => h.jsonValue(), () => null);
      check(told?.fold && sent.length === 1 && (await now()).includes("Taro, wait. Taro!"), `the list folded, Replace all: what it did is said over the page, nothing is sent (${JSON.stringify(told)})`);
      await page.waitForFunction(() => !FD.busy && !FD.timer, null, { timeout: 15000 }); await wipe();
      await page.click("#fd-list-sw"); await page.click("#fd-undo-all"); await said("Undone on 1 page\\.", 1);
      check(await ev(() => !FD.fold && !document.querySelector("#toast").textContent) && (await now()).includes("Taro, wait. Jiro!"), "the list open: it says it itself, nothing over the page");
      await apply();
      check(sent.length === 2 && await saved() === "Taro is here. | Taro, wait. Jiro! | Hanako and Taro went home.", `applied together: ${sent.length} requests in all`);
      // ---- the states
      await page.click('#fd-in button[data-in="src"]'); s = await find("タロウ");
      check(s.total === 4 && s.ticks === 0 && s.allOff && s.note.startsWith("Replace changes the translation.") && await ev(() => document.querySelectorAll("#fd-results .fd-src mark").length === 4), `In the original: found there, Replace off with its sentence (${s.status})`);
      await page.click('#fd-in button[data-in="tr"]'); s = await find("Taro");
      // (the Replace field still held "Taro", the query itself: no line would change, so no tick box anywhere)
      await page.fill("#fd-rep", "Jiro"); await page.waitForFunction(() => !FD.timer && FD.plan && FD.rep === "Jiro" && document.querySelector("#fd-results .fd-tick"), null, { timeout: 5000 });
      await ev(() => { const ta = document.querySelector('#mg-units textarea[data-tr="1"]'); ta.value += " (typed)"; ta.dispatchEvent(new Event("input", { bubbles: true })); });
      await sleep(150);
      await page.waitForFunction(() => [...document.querySelectorAll("#fd-results .fd-tr")].some((x) => x.textContent.includes("(typed)")), null, { timeout: 5000 }).catch(() => {});
      const dirty = await ev(() => { const pg = MG.page, g = [...document.querySelectorAll("#fd-results .fd-group")].find((x) => FD.groups[+x.dataset.g].pi === pg); return { tick: !!g?.querySelector(".fd-tick"), text: g?.querySelector(".fd-hit .fd-tr")?.textContent || "" }; });
      check(dirty.tick && dirty.text.includes("(typed)") && /Jiro.*\(typed\)$/.test(dirty.text), `a line typed and not applied yet: found as it reads now, and replaced in that text (${JSON.stringify(dirty)})`);
      await ev(() => { MG.dirty.clear(); return mgOpen(MG.job.id, true); }); await sleep(200);
      await ev(() => { MG.job.state = "lettering"; MG.job.progress = { step: 1, of: 3 }; mgRenderHead(); }); await sleep(150); s = await state();
      check(s.total >= 1 && s.ticks === 0 && s.allOff && s.note === "The project is being worked on. You can find now and replace when it is done.", "the project at work: find works, every Replace is off");
      // (it only waits behind another project: Replace is taken, as Apply is)
      await ev(() => { MG.job.state = "queued"; MG.job.progress = null; mgRenderHead(); }); await sleep(150); s = await state();
      check(s.total >= 1 && s.ticks >= 1 && !s.allOff && !s.note, `the project waits in the queue: Replace is offered (${s.ticks} ticks, "${s.note}")`);
      await ev(() => mgOpen(MG.job.id, true)); await sleep(300);
      // (the button follows the project's head through an observer: one turn of the page's loop later)
      const lock0 = await ev(() => { const o = MG.job.lock; MG.job.lock = "wrong_key"; mgRenderHead(); return o === undefined ? null : o; }); await sleep(150);
      const locked = await ev(() => document.querySelector("#fd-open").disabled && !document.querySelector("#fd-open").hidden);
      await ev((o) => { if (o === null) delete MG.job.lock; else MG.job.lock = o; mgRenderHead(); }, lock0); await sleep(150);
      check(locked && await ev(() => !document.querySelector("#fd-open").disabled),
        "a project that does not open with this key: the Find button is off");
      // (the open page, in the view that shows the translated picture)
      check(await ev(() => { const p = mgCur(), v = MG.view; if (v === "src") MG.view = "tr"; p.relettering = true; mgRender(); const c = document.querySelector(".mg-tr figcaption .mg-relet")?.textContent; delete p.relettering; MG.view = v; mgRender(); return c === "Lettering again" && !document.querySelector(".mg-relet"); }),
        "a page whose lines wait for their lettering: the chip \"Lettering again\"");
      // ---- looks: dark, Japanese, Korean, a phone
      await ev(() => themeSet("dark")); await sleep(200); await shot("find_desk_dark"); await ev(() => themeSet("light"));
      for (const l of ["ja", "ko"]) { await page.selectOption("#ui-lang", l); await sleep(300); if (l === "ja") await shot("find_desk_ja"); }
      check(await ev(() => FD.open && document.querySelector("#fd").getAttribute("aria-label") === FIND_I18N.ko["find.title"] && document.querySelector("#fd-q").placeholder === FIND_I18N.ko["find.ph"]
        && document.querySelector("#fd-q").value === "Taro" && document.querySelector("#fd-open").textContent.trim() === FIND_I18N.ko["find.open"]),
        "a new page language: the bar drawn again in it, still open, the query kept");
      await page.selectOption("#ui-lang", "en"); await sleep(300);
      await page.setViewportSize({ width: 390, height: 800 }); await sleep(400);
      await ev(() => { if (FD.fold) document.querySelector("#fd-list-sw").click(); }); await sleep(100);
      const phone = await ev(() => { const r = document.querySelector("#fd").getBoundingClientRect(), g = document.querySelector("#fd-results .fd-group"), c = g.querySelector(".fd-ctx");
        const top = (s) => Math.round(document.querySelector(s).getBoundingClientRect().top), one = ["#fd-q", "#fd-next", "#fd-list-sw", "#fd-close"].map((s) => top(s));
        const st = { bar: r.height < innerHeight / 2 && r.right <= innerWidth && !document.querySelector("main").inert, row1: Math.max(...one) - Math.min(...one) <= 8, rest: top("#fd-mc") > top("#fd-q") + 20,
          repInBar: document.querySelector("#fd-rep-sw").getClientRects().length, ctx: c ? c.getClientRects().length : -1,
          stacked: g.querySelector(".fd-hit .fd-src").getBoundingClientRect().bottom <= g.querySelector(".fd-hit .fd-tr").getBoundingClientRect().top + 1, wide: document.documentElement.scrollWidth <= innerWidth };
        g.querySelector(".fd-ctx-sw").click(); st.ctxOpen = document.querySelector("#fd-results .fd-group .fd-ctx")?.getClientRects().length || 0; return st; });
      check(phone.bar && phone.row1 && phone.rest && phone.repInBar === 0 && phone.ctx === 0 && phone.ctxOpen > 0 && phone.stacked && phone.wide,
        `a phone: the bar in two rows (the field, ↑ ↓, ≡ and ✕ on the first), the columns stacked, the neighbours behind "Lines before and after" (${JSON.stringify(phone)})`);
      await page.click("#fd-more");
      check(await ev(() => { const m = [...document.querySelectorAll("#fd-menu .fd-mi")].filter((x) => x.getClientRects().length); return m[0]?.id === "fd-rep-mi" && m[0].getAttribute("aria-expanded") === String(FD.showRep); }),
        "a phone: Replace is the first line of ⋯");
      await page.keyboard.press("Escape");
      check(await ev(() => FD.open && !FD.menu && document.activeElement?.id === "fd-more"), "Esc closes ⋯ first, the bar stays");
      await shot("find_phone_light"); await ev(() => themeSet("dark")); await sleep(200); await shot("find_phone_dark"); await ev(() => themeSet("light"));
      await page.click("#fd-results .fd-hit .fd-go");
      await page.waitForFunction(() => { const f = document.querySelector("#mg-stage .fd-flash")?.getBoundingClientRect(), b = document.querySelector("#fd").getBoundingClientRect();
        const ep = (window.edOn?.() ? document.querySelector("#ed-page") : document.documentElement).getBoundingClientRect(), cov = f && f.left < b.right && b.left < f.right && f.top < b.bottom && b.top < f.bottom; return f && !cov && f.top >= ep.top - 1 && f.bottom <= Math.min(ep.bottom, innerHeight) + 1; }, null, { timeout: 4000 }).catch(() => {});
      const tap = await ev(() => { const f = document.querySelector("#mg-stage .fd-flash")?.getBoundingClientRect(), b = document.querySelector("#fd").getBoundingClientRect();
        const ep = (window.edOn?.() ? document.querySelector("#ed-page") : document.documentElement).getBoundingClientRect(), cov = f && f.left < b.right && b.left < f.right && f.top < b.bottom && b.top < f.bottom; const R = (x) => x ? [x.left, x.top, x.right, x.bottom].map(Math.round).join(",") : "none";
        return { open: FD.open && !document.querySelector("#fd").hidden, folded: FD.fold, row: !!document.querySelector("#mg-units .mg-unit.sel"),
          seen: !!f && !cov && f.top >= ep.top - 1 && f.bottom <= Math.min(ep.bottom, innerHeight) + 1, barTop: Math.round(b.top), at: R(f), bar: R(b), area: R(ep) }; });
      check(tap.open && tap.folded && tap.row && tap.seen, `a phone: a tap on a hit folds the results away, the bar stays at the top, the line's place outlined in view (${JSON.stringify(tap)})`);
      if (SHOTS) await shot("find_phone_hit_light");
      const icons = await ev(() => { const b = document.querySelector("#fd-open"), n = document.querySelector("#nm-open"), e = document.querySelector("#ed-tools"); const rb = b.getBoundingClientRect(), re = e.getBoundingClientRect();
        return { row: rb.top >= re.top - 1 && rb.bottom <= re.bottom + 1 && rb.width > 0, h: Math.round(rb.height), named: b.textContent.trim() === "Find", one: !n || !n.getClientRects().length }; });
      check(icons.row && icons.h >= 44 && icons.named && icons.one, `a phone: the Find button on Edit mode's tool row, 44 px or more tall, its name kept; no second button (${JSON.stringify(icons)})`);
      await shot("bar_phone_light");
      await page.setViewportSize({ width: 320, height: 640 }); await sleep(300);
      check(await ev(() => FD.open && document.documentElement.scrollWidth <= innerWidth && document.querySelector("#fd").scrollWidth <= innerWidth + 1), "320 px: the page does not scroll sideways; the bar fits");
      await page.click("#fd-close"); await sleep(200);   // (a phone: the bar lies over Edit mode's tool row, Find under it)
      check(await ev(() => !FD.open && document.querySelector("#fd").hidden && document.activeElement?.id === "fd-open"), "a phone: the bar's ✕ closes it, the focus back on Find");
      await page.click("#fd-open"); await sleep(300);
      check(await ev(() => FD.open && document.activeElement.id === "fd-q"), "320 px: Find opens the bar with the focus in the field");
      await page.keyboard.press("Escape");
      check(await ev(() => !FD.open && !document.querySelector("#mg-stage .fd-flash") && document.activeElement?.id === "fd-open"), "Esc closes the bar (an outline goes with it); the focus is back on what opened it");
      await page.setViewportSize({ width: 1400, height: 900 }); await sleep(300);
      errors.push(...L.errors); csp.push(...L.csp);
      await L.ctx.close();
    }

    check(csp.length === 0, "the site's Content-Security-Policy reported no violation" + (csp.length ? ": " + [...new Set(csp)].slice(0, 5).join(" | ") : ""));
    check(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  } catch (e) {
    check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.stack);
    log("page errors:", [...errors, ...(L?.errors || [])].slice(0, 5).join(" | "), "| CSP:", [...new Set([...csp, ...(L?.csp || [])])].slice(0, 5).join(" | "));
  } finally {
    await browser.close();
    if (L?.proc) L.proc.kill("SIGTERM");
    if (stand) stand.kill("SIGTERM");
    skips.forEach((x) => log("  skipped:", x));
    log(`RESULT: ${pass} passed, ${fails.length} failed, ${skips.length} skipped`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
})();

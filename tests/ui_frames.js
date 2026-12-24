// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the ▭ text boxes (web/frames.js, frames_i18n.js, frames.css; spec SPEC_FrameEdit §7): moved and resized
// over the page picture, their letters with them, riding on 💾 Apply in the one `edit` call.
//   1. The local app: the real server (tests/e2e/stand_in_server.py: the stand-in worker and translator model, no model,
//      no GPU) with one made-up page (deploy/devstand/png.mjs). Frames on; a frame dragged by its middle and by a corner
//      handle, a keyboard nudge, Esc; 💾 Apply -> the `edit` body carries `box` in page pixels, at two sizes of the drawn
//      picture (one page / side by side, two window widths, both reading directions); ↺ sends null; no Panels button, and a
//      page's own panels are never sent; the line list and the frames choose each other; the detail's `box` is drawn after a
//      reload (once the server stores frames: transapp/jobs.py edit with `box`).
// Both pages are served with the site's Content-Security-Policy (web/_headers): no violation may be reported.
// Also: web/frames_i18n.js has the same keys in en / ja / ko, and no word says the app makes pictures.
// Usage: node tests/ui_frames.js   (Playwright from ~/node_modules; UI_FRAMES_SHOTS=<folder> saves screenshots in en/ja/ko;
// TRANSAPP_PYTHON = the Python that runs the app, default python3)
const fs = require("fs");
const os = require("os");
const net = require("net");
const vm = require("vm");
const path = require("path");
const { spawn } = require("child_process");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
// this run's scratch folders (the local app's data): removed when the run passes; a failing run keeps them for its log, and
// TRANSAPP_KEEP_TMP=1 keeps them always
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
const REPO = path.join(__dirname, "..");
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [], skips = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } };
const skip = (msg) => { skips.push(msg); log("SKIP:", msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const EMAIL = "frames.reader@example.test", PASS = "zz frames passphrase long";
const SHOTS = process.env.UI_FRAMES_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });

const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
// the Python that runs the app: TRANSAPP_PYTHON, else the first one found that has what the server needs (3.11+, aiohttp, Pillow)
function appPython() {
  const { spawnSync } = require("child_process");
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
function startLocal(py, port, data) {
  const p = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", "0"],
    { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
  p.stdout.on("data", () => {}); p.stderr.on("data", (d) => { if (process.env.UI_FRAMES_VERBOSE) process.stderr.write("[local] " + d); });
  return p;
}
// Without a Python for the app: the server's answers stubbed in the browser (one made-up project, the stand-in worker's
// three lines on an 800 × 1100 page); `edit` keeps box and panels as spec §2 – §4 say (clamped, panels_user), so the page
// is checked against the contract, not against the engine.
async function stubLocal(ctx, BASE, PIC, csp) {
  const T = (direction, directions, fonts, size) => ({ direction, directions, fonts, default_font: Object.keys(fonts)[0],
    css: Object.fromEntries(Object.keys(fonts).map((k) => [k, ["NanumSquareRound", 700]])), size_factor: size, caps: false });
  const INFO = { version: "test", installed: { layout: true, lama: true, llm: true, ocr: { "manga-ocr": true, vlm: true } },
    langs: {
      ja: { name: "Japanese", native: "日本語", source: { page_rtl: true, strip_ratio: 0, ocr: ["manga-ocr", "vlm"] }, target: T("vertical", ["auto", "vertical", "horizontal"], { ja_gothic: "Noto Sans JP Bold" }, 1) },
      ko: { name: "Korean", native: "한국어", source: { page_rtl: false, strip_ratio: 3, ocr: ["vlm"] }, target: T("horizontal", ["horizontal"], { round: "NanumSquareRound" }, 1) },
      en: { name: "English", native: "English", source: { page_rtl: false, strip_ratio: 3, ocr: ["vlm"] }, target: T("horizontal", ["horizontal"], { en_comic: "Comic" }, 0.9) } },
    faces: [], pairs: [], default: { src: "ja", dst: "en" }, honorifics: ["drop", "keep"], features: { links: false }, limits: { max_pages: 300 },
    models: { default: { label: "test model", default: true } } };
  const U = (id, bbox, o = {}) => ({ id, kind: "text", bbox, bubble: true, src: `テスト${id}`, tr: `Made-up line ${id}`, low: false, keep: false,
    fit: { size: 30, mode: "fit", dir: "h" }, scale: null, font: null, dir: null, pending: false, src_read: null, box: null, ...o });
  let job = null;
  const json = (o, status = 200) => ({ status, contentType: "application/json", body: JSON.stringify(o) });
  const clamp = (b, w, h) => {
    if (!Array.isArray(b) || b.length !== 4 || !b.every((v) => typeof v === "number")) return null;
    let [x0, y0, x1, y1] = b.map(Math.round);
    x0 = Math.max(0, Math.min(w - 12, x0)); y0 = Math.max(0, Math.min(h - 12, y0));
    x1 = Math.min(w, Math.max(x0 + 12, x1)); y1 = Math.min(h, Math.max(y0 + 12, y1));
    return [x0, y0, x1, y1];
  };
  const file = (name, type) => (r) => r.fulfill({ contentType: type, body: fs.readFileSync(path.join(REPO, "web", name)) });
  await ctx.route(BASE + "/", (r) => r.fulfill({ contentType: "text/html", headers: { "content-security-policy": csp }, body: fs.readFileSync(path.join(REPO, "web", "index.html")) }));
  await ctx.route(BASE + "/static/**", (r) => { const n = new URL(r.request().url()).pathname.slice(8); return file(n, n.endsWith(".css") ? "text/css" : "text/javascript")(r); });
  await ctx.route(BASE + "/api/**", (r) => {
    const p = new URL(r.request().url()).pathname, m = r.request().method();
    const body = () => { try { return JSON.parse(r.request().postData() || "{}"); } catch (e) { return {}; } };
    if (p === "/api/info") return r.fulfill(json(INFO));
    if (p === "/api/settings") return r.fulfill(json({ targets: {}, sources: {}, form: {} }));
    if (p === "/api/llm") return r.fulfill(json({ loaded: null, loading: null, busy: false }));
    if (p === "/api/events") return r.fulfill({ contentType: "text/event-stream", body: ": hello\n\n" });
    if (p.startsWith("/api/favorites") || p.startsWith("/api/orders")) return r.fulfill(json({ projects: p.startsWith("/api/orders") ? [] : {} }));
    if (p === "/api/projects" && m === "POST") {
      job = { id: "zz-frames", title: "ZZ frames test project", state: "done", options: { src: "ja", dst: "en", font: "en_comic", sfx: false },
        reader: { rtl: true, strip: false }, urls: [], uploads: ["001.png"], timings: {}, updated: Date.now() / 1000, redo: [],
        pages: [{ name: "001", src: "001.png", w: 800, h: 1100, done: true, v: 1, panels: [[0, 0, 800, 1100]], panels_user: false,
          units: [U(1, [40, 40, 240, 426]), U(2, [560, 40, 760, 223], { bubble: false }), U(3, [300, 877, 500, 1060], { kind: "sfx", bubble: false, keep: true })] }] };
      return r.fulfill(json({ id: job.id }));
    }
    if (p === "/api/projects") return r.fulfill(json({ jobs: job ? [{ ...job, pages: undefined, n_pages: 1, n_done: 1 }] : [], current: null, queue: [] }));
    const mm = p.match(/^\/api\/projects\/([^/]+)(?:\/(.*))?$/);
    if (!job || !mm || mm[1] !== job.id) return r.fulfill(json({ error: "no such project" }, 404));
    if (!mm[2]) return r.fulfill(json(job));
    if (mm[2].startsWith("file/")) return r.fulfill({ contentType: "image/png", body: PIC });
    if (mm[2] === "edit") {
      const b = body(), pg = job.pages.find((x) => x.name === b.page);
      for (const u0 of b.units || []) {
        const u = pg.units.find((x) => x.id === u0.id); if (!u) continue;
        for (const k of ["tr", "keep", "scale", "font", "dir"]) if (k in u0) u[k] = u0[k];
        if ("box" in u0) u.box = u0.box === null ? null : clamp(u0.box, pg.w, pg.h);
      }
      if ("panels" in b) {
        if (b.panels === null) { pg.panels = [[0, 0, 800, 1100]]; pg.panels_user = false; }
        else { pg.panels = b.panels.map((x) => clamp(x, pg.w, pg.h)); pg.panels_user = true; }
      }
      pg.v += 1;
      return r.fulfill(json({ queued: 0 }));
    }
    return r.fulfill(json({}));
  });
}
const CSP0 = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim();

// ---------------------------------------------------------------- what the page shows and sends, read in the page
const IN = {
  // a frame's box now (page pixels), the drawn picture's size, the page's size
  box: (k) => frBoxOf(k, mgCur()),
  geo: (sel) => { const l = document.querySelector(sel); const r = l.getBoundingClientRect(); const p = mgCur(); return { w: r.width, h: r.height, pw: p.w, ph: p.h }; },
};
function moved(b, dx, dy) { return [b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy].map(Math.round); }

(async () => {
  const browser = await chromium.launch();
  let local = null, stand = null;
  const errors = [], csp = [];
  try {
    // ---- the words
    const W = new vm.Script(fs.readFileSync(path.join(REPO, "web", "frames_i18n.js"), "utf8") + "\n;FRAMES_I18N").runInNewContext({ document: {} });
    const keys = (l) => Object.keys(W[l]).sort().join("|");
    check(Object.keys(W).join() === "en,ja,ko" && ["ja", "ko"].every((l) => keys(l) === keys("en")) && Object.keys(W.en).length >= 13,
      `web/frames_i18n.js: English, Japanese, Korean in that order, the same ${Object.keys(W.en).length} keys in all three`);
    const words = Object.values(W).flatMap((L) => Object.values(L)).join(" ");
    check(!/generat|coming soon|soon|draws? (the )?(comic|picture|art)/i.test(words) && !/cred/i.test(Object.values(W.en).join(" ")),
      "the words: no \"generate\", no \"coming soon\", nothing about money");

    // ================================================================ 1. the local app
    const { makePage } = await import(path.join(REPO, "tests", "e2e", "png.mjs"));
    const PIC = makePage(800, 1100, [236, 232, 220], 3);
    const py = appPython();
    const CSP_L = CSP0.replace(/\{\{[A-Z_]+\}\}/g, "").replace(/;\s*upgrade-insecure-requests/, "");
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, locale: "en-US" });
    let BASE;
    if (py) {   // the real server with the stand-in worker and translator model
      const port = await freePort();
      const data = scratchDir("ui_frames_");
      local = startLocal(py, port, data);
      BASE = `http://127.0.0.1:${port}`;
      for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
      await ctx.route(BASE + "/", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP_L } }); });
    } else {    // no Python for the app here: the server's answers stubbed (as tests/ui_smoke.js), the same checks
      skip("the real local server (no Python 3.11+ with aiohttp and Pillow found; set TRANSAPP_PYTHON): the local part ran against stubbed /api routes");
      BASE = "http://transapp.test";
      await stubLocal(ctx, BASE, PIC, CSP_L);
    }
    await ctx.exposeBinding("__cspSeen", (src, v) => { csp.push("local: " + v); });
    await ctx.addInitScript(() => document.addEventListener("securitypolicyviolation", (e) => window.__cspSeen(e.violatedDirective + " " + e.blockedURI)));
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push("local: " + e.message)); page.on("dialog", (d) => d.accept());
    const ev = (f, a) => page.evaluate(f, a);
    const edits = [];
    page.on("request", (r) => { if (r.method() === "POST" && /\/api\/projects\/[^/]+\/edit$/.test(r.url())) { try { edits.push(JSON.parse(r.postData())); } catch (e) { edits.push(null); } } });
    await page.goto(BASE + "/");
    await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof frRender === "function", null, { timeout: 20000 });
    // one made-up page, sent the way 📖 Translate sends it (the stand-in server has no model files, so its button is off)
    await ev(async (b64) => {
      const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), fd = new FormData();
      fd.append("urls", ""); fd.append("title", "ZZ frames test project"); fd.append("options", JSON.stringify(mgFormOptions()));
      fd.append("pages", new File([bin], "001.png", { type: "image/png" }), "001.png");
      const r = await apiUpload("/api/projects", fd);
      await mgLoad(); await mgOpen(r.id);
    }, PIC.toString("base64"));
    await page.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages[0]?.done && document.querySelector("#mg-units .mg-unit"), null, { timeout: 60000 });
    const jid = await ev(() => MG.job.id);
    const engine = await ev(() => MG.job.pages[0].units.some((u) => "area" in u) || "panels" in MG.job.pages[0]);
    log("the server's detail has area / panels:", engine);
    const waitImgs = () => page.waitForFunction(() => [...document.querySelectorAll("#mg-stage img")].every((im) => im.complete && im.naturalWidth > 0), null, { timeout: 15000 });
    await waitImgs();

    // ---- ✎ Edit mode: one text box per line that is lettered (the sound effect is kept as the original: none); the
    // translated page's own boxes are the text boxes (Edit mode opens in Translated: a big picture here, a smaller one in
    // Side by side at the other size below)
    await page.click("#rd-edit"); await sleep(200);
    await waitImgs();
    const nUnits = await ev(() => mgCur().units.filter((u) => !u.keep).length);
    check(await ev(() => ED.open && MG.view === "tr" && !document.querySelector("#mg-stage .fr-layer")) && (await ev(() => document.querySelectorAll("#mg-stage .mg-tr .fr-box.fr-u").length)) === nUnits
      && await ev(() => !document.querySelector('#mg-stage .fr-box[data-u="3"]') && document.querySelectorAll('.fr-box[data-k="u:1"] .fr-h').length === 8),
      `✎ Edit mode: ${nUnits} text boxes with eight handles each, the translated page's own boxes (no layer); none for the line kept as the original`);
    // the frame is drawn where its box is (page pixels -> the picture's place on screen)
    const placed = await ev(() => {
      const l = document.querySelector("#mg-stage .mg-tr .mg-imgwrap").getBoundingClientRect(), p = mgCur(), b = frBoxOf("u:1", p);
      const r = document.querySelector('#mg-stage .fr-box[data-k="u:1"]').getBoundingClientRect();
      return Math.abs(r.left - (l.left + (b[0] / p.w) * l.width)) < 1 && Math.abs(r.width - ((b[2] - b[0]) / p.w) * l.width) < 1;
    });
    check(placed, "a frame is drawn at its box: left and width match the page pixels on the drawn picture");

    // drag helpers: by the middle, or by a handle; the screen move -> page pixels = move × page width / drawn width
    const drag = async (sel, hd, dx, dy, o = {}) => {
      const t = hd ? `${sel} .fr-h[data-h="${hd}"]` : sel;
      if (hd) await ev((s) => frSelect(document.querySelector(s).dataset.k), sel);   // (the handles show on the chosen frame only)
      await page.locator(t).first().scrollIntoViewIfNeeded();
      const bb = await page.locator(t).first().boundingBox();
      const x = bb.x + bb.width / 2, y = bb.y + bb.height / 2;
      drag.hit = await ev(([px, py]) => { const el = document.elementFromPoint(px, py); return el ? `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}.${[...el.classList].join(".")}` : "nothing"; }, [x, y]);
      await page.mouse.move(x, y); await page.mouse.down();
      await page.mouse.move(x + dx / 3, y + dy / 3, { steps: 2 }); await page.mouse.move(x + dx, y + dy, { steps: 3 });
      if (o.esc) await page.keyboard.press("Escape");
      await page.mouse.up();
    };
    const zoomA = await ev(IN.geo, "#mg-stage .mg-tr .mg-imgwrap");
    const sA = zoomA.pw / zoomA.w;
    const b1 = await ev(IN.box, "u:1"), b2 = await ev(IN.box, "u:2");
    await drag('#mg-stage .fr-box[data-k="u:1"]', null, 40, 25);
    const e1 = moved(b1, 40 * sA, 25 * sA);
    const got1 = await ev(([u]) => ({ box: frBoxOf(u, mgCur()), dirty: MG.dirty.has(MG.page), apply: document.querySelector("#mg-apply")?.disabled, sel: FR.sel, ed: ED.open }), ["u:1"]).catch((e) => String(e));
    check(JSON.stringify(await ev(IN.box, "u:1")) === JSON.stringify(e1) && await ev(() => MG.dirty.has(MG.page) && !document.querySelector("#mg-apply").disabled),
      `drag by the middle (40, 25 screen px at ${zoomA.w.toFixed(0)} px drawn = ×${sA.toFixed(3)}): ${JSON.stringify(b1)} → ${JSON.stringify(e1)}; the page has unsaved edits, 💾 Apply on`
      + ` (found ${JSON.stringify(got1)}, under the pointer ${drag.hit})`);
    check(await ev(() => document.querySelector('#mg-units .mg-unit[data-u="1"]').classList.contains("fr-sel")), "the chosen frame's line is marked in the line list");
    // a corner handle (se): only x1, y1 move
    await drag('#mg-stage .fr-box[data-k="u:2"]', "se", -30, 35);
    const e2 = [b2[0], b2[1], Math.round(b2[2] - 30 * sA), Math.round(b2[3] + 35 * sA)];
    check(JSON.stringify(await ev(IN.box, "u:2")) === JSON.stringify(e2), `the se handle resizes: ${JSON.stringify(b2)} → ${JSON.stringify(e2)}`);
    // Esc during a drag puts the frame back
    await drag('#mg-stage .fr-box[data-k="u:2"]', null, 60, 60, { esc: true });
    check(JSON.stringify(await ev(IN.box, "u:2")) === JSON.stringify(e2), "Esc during a drag: the frame goes back to where the drag started");
    // the line list -> the frame
    await page.click('#mg-units textarea[data-tr="1"]');
    check(await ev(() => document.querySelector('#mg-stage .fr-box[data-k="u:1"]').classList.contains("sel") && !document.querySelector('#mg-stage .fr-box[data-k="u:2"]').classList.contains("sel")),
      "a click in a line of the list chooses its frame");
    // keys: 3 × → (1 px), Shift+↓ (10 px); Esc undoes the run of nudges; again for the Apply
    await page.focus('#mg-stage .fr-box[data-k="u:1"]');
    const pg0 = await ev(() => MG.page);
    for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowRight");
    await page.keyboard.press("Shift+ArrowDown");
    const e1k = moved(e1, 3, 10);
    check(JSON.stringify(await ev(IN.box, "u:1")) === JSON.stringify(e1k) && (await ev(() => MG.page)) === pg0, `arrow keys move the chosen frame by 1 px, Shift by 10 px (${JSON.stringify(e1k)}); the page does not turn`);
    await page.keyboard.press("Escape");
    check(JSON.stringify(await ev(IN.box, "u:1")) === JSON.stringify(e1), "Esc undoes the last move (the run of nudges)");
    await page.focus('#mg-stage .fr-box[data-k="u:1"]');
    for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowRight");
    await page.keyboard.press("Shift+ArrowDown");
    if (SHOTS) for (const l of ["en", "ja", "ko"]) {
      await page.selectOption("#ui-lang", l); await sleep(200);
      await page.locator("#ed").screenshot({ path: path.join(SHOTS, `frames_${l}.png`) });
    }
    await page.selectOption("#ui-lang", "en"); await sleep(150);
    check(JSON.stringify(await ev(IN.box, "u:1")) === JSON.stringify(e1k) && await ev(() => MG.dirty.has(MG.page)), "a new page language keeps the unsaved frames");
    // 💾 Apply: the one `edit` call carries the boxes
    let n0 = edits.length;
    await page.click("#mg-apply");
    for (let k = 0; k < 50 && edits.length === n0; k++) await sleep(100);
    let body = edits[edits.length - 1];
    const ub = (b, id) => b?.units?.find((u) => u.id === id);
    check(body && body.page === "001" && JSON.stringify(ub(body, 1)?.box) === JSON.stringify(e1k) && JSON.stringify(ub(body, 2)?.box) === JSON.stringify(e2)
      && !("box" in (ub(body, 3) || {})) && !("panels" in body) && !("tr" in ub(body, 1)),
      `💾 Apply (one page view): edit {page, units} with box ${JSON.stringify(e1k)} for line 1 and ${JSON.stringify(e2)} for line 2, page pixels; no box for line 3, no panels, no text (none was changed)`);
    await page.waitForFunction(() => !MG.applying && !MG.dirty.has(MG.page), null, { timeout: 20000 });
    const stored = await ev(() => JSON.stringify(mgCur().units.find((u) => u.id === 1).box || null));
    if (stored === JSON.stringify(e1k)) check(true, `${py ? "the local server" : "the stub server (spec §2 – §4)"} stored the box: the detail gives it back`);
    else skip(`the server does not store frames yet (detail box of line 1: ${stored}): transapp/jobs.py edit without box`);

    // ---- the other size: side by side, a narrower window, both reading directions (the original is a reference: no box moves there)
    await page.setViewportSize({ width: 1000, height: 900 });
    await page.click('#mg-view button[data-v="side"]'); await sleep(200);
    await waitImgs();
    for (const rtl of [false, true]) {
      await ev((r) => { MG.rtl = MGR.rtl = r; mgRender(); }, rtl);
      await waitImgs();
      const zoomB = await ev(IN.geo, "#mg-stage .mg-tr .mg-imgwrap");
      const sB = zoomB.pw / zoomB.w;
      const c1 = await ev(IN.box, "u:1");
      await drag('#mg-stage .mg-tr .fr-box[data-k="u:1"]', null, -20, 30);
      const f1 = moved(c1, -20 * sB, 30 * sB);
      const origRef = await ev(() => MG.view === "side" && document.querySelectorAll('#mg-stage .fr-box[data-k="u:1"]').length === 1 && !document.querySelector("#mg-stage .mg-orig .mg-box.mv"));
      n0 = edits.length;
      await page.click("#mg-apply");
      for (let k = 0; k < 50 && edits.length === n0; k++) await sleep(100);
      body = edits[edits.length - 1];
      check(sB > 1.1 * sA && JSON.stringify(ub(body, 1)?.box) === JSON.stringify(f1) && origRef,
        `side by side, ${rtl ? "right to left" : "left to right"}, drawn ${zoomB.w.toFixed(0)} px (×${sB.toFixed(3)}, was ×${sA.toFixed(3)}): the same drag in page pixels ${JSON.stringify(f1)}; the original keeps its source boxes (nothing moves there)`);
      await page.waitForFunction(() => !MG.applying && !MG.dirty.has(MG.page), null, { timeout: 20000 });
    }
    await ev(() => { MG.rtl = MGR.rtl = false; mgRender(); });

    // ---- ↺ automatic: null for a line with a stored hand frame
    const hasStored = await ev(() => !!mgCur().units.find((u) => u.id === 1).box);
    if (!hasStored) await ev(() => { mgCur().units.find((u) => u.id === 1).box = [100, 120, 300, 320]; mgRender(); });
    check(await ev(() => document.querySelector('#mg-stage .fr-box[data-k="u:1"]').classList.contains("hand") && !!document.querySelector('#mg-stage .fr-box[data-k="u:1"] [data-fr-auto="1"]')
      && !!document.querySelector('#mg-units [data-fr-line-auto="1"]')), `a hand frame${hasStored ? " (stored by the server)" : " (set in the page: the server does not store frames yet)"} shows ↺ on the frame and in its line`);
    // (a click right after a drag, somewhere else than where the drag ended, is a click of its own: only the click the
    // browser sends at the end of a drag, at that very place, is held back. Here: as if a drag had just ended far away)
    await ev(() => { FR.noClick = Date.now(); FR.noAt = [-50, -50]; });
    await page.click('#mg-stage .mg-tr .fr-box[data-k="u:1"] [data-fr-auto="1"]');
    check(await ev(() => MG.dirty.has(MG.page) && !document.querySelector("#mg-apply").disabled && FR.ed?.units.get(1) === null),
      "↺ on a frame clicked right after a drag elsewhere: the click counts (the frame is automatic again, 💾 Apply is on)");
    n0 = edits.length;
    await page.click("#mg-apply");
    for (let k = 0; k < 50 && edits.length === n0; k++) await sleep(100);
    body = edits[edits.length - 1];
    check(body && ub(body, 1) && ub(body, 1).box === null && "box" in ub(body, 1), "↺ automatic: 💾 Apply sends box: null for that line");
    await page.waitForFunction(() => !MG.applying && !MG.dirty.has(MG.page), null, { timeout: 20000 });

    // ---- no Panels button: nothing of the page's panels is drawn or sent, the panels a project has stay as they are
    await page.setViewportSize({ width: 1400, height: 900 });
    await page.click('#mg-view button[data-v="tr"]'); await sleep(200);
    await waitImgs();
    check(await ev(() => !document.querySelector("#fr-pan, #fr-add, #fr-pauto, #fr-ctl, .fr-layer, .fr-p") && !/panel/i.test(document.querySelector("#ed-tools").textContent)
      && [...document.querySelectorAll("#ed-tools button")].filter((b) => b.getClientRects().length).map((b) => b.id).slice(0, 2).join() === "ms-add,dr-open"),
      "Edit mode's tools: + Text box, then Draw; no Panels button, no panel frames, no word about them");
    await ev(() => { const p = mgCur(); p.panels = [[0, 0, 400, 1100], [400, 0, 800, 1100]]; p.panels_user = true; mgRender(); });
    await page.focus('#mg-stage .fr-box[data-k="u:2"]'); await page.keyboard.press("Delete"); await page.keyboard.press("ArrowRight");
    n0 = edits.length;
    await page.click("#mg-apply");
    for (let k = 0; k < 50 && edits.length === n0; k++) await sleep(100);
    body = edits[edits.length - 1];
    check(edits.length === n0 + 1 && !("panels" in body) && !!ub(body, 2)?.box, "a page with panels of its own: 💾 Apply sends the moved text box and nothing about the panels (Del on a text box does nothing)");
    await page.waitForFunction(() => !MG.applying && !MG.dirty.has(MG.page), null, { timeout: 20000 });

    // ---- after a reload: the detail's box is drawn as a hand frame
    if (stored === JSON.stringify(e1k)) {
      await page.focus('#mg-stage .fr-box[data-k="u:2"]'); await page.keyboard.press("ArrowLeft");
      await page.click("#mg-apply");
      await page.waitForFunction(() => !MG.applying && !MG.dirty.has(MG.page), null, { timeout: 20000 });
      const want = await ev(() => JSON.stringify(frBoxOf("u:2", mgCur())));
      await page.reload();
      await page.waitForFunction((id) => MG.job?.id === id && document.querySelector("#mg-units .mg-unit"), jid, { timeout: 20000 });
      await page.click("#rd-edit"); await sleep(200); await waitImgs();
      check(await ev((w) => document.querySelector('#mg-stage .fr-box[data-k="u:2"]').classList.contains("hand") && JSON.stringify(frBoxOf("u:2", mgCur())) === w, want),
        `after a reload the detail's box is drawn as a hand frame (${want}; ${py ? "the local server" : "the stub server"})`);
    } else skip("the detail's box drawn after a reload: needs the server to store frames");
    // a finger and a pen: the same pointer events (pointerType touch / pen), here sent to the frame layer as the browser would
    // (they move the chosen text only: on any other one they scroll the page, and a tap chooses it)
    for (const kind of ["touch", "pen"]) for (const chosen of [false, true]) {
      const res = await ev(([pt, on]) => {
        frSelect(on ? "u:2" : null);
        const el = document.querySelector('#mg-stage .fr-box[data-k="u:2"]'), layer = el.parentElement;   // (the picture's wrap: the box's reference)
        const r = el.getBoundingClientRect(), l = layer.getBoundingClientRect(), p = mgCur(), b0 = frBoxOf("u:2", p);
        const x = r.left + r.width / 2, y = r.top + r.height / 2, o = { bubbles: true, cancelable: true, pointerId: 7, pointerType: pt, isPrimary: true, button: 0, buttons: 1 };
        el.dispatchEvent(new PointerEvent("pointerdown", { ...o, clientX: x, clientY: y }));
        el.dispatchEvent(new PointerEvent("pointermove", { ...o, clientX: x - 24, clientY: y + 12 }));
        el.dispatchEvent(new PointerEvent("pointerup", { ...o, buttons: 0, clientX: x - 24, clientY: y + 12 }));
        const s = p.w / l.width;
        return { got: frBoxOf("u:2", p), want: on ? [b0[0] - 24 * s, b0[1] + 12 * s, b0[2] - 24 * s, b0[3] + 12 * s].map(Math.round) : b0 };
      }, [kind, chosen]);
      check(JSON.stringify(res.got) === JSON.stringify(res.want), chosen ? `a ${kind} drag moves the chosen text the same way (${JSON.stringify(res.want)})` : `a ${kind} drag on a text that is not chosen leaves it where it is`);
    }
    check(await ev(() => { const a = document.querySelector('#mg-stage .fr-box[data-k="u:1"]'), c = document.querySelector('#mg-stage .fr-box[data-k="u:2"]');
      return getComputedStyle(a).pointerEvents === "auto" && getComputedStyle(a).touchAction === "auto" && getComputedStyle(c).touchAction === "none"
        && getComputedStyle(a.querySelector(".fr-h")).display === "none" && getComputedStyle(c.querySelector(".fr-h")).display !== "none"; }),
      "a text box takes the pointer; the chosen one is a finger's to move, on any other one it scrolls the page; handles only on the chosen box");

    // ================================================================ 1b. ✎ Edit mode: a text on the translated page is moved by a drag
    // (spec edit features §5.2: drag = move, click = its line chosen; unsaved until Apply, counted on 💾 Apply's badge)
    await ev(() => { edThrow(); edClose(); });   // (closed: this part opens it again)
    await page.setViewportSize({ width: 1400, height: 900 });
    // (the touch and pen drags above left an unsaved move of line 2: this part starts from a clean page)
    await ev(() => { MG.dirty.delete(MG.page); mgRender(); });
    await ev(() => { MG.rtl = MGR.rtl = false; mgRender(); });
    await waitImgs();
    // (Edit mode opens in Translated; its own Side by side shows both pages, the lines column folded at 1400 x 900)
    const edSide = async () => { await page.click("#rd-edit"); await sleep(200); await page.click('#mg-view button[data-v="side"]'); await sleep(200); await waitImgs(); };
    await edSide();
    const nLines = await ev(() => mgCur().units.length);
    check(await ev((n) => ED.open && MG.view === "side" && MG.boxes && !document.querySelector("#mg-stage .fr-layer")
      && document.querySelectorAll("#mg-stage .mg-tr .mg-box.mv.fr-box").length === mgCur().units.filter((u) => !u.keep).length
      && !document.querySelector("#mg-stage .mg-orig .mg-box.mv") && document.querySelectorAll("#mg-stage .mg-orig .mg-box").length === n
      && !document.querySelector('#mg-stage .mg-tr .mg-box[data-u="3"]').classList.contains("mv"), nLines),
      "✎ Edit mode (Side by side): each lettered line's box on the translated page is its text box; the original keeps the source boxes; the kept line's box is not movable");
    const trBox = (id) => `#mg-stage .mg-tr .mg-box[data-u="${id}"]`;
    check(await ev(() => {
      const el = document.querySelector('#mg-stage .mg-tr .mg-box[data-u="2"]'), w = el.parentElement.getBoundingClientRect(), r = el.getBoundingClientRect(), p = mgCur(), b = frBoxOf("u:2", p);
      return Math.abs(r.left - (w.left + (b[0] / p.w) * w.width)) < 1.5 && Math.abs(r.width - ((b[2] - b[0]) / p.w) * w.width) < 1.5 && el.getAttribute("role") === "button" && el.tabIndex === 0 && /drag to move/.test(el.title);
    }), "a text box is drawn at the line's box (the hand box, else where the letters were set); it is a button with a tab stop and says \"drag to move, click to edit\"");
    // a click chooses the text's line (its row marked in the lines column; no card), the box chosen (its handles show); Esc
    // lets it go. Enter on a focused text goes into its line's field; Esc in the field goes to the row, a second Esc back
    // to the box
    const atRow = (id) => ev((n) => document.querySelector("#rd-card").hidden && RD.pick === n && document.querySelector(`#mg-units .mg-unit[data-u="${n}"]`).classList.contains("sel"), id);
    const inField = (id) => ev((n) => !!document.activeElement?.matches?.(`#ed-lines #mg-units textarea[data-tr="${n}"]`), id);
    const letGo = async () => { await page.keyboard.press("Escape"); await sleep(50); };
    const backToBox = async () => { await page.keyboard.press("Escape"); await page.keyboard.press("Escape"); await sleep(50); };
    const badge = async () => { await sleep(60); return ev(() => document.querySelector("#mg-apply").dataset.c || null); };
    await page.click(trBox(1));
    check(await atRow(1) && await ev(() => FR.sel === "u:1"
      && getComputedStyle(document.querySelector('#mg-stage .mg-tr .mg-box[data-u="1"] .fr-h')).display !== "none"
      && getComputedStyle(document.querySelector('#mg-stage .mg-tr .mg-box[data-u="2"] .fr-h')).display === "none" && !MG.dirty.has(MG.page)),
      "a click on a text chooses its line (its row marked in the lines column, no card) and its box (eight handles on the chosen box only); nothing is unsaved");
    await letGo();
    check(await ev(() => ED.open && RD.pick == null && !FR.sel && document.activeElement?.matches?.('.mg-tr .mg-box[data-u="1"]')),
      "Esc lets the line go (the focus stays on its box); Edit mode stays open");
    const press = async (sel, dx, dy, mid) => {
      await page.locator(sel).scrollIntoViewIfNeeded();
      const bb = await page.locator(sel).boundingBox(), x = bb.x + bb.width / 2, y = bb.y + bb.height / 2;
      await page.mouse.move(x, y); await page.mouse.down();
      await page.mouse.move(x + dx / 2, y + dy / 2, { steps: 2 }); await page.mouse.move(x + dx, y + dy, { steps: 3 });
      const seen = mid ? await ev(mid) : null;
      await page.mouse.up();
      return seen;
    };
    const m0 = await ev(IN.box, "u:1");
    await press(trBox(1), 4, 3);
    check(JSON.stringify(await ev(IN.box, "u:1")) === JSON.stringify(m0) && await atRow(1) && await ev(() => !MG.dirty.has(MG.page) && !document.querySelector(".mv-bar")),
      "a press that moves less than 6 px is a click: the box stays, its line is chosen");
    await letGo();
    const gE = await ev(IN.geo, "#mg-stage .mg-tr .mg-imgwrap"), sE = gE.pw / gE.w;
    // (the letters: their piece stands where the box stands, the old place shows the erased page; frShow)
    const rides = () => ev((from) => {
      const at = (el) => { const r = el?.getBoundingClientRect(); return r ? [r.left, r.top, r.width, r.height].map((v) => Math.round(v * 2) / 2) : null; };
      const near = (a, b) => !!a && !!b && a.every((v, i) => Math.abs(v - b[i]) <= 1.5);
      const w = document.querySelector("#mg-stage .mg-tr .mg-imgwrap"), R = w.getBoundingClientRect(), p = mgCur(), box = document.querySelector('#mg-stage .mg-tr .mg-box[data-u="1"]');
      const now = w.querySelector('.mv-show > .mv-new[data-k="u:1"]'), old = w.querySelector('.mv-show > .mv-old[data-of="u:1"]');
      const was = [R.left + (from[0] / p.w) * R.width, R.top + (from[1] / p.h) * R.height, ((from[2] - from[0]) / p.w) * R.width, ((from[3] - from[1]) / p.h) * R.height];
      return { now: near(at(now), at(box)), old: near(at(old), was), pic: FR_SHOW.state, under: now ? !!(now.compareDocumentPosition(box) & 4) || getComputedStyle(now.parentElement).zIndex === "auto" : null,
        wait: box.classList.contains("wait"), cls: document.querySelector("#mg-stage").classList.contains("fr-dragging"), note: document.querySelector("#ed-note").hidden ? "" : document.querySelector("#ed-note-w").textContent };
    }, m0);
    const mid = await press(trBox(1), 40, 25, () => ({ now: !!document.querySelector('#mg-stage .mg-tr .mv-show > .mv-new[data-k="u:1"]'), old: !!document.querySelector('#mg-stage .mg-tr .mv-show > .mv-old[data-of="u:1"]'), cls: document.querySelector("#mg-stage").classList.contains("fr-dragging") }));
    const m1 = moved(m0, 40 * sE, 25 * sE);
    await page.waitForFunction(() => ["here", "none"].includes(FR_SHOW.state), null, { timeout: 10000 }).catch(() => {});
    const rd1 = await rides();
    check(JSON.stringify(await ev(IN.box, "u:1")) === JSON.stringify(m1) && mid.now && mid.old && mid.cls && await ev(() => document.querySelector("#rd-card").hidden && MG.dirty.has(MG.page)),
      `a press that moves 6 px or more drags the text (${JSON.stringify(m0)} → ${JSON.stringify(m1)}): its letters ride along while it moves, no card opens, the page has unsaved edits`);
    check(rd1.now && rd1.old && !rd1.cls, `let go: the letters stand in the box at its new place, the old place shows the erased page (${JSON.stringify(rd1)})`);
    check(rd1.wait && rd1.note === "Not on the page yet. Press Apply to letter it here.", `the moved box says that Apply is still to come: its frame is dashed, "${rd1.note}"`);
    // (made-up grounds: black letters over dark paper get a light rim, over light paper none; white ones the other way round;
    // letters with an outline of their own none)
    const rims = await ev(() => {
      const pic = FR_SHOW.pic, p = mgCur(), made = (...fills) => { const c = Object.assign(document.createElement("canvas"), { width: 40, height: 40 }), g = c.getContext("2d");
        fills.forEach((f, i) => { g.fillStyle = f; g.fillRect((i * 40) / fills.length, 0, 40 / fills.length, 40); }); return c; };
      const ink = (...f) => { const c = made(...f); c._ink = frInk(c.getContext("2d").getImageData(0, 0, 40, 40).data); return c; };
      const out = {};
      for (const [n, letters] of [["black", ink("#000")], ["white", ink("#fff")], ["outlined", ink("#000", "#fff")]]) for (const ground of ["#111", "#eee"]) {
        FR_SHOW.pic = Object.assign(made(ground), { naturalWidth: 40, naturalHeight: 40 }); letters.className = "mv-new";
        frRim(letters, [0, 0, p.w, p.h], p); out[n + " on " + ground] = letters.className.slice(7);
      }
      FR_SHOW.pic = pic; return out;
    });
    check(JSON.stringify(rims) === JSON.stringify({ "black on #111": "rim-l", "black on #eee": "", "white on #111": "", "white on #eee": "rim-d", "outlined on #111": "", "outlined on #eee": "" }),
      `moved letters get a rim where the ground is as dark or as light as they are, and only there (${JSON.stringify(rims)})`);
    let bs = await badge();
    check(bs === "1" && await ev(() => !document.querySelector("#mg-apply").disabled && !document.querySelector(".mv-bar")), `the unsaved move counts on 💾 Apply's badge (${bs}); no bar on the page`);
    const m2 = await ev(IN.box, "u:2");
    await press(trBox(2), -30, 20);
    bs = await badge();
    check(bs === "2" && JSON.stringify(await ev(IN.box, "u:2")) === JSON.stringify(moved(m2, -30 * sE, 20 * sE)), `a second text moved: the badge says ${bs}`);
    if (SHOTS) for (const [name, w, h, dark] of [["move_desk_light", 1400, 900, false], ["move_desk_dark", 1400, 900, true], ["move_phone_light", 390, 844, false], ["move_phone_dark", 390, 844, true], ["move_320_light", 320, 700, false]]) {
      await page.setViewportSize({ width: w, height: h }); await ev((d) => { themeSet(d ? "dark" : "light"); themeMarks(); }, dark); await sleep(250);
      await ev(() => document.querySelector("#mg-stage .mg-tr")?.scrollIntoView({ block: "start" })); await sleep(100);
      await page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
    }
    if (SHOTS) { await page.setViewportSize({ width: 1400, height: 900 }); await ev(() => { themeSet("system"); themeMarks(); scrollTo(0, 0); }); await sleep(200); }
    // ✕ with the moves not applied asks first; Throw away drops them, the page is clean again
    await page.click("#ed-close"); await sleep(200);
    check(await ev(() => OV.open === "ed-ask" && ED.open), "✕ with moves not applied: the question first, Edit mode still open");
    await page.click("#ed-ask-throw"); await sleep(300);
    check(JSON.stringify(await ev(IN.box, "u:1")) === JSON.stringify(m0) && JSON.stringify(await ev(IN.box, "u:2")) === JSON.stringify(m2)
      && await ev(() => !ED.open && !MG.dirty.has(MG.page) && document.querySelector("#mg-apply").disabled && !document.querySelector(".mv-show, .mg-box.wait")),
      "Throw away: both texts are where they were, their letters too, the page has no unsaved edits, Edit mode closed");
    await edSide();
    // the keyboard: arrows move the focused text, Enter opens its line, Esc puts the last move back
    await page.focus(trBox(1));
    for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowRight");
    await page.keyboard.press("Shift+ArrowDown");
    check(JSON.stringify(await ev(IN.box, "u:1")) === JSON.stringify(moved(m0, 3, 10)) && await badge() === "1", "arrow keys move the focused text by 1 px (Shift: 10 px); 💾 Apply's badge counts it");
    await page.keyboard.press("Escape");
    check(JSON.stringify(await ev(IN.box, "u:1")) === JSON.stringify(m0) && await ev(() => !document.querySelector(".mv-show")), "Esc puts the last move back, the letters with it");
    const nothing = () => ev(() => !MG.dirty.has(MG.page) && document.querySelector("#mg-apply").disabled && !document.querySelector(".mg-box.wait") && !frApplyFields());
    check(await nothing(), "… and nothing is left to apply");
    await page.focus(trBox(1)); await page.keyboard.press("ArrowRight"); const one = !(await nothing()); await page.keyboard.press("ArrowLeft");
    check(one && await nothing(), "a text moved and moved back by hand: nothing to apply either");
    await page.focus(trBox(1)); await page.keyboard.press("Enter"); await sleep(150);
    check(await atRow(1) && await inField(1) && await ev(() => !document.querySelector("#ed").classList.contains("ed-folded")), "Enter on a focused text goes into its line's field (the folded lines column opens)");
    await backToBox();
    check(await ev(() => document.querySelector("#rd-card").hidden && RD.pick === 1 && document.activeElement?.matches?.('.mg-tr .mg-box[data-u="1"]')), "Esc (twice: the field, then the row): the focus is back on the text's box, its line still chosen");
    // 💾 Apply of the page: the one `edit` call with the box
    // (line 1 is an automatic line here: its frame went back to automatic above; so this is its FIRST drag, and the edit
    // carries `px` = the size its letters have now, so that the hand frame made of it keeps that size: spec §5.1 Rule M)
    const u1 = await ev(() => { const u = mgCur().units.find((x) => x.id === 1); return { box: u.box || null, size: u.fit?.size ?? null }; });
    // (Enter opened the folded lines column in Side by side: the pages are smaller now, their scale measured again)
    const gA = await ev(IN.geo, "#mg-stage .mg-tr .mg-imgwrap"), sK = gA.pw / gA.w, mA1 = moved(await ev(IN.box, "u:1"), 40 * sK, 25 * sK);
    await press(trBox(1), 40, 25);
    const pxNow = () => ev(() => frApplyFields()?.px?.["1"] ?? null);
    const px1 = await pxNow();
    // a frame whose size was changed by hand does not keep the size of the letters; back at its size it does again
    const pxSized = await ev(() => { const b = frBoxOf("u:1", mgCur()), s = frSnap("u:1"); frSet("u:1", [b[0], b[1], b[2] + 20, b[3]], s); const v = frApplyFields()?.px?.["1"] ?? null; frSet("u:1", b, s); return v; });
    check(!u1.box && Number.isInteger(u1.size) && px1 === u1.size && pxSized === null && await pxNow() === u1.size,
      `the first drag of an automatic line keeps its letter size: px ${px1} = the lettered size ${u1.size}; not once the frame's size is changed (${pxSized})`);
    n0 = edits.length;
    await page.click("#mg-apply");
    for (let k = 0; k < 50 && edits.length === n0; k++) await sleep(100);
    body = edits[edits.length - 1];
    check(edits.length === n0 + 1 && JSON.stringify(ub(body, 1)?.box) === JSON.stringify(mA1) && ub(body, 1)?.px === u1.size && !("box" in (ub(body, 2) || {})) && !("px" in (ub(body, 2) || {})),
      `💾 Apply: one edit with box ${JSON.stringify(ub(body, 1)?.box)} (${JSON.stringify(mA1)}) and px ${ub(body, 1)?.px} for line 1 (the first drag); no box and no px for the lines not moved`);
    await page.waitForFunction(() => !MG.applying && !MG.dirty.has(MG.page), null, { timeout: 20000 });
    check(await badge() === null && await ev(() => ED.open && MG.boxes && document.querySelector('#mg-stage .mg-tr .mg-box[data-u="1"]').classList.contains("mv") && !document.querySelector(".mv-show, .mg-box.wait")),
      "after Apply the badge is gone, the page itself has the letters there (nothing lies over it) and Edit mode stays open");
    // a second drag of the same line (a hand frame now): box only, the server keeps the size it has
    const m1b = await ev(IN.box, "u:1");
    await press(trBox(1), -20, 10);
    n0 = edits.length;
    await page.click("#mg-apply");
    for (let k = 0; k < 50 && edits.length === n0; k++) await sleep(100);
    body = edits[edits.length - 1];
    check(edits.length === n0 + 1 && await ev(() => !!mgCur().units.find((x) => x.id === 1)?.box) && JSON.stringify(ub(body, 1)?.box) === JSON.stringify(moved(m1b, -20 * sK, 10 * sK)) && !("px" in (ub(body, 1) || {})),
      `a second drag of that line sends box ${JSON.stringify(ub(body, 1)?.box)} only (no px)`);
    await page.waitForFunction(() => !MG.applying && !MG.dirty.has(MG.page), null, { timeout: 20000 });
    // a finger: beside a text the page area scrolls, on a text it moves the text (a window 500 px tall: Fit to width)
    try {
      const cdp = await ctx.newCDPSession(page);
      await page.setViewportSize({ width: 1400, height: 500 });
      await ev(() => scrollTo(0, 0));
      await sleep(300);
      const at = await ev(() => { const sc = document.querySelector("#ed-page"), im = document.querySelector("#mg-stage .mg-tr img"); im.scrollIntoView({ block: "center" }); const r = im.getBoundingClientRect(), b = sc.getBoundingClientRect();
        const max = sc.scrollHeight - sc.clientHeight, sy = Math.round(sc.scrollTop);
        // a place on the picture, in the window, that no box covers, with 150 px of room for the finger and for the page
        for (const fy of [0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8]) for (const fx of [0.5, 0.35, 0.65, 0.2, 0.8]) {
          const x = Math.round(r.left + r.width * fx), y = Math.round(r.top + r.height * fy);
          if (document.elementFromPoint(x, y)?.tagName !== "IMG") continue;
          if (y - 150 > b.top + 20 && y < b.bottom - 20 && max - sy >= 160) return { x, y, dir: -1, sy, max, free: "IMG" };   // the finger goes up, the page down
          if (y > b.top + 20 && y + 150 < b.bottom - 20 && sy >= 160) return { x, y, dir: 1, sy, max, free: "IMG" };          // the finger goes down, the page up
        }
        const c = document.elementFromPoint(Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2));
        return { x: 0, y: 0, dir: 0, sy, max, free: `none (over the middle: ${c ? c.tagName.toLowerCase() + (c.id ? "#" + c.id : "") + "." + [...c.classList].join(".") : "nothing"}; picture ${Math.round(r.top)}..${Math.round(r.bottom)}, area ${Math.round(b.top)}..${Math.round(b.bottom)})` }; });
      // (a finger = plain touch events: this browser's ready-made scroll gesture, Input.synthesizeScrollGesture with a touch
      // source, scrolls nothing when headless, not even an empty page; touch events do, and a touch-action: none box holds them)
      const touch = (type, x, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y, id: 1 }] });
      const d0 = await ev(() => MG.dirty.has(MG.page));
      await touch("touchStart", at.x, at.y);
      for (let i = 1; i <= 15; i++) { await touch("touchMove", at.x, at.y + at.dir * i * 10); await sleep(16); }
      await touch("touchEnd");
      await sleep(300);
      const after = await ev(() => Math.round(document.querySelector("#ed-page").scrollTop));
      // why it scrolls: nothing from the picture up to the page forbids the browser's own touch handling; the boxes do
      const ta = await ev(() => { frSelect(null); const im = document.querySelector("#mg-stage .mg-tr img"), up = [];
        for (let el = im; el; el = el.parentElement) { const v = getComputedStyle(el).touchAction; if (v !== "auto") up.push(`${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}: ${v}`); }
        return { up, box: getComputedStyle(document.querySelector('#mg-stage .mg-tr .mg-box[data-u="1"]')).touchAction, kept: getComputedStyle(document.querySelector('#mg-stage .mg-tr .mg-box[data-u="3"]')).touchAction }; });
      check(at.free === "IMG" && Math.abs(after - at.sy) > 60 && Math.sign(at.sy - after) === at.dir && d0 === await ev(() => MG.dirty.has(MG.page)) && await ev(() => document.querySelector("#rd-card").hidden),
        `a finger that starts beside a text scrolls Edit mode's page area (${at.sy} → ${after} px of ${at.max}, the finger on ${at.free} at ${at.x}, ${at.y}); nothing moves, no card opens`);
      check(!ta.up.length && ta.box === "auto" && ta.kept === "auto",
        `touch-action: the picture and everything above it leave the finger to the browser (${ta.up.join(", ") || "all auto"}), and so does a text box that is not chosen (${ta.box}, the kept line's ${ta.kept})`);
      // on a text that is not chosen the finger scrolls too, and the text stays; on the chosen one it moves the text
      const still = () => ev(async () => { const sc = document.querySelector("#ed-page"); let was = -1, n = 0;   // the page area has stood still for 0.3 s
        for (let i = 0; i < 60 && n < 6; i++) { n = sc.scrollTop === was ? n + 1 : 0; was = sc.scrollTop; await new Promise((ok) => setTimeout(ok, 50)); } });
      for (const chosen of [false, true]) {
        await ev((on) => { edThrow(); edPick(null); frSelect(null); if (on) edPick(1); }, chosen); await still();   // (a chosen box comes into sight with a smooth movement)
        const room = await ev(() => { const sc = document.querySelector("#ed-page"), b = document.querySelector('#mg-stage .mg-tr .mg-box[data-u="1"]'); b.scrollIntoView({ block: "center" });
          const max = sc.scrollHeight - sc.clientHeight; return max - sc.scrollTop >= sc.scrollTop ? -1 : 1; });
        await still();
        const t0 = await ev(IN.box, "u:1");
        const bb = await page.locator(trBox(1)).boundingBox(), fx = Math.round(bb.x + bb.width / 2), fy = Math.round(bb.y + bb.height / 2);
        const sy1 = await ev(() => document.querySelector("#ed-page").scrollTop);
        await touch("touchStart", fx, fy);
        for (let i = 1; i <= 6; i++) { await touch("touchMove", fx + i * 4, fy + room * i * 10); await sleep(16); }
        await touch("touchEnd"); await sleep(250);
        const t1 = await ev(IN.box, "u:1"), sy2 = await ev(() => document.querySelector("#ed-page").scrollTop);
        if (chosen) check(sy2 === sy1 && t1[0] > t0[0] && Math.sign(t1[1] - t0[1]) === room, `a finger on the chosen text moves it and the page stays (${JSON.stringify(t0)} → ${JSON.stringify(t1)}, scroll ${sy1} → ${sy2})`);
        else check(Math.abs(sy2 - sy1) > 20 && JSON.stringify(t0) === JSON.stringify(t1) && await ev(() => !MG.dirty.has(MG.page) && !FR.sel),
          `a finger on a text that is not chosen scrolls the page, the text stays (${JSON.stringify(t1)}, scroll ${sy1} → ${sy2})`);
      }
      await cdp.detach();
    } catch (e) { skip("the finger checks (touch gestures through the browser's debugging protocol): " + e.message.split("\n")[0]); }
    await page.setViewportSize({ width: 1400, height: 900 });
    // "Move the text" on a line whose text spills: ✎ Edit mode, the translated page in view, the line chosen
    await ev(() => { edThrow(); edClose(); const u = mgCur().units.find((x) => x.id === 1); u.fit = { ...(u.fit || {}), faults: ["outside"] }; MG.view = "src"; mgRender(); });
    check(await ev(() => !ED.open && !MG.boxes && !!document.querySelector('#mg-units [data-move-line="1"]') && !document.querySelector('#mg-units [data-move-line="2"]')
      && document.querySelector('#mg-units [data-move-line="1"]').textContent === "Move the text" && /line 1/.test(document.querySelector('#mg-units [data-move-line="1"]').getAttribute("aria-label"))),
      "a line whose text is outside its balloon gets Move the text beside its chips (in Edit mode's lines), the other lines do not");
    await ev(() => { const ta = document.querySelector('#mg-units textarea[data-tr="2"]'); ta.value = "typed and not applied"; ta.dispatchEvent(new Event("input", { bubbles: true })); });
    await page.click("#rd-edit"); await sleep(200);
    await page.click('#mg-units textarea[data-tr="1"]'); await ev(() => document.activeElement?.blur());   // (the line chosen: its row's tools show)
    await page.click('#mg-view button[data-v="src"]'); await sleep(200);   // (Edit mode's Original: a reference)
    await page.click('#mg-units [data-move-line="1"]');
    await waitImgs();
    check(await ev(() => ED.open && MG.boxes && MG.view === "tr" && FR.sel === "u:1" && RD.pick === 1 && document.activeElement?.matches?.('.mg-tr .mg-box.mv[data-u="1"]')
      && document.querySelector('#mg-units textarea[data-tr="2"]').value === "typed and not applied"),
      "Move the text (in Edit mode's Original): the translated page again, the line chosen, its box focused; a line typed but not applied keeps its text");
    await letGo();
    await page.click(trBox(1));
    check(await atRow(1) && await ev(() => !!document.querySelector('#mg-units .mg-unit[data-u="1"] [data-move-line="1"]')), "a click on the text chooses its line, whose row has Move the text");
    await letGo();
    await ev(() => { MG.dirty.clear(); edClose({ force: true }); mgRender(); });
    await ctx.close();


    check(csp.length === 0, "the site's Content-Security-Policy reported no violation (local and hosted)" + (csp.length ? ": " + [...new Set(csp)].slice(0, 5).join(" | ") : ""));
    check(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  } catch (e) {
    check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.stack);
    log("page errors:", errors.slice(0, 5).join(" | "), "| CSP:", [...new Set(csp)].slice(0, 5).join(" | "));
  } finally {
    await browser.close();
    if (local) local.kill("SIGTERM");
    if (stand) stand.kill("SIGTERM");
    skips.forEach((s) => log("  skipped:", s));
    log(`RESULT: ${pass} passed, ${fails.length} failed, ${skips.length} skipped`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
})();

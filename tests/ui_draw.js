// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the 🎨 drawing editor (web/draw.js, draw_worker.mjs, draw_i18n.js, draw.css; spec: page drawing edits
// §1, §2, §4) against the local app: the real server (tests/e2e/stand_in_server.py: the stand-in worker and translator
// model, no model, no GPU) and its drawing routes (transapp/draw.py), with one made-up page drawn here (white paper, a
// closed box with a line and a grey square in it, a second box with a 3 px opening in its border).
// Checked: a fill stays inside a closed area; a 3 px opening leaks at gap 0 and holds at gap 2; "keep the lines" vs
// "cover"; brush; both erasers; a frame shape from a panel, a corner drag, Del; undo / redo across the tools and more than
// 30 steps; 💾 Save -> reload -> the same pixels (hashes of every layer); a drawing saved from somewhere else meanwhile
// (both answers); 🗑; the layers over the viewer's page and in the 📖 reader; English, Japanese, Korean; keyboard reach,
// Esc and the focus going back; a 390 px wide window (screenshot); a detail whose line id / kind hold markup injects
// nothing; the site's Content-Security-Policy (web/_headers) reports no violation, and it allows the module Worker.
// Usage: node tests/ui_draw.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_DRAW_SHOTS=<folder> saves the screenshots)
const fs = require("fs");
const os = require("os");
const net = require("net");
const vm = require("vm");
const path = require("path");
const { spawn, spawnSync } = require("child_process");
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
const SHOTS = process.env.UI_DRAW_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const J = (o) => JSON.stringify(o);

const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
function startLocal(py, port, data) {
  const p = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", "0"],
    { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
  p.stdout.on("data", () => {}); p.stderr.on("data", (d) => { if (process.env.UI_DRAW_VERBOSE) process.stderr.write("[local] " + d); });
  return p;
}
const CSP0 = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim();

// ---------------------------------------------------------------- the made-up page (800 × 1100)
const W = 800, H = 1100;
const BOX_A = [100, 450, 380, 700], BOX_B = [420, 450, 700, 700], GREY = [140, 600, 220, 680], BORDER = 6;
function makePage(core) {
  const pic = core.newLayer(W, H), d = pic.data;
  const rect = (x0, y0, x1, y1, v) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const i = (y * W + x) * 4; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; } };
  rect(0, 0, W, H, 255);
  for (const [x0, y0, x1, y1] of [BOX_A, BOX_B]) {
    rect(x0, y0, x1, y0 + BORDER, 0); rect(x0, y1 - BORDER, x1, y1, 0); rect(x0, y0, x0 + BORDER, y1, 0); rect(x1 - BORDER, y0, x1, y1, 0);
  }
  rect(560, BOX_B[1], 563, BOX_B[1] + BORDER, 255);   // a 3 px opening in box B's top border
  rect(150, 560, 330, 564, 0);                         // a line inside box A
  rect(...GREY, 200);                                  // a light grey square inside box A
  return Buffer.from(core.encodePNG(pic));
}

(async () => {
  const browser = await chromium.launch();
  let local = null;
  const errors = [], csp = [];
  try {
    // ---- the words and the policy
    const WD = new vm.Script(fs.readFileSync(path.join(REPO, "web", "draw_i18n.js"), "utf8") + "\n;DRAW_I18N").runInNewContext({ document: {} });
    const keys = (l) => Object.keys(WD[l]).sort().join("|");
    check(Object.keys(WD).join() === "en,ja,ko" && ["ja", "ko"].every((l) => keys(l) === keys("en")) && Object.keys(WD.en).length >= 60,
      `web/draw_i18n.js: English, Japanese, Korean in that order, the same ${Object.keys(WD.en).length} keys in all three`);
    const words = Object.values(WD).flatMap((L) => Object.values(L)).join(" ");
    const code = ["draw.js", "draw_worker.mjs", "draw.css", "draw_i18n.js"].map((f) => fs.readFileSync(path.join(REPO, "web", f), "utf8")).join("\n")
      .replace(new RegExp("</?s" + "vg\\b[^>]*>", "g"), "");   // (the buttons' icons are drawn with that tag: it names no feature)
    // the held words (spec: nothing of what was held back may be named or implied), written in pieces so this file names none
    const HELD = new RegExp(["tra" + "c(e|ing)", "vec" + "tor", "s" + "vg", "gene" + "rat", "coming soon", "soon", "ベク" + "ター", "トレ" + "ース", "벡" + "터", "트레" + "이스", "생" + "성"].join("|"), "i");
    check(!HELD.test(words + code), "none of the held words in the editor's words or code, no \"coming soon\"");
    check(/worker-src 'self'/.test(CSP0) && /form-action '(none|self)'/.test(CSP0) && /script-src 'self';/.test(CSP0), "the page's Content-Security-Policy: worker-src 'self' (the drawing engine's module Worker), form-action restricted ('none': no form posts at all), script-src 'self'");

    const py = appPython();
    if (!py) { skip("the local app (no Python 3.11+ with aiohttp and Pillow found; set TRANSAPP_PYTHON): the page checks need its drawing routes"); return; }
    const core = await import(path.join(REPO, "mcp", "draw_core.mjs"));
    const PIC = makePage(core);
    const port = await freePort();
    const data = scratchDir("ui_draw_");
    local = startLocal(py, port, data);
    const BASE = `http://127.0.0.1:${port}`;
    for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    const CSP_L = CSP0.replace(/\{\{[A-Z_]+\}\}/g, "").replace(/;\s*upgrade-insecure-requests/, "");
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 950 }, locale: "en-US" });
    await ctx.route(BASE + "/", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP_L } }); });
    // the engine runs under the same policy (a worker takes the policy of its own script's answer)
    await ctx.route(BASE + "/static/draw_worker.mjs", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-type": "text/javascript; charset=utf-8", "content-security-policy": CSP_L } }); });
    await ctx.exposeBinding("__cspSeen", (src, v) => { csp.push(v); });
    await ctx.addInitScript(() => document.addEventListener("securitypolicyviolation", (e) => window.__cspSeen(e.violatedDirective + " " + e.blockedURI)));
    const page = await ctx.newPage();
    let dialogs = [], answer = true;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (d) => { dialogs.push(d.message()); if (answer) d.accept(); else d.dismiss(); });
    const ev = (f, a) => page.evaluate(f, a);
    await page.goto(BASE + "/");
    await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof drRender === "function", null, { timeout: 20000 });
    await ev(async (b64) => {
      const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), fd = new FormData();
      fd.append("urls", ""); fd.append("title", "ZZ drawing test project"); fd.append("options", JSON.stringify(mgFormOptions()));
      fd.append("pages", new File([bin], "001.png", { type: "image/png" }), "001.png");
      const r = await apiUpload("/api/projects", fd);
      await mgLoad(); await mgOpen(r.id);
    }, PIC.toString("base64"));
    await page.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages[0]?.done, null, { timeout: 60000 });
    const jid = await ev(() => MG.job.id);
    check(await ev(() => "draw" in MG.job.pages[0] && MG.job.pages[0].draw === 0), "the project detail gives each page's drawing rev (draw: 0 = none)");
    await ev(() => { MG.view = "tr"; mgRender(); });
    // the page's panels (the stand-in reader finds only the whole page): two of them, as a reader finds them
    await ev(({ a, b }) => { mgCur().panels = [a, b]; }, { a: BOX_A, b: BOX_B });
    check(await ev(() => { const b = document.querySelector("#dr-open"); return !!b && !b.disabled && b.textContent === "Draw" && !ED.open && !b.getClientRects().length; }),
      "🎨 Draw is ✎ Edit mode's (not on the project page, which only reads), on for a lettered page");

    // ---- one Draw button only, on ✎ Edit mode's rail (none under the page)
    await ev(() => scrollTo(0, 0));
    await page.click("#rd-edit"); await sleep(300);
    check(await ev(() => MG.boxes && !document.querySelector("#dr-open2") && !document.querySelector("#rd-edit").nextElementSibling?.matches?.("button[id^=dr-]")
      && document.querySelectorAll('button[id^="dr-open"]').length === 1),
      "✎ Edit mode: one Draw button only, on its rail (none under the page beside ✎ Edit mode)");
    await ev(() => document.querySelector("#dr-open").scrollIntoView({ block: "center" })); await sleep(400);
    await page.click("#dr-open");
    await page.waitForFunction(() => DR.open && DR.ed?.ready && document.querySelector("#dr-stage .dr-page")?.complete, null, { timeout: 20000 });
    await ev(() => DR.queue);
    check(await ev(() => OV.open === "dr-ed"), "Draw opens the drawing editor");
    await page.keyboard.press("Escape");
    check(await ev(() => !DR.open && document.activeElement === document.querySelector("#dr-open")), "Esc closes the editor; the focus goes back to the Draw button that opened it");
    await page.click("#ed-close"); await sleep(200);
    await ev(() => scrollTo(0, 0)); await sleep(200);
    check(await ev(() => !ED.open && !MG.boxes && !document.querySelector("#dr-open").getClientRects().length), "✎ Edit mode closed: Draw is not on the page");
    // a phone: Draw is on ✎ Edit mode's tool row at the top (the window lies over the tab bar): in sight at once
    await page.setViewportSize({ width: 390, height: 844 }); await sleep(300);
    await ev(() => { rdEditSet(false); scrollTo(0, 0); rdEditSet(true); }); await sleep(500);
    const onTop = await ev(() => { const r = document.querySelector("#dr-open").getBoundingClientRect(), t = document.querySelector("#ed-tools").getBoundingClientRect();
      const row = document.querySelector("#dr-open").closest("#ed-tools, .ed-tools, .ed-rail") || document.querySelector("#ed-tools");
      return { on: r.width > 0 && r.top >= t.top - 1 && r.bottom <= t.bottom + 1, top: Math.round(r.top), left: Math.round(r.left), right: Math.round(r.right), vw: innerWidth,
        row: row ? [row.id || row.className, row.scrollWidth, row.clientWidth] : null, boxes: MG.boxes, ctl: !$("#dr-ctl")?.hidden, dis: document.querySelector("#dr-open").disabled }; });
    check(onTop.on && !onTop.dis, `a phone, ✎ Edit mode: Draw on the tool row at the top, in sight (${JSON.stringify(onTop)})`);
    await ev(() => { rdEditSet(false); scrollTo(0, 0); });
    await page.setViewportSize({ width: 1400, height: 950 }); await sleep(300);

    // ---- open: the box takes the focus, the engine runs in a module Worker
    const open = async () => {
      if (!(await ev(() => ED.open))) { await page.click("#rd-edit"); await page.waitForFunction(() => ED.open); }   // (Draw: ✎ Edit mode's rail)
      await page.click("#dr-open");
      await page.waitForFunction(() => DR.open && DR.ed?.ready && document.querySelector("#dr-stage .dr-page")?.complete, null, { timeout: 20000 });
      await ev(() => DR.queue);
    };
    // ---- Draw takes the place of ✎ Edit mode's tools: the page keeps its exact size and place, and the stage lies on it
    const rectOf = (sel) => ev((q) => { const r = document.querySelector(q).getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map((v) => Math.round(v * 100) / 100); }, sel);
    const TRPIC = "#mg-stage .mg-tr img[data-dr]", sameR = (a, b) => a.every((v, i) => Math.abs(v - b[i]) <= 0.5);
    if (!(await ev(() => ED.open))) { await page.click("#rd-edit"); await page.waitForFunction(() => ED.open); }
    for (const [w, h] of [[1440, 900], [1920, 1080], [390, 844]]) {
      await page.setViewportSize({ width: w, height: h }); await sleep(250);
      for (const [v, fit] of w < 760 ? [["tr", "page"]] : [["tr", "page"], ["tr", "width"], ["side", "page"], ["side", "width"]]) {
        await ev(([a, b]) => { edView(a); rdFitSet(b); }, [v, fit]); await sleep(150);
        await ev(() => { document.querySelector("#ed-page").scrollTop = 120; }); await sleep(80);
        const was = await rectOf(TRPIC), top = await rectOf("#ed-top");
        await open();
        const on = await rectOf(TRPIC), st = await rectOf("#dr-stage"), top2 = await rectOf("#ed-top");
        const rail = await ev(() => { const b = document.querySelector("#dr-close").getBoundingClientRect(); return { old: getComputedStyle(document.querySelector("#ed-tools")).display, done: document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2)?.closest("button")?.id }; });
        // the page area and the stage scroll as one, both ways
        const roll = await ev(async () => { const pa = document.querySelector("#ed-page"), sc = document.querySelector("#dr-scroll"), im = () => document.querySelector("#mg-stage .mg-tr img[data-dr]").getBoundingClientRect().top - document.querySelector("#dr-stage").getBoundingClientRect().top;
          const wait = async () => { for (let k = 0; k < 40; k++) { await new Promise((r) => setTimeout(r, 50)); if (Math.abs(im()) <= 0.6) return; } }, o = []; sc.scrollTop = 40; await wait(); o.push(im()); pa.scrollTop = 90; await wait(); o.push(im()); return o.map((x) => Math.round(x * 100) / 100); });
        await page.click("#dr-close"); await sleep(80);
        await ev(() => { document.querySelector("#ed-page").scrollTop = 120; }); await sleep(80);
        const off = await rectOf(TRPIC);
        check(sameR(was, on) && sameR(on, st) && sameR(was, off) && sameR(top, top2) && rail.old === "none" && rail.done === "dr-close" && roll.every((x) => Math.abs(x) <= 0.6),
          `${w} x ${h}, ${v}, ${fit}: Draw on and off, the page stays where it is (${J(was)} / ${J(on)}), the stage on it ${J(st)}, also when scrolled ${J(roll)}; row 1 the same; Done drawing in sight (${J(rail)})`);
      }
    }
    await page.setViewportSize({ width: 1400, height: 950 }); await ev(() => { edView("tr"); rdFitSet("page"); }); await sleep(250);
    // the options stand in a panel; a press on the page with the panel over it puts it away first (they come back with the tool)
    const opts = () => ev(() => { if (!DR.pop) drPop(true, DR.tool); });
    const away = () => ev(() => { if (DR.pop && DR.tool !== "frames") drPop(false); });
    await open();
    check(await ev(() => document.querySelector("#dr-ed").contains(document.activeElement) && OV.open === "dr-ed"), "Draw opens: the focus goes into its tools");
    const pops = [];
    pops.push(await ev(() => DR.pop));
    await page.click('#dr-tools [data-tool="brush"]'); pops.push(await ev(() => DR.pop && !!document.querySelector("#dr-pop #dr-size").getClientRects().length));
    await page.click('#dr-tools [data-tool="brush"]'); pops.push(await ev(() => DR.pop));
    await page.click("#dr-sz"); pops.push(await ev(() => DR.pop && document.activeElement.id === "dr-size"));
    await page.keyboard.press("Escape"); pops.push(await ev(() => DR.pop || !DR.open));
    await page.click("#dr-col"); pops.push(await ev(() => DR.pop && document.activeElement.matches(".dr-sw, #dr-color")));
    await page.click("#dr-col"); pops.push(await ev(() => DR.pop));
    await page.click('#dr-tools [data-tool="fill"]'); await page.click('#dr-tools [data-tool="pan"]'); pops.push(await ev(() => DR.pop));
    check(J(pops) === J([false, true, false, true, false, true, false, false]),
      `the options: closed at first; a tool opens them, pressed again it closes them; Size and Colour open at their field; Esc closes them and Draw stays; Scroll has none (${J(pops)})`);
    await page.click('#dr-tools [data-tool="fill"]'); await away();
    check(await ev(async () => (await drEngine()).kind === "worker"), "the core runs in a module Web Worker (the policy's worker-src 'self')");
    const info = (at) => ev((a) => drCall("info", { at: a }), at || null);
    const H0 = (await info()).hash;
    // a page pixel -> the screen
    const scr = (x, y) => ev(([px, py]) => { const r = document.querySelector("#dr-stage").getBoundingClientRect(); return [r.left + ((px + 0.5) * r.width) / DR.ed.w, r.top + ((py + 0.5) * r.height) / DR.ed.h]; }, [x, y]);
    const clickAt = async (x, y) => { await away(); const [sx, sy] = await scr(x, y); await page.mouse.click(sx, sy); await ev(() => DR.queue); };
    const dragAt = async (pts) => {
      await away();
      const s = []; for (const [x, y] of pts) s.push(await scr(x, y));
      await page.mouse.move(...s[0]); await page.mouse.down();
      for (const p of s.slice(1)) await page.mouse.move(p[0], p[1], { steps: 6 });
      await page.mouse.up(); await ev(() => DR.queue);
    };
    const setRange = (sel, v) => ev(([s, x]) => { const el = document.querySelector(s); el.value = String(x); el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true })); }, [sel, v]);
    const status = () => ev(() => document.querySelector("#dr-status").textContent);
    const RED = [224, 82, 74];

    // ---- 🪣 fill inside a closed area (a click with the mouse)
    await clickAt(200, 500);
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "draw_fill.png") });
    // what the screen shows (a 1 px screenshot) at a filled place, on the line and outside the box
    const seen = async (x, y) => { const [sx, sy] = await scr(x, y); const p = core.decodePNG(await page.screenshot({ clip: { x: Math.floor(sx), y: Math.floor(sy), width: 1, height: 1 } })); return Array.from(p.data.slice(0, 3)); };
    const near = (a, b) => a.every((v, i) => Math.abs(v - b[i]) <= 3);
    // the line (page rows 560 - 563) is drawn at about half size: the darkest of its four rows on the screen is the one
    // wholly on the line (one fixed row can land on a blended edge when the bar above changes the page's size)
    const sFill = await seen(200, 500), sOut = await seen(60, 500);
    let sLine = null;
    for (const y of [560, 561, 562, 563]) { const s = await seen(240, y); if (!sLine || s[0] + s[1] + s[2] < sLine[0] + sLine[1] + sLine[2]) sLine = s; }
    check(near(sFill, RED) && near(sOut, [255, 255, 255]) && near(sLine, [0, 0, 0]), `the screen shows it: ${J(sFill)} in the box, ${J(sOut)} outside, ${J(sLine)} on the line`);
    let a = await info([200, 500]), out1 = await info([90, 500]), mid = await info([400, 500]), line = await info([240, 561]);
    check(J(a.at.mul) === J([...RED, 255]) && a.at.top[3] === 0 && J(a.at.comp.slice(0, 3)) === J(RED) && out1.at.mul[3] === 0 && mid.at.mul[3] === 0
      && J(line.at.comp.slice(0, 3)) === J([0, 0, 0]) && /Filled/.test(await status()) && await ev(() => MG.dirty.has(MG.page)),
      "🪣 a click inside the closed box fills it (keep the lines: into mul), nothing outside it; the line inside stays black; the page has unsaved edits");

    // ---- gap tolerance: the 3 px opening leaks at gap 0 and holds at gap 2
    await setRange("#dr-gap", 0);
    const fill = (x, y) => ev(([px, py]) => drQ(() => drFill(px, py)), [x, y]);
    let r0 = await fill(560, 600);
    const far0 = await info([760, 300]);
    check(r0.leaked && far0.at.mul[3] === 255 && (await status()) === "This filled almost the whole page: undo, or raise the gap tolerance." && await ev(() => document.querySelector("#dr-status").classList.contains("warn")),
      `gap 0: the fill in box B runs out through the 3 px opening (${r0.area} px, leaked) and the leak warning shows`);
    await page.keyboard.press("Control+z"); await ev(() => DR.queue);
    check((await info([760, 300])).at.mul[3] === 0, "Ctrl+Z takes the leaked fill back");
    await setRange("#dr-gap", 2);
    let r2 = await fill(560, 600);
    const inB = (b) => b[0] >= BOX_B[0] && b[1] >= BOX_B[1] && b[2] <= BOX_B[2] && b[3] <= BOX_B[3];
    check(!r2.leaked && inB(r2.bbox) && (await info([760, 300])).at.mul[3] === 0 && (await info([561, 440])).at.mul[3] === 0 && (await info([560, 600])).at.mul[3] === 255,
      `gap 2: the same fill holds inside box B (${r2.area} px, box ${J(r2.bbox)})`);

    // ---- keep the lines vs cover (on the light grey square: multiply keeps its grey, cover paints over it)
    await fill(180, 640);
    const keepC = await info([180, 640]);
    const mulx = (p, c) => Math.floor((p * c * 255 + 32512) / 65025);
    await page.keyboard.press("Control+z"); await ev(() => DR.queue);
    await opts(); await page.check('input[name="dr-mode"][value="cover"]');
    await fill(180, 640);
    const covC = await info([180, 640]);
    check(J(keepC.at.comp.slice(0, 3)) === J(RED.map((c) => mulx(200, c))) && keepC.at.mul[3] === 255 && J(covC.at.comp.slice(0, 3)) === J(RED) && covC.at.top[3] === 255 && covC.at.mul[3] === 0,
      `keep the lines: grey × colour = ${J(keepC.at.comp.slice(0, 3))} (mul); cover: the colour itself ${J(covC.at.comp.slice(0, 3))} (top)`);
    await opts(); await page.check('input[name="dr-mode"][value="keep"]');

    // ---- 🖌 brush, 🧽 eraser (my edits only / to paper)
    await page.click('#dr-tools [data-tool="brush"]');
    await opts(); await page.click('#dr-opts .dr-sw[data-c="#3b82f6"]');
    await setRange("#dr-size", 10);
    await dragAt([[450, 800], [550, 800], [650, 800]]);
    const br = await info([550, 800]);
    check(J(br.at.top) === J([59, 130, 246, 255]) && J(br.at.comp.slice(0, 3)) === J([59, 130, 246]), "🖌 a brush stroke paints the colour into top");
    await page.click('#dr-tools [data-tool="eraser"]');
    await opts(); await page.check('input[name="dr-ekind"][value="edits"]');
    await setRange("#dr-esize", 30);
    await dragAt([[500, 800], [520, 800]]);
    const e1 = await info([510, 800]);
    check(e1.at.top[3] === 0 && e1.at.mul[3] === 0 && J(e1.at.comp.slice(0, 3)) === J([255, 255, 255]) && (await info([600, 800])).at.top[3] === 255,
      "🧽 my edits only: the brush is gone there and the page shows through; the rest of the stroke stays");
    await opts(); await page.check('input[name="dr-ekind"][value="paper"]');
    await setRange("#dr-esize", 20);
    await dragAt([[103, 520], [103, 540]]);
    const e2 = await info([102, 530]);
    check(J(e2.at.comp.slice(0, 3)) === J([255, 255, 255]) && e2.at.top[3] === 255 && J(e2.at.top.slice(0, 3)) === J([255, 255, 255]) && e2.at.mul[3] === 0,
      "🧽 to paper: the page's own black border is covered with paper white there, my fill under it removed");

    // ---- the rail: names, sizes; the size in use; row 1's Undo and Redo take the strokes first
    check(await ev(() => {
      const all = [...document.querySelectorAll("#dr-bar button")].filter((b) => b.getClientRects().length);
      return all.every((b) => (b.getAttribute("aria-label") || b.textContent).trim() && b.offsetWidth >= 24 && b.offsetHeight >= 24) && document.querySelectorAll("#dr-tools [data-tool]").length === 5
        && all[all.length - 1].id === "dr-close" && all[all.length - 1].textContent === "Done drawing" && !document.querySelector("#tp-pill");
    }), "the rail: five tools, every button has a name and is at least 24 px, Done drawing is the last one; no floating pill");
    await page.click('#dr-tools [data-tool="brush"]');
    await setRange("#dr-size", 14);
    check(await ev(() => DR.size === 14 && document.querySelector("#dr-sz b").textContent === "14" && document.querySelector("#dr-sz").getAttribute("aria-label") === "Size 14 px"), "the size set in the options stands on the rail");
    await dragAt([[700, 1000], [760, 1000]]);
    const pb = (await info([730, 1000])).at.top[3];
    await page.click("#hi-undo"); await ev(() => DR.queue);
    const pu = (await info([730, 1000])).at.top[3];
    await page.click("#hi-redo"); await ev(() => DR.queue);
    const pr = (await info([730, 1000])).at.top[3];
    check(pb === 255 && pu === 0 && pr === 255 && dialogs.length === 0 && await ev(() => document.querySelector("#dr-undo").hidden), `row 1's Undo takes the stroke back and its Redo brings it again, nothing is asked (alpha ${pb} → ${pu} → ${pr}); the rail has no second pair`);
    await page.click("#hi-undo"); await ev(() => DR.queue);
    // the options over the page: the first stroke puts them away; and a finished stroke leaves the tool as it is
    await opts();
    const over = await ev(() => { const a = document.querySelector("#dr-pop").getBoundingClientRect(), b = document.querySelector("#dr-stage").getBoundingClientRect(); return a.right > b.left; });
    { const [sx, sy] = await scr(730, 1050); await page.mouse.click(sx, sy); await ev(() => DR.queue); }
    check(over && await ev(() => !DR.pop && DR.tool === "brush"), "the options lie over the page: the first stroke puts them away");
    await page.click("#hi-undo"); await ev(() => DR.queue);
    await page.click('#dr-tools [data-tool="eraser"]');
    check(await ev(() => DR.tool === "eraser" && document.querySelector('#dr-tools [data-tool="eraser"]').classList.contains("on")), "the eraser is chosen and marked");

    // ---- straight lines (Shift, the switch, Shift + click) and the colour and line width from the page (spec edit features §6)
    await ev(() => { window.__strokes = []; const real = drStroke; window.drStroke = (ch, kind) => { window.__strokes.push({ ch: JSON.parse(JSON.stringify(ch)), kind }); return real(ch, kind); }; });
    const lastStroke = () => ev(() => window.__strokes[window.__strokes.length - 1]);
    const nStrokes = () => ev(() => window.__strokes.length);
    const lineDrag = async (pts, shift) => {
      await away();
      const s = []; for (const [x, y] of pts) s.push(await scr(x, y));
      await page.mouse.move(...s[0]);
      if (shift) await page.keyboard.down("Shift");
      await page.mouse.down();
      for (const q of s.slice(1)) await page.mouse.move(q[0], q[1], { steps: 5 });
      const st = await status();
      await page.mouse.up();
      if (shift) await page.keyboard.up("Shift");
      await ev(() => DR.queue);
      return st;
    };
    const nearPt = (a, b) => Math.abs(a[0] - b[0]) < 0.75 && Math.abs(a[1] - b[1]) < 0.75;
    await page.click('#dr-tools [data-tool="brush"]');
    await opts(); await page.click('#dr-opts .dr-sw[data-c="#000000"]');
    await setRange("#dr-size", 4);
    // Shift held over a wobbly drag: one segment from the first point to the last; 0.9° off level snaps to level
    let stMid = await lineDrag([[440, 975], [500, 990], [560, 962], [640, 978]], true);
    let ls = await lastStroke();
    check(ls && ls.kind === "brush" && ls.ch.length === 1 && ls.ch[0].length === 2 && nearPt(ls.ch[0][0], [440, 975]) && nearPt(ls.ch[0][1], [640, 975]) && ls.ch[0][0][1] === ls.ch[0][1][1]
      && (await info([540, 975])).at.top[3] === 255 && (await info([500, 990])).at.top[3] === 0 && /^Straight line: \d+ px long$/.test(stMid),
      `Shift while dragging: the stroke is two points ${J(ls?.ch?.[0]?.map((q) => q.map(Math.round)))}, level (within 4° it snaps); the wobble is not drawn; the status says "${stMid}"`);
    // the switch does the same without a key; a slanted line is not snapped; near upright snaps to upright
    await opts(); await page.check("#dr-straight");
    check(await ev(() => DR.straight), "the Straight line switch is on");
    await lineDrag([[440, 1010], [520, 1030], [600, 1080]], false);
    ls = await lastStroke();
    check(ls.ch[0].length === 2 && nearPt(ls.ch[0][0], [440, 1010]) && nearPt(ls.ch[0][1], [600, 1080]) && (await info([520, 1045])).at.top[3] === 255 && (await info([520, 1030])).at.top[3] === 0,
      `the switch on, no key: a slanted segment ${J(ls.ch[0].map((q) => q.map(Math.round)))} as dragged`);
    await lineDrag([[720, 760], [712, 800], [723, 860]], false);
    ls = await lastStroke();
    check(ls.ch[0].length === 2 && ls.ch[0][0][0] === ls.ch[0][1][0] && nearPt(ls.ch[0][1], [720, 860]), `1.7° off upright snaps to upright: ${J(ls.ch[0].map((q) => q.map(Math.round)))}`);
    await opts(); await page.uncheck("#dr-straight");
    check(await ev(() => !DR.straight), "the Straight line switch is off again");
    // Shift + click: a segment from the end of the last stroke to the click; a plain click is a dot
    let ns = await nStrokes();
    await page.keyboard.down("Shift"); await clickAt(760, 900); await page.keyboard.up("Shift");
    ls = await lastStroke();
    check((await nStrokes()) === ns + 1 && ls.ch[0].length === 2 && nearPt(ls.ch[0][0], [720, 860]) && nearPt(ls.ch[0][1], [760, 900]) && (await info([740, 880])).at.top[3] === 255,
      `Shift + click joins the last end to the click: ${J(ls.ch[0].map((q) => q.map(Math.round)))}`);
    await clickAt(780, 1040);
    ls = await lastStroke();
    check(ls.ch[0].length === 1 && nearPt(ls.ch[0][0], [780, 1040]), "a plain click is still a dot");
    // a free stroke stays free
    await dragAt([[300, 1010], [330, 1030], [360, 1010]]);
    ls = await lastStroke();
    check(ls.ch[0].length > 2, `without Shift or the switch a drag is a free stroke (${ls.ch[0].length} points)`);
    // the colour and the line's width from the page: "From the page", then a click on box A's 6 px border
    await opts(); await page.click("#dr-pick");
    check(await ev(() => DR.picking && document.querySelector("#dr-stage").classList.contains("picking")), "From the page starts picking");
    ns = await nStrokes();
    await clickAt(103, 620);
    let stp = await status();
    check(await ev(() => DR.color === "#000000" && !DR.picking && !!document.querySelector("#dr-status #dr-usew")) && /^Colour #000000 taken; the line there is about 6 px wide\. ?Use 6 px$/.test(stp.replace(/\s+/g, " ")) && (await nStrokes()) === ns,
      `a click on the border: "${stp.replace(/\s+/g, " ")}" (nothing is drawn)`);
    await page.click("#dr-usew");
    check(await ev(() => DR.size === 6 && DR.tool === "brush" && document.querySelector("#dr-size").value === "6" && document.querySelector("#dr-sz b").textContent === "6"), "Use 6 px sets the brush width (the options and the rail follow)");
    // key I on the page starts picking, Esc cancels; Alt + click picks at once: inside the fill there is no line, so no width
    await page.focus("#dr-stage"); await page.keyboard.press("i");
    const pickedI = await ev(() => DR.picking);
    await page.keyboard.press("Escape");
    check(pickedI && await ev(() => !DR.picking && DR.open), "the key I on the page starts picking; Esc cancels it (the editor stays open)");
    await page.keyboard.down("Alt"); await clickAt(200, 500); await page.keyboard.up("Alt");
    stp = await status();
    check(await ev(() => DR.color === "#e0524a" && !document.querySelector("#dr-usew")) && stp === "Colour #e0524a taken." && (await nStrokes()) === ns, `Alt + click takes the colour at once; in an area there is no line width: "${stp}"`);
    if (SHOTS) {
      await opts(); await page.check("#dr-straight");
      for (const [name, w, h, dark] of [["pen_desk_light", 1400, 950, false], ["pen_desk_dark", 1400, 950, true], ["pen_phone_light", 390, 844, false], ["pen_phone_dark", 390, 844, true], ["pen_320_light", 320, 700, false]]) {
        await page.setViewportSize({ width: w, height: h }); await ev((d) => { themeSet(d ? "dark" : "light"); themeMarks(); }, dark); await sleep(300);
        await page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
      }
      await page.setViewportSize({ width: 1400, height: 950 }); await ev(() => { themeSet("system"); themeMarks(); }); await sleep(300);
      await opts(); await page.uncheck("#dr-straight");
    }
    await opts(); await page.click('#dr-opts .dr-sw[data-c="#3b82f6"]');
    await page.click('#dr-tools [data-tool="eraser"]');

    // ---- ▱ a frame shape from a panel, a corner drag, Del
    await page.click('#dr-tools [data-tool="frames"]');
    await opts(); await page.selectOption("#dr-panel", "0");
    await page.click("#dr-from"); await ev(() => DR.queue);
    const f0 = await ev(() => DR.ed.frames[0]);
    check(f0 && f0.width === 6 && f0.color === "#000000" && J(f0.pts) === J([[102.5, 452.5], [376.5, 452.5], [376.5, 696.5], [102.5, 696.5]]) && J(f0.cover) === J(f0.pts) && f0.panel === 1,
      `▱ shape from panel 1: the measured border (6 px, #000000) at its middle line ${J(f0?.pts)}, cover = the old border${f0?.width === 6 ? "" : " (got " + J(f0) + ")"}`);
    check(await ev(() => document.querySelectorAll("#dr-handles .dr-h").length === 4 && [...document.querySelectorAll("#dr-handles .dr-h")].every((b) => b.getAttribute("aria-label"))),
      "the chosen shape shows four corner handles, each with a label");
    const hb = await page.locator('#dr-handles .dr-h[data-k="2"]').boundingBox();
    const sc = await ev(() => DR.ed.w / document.querySelector("#dr-stage").getBoundingClientRect().width);
    await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2); await page.mouse.down();
    await page.mouse.move(hb.x + hb.width / 2 + 20, hb.y + hb.height / 2 + 15, { steps: 3 }); await page.mouse.move(hb.x + hb.width / 2 + 40, hb.y + hb.height / 2 + 30, { steps: 3 });
    await page.mouse.up(); await ev(() => DR.queue);
    const f1 = await ev(() => DR.ed.frames[0]);
    const want = [Math.round((376.5 + 40 * sc) * 2) / 2, Math.round((696.5 + 30 * sc) * 2) / 2];
    const oldB = await info([200, 694]), newC = await info([Math.round(want[0]), Math.round(want[1])]);
    check(J(f1.pts[2]) === J(want) && J(f1.pts[0]) === J(f0.pts[0]) && J(oldB.at.frames) === J([255, 255, 255, 255]) && newC.at.frames[3] > 0 && newC.at.comp[0] < 80,
      `a corner dragged (40, 30 screen px ×${sc.toFixed(3)}): ${J(f0.pts[2])} → ${J(want)}; the old border under it is paper white, the line runs to the new corner`);
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "draw_frames.png") });
    await page.focus('#dr-handles .dr-h[data-k="2"]');
    await page.keyboard.press("ArrowLeft"); await page.keyboard.press("ArrowLeft"); await ev(() => DR.queue);
    const nUndo = await ev(() => DR.ed.undo.length);
    check(await ev((w) => JSON.stringify(DR.ed.frames[0].pts[2]) === JSON.stringify([w[0] - 2, w[1]]), want) && nUndo >= 1, "arrow keys move the focused corner by 1 px");
    // the same without a drag or a key: the → step button (it joins the nudges' undo step)
    await page.click("#dr-nudge-right"); await ev(() => DR.queue);
    check(await ev(([w, n]) => JSON.stringify(DR.ed.frames[0].pts[2]) === JSON.stringify([w[0] + 8, w[1]]) && DR.ed.undo.length === n
      && document.querySelector("#dr-nudge-right").getAttribute("aria-label") === "Move right", [want, nUndo]),
      "the → step button moves the chosen corner by 10 px without a drag (same undo step as the arrow keys; named)");
    await page.focus('#dr-handles .dr-h[data-k="2"]');
    await page.keyboard.press("Delete"); await ev(() => DR.queue);
    check(await ev(() => DR.ed.frames.length === 0) && (await info([200, 694])).at.frames[3] === 0, "Del removes the chosen shape (the old border shows again)");
    const runUndo = await ev(() => DR.ed.undo.length);
    check(runUndo === nUndo + 1 && await ev((n) => DR.ed.undo[n - 1].list && DR.ed.undo[n - 2].list, nUndo), `the two arrow nudges of one corner are one undo step (${nUndo} steps, then Del)`);

    // ---- undo / redo across the tools; more than 30 steps
    const HF = (await info()).hash;
    let steps = 0;
    while (await ev(() => !document.querySelector("#dr-undo").disabled) && steps < 100) { await page.click("#hi-undo"); await ev(() => DR.queue); steps++; }
    const HU = (await info()).hash;
    check(J(HU) === J(H0) && await ev(() => DR.ed.frames.length === 0 && !MG.dirty.has(MG.page)),
      `↶ ${steps} times (fills, brush, erasers, frame shapes): every layer is back as loaded (hashes), the page is no longer unsaved`);
    for (let i = 0; i < steps; i++) { await page.keyboard.press("Control+Shift+z"); await ev(() => DR.queue); }
    check(J((await info()).hash) === J(HF) && await ev(() => DR.ed.redo.length === 0 && MG.dirty.has(MG.page)), `Ctrl+Shift+Z ${steps} times: every layer as before the undo (hashes)`);
    await ev(async () => { for (let i = 0; i < 35; i++) await drQ(() => drStroke([[[30 + i * 6, 1050]]], "brush")); });
    const n35 = await ev(() => DR.ed.undo.length);
    await ev(async () => { for (let i = 0; i < 35; i++) await drQ(() => drUndo()); });
    check(n35 >= steps + 35 && J((await info()).hash) === J(HF), `35 more steps kept (${n35} in the history) and undone again: the same pixels`);

    // ---- 💾 Save -> reload -> the same pixels
    await opts(); await page.selectOption("#dr-panel", "1"); await page.click("#dr-from"); await ev(() => DR.queue);
    const HS = (await info()).hash, listS = await ev(() => JSON.stringify(DR.ed.frames));
    await page.click("#dr-save");
    await page.waitForFunction(() => document.querySelector("#dr-status").textContent === "Saved.", null, { timeout: 20000 });
    const rev1 = await ev(() => DR.ed.rev);
    const stored = await (await fetch(`${BASE}/api/projects/${jid}/draw/001`)).json();
    check(rev1 >= 1 && stored.rev === rev1 && J(stored.parts) === J(["mul", "top", "frames"]) && await ev(() => !MG.dirty.has(MG.page) && document.querySelector("#dr-save").disabled),
      `💾 Save: the store holds rev ${rev1} with mul, top and frames; the page has no unsaved edits`);
    // the status line in a new page language (English -> Japanese -> Spanish, a pack), the editor still open
    const drSaid = [];
    for (const l of ["ja", "es", "en"]) {
      await ev((x) => setUiLang(x), l);
      await page.waitForFunction((x) => uiLang() === x && (["en", "ja", "ko"].includes(x) || Object.hasOwn(I18N_PACKS, x)) && document.querySelector("#dr-status").textContent === dt("st.saved"), l, { timeout: 15000 }).catch(() => {});
      drSaid.push(await ev((x) => ({ l: x, got: document.querySelector("#dr-status").textContent, want: dt("st.saved"), open: DR.open }), l));
    }
    check(drSaid.every((x) => x.got === x.want && x.open) && drSaid[0].got !== "Saved." && drSaid[1].got !== "Saved." && drSaid[2].got === "Saved.",
      `a new page language: the editor's status line says itself again in it (${drSaid.map((x) => `${x.l}: "${x.got}"`).join(", ")}), the editor still open`);
    await opts(); await page.keyboard.press("Escape");
    check(await ev(() => DR.open && !DR.pop), "Esc with the options open closes the options only");
    await page.keyboard.press("Escape");
    check(await ev(() => !DR.open && document.querySelector("#dr-ed").hidden && document.activeElement === document.querySelector("#dr-open")),
      "Esc closes the editor; the focus goes back to 🎨 Draw");
    await page.reload();
    await page.waitForFunction((id) => MG.ready && typeof drRender === "function" && (MG.job?.id === id || !MG.job), jid, { timeout: 20000 });
    await ev(async (id) => { if (MG.job?.id !== id) await mgOpen(id); MG.view = "tr"; mgRender(); }, jid);
    await page.waitForFunction(() => { const o = document.querySelector("#mg-stage .mg-tr .dr-ov"); return o && o.querySelectorAll("canvas").length === 3; }, null, { timeout: 15000 });
    const ovPx = await ev(() => {
      const ov = document.querySelector("#mg-stage .mg-tr .dr-ov"), im = ov.previousElementSibling, m = ov.querySelector(".dr-mul");
      const r = ov.getBoundingClientRect(), ri = im.getBoundingClientRect();
      return { same: Math.abs(r.width - (ri.width - 2)) < 1.5 && Math.abs(r.left - (ri.left + 1)) < 1.5, blend: getComputedStyle(m).mixBlendMode,
        px: Array.from(m.getContext("2d").getImageData(200, 500, 1, 1).data), draw: MG.job.pages[0].draw };
    });
    check(ovPx.same && ovPx.blend === "multiply" && J(ovPx.px) === J([...RED, 255]) && ovPx.draw === rev1,
      "after a reload the viewer lays the drawing over the translated page (mul multiplied, top, frames), at the picture's place");
    const vAt = async (x, y) => {
      const [sx, sy] = await ev(([px, py]) => { const im = document.querySelector("#mg-stage .mg-tr img"); im.scrollIntoView({ block: "center" }); const r = im.getBoundingClientRect();
        return [r.left + 1 + ((px + 0.5) * (r.width - 2)) / 800, r.top + 1 + ((py + 0.5) * (r.height - 2)) / 1100]; }, [x, y]);
      return Array.from(core.decodePNG(await page.screenshot({ clip: { x: Math.floor(sx), y: Math.floor(sy), width: 1, height: 1 } })).data.slice(0, 3));
    };
    const vFill = await vAt(200, 500), vOut = await vAt(60, 500);
    check(near(vFill, RED) && near(vOut, [255, 255, 255]), `the viewer's screen shows the fill over the page (${J(vFill)} in the box, ${J(vOut)} outside)`);
    await page.evaluate(() => mgrOpen("tr"));
    await page.waitForFunction(() => document.querySelector("#mgr-stage .dr-ov canvas"), null, { timeout: 15000 });
    check(await ev(() => { const ov = document.querySelector("#mgr-stage .dr-ov"), im = ov.previousElementSibling; return im.dataset.dr === "001" && Math.abs(ov.getBoundingClientRect().width - im.getBoundingClientRect().width) < 1.5; }),
      "📖 the reader shows the drawing over the translated page too");
    await ev(() => mgrClose());
    await ev(() => { MG.view = "side"; mgRender(); });
    await page.waitForFunction(() => document.querySelector("#mg-stage .mg-tr .dr-ov canvas") && !document.querySelector("#mg-stage .mg-orig .dr-ov"), null, { timeout: 15000 });
    check(true, "side by side: the drawing lies over the translated page only, not over the original");
    await ev(() => { MG.view = "tr"; mgRender(); });
    await open();
    const HR = (await info()).hash;
    check(J(HR) === J(HS) && await ev((l) => JSON.stringify(DR.ed.frames) === l, listS) && !(await ev(() => MG.dirty.has(MG.page))),
      `reopened after the reload: mul ${HR.mul}, top ${HR.top}, frames ${HR.frames} and the flattened page are the saved pixels; the same shapes`);

    // ---- window.drawFlatten gives the flattened page the editor shows (the same pixels: the core's composite)
    const flat = await ev(async (id) => {
      const im = document.querySelector("#dr-stage .dr-page"), s = await drawStore.load(id, "001", { raw: true });
      const blob = await drawFlatten(im, s.layers), p = await (await drMod()).pngDecode(new Uint8Array(await blob.arrayBuffer()));
      let x = 0x811c9dc5; for (let i = 0; i < p.data.length; i++) { x ^= p.data[i]; x = Math.imul(x, 0x01000193); }
      return { type: blob.type, w: p.width, h: p.height, hash: (x >>> 0).toString(16).padStart(8, "0") };
    }, jid);
    check(flat.type === "image/png" && flat.w === W && flat.h === H && flat.hash === HR.comp, `drawFlatten(page, stored layers) = the flattened page the editor holds (${flat.hash})`);

    // ---- the page's PNG reader: a layer whose image data goes on far past its rows is read only as far as its rows,
    // and a picture over the core's size limits is refused before anything is allocated
    {
      const zlib = require("zlib");
      const crcT = Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
      const crc = (b) => { let c = 0xffffffff; for (const v of b) c = crcT[(c ^ v) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
      const u32 = (n) => { const b = Buffer.alloc(4); b.writeUInt32BE(n >>> 0); return b; };
      const chunk = (kind, body) => { const kb = Buffer.concat([Buffer.from(kind, "latin1"), body]); return Buffer.concat([u32(body.length), kb, u32(crc(kb))]); };
      const pngOf = (w, h, z) => Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
        chunk("IHDR", Buffer.concat([u32(w), u32(h), Buffer.from([8, 6, 0, 0, 0])])), chunk("IDAT", z), chunk("IEND", Buffer.alloc(0))]);
      const BW = 64, BH = 64, rows = Buffer.alloc((BW * 4 + 1) * BH);
      for (let y = 0; y < BH; y++) rows.fill(7, y * (BW * 4 + 1) + 1, (y + 1) * (BW * 4 + 1));   // filter 0, every byte 7
      const EXTRA = 128 * 1024 * 1024;
      const bomb = pngOf(BW, BH, zlib.deflateSync(Buffer.concat([rows, Buffer.alloc(EXTRA)]), { level: 9 }));
      const huge = pngOf(40000, 2, zlib.deflateSync(Buffer.alloc(16)));
      const got = await ev(async ([b64, h64]) => {
        const bytes = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
        const Orig = window.DecompressionStream; let inflated = 0;
        window.DecompressionStream = class {   // counts what the reader takes out of the inflater
          constructor(f) {
            const d = new Orig(f);
            this.writable = d.writable;
            this.readable = d.readable.pipeThrough(new TransformStream({ transform(c, ctl) { inflated += c.length; ctl.enqueue(c); } }));
          }
        };
        const mod = await drMod(); let p = null, err = null, hugeErr = null;
        try { p = await mod.pngDecode(bytes(b64)); } catch (e) { err = String(e?.message || e); }
        try { await mod.pngDecode(bytes(h64)); } catch (e) { hugeErr = { code: e?.code, msg: String(e?.message || e) }; }
        window.DecompressionStream = Orig;
        return { w: p?.width, h: p?.height, all7: !!p && p.data.every((v) => v === 7), err, inflated, hugeErr };
      }, [bomb.toString("base64"), huge.toString("base64")]);
      check(got.w === BW && got.h === BH && got.all7 && !got.err,
        `pngDecode of a ${bomb.length >> 10} kB layer with 128 MB of data past its rows: the ${BW} x ${BH} picture, exact (${got.err || "no error"})`);
      check(got.inflated < 40 * 1024 * 1024,
        `... and the reader took only ${(got.inflated / 1048576).toFixed(1)} MB out of the inflater (the whole stream is over 128 MB)`);
      check(got.hugeErr?.code === "bad_png" && /over the limits/.test(got.hugeErr.msg),
        `pngDecode of a 40000 x 2 PNG: refused before reading (${got.hugeErr?.code}: ${got.hugeErr?.msg})`);
    }
    // a pen and a finger draw like the mouse (pointer events, as the browser sends them)
    await page.click('#dr-tools [data-tool="brush"]');
    for (const [kind, y] of [["pen", 900], ["touch", 940]]) {
      await ev(async ([pt, py]) => {
        const st = document.querySelector("#dr-stage"), r = st.getBoundingClientRect(), X = (x) => r.left + ((x + 0.5) * r.width) / DR.ed.w, Y = (v) => r.top + ((v + 0.5) * r.height) / DR.ed.h;
        const o = { bubbles: true, cancelable: true, pointerId: 9, pointerType: pt, isPrimary: true, button: 0, buttons: 1 };
        st.dispatchEvent(new PointerEvent("pointerdown", { ...o, clientX: X(450), clientY: Y(py) }));
        st.dispatchEvent(new PointerEvent("pointermove", { ...o, clientX: X(550), clientY: Y(py) }));
        st.dispatchEvent(new PointerEvent("pointerup", { ...o, buttons: 0, clientX: X(650), clientY: Y(py) }));
        await DR.queue;
      }, [kind, y]);
      check((await info([550, y])).at.top[3] === 255, `a ${kind} stroke paints like the mouse`);
    }
    await ev(async () => { await drQ(() => drUndo()); await drQ(() => drUndo()); });
    // ---- a drawing saved from somewhere else meanwhile
    const theirs = await ev(async (id) => (await drawStore.save(id, "001", { base_rev: DR.ed.rev, frames: [], layers: {} })).rev, jid);
    await page.click('#dr-tools [data-tool="brush"]');
    await clickAt(60, 1000);
    answer = false; dialogs = [];
    await page.click("#dr-save"); await ev(() => DR.queue);
    check(dialogs.length === 1 && /saved from somewhere else/.test(dialogs[0]) && await ev((r) => DR.ed.rev === r && DR.ed.frames.length === 0 && !MG.dirty.has(MG.page), theirs)
      && (await info([60, 1000])).at.top[3] === 0 && (await info()).hash.mul === HS.mul,
      `stale (rev ${theirs} saved elsewhere): "load that one" drops my unsaved dot and shows theirs (no shapes)`);
    const theirs2 = await ev(async (id) => (await drawStore.save(id, "001", { base_rev: DR.ed.rev, frames: [], layers: {} })).rev, jid);
    await clickAt(60, 1000);
    answer = true; dialogs = [];
    await page.click("#dr-save"); await page.waitForFunction(() => document.querySelector("#dr-status").textContent === "Saved.", null, { timeout: 20000 });
    const st2 = await (await fetch(`${BASE}/api/projects/${jid}/draw/001`)).json();
    check(dialogs.length === 1 && st2.rev === theirs2 + 1 && await ev((r) => DR.ed.rev === r, st2.rev), `stale again: "keep mine" saves over it (rev ${theirs2} → ${st2.rev})`);
    await clickAt(80, 1000); dialogs = [];
    await ev(async () => { const b = document.querySelector("#dr-save"); b.click(); b.click(); await DR.queue; });
    const st2b = await (await fetch(`${BASE}/api/projects/${jid}/draw/001`)).json();
    check(!dialogs.length && st2b.rev === st2.rev + 1 && await ev((r) => DR.ed.rev === r && !drDirty(), st2b.rev), `Save pressed twice: one save, one step to undo (rev ${st2.rev} → ${st2b.rev})`);

    // ---- 🗑 remove this page's drawing (↶ brings it back, unsaved)
    const Hb = (await info()).hash;
    await page.click("#dr-clear"); await ev(() => DR.queue);
    const st3 = await (await fetch(`${BASE}/api/projects/${jid}/draw/001`)).json();
    const Hc = (await info()).hash;
    check(st3.rev > st2.rev && J(st3.layers) === J({ mul: null, top: null, frames: null }) && Hc.mul === H0.mul && Hc.top === H0.top && await ev(() => MG.job.pages[0].draw === 0 && !MG.dirty.has(MG.page)),
      "🗑 removes the stored drawing (no layer left) and empties the editor");
    // 🗑 is a step of the page's history (web/history.js): ↶ undoes it on the server and the editor loads the drawing again
    await page.click("#hi-undo");
    await page.waitForFunction((r) => !HI.busy && DR.ed?.ready && DR.ed.rev > r, st3.rev, { timeout: 20000 }); await ev(() => DR.queue);
    const st4 = await (await fetch(`${BASE}/api/projects/${jid}/draw/001`)).json();
    check(J((await info()).hash) === J(Hb) && st4.rev > st3.rev && st4.layers.mul && await ev(() => !MG.dirty.has(MG.page) && MG.job.pages[0].draw > 0),
      "↶ after 🗑 undoes the removal in the page's history: the stored drawing is back (saved, not an unsaved edit)");

    // ---- the keyboard: every control reached by Tab, each with a name; the stage: arrows + Enter fill
    await page.click('#dr-tools [data-tool="fill"]');
    const tabbed = new Set();
    await opts(); await page.focus("#dr-tools [data-tool='fill']");
    for (let i = 0; i < 160; i++) { await page.keyboard.press("Tab"); tabbed.add(await ev(() => { const a = document.activeElement; return a.id || a.dataset.tool || a.dataset.zoom || a.dataset.c || a.name + ":" + a.value; })); }
    const ctrls = await ev(() => [...document.querySelectorAll("#dr-ed button, #dr-ed input, #dr-ed select, #dr-stage")].filter((el) => !el.disabled && el.getClientRects().length)
      .map((el) => ({ k: el.id || el.dataset.tool || el.dataset.zoom || el.dataset.c || el.name + ":" + el.value, named: !!(el.getAttribute("aria-label") || el.textContent.trim() || el.closest("label")?.textContent.trim() || el.title) })));
    const missed = ctrls.filter((c) => c.k && !tabbed.has(c.k) && !c.k.startsWith("dr-mode:") && !c.k.startsWith("dr-ekind:"));
    check(missed.length === 0 && ctrls.every((c) => c.named) && await ev(() => document.querySelector("#ed").contains(document.activeElement)) && tabbed.has("mg-apply") + tabbed.has("ed-close") > 0,
      `Tab reaches every control of Draw (${ctrls.length}; radio groups by their checked one) goes on to row 1 and stays in ✎ Edit mode's window; every control has a name${missed.length ? ": missed " + J(missed.slice(0, 5)) : ""}`);
    await page.focus("#dr-stage");
    const u0 = await ev(() => DR.ed.undo.length);
    for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowDown");
    for (let i = 0; i < 8; i++) await page.keyboard.press("ArrowRight");   // (into box B)
    await page.keyboard.press("Enter"); await ev(() => DR.queue);
    check(await ev((n) => DR.ed.undo.length === n + 1 && !document.querySelector("#dr-cur").hidden, u0), "on the page: arrow keys move the cross, Enter fills there");

    // ---- three languages
    const langOf = async (l) => {
      await ev((x) => { const s = document.querySelector("#ui-lang"); s.value = x; s.dispatchEvent(new Event("change", { bubbles: true })); }, l); await sleep(200);
      return ev(() => ({ fill: document.querySelector('#dr-tools [data-tool="fill"]').textContent, save: document.querySelector("#dr-save").textContent, btn: document.querySelector("#dr-open").textContent }));
    };
    const L = {};
    for (const l of ["ja", "ko", "en"]) {
      L[l] = await langOf(l);
      if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `draw_${l}.png`) });
    }
    check(["en", "ja", "ko"].every((l) => L[l].fill === WD[l]["tool.fill"] && L[l].save === WD[l]["save"] && L[l].btn === WD[l]["sw.draw"]),
      `the editor follows the page's language: ${["en", "ja", "ko"].map((l) => L[l].fill).join(" / ")}`);

    // ---- 390 px wide
    await page.setViewportSize({ width: 390, height: 844 }); await sleep(300);
    const narrow = await ev(() => { const t = document.querySelector("#dr-bar").getBoundingClientRect(), d = document.querySelector("#dr-close").getBoundingClientRect(), st = document.querySelector("#dr-stage").getBoundingClientRect();
      const hid = [...document.querySelectorAll("#rd-card, #ed-bb, #ed-tr .seg, #mg-prev, #mg-next")].filter((x) => x.getClientRects().length && getComputedStyle(x).visibility !== "hidden").map((x) => x.id || x.className);
      return { row: [t.left, t.width, t.height].map(Math.round), done: Math.round(d.right), st: st.width, doc: document.documentElement.scrollWidth, small: [...document.querySelectorAll("#dr-tools button, #dr-col, #dr-sz, #dr-close")].filter((b) => b.offsetWidth < 40 || b.offsetHeight < 40).length, hid }; });
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "draw_390.png") });
    check(narrow.row[1] === 390 && narrow.row[2] <= 58 && narrow.done === 390 && narrow.doc <= 390 && narrow.st > 370 && narrow.st <= 390 && !narrow.small && !narrow.hid.length,
      `390 px wide: the tool row holds the drawing tools (${J(narrow.row)}), Done drawing at its end, 40 px each, the page ${narrow.st.toFixed(0)} px wide, no line card, view switch or page arrows over it ${J(narrow.hid)}${SHOTS ? " (screenshot draw_390.png)" : ""}`);
    const under = await ev(() => { const p = document.querySelector("#dr-pop").getBoundingClientRect(), t = document.querySelector("#dr-bar").getBoundingClientRect(); return [DR.pop, Math.round(t.bottom), Math.round(p.top), Math.round(p.left), Math.round(p.right)]; });
    check(under[0] && under[2] >= under[1] && under[3] >= 0 && under[4] <= 390, `the options, open while the window became narrow, stand under the tool row ${J(under)}`);
    await page.click('#dr-zoom [data-zoom="4"]');
    check(await ev(() => { const sc = document.querySelector("#dr-scroll"); return document.querySelector("#dr-stage").offsetWidth > 3 * sc.clientWidth && sc.scrollWidth > sc.clientWidth; }), "×4: the page is four times as big and scrolls");
    await page.click('#dr-zoom [data-zoom="1"]');
    await page.setViewportSize({ width: 1400, height: 950 });

    // ---- leaving the page with unsaved drawing asks first
    await ev(() => drPop(false)); await page.keyboard.press("Escape");
    dialogs = []; answer = false;
    await ev(() => mgrOpen("tr"));
    check(dialogs.length === 1 && await ev(() => !MGR.open && MG.dirty.has(MG.page)), "unsaved drawing counts as an unsaved edit: opening the reader asks first (cancel keeps it)");
    answer = true;
    const shownUnsaved = await ev(() => !!document.querySelector("#mg-stage .mg-tr .dr-ov") && document.querySelector("#dr-dot") && !document.querySelector("#dr-dot").hidden);
    check(shownUnsaved, "the viewer shows the unsaved drawing too, and 🎨 Draw is marked ●");
    const onlyDrawn = await ev(async () => { const f = window.fetch, rev = DR.ed.rev; let edits = 0; window.fetch = (u, o) => { if (o?.method === "POST" && /\/edit$/.test(String(u))) edits++; return f(u, o); };
      try { return { done: await mgApply(), edits, saved: DR.ed.rev > rev && !drDirty(), dirty: MG.dirty.has(MG.page), off: document.querySelector("#mg-apply").disabled }; } finally { window.fetch = f; } });
    check(onlyDrawn.done && onlyDrawn.saved && !onlyDrawn.edits && !onlyDrawn.dirty && onlyDrawn.off, `💾 Apply with only a drawing not saved: it is saved, no edit of the lines is sent (${J(onlyDrawn)})`);

    // ---- a fill of a big page on the page's own thread (why the core runs in a Worker)
    const ms = await ev(async () => {
      const C = await import("/static/mcp/draw_core.mjs"), w = 3000, h = 4500, d = new Uint8ClampedArray(w * h * 4).fill(255);
      const t0 = performance.now(); C.fillAt(d, w, h, 10, 10, { gap: 2 }); return Math.round(performance.now() - t0);
    });
    log(`a whole-page fill of a blank 3000 × 4500 page on the page's own thread: ${ms} ms`);
    check(ms > 0, `a fill of a 3000 × 4500 page takes ${ms} ms on the page's thread (over 150 ms: the editor runs the core in a Worker)`);


    // ---- a detail whose line id / kind / box hold markup injects nothing
    await page.route(`${BASE}/api/projects/${jid}`, async (route) => {
      const r = await route.fetch(), j = await r.json();
      const u = j.pages[0].units;
      if (u[0]) u[0].id = '1"><b id="pwn1">x</b>';
      if (u[1]) { u[1].kind = '"><b id="pwn2">x</b>'; u[1].bbox = ['1"><b id="pwn3">', 0, 10, 10]; }
      await route.fulfill({ response: r, body: JSON.stringify(j), headers: { ...r.headers(), "content-type": "application/json" } });
    });
    await ev(async (id) => { MG.dirty.clear(); MG.boxes = true; await mgOpen(id, MG.job?.id === id); MG.view = "side"; mgRender(); }, jid);
    await sleep(300);
    check(await ev(() => !document.querySelector("#pwn1, #pwn2, #pwn3") && document.querySelectorAll("#mg-units .mg-unit").length >= 1
      && [...document.querySelectorAll("#mg-units .mg-unit")].every((el) => /^\d+$/.test(el.dataset.u))),
      "a detail whose line id, kind and box hold markup: nothing is injected (the id line left out, the kind from the known list, box numbers through Number)");
    await page.unroute(`${BASE}/api/projects/${jid}`);

    check(csp.length === 0, "the site's Content-Security-Policy reported no violation" + (csp.length ? ": " + [...new Set(csp)].slice(0, 5).join(" | ") : ""));
    check(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
    await ctx.close();
  } catch (e) {
    check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.stack);
    log("page errors:", errors.slice(0, 5).join(" | "), "| CSP:", [...new Set(csp)].slice(0, 5).join(" | "));
  } finally {
    await browser.close();
    if (local) local.kill("SIGTERM");
    skips.forEach((s) => log("  skipped:", s));
    log(`RESULT: ${pass} passed, ${fails.length} failed, ${skips.length} skipped`); fails.forEach((f) => log("  failed:", f));
    console.log(`${pass} / ${pass + fails.length} passed`);
    process.exit(fails.length ? 1 : 0);
  }
})();

// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the page's undo / redo history (web/history.js, history.css, the 🎨 editor's part in web/draw.js, the
// words in web/i18n.js) against the local app: the real server (tests/e2e/stand_in_server.py: the stand-in worker and
// translator model, no model, no GPU) and its history routes (GET /api/projects/{id}/history/{page}, POST …/undo, …/redo),
// with two made-up pages (the second only for steps pressed around a page turn). A server without those routes gets a small stand-in of them in the browser (the checks that need
// the server to put lines and drawings back are then skipped and named).
// Checked: ↶ ↷ and the keys undo and redo a hand edit (the lines and the picture come back); a step made with the header
// X-Willtoon-Who: agent shows "Agent" in 🕘, the translator model's "Gemma", the first translation, undone steps greyed;
// keys do nothing while a text field has the focus (the browser's own undo works there) nor in the reader; a locked page
// disables both buttons and says why; a refusal shows as a sentence; the 🎨 editor's unsaved strokes first, then the
// stored step; the old actions renamed in English, Japanese and Korean (no "Redo" on them); every new key in all three.
// Usage: node tests/ui_history.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_HISTORY_SHOTS=<folder> saves screenshots of the buttons and the list in each language)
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
const SHOTS = process.env.UI_HISTORY_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const J = (o) => JSON.stringify(o);

const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
function startLocal(py, port, data, delay) {
  const p = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", String(delay)],
    { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
  p.stdout.on("data", () => {}); p.stderr.on("data", (d) => { if (process.env.UI_HISTORY_VERBOSE) process.stderr.write("[local] " + d); });
  return p;
}
const CSP0 = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim();
// a made-up page: white paper with two closed boxes (the stand-in reader finds its lines)
function makePage(core) {
  const W = 800, H = 1100, pic = core.newLayer(W, H), d = pic.data;
  const rect = (x0, y0, x1, y1, v) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const i = (y * W + x) * 4; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; } };
  rect(0, 0, W, H, 255);
  for (const [x0, y0, x1, y1] of [[100, 150, 380, 400], [420, 450, 700, 700]]) { rect(x0, y0, x1, y0 + 6, 0); rect(x0, y1 - 6, x1, y1, 0); rect(x0, y0, x0 + 6, y1, 0); rect(x1 - 6, y0, x1, y1, 0); }
  return Buffer.from(core.encodePNG(pic));
}
// the words the old actions must now carry, and the words of the history's Redo that must not be on them
const RENAMED = {
  en: { tr: "Re-translate page", rd: "Re-read page", line: "Re-translate this line", redo: /Redo/ },
  ja: { tr: "ページを再翻訳", rd: "ページを読み直す", line: "このセリフを再翻訳", redo: /やり直す/ },
  ko: { tr: "페이지 다시 번역", rd: "페이지 다시 읽기", line: "이 줄 다시 번역", redo: /다시 실행/ },
};

(async () => {
  const browser = await chromium.launch();
  let local = null;
  const errors = [], csp = [];
  try {
    // ---- the words: every key history.js names, in all three languages, the same placeholders
    const I = new vm.Script(fs.readFileSync(path.join(REPO, "web", "i18n.js"), "utf8") + "\n;I18N")
      .runInNewContext({ document: { addEventListener() {}, documentElement: {} }, localStorage: { getItem() { return null; } }, navigator: { languages: ["en"] }, window: {} });
    const hsrc = fs.readFileSync(path.join(REPO, "web", "history.js"), "utf8");
    const named = [...new Set([...hsrc.matchAll(/t\("([a-z]+\.[A-Za-z_.]+)"/g)].map((m) => m[1]).filter((k) => !/[._]$/.test(k)))];   // (not the stems of built keys)
    const what = ["edit", "frames", "line", "retranslate", "reread", "draw", "draw_clear", "hide", "show", "other"].map((w) => "hist.what." + w)
      .concat(["edit", "line", "draw"].flatMap((w) => [`hist.what.${w}1`, `hist.what.${w}N`]));
    const keys = [...named, ...what, ...["running", "waiting", "no_base", "other"].map((k) => "hist.lock." + k), ...["user", "agent", "model"].map((k) => "hist.who." + k),
      "code.history_locked", "code.no_undo", "code.no_redo", "now.rereadFew", "now.rereadMany"];
    const vars = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join();
    const missing = keys.filter((k) => !["en", "ja", "ko"].every((l) => typeof I[l][k] === "string" && I[l][k].trim()) || vars(I.ja[k]) !== vars(I.en[k]) || vars(I.ko[k]) !== vars(I.en[k]));
    check(named.length >= 15 && missing.length === 0, `the ${keys.length} history keys (${named.length} named in history.js) exist in en / ja / ko with the same placeholders` + (missing.length ? ": " + missing.join(", ") : ""));
    // the old actions' words: none says "again" / やり直し / 다시 하기 any more, and none carries the history's Redo
    const OLD = ["edit.retranslate", "edit.reread", "unit.redo", "unit.redoOn", "unit.redoTitle", "unit.pending", "unit.pendingTitle", "confirm.retranslate", "confirm.reread",
      "toast.queuedOne", "toast.queuedMany", "now.redoFew", "now.redoMany", "now.linesFew", "now.linesMany", "now.rereadFew", "now.rereadMany", "fault.ink_leftT"];
    // (the old buttons' names, not the plain word: "ask again when it is done" stays)
    const AGAIN = { en: /Translate again|Read again|this line again|Page redos|redone|Again ✓|translating again|\bredo/i, ja: /やり直|再読み取り/, ko: /다시 하기|다시 인식|다시 실행/ };
    const bad = OLD.flatMap((k) => ["en", "ja", "ko"].filter((l) => AGAIN[l].test(I[l][k] || "") || RENAMED[l].redo.test(I[l][k] || "")).map((l) => `${l}:${k}`));
    check(bad.length === 0, `the old actions' ${OLD.length} sentences (buttons, titles, confirms, toasts, ⏳ Now) in en / ja / ko: no "again", no "Redo"` + (bad.length ? ": " + bad.join(", ") : ""));

    const py = appPython();
    if (!py) { skip("the local app (no Python 3.11+ with aiohttp and Pillow found; set TRANSAPP_PYTHON): the page checks need its routes"); return; }
    const core = await import(path.join(REPO, "mcp", "draw_core.mjs"));
    const PIC = makePage(core);
    const port = await freePort();
    const data = scratchDir("ui_hist_");
    local = startLocal(py, port, data, 1.5);   // a page takes 1.5 s: long enough to see the lock of a re-translate
    const BASE = `http://127.0.0.1:${port}`;
    for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    const CSP_L = CSP0.replace(/\{\{[A-Z_]+\}\}/g, "").replace(/;\s*upgrade-insecure-requests/, "");
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 950 }, locale: "en-US" });
    await ctx.route(BASE + "/", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP_L } }); });
    await ctx.route(BASE + "/static/draw_worker.mjs", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-type": "text/javascript; charset=utf-8", "content-security-policy": CSP_L } }); });
    await ctx.exposeBinding("__cspSeen", (src, v) => { csp.push(v); });
    await ctx.addInitScript(() => document.addEventListener("securitypolicyviolation", (e) => window.__cspSeen(e.violatedDirective + " " + e.blockedURI)));
    const page = await ctx.newPage();
    let dialogs = [], answer = true;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (d) => { dialogs.push(d.message()); if (answer) d.accept(); else d.dismiss(); });
    const ev = (f, a) => page.evaluate(f, a);
    await page.goto(BASE + "/");
    await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof histRender === "function", null, { timeout: 20000 });
    const jid = await ev(async (b64) => {
      const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), fd = new FormData();
      fd.append("urls", ""); fd.append("title", "ZZ history test project"); fd.append("options", JSON.stringify(mgFormOptions()));
      for (const n of ["001.png", "002.png"]) fd.append("pages", new File([bin], n, { type: "image/png" }), n);
      const r = await apiUpload("/api/projects", fd);
      await mgLoad(); await mgOpen(r.id); return r.id;
    }, PIC.toString("base64"));
    await page.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages.length === 2 && MG.job.pages.every((p) => p.done && p.units.length > 0), null, { timeout: 60000 });
    await ev(async () => { await mgOpen(MG.job.id, true); MG.view = "tr"; mgRender(); });
    await page.click("#rd-edit"); await page.waitForFunction(() => ED.open);   // (↶ ↷ 🕘, 💾 Apply and the lines: ✎ Edit mode)

    // ---- the real routes, or a stand-in of them in the browser
    const hp = `${BASE}/api/projects/${jid}/history/001`;
    const probe = await fetch(hp);
    const REAL = probe.status === 200;
    const first = REAL ? await probe.json() : null;
    log(REAL ? `the server's history routes answer: ${J(first)}` : `no history routes on this server (GET answered ${probe.status}): a stand-in in the browser`);
    const FAKE = { cursor: 0, steps: [], locked: "" };
    if (!REAL) {
      const view = () => ({ page: "001", cursor: FAKE.cursor, steps: FAKE.steps.map((s, i) => ({ ...s, undone: i >= FAKE.cursor })),
        can_undo: FAKE.cursor > 0 && !FAKE.locked, can_redo: FAKE.cursor < FAKE.steps.length && !FAKE.locked, locked: FAKE.locked });
      await page.route(/\/api\/projects\/[^/]+\/history\/001(\/(undo|redo))?$/, (route) => {
        const op = route.request().url().match(/\/(undo|redo)$/)?.[1];
        const no = (code, extra = {}) => route.fulfill({ status: 409, contentType: "application/json", body: J({ error: code, code, ...extra }) });
        if (op && FAKE.locked) return no("history_locked", { locked: FAKE.locked });
        if (op === "undo") { if (!FAKE.cursor) return no("no_undo"); FAKE.cursor--; }
        if (op === "redo") { if (FAKE.cursor >= FAKE.steps.length) return no("no_redo"); FAKE.cursor++; }
        return route.fulfill({ contentType: "application/json", body: J(view()) });
      });
      // a hand edit / an agent's edit makes a step, as the server would
      await page.route(new RegExp(`/api/projects/${jid}/edit$`), async (route) => {
        const r = await route.fetch(), who = route.request().headers()["x-willtoon-who"] === "agent" ? "agent" : "user";
        FAKE.steps = FAKE.steps.slice(0, FAKE.cursor); FAKE.steps.push({ id: "s" + (FAKE.steps.length + 1), who, what: "edit", n: 1, t: Date.now() / 1000 }); FAKE.cursor = FAKE.steps.length;
        await route.fulfill({ response: r });
      });
      await ev(() => { HI.sig = ""; histRender(); });
    }
    check(REAL ? Array.isArray(first.steps) && first.steps.length === 0 && first.cursor === 0 && first.can_undo === false && first.locked === "" : true,
      REAL ? "the real GET of a freshly lettered page: no steps, cursor 0, nothing to undo, not locked (the first translation is the base)" : "(stand-in routes)");
    const st = () => ev(() => ({ hidden: document.querySelector("#hi-ctl").hidden, u: document.querySelector("#hi-undo").disabled, r: document.querySelector("#hi-redo").disabled,
      ut: document.querySelector("#hi-undo").title, rt: document.querySelector("#hi-redo").title, tr: document.querySelector("#mg-units textarea[data-tr]")?.value,
      v: MG.job.pages[0].v, busy: HI.busy }));
    await page.waitForFunction(() => !document.querySelector("#hi-ctl").hidden && HI.st, null, { timeout: 10000 });
    let s = await st();
    check(!s.hidden && s.u && s.r && s.ut === I.en["hist.noUndo"] && await ev(() => !!document.querySelector("#mg-apply").nextElementSibling?.matches("#hi-ctl")),
      "↶ ↷ 🕘 sit beside 💾 Apply; on a page with no change yet both are off and say \"Nothing to undo\"");

    // ---- a hand edit, then ↶ (button) and ↷ (keys)
    const tr0 = s.tr, v0 = s.v, uid = await ev(() => MG.job.pages[0].units[0].id);
    await page.fill(`#mg-units textarea[data-tr="${uid}"]`, "ZZ edited line");
    await page.click("#mg-apply");
    await page.waitForFunction(() => MG.job.pages[0].units[0].tr === "ZZ edited line" && !MG.applying, null, { timeout: 20000 });
    await page.waitForFunction(() => !document.querySelector("#hi-undo").disabled, null, { timeout: 10000 });
    const v1 = (await st()).v;
    check(true, `💾 Apply of a hand edit: ↶ is on (picture v ${v0} → ${v1})`);
    const toasts = () => ev(() => [...document.querySelectorAll("#toast div")].map((d) => d.textContent));
    await page.click("#hi-undo");
    await page.waitForFunction((t0) => !HI.busy && document.querySelector("#mg-units textarea[data-tr]")?.value === t0, tr0, { timeout: 20000 }).catch(() => {});
    s = await st();
    const tUndo = await toasts();
    if (REAL) check(s.tr === tr0 && s.v > v1 && !s.r && tUndo.includes("Undone: You, 1 line edited"),
      `↶ Undo: the line is back ("${s.tr}"), the page lettered again (v ${v1} → ${s.v}), ↷ on; toast "${tUndo.slice(-1)[0]}"`);
    else { check(!s.r && tUndo.includes("Undone: You, 1 line edited"), `↶ Undo (stand-in routes): ↷ on; toast "${tUndo.slice(-1)[0]}"`); skip("the server puts the line and the picture back after ↶ (needs the real routes)"); }
    await page.focus("#hi-redo"); await ev(() => document.activeElement.blur());
    await page.keyboard.press("Control+Shift+z");
    await page.waitForFunction(() => !HI.busy && HI.st && !HI.st.can_redo, null, { timeout: 20000 });
    s = await st();
    check((!REAL || s.tr === "ZZ edited line") && s.r && !s.u && (await toasts()).includes("Redone: You, 1 line edited"), `Ctrl+Shift+Z redoes it${REAL ? ` (the line is "${s.tr}" again)` : ""}`);
    await page.keyboard.press("Control+z");
    await page.waitForFunction(() => !HI.busy && HI.st && HI.st.can_redo, null, { timeout: 20000 });
    await page.keyboard.press("Control+y");
    await page.waitForFunction(() => !HI.busy && HI.st && !HI.st.can_redo, null, { timeout: 20000 });
    s = await st();
    check((!REAL || s.tr === "ZZ edited line") && !s.u, "Ctrl+Z then Ctrl+Y: undone and redone again");
    const cur = async () => (REAL ? (await (await fetch(hp)).json()).cursor : FAKE.cursor);
    // ---- pressed again while a step is on its way: one more step, made after it; none beyond the last; a key held down piles nothing up
    await page.fill(`#mg-units textarea[data-tr="${uid}"]`, "ZZ second line");
    await page.click("#mg-apply");
    await page.waitForFunction(() => MG.job.pages[0].units[0].tr === "ZZ second line" && !MG.applying && !document.querySelector("#hi-undo").disabled, null, { timeout: 20000 });
    await ev(() => document.activeElement?.blur());
    const top = await cur(), quiet = async () => { await page.waitForFunction(() => !HI.busy && !HI.next.length, null, { timeout: 30000 }).catch(() => {}); await sleep(100); };
    await ev(() => { window.SENT = []; const s = window.historySource; for (const d of ["undo", "redo"]) { const f = s[d]; s[d] = async (...a) => { window.SENT.push(d); await window.HOLD; return f(...a); }; } });
    const hold = () => ev(() => { window.HOLD = new Promise((r) => { window.GO = r; }); }), go = () => ev(() => { window.HOLD = null; window.GO(); });   // (the answer waits: what is pressed now is pressed during the step)
    await hold();
    await page.keyboard.press("Control+z"); await page.keyboard.press("Control+z");
    const onWay = await ev(() => ({ busy: HI.busy, off: document.querySelector("#hi-undo").disabled, look: getComputedStyle(document.querySelector("#hi-undo")).opacity }));
    await go(); await quiet(); s = await st();
    check(top === 2 && (await cur()) === 0 && (!REAL || s.tr === tr0) && J(await ev(() => window.SENT)) === J(["undo", "undo"]),
      `Ctrl+Z pressed twice in a row: two steps back, one after the other (step ${top} → ${await cur()}, "${s.tr}")`);
    check(onWay.busy && !onWay.off && Number(onWay.look) < 1, `… meanwhile ↶ looks at rest and still takes a press (${J(onWay)})`);
    const told = (await toasts()).length;
    await hold(); for (let i = 0; i < 3; i++) await page.click("#hi-redo");
    await go(); await quiet(); s = await st();
    check((await cur()) === top && (!REAL || s.tr === "ZZ second line") && !(await toasts()).slice(told).includes(I.en["code.no_redo"]),
      `↷ pressed three times where two steps are left: both, and nothing is said of a third (step ${await cur()}, "${s.tr}")`);
    await ev(() => { window.SENT = []; for (let i = 0; i < 6; i++) document.dispatchEvent(new KeyboardEvent("keydown", { key: "z", ctrlKey: true, repeat: i > 0, bubbles: true, cancelable: true })); });
    await quiet();
    check((await cur()) === top - 1 && await ev(() => window.SENT.length === 1), "a key held down: one step at a time, its repeats meanwhile are not kept");
    // the buttons are painted anew while the mouse is down on one: the press counts all the same (Safari lost it)
    const at = await ev(() => { window.SENT = []; const r = document.querySelector("#hi-redo span").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
    await page.mouse.move(at[0], at[1]); await page.mouse.down(); await ev(() => histRender()); await page.mouse.up(); await sleep(100); await quiet();
    check((await cur()) === top && J(await ev(() => window.SENT)) === J(["redo"]), `a press on ↷ while the buttons are painted anew counts (step ${await cur()})`);
    // ---- Ctrl+Z held down for 3 s where nothing is left to undo (the second page): said once, gone soon after the key is let go
    await ev(() => { MG.page = 1; mgRender(); document.activeElement?.blur(); }); await page.waitForFunction(() => HI.st && !HI.st.can_undo && !HI.busy, null, { timeout: 10000 }).catch(() => {}); await sleep(300);
    await ev(() => { const q = document.querySelector("#toast"); q.querySelectorAll("div").forEach((d) => d.remove()); window.CAME = 0; window.SEEN = new MutationObserver((l) => { for (const m of l) window.CAME += m.addedNodes.length; }); window.SEEN.observe(document.querySelector("#toast-alert"), { childList: true, subtree: true }); });
    await page.keyboard.down("Control"); let reps = 0;
    for (const t0 = Date.now(); Date.now() - t0 < 3000; reps++) { await page.keyboard.down("z"); await sleep(25); }
    await page.keyboard.up("z"); await page.keyboard.up("Control");
    const letGo = Date.now(), noneLeft = await toasts();
    await page.waitForFunction(() => !document.querySelector("#toast-alert div"), null, { timeout: 6000 }).catch(() => {});
    const after = Date.now() - letGo, heldNow = await ev(() => { window.SEEN.disconnect(); const left = document.querySelectorAll("#toast-alert div").length; document.querySelectorAll("#toast div").forEach((d) => d.remove()); return { came: window.CAME, left }; });
    check(reps > 20 && J(noneLeft) === J([I.en["code.no_undo"]]) && heldNow.came === 1 && !heldNow.left && after < 5500, `Ctrl+Z held down for 3 s with nothing left (${reps} times): one note, read out once, gone ${after} ms after the key is let go (${J(noneLeft.slice(0, 3))}, ${J(heldNow)})`);
    await ev(() => { MG.page = 0; mgRender(); document.activeElement?.blur(); }); await page.waitForFunction(() => HI.st?.can_undo && !HI.busy, null, { timeout: 10000 }).catch(() => {}); await sleep(200);
    // ---- what is kept is made as if pressed slowly, and nothing stays behind for a later press
    const said = async () => J(await ev(() => window.SENT)), anew = () => ev(() => { window.SENT = []; });
    await anew(); await hold();
    for (const b of ["#hi-undo", "#hi-redo", "#hi-undo"]) await page.click(b, { timeout: 2000 }).catch(() => {});
    await go(); await quiet();
    check((await cur()) === top - 1 && await said() === J(["undo", "redo", "undo"]), `↶ ↷ ↶ pressed in a row from the newest step: ↷ takes its press while the first ↶ is on its way, one step back in the end (step ${await cur()}, ${await said()})`);
    if (REAL) {
      // the project is read again in the middle of the step (it letters the page: "running")
      await anew(); await hold();
      await page.click("#hi-redo", { timeout: 2000 }).catch(() => {});
      const mid = await ev(() => { MG.job.pages[0].hist = { ...MG.job.pages[0].hist, undo: false, redo: false, locked: "running" }; histRender(); return document.querySelector("#hi-undo").disabled; });
      await page.click("#hi-undo", { timeout: 2000 }).catch(() => {});
      await go(); await quiet();
      check(!mid && (await cur()) === top - 1 && await said() === J(["redo", "undo"]), `the project read again while its own step runs: ↶ stays on and takes the press (step ${await cur()}, ${await said()})`);
      // … and again when it goes on to the next part of the step (first erased, then lettered): the page asks for its steps then, as
      // it does each time while the list is open
      for (const list of [false, true]) {
        await anew(); if (list) { await ev(() => histPopOpen()); await sleep(200); }
        await hold(); await ev(() => { const s = window.historySource; window.GET = s.get; s.get = async (...a) => ({ ...(await window.GET.apply(s, a)), can_undo: false, can_redo: false, locked: "running" }); window.ASKED = HI.asking; });
        const b = list ? "#hi-pop-" : "#hi-";
        await page.click(b + "redo", { timeout: 2000 }).catch(() => {});
        const on = [];
        for (const state of ["erasing", "lettering"]) { await ev((x) => { MG.job = { ...MG.job, state: x }; MG.job.pages[0].hist = { ...MG.job.pages[0].hist, undo: false, redo: false, locked: "running", n: 90 + x.length }; histRender(); }, state); await sleep(150); on.push(await ev((q) => !document.querySelector(q).disabled && !document.querySelector("#hi-pop .hi-lock"), b + "undo")); }
        await ev(() => { MG.job = { ...MG.job, state: "translating" }; histRender(); }); await sleep(150); on.push(await ev((q) => !document.querySelector(q).disabled, b + "undo"));
        const asked = await ev(() => { window.historySource.get = window.GET; return HI.asking - window.ASKED; });
        await page.click(b + "undo", { timeout: 2000 }).catch(() => {});
        await go(); await quiet(); if (list) await ev(() => histPopClose(false));
        check(asked > 0 && on.every(Boolean) && (await cur()) === top - 1 && await said() === J(["redo", "undo"]), `… at every part of the step, the list ${list ? "open" : "closed"} (${J(on)}, asked ${asked} times, step ${await cur()}, ${await said()})`);
      }
      // … and asked in the step's time, answered only after the step's own answer: its "running" is over by then
      await anew(); await hold();
      await ev(() => { const s = window.historySource; window.GET = s.get; s.get = async () => { await new Promise((r) => { window.LATE = r; }); return { page: "001", cursor: 0, steps: [], can_undo: false, can_redo: false, locked: "running" }; }; });
      await page.click("#hi-redo", { timeout: 2000 }).catch(() => {});
      await ev(() => { MG.job = { ...MG.job, state: "lettering" }; histRender(); });
      const lateAsked = await ev(() => typeof window.LATE === "function");
      await go(); await quiet();
      await ev(() => { window.historySource.get = window.GET; window.LATE?.(); }); await sleep(200); s = await st();
      check(lateAsked && !s.u && s.r && await ev(() => !HI.st.locked) && (await cur()) === top, `… a question of the step's time, answered after the step: ↶ stays on (asked ${lateAsked}, ↶ off ${s.u}, lock "${await ev(() => HI.st.locked)}", step ${await cur()})`);
      await ev(() => window.histRefresh()); await sleep(300);
      await page.keyboard.press("Control+z"); await quiet();
    }
    await anew(); await hold();
    for (const k of ["y", "y", "y", "z"]) await page.keyboard.press("Control+" + k);
    await go(); await quiet();
    check((await cur()) === top - 1 && await said() === J(["redo", "undo"]), `↷ three times where one step is left, then ↶: the two that cannot be made are passed over, the ↶ is not (step ${await cur()}, ${await said()})`);
    await page.keyboard.press("Control+y"); await quiet();
    dialogs = []; answer = false; await anew(); await hold();
    for (let i = 0; i < 3; i++) await page.keyboard.press("Control+z");
    await page.fill(`#mg-units textarea[data-tr="${uid}"]`, "ZZ typed meanwhile"); await ev(() => document.activeElement.blur());
    await go(); await page.waitForFunction(() => !HI.busy, null, { timeout: 20000 }); await sleep(400);
    const no = { asked: dialogs.length, sent: await said(), kept: await ev(() => HI.next.length) };
    answer = true; await ev(() => { MG.dirty.clear(); mgRender(); });
    await page.keyboard.press("Control+y"); await quiet(); await anew();
    await page.keyboard.press("Control+z"); await quiet();
    check(no.asked === 1 && no.sent === J(["undo"]) && no.kept === 0 && (await cur()) === top - 1 && await said() === J(["undo"]),
      `↶ three times, a line typed meanwhile, the question answered No: the third press goes too, and the next ↶ is one step (${J(no)}, then ${await said()}, step ${await cur()})`);
    await page.keyboard.press("Control+y"); await quiet();
    if (REAL) {
      const cur2 = async () => (await (await fetch(hp.replace(/001$/, "002"))).json()).cursor;
      await ev(async () => { await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/edit`, { page: "002", units: [{ id: MG.job.pages[1].units[0].id, tr: "ZZ second page" }] }); await mgOpen(MG.job.id, true); });
      await anew(); await hold();
      await page.keyboard.press("Control+z"); await page.keyboard.press("Control+z");
      await ev(() => { MG.page = 1; mgRender(); document.activeElement?.blur(); });
      await page.keyboard.press("Control+z");
      await go(); await quiet();
      check((await cur()) === top - 1 && (await cur2()) === 0 && await said() === J(["undo", "undo"]), `↶ twice, the page turned, ↶ there: one step on each page, the second press of the page left is dropped (steps ${await cur()} and ${await cur2()})`);
      await ev(() => { MG.page = 0; mgRender(); }); await page.keyboard.press("Control+y"); await quiet();
      await anew(); await hold();
      await page.keyboard.press("Control+z"); await page.keyboard.press("Control+z");
      await ev(() => { drOpen(); }); await page.waitForFunction(() => DR.open, null, { timeout: 5000 });
      await go(); await quiet();
      check((await cur()) === top - 1 && await said() === J(["undo"]), `🎨 Draw opened while a step is on its way: no kept step is made under it (step ${await cur()}, ${await said()})`);
      await page.waitForFunction(() => DR.ed?.ready, null, { timeout: 20000 }); await page.click("#dr-close"); await page.waitForFunction(() => !DR.open, null, { timeout: 5000 });
      await page.keyboard.press("Control+y"); await quiet();
    }

    // ---- keys inside a text field: the browser's own undo, the history untouched
    const c0 = await cur();
    await page.click(`#mg-units textarea[data-tr="${uid}"]`); await page.keyboard.press("End"); await page.keyboard.type(" xyz");
    await page.keyboard.press("Control+z"); await sleep(400);
    const inField = await ev((id) => document.querySelector(`#mg-units textarea[data-tr="${id}"]`).value, uid);
    check((await cur()) === c0 && !inField.endsWith(" xyz"),
      `Ctrl+Z in a line's text field: the field's own undo ("${inField}"), the page history stays at step ${c0}`);
    await ev(() => { document.activeElement.blur(); MG.dirty.clear(); mgRender(); });
    // the reader: the keys do nothing there
    await ev(() => mgrOpen("tr")); await page.keyboard.press("Control+z"); await sleep(400);
    check((await cur()) === c0 && await ev(() => MGR.open), "📖 reader mode: Ctrl+Z does nothing to the page history");
    await ev(() => mgrClose());

    // ---- unsaved line edits: asked first; cancel keeps them and changes nothing
    await page.fill(`#mg-units textarea[data-tr="${uid}"]`, "ZZ unsaved");
    await ev(() => document.activeElement.blur());
    dialogs = []; answer = false;
    await page.click("#hi-undo"); await sleep(300);
    check(dialogs.length === 1 && dialogs[0] === I.en["hist.dirtyAsk"] && (await cur()) === c0 && await ev((id) => document.querySelector(`#mg-units textarea[data-tr="${id}"]`).value === "ZZ unsaved" && MG.dirty.has(0), uid),
      "↶ with unsaved line edits asks first; Cancel keeps them and the history");
    answer = true; await ev(() => { MG.dirty.clear(); mgRender(); });

    // ---- an agent's edit (header X-Willtoon-Who: agent) and the 🕘 list
    await ev(async ([id, u]) => {
      const r = await fetch(`/api/projects/${encodeURIComponent(id)}/edit`, { method: "POST", headers: { "Content-Type": "application/json", "X-Willtoon-Who": "agent" },
        body: JSON.stringify({ page: "001", units: [{ id: u, tr: "ZZ agent line" }] }) });
      if (!r.ok) throw new Error("agent edit " + r.status);
      await mgOpen(id, MG.job?.id === id);
    }, [jid, uid]);
    await page.click("#hi-list-btn");
    await page.waitForFunction(() => document.querySelectorAll("#hi-pop .hi-step").length >= 3, null, { timeout: 10000 });
    const list = async () => ev(() => [...document.querySelectorAll("#hi-pop .hi-step")].map((li) => ({ who: li.querySelector(".hi-who")?.textContent || "", what: li.querySelector(".hi-what").textContent,
      ago: li.querySelector(".hi-ago")?.textContent || "", undone: li.classList.contains("undone"), op: getComputedStyle(li).opacity,
      strike: getComputedStyle(li.querySelector(".hi-what")).textDecorationLine, color: getComputedStyle(li).color })));
    let L = await list();
    check(L[0].who === "Agent" && L[0].what === "1 line edited" && /ago$/.test(L[0].ago) && L[1].who === "You" && L.at(-1).what === "First translation" && !L.at(-1).who
      && await ev(() => document.querySelector("#hi-list-btn").getAttribute("aria-expanded") === "true"),
      `🕘 lists the steps newest first: ${L.map((x) => `${x.who || "·"} ${x.what}`).join(" | ")}`);
    // ↶ at the drawer's foot: the same step as the one beside Apply
    check(await ev(() => !document.querySelector("#hi-pop-undo").disabled && document.querySelector("#hi-pop-undo").textContent === document.querySelector("#hi-undo").textContent),
      "the drawer's ↶ follows the one beside Apply");
    await page.click("#hi-pop-undo");
    await page.waitForFunction(() => !HI.busy && document.querySelector("#hi-pop .hi-step.undone"), null, { timeout: 20000 });
    L = await list();
    check(L[0].undone && Number(L[0].op) === 1 && L[0].strike.includes("line-through") && L[0].color === "rgb(107, 107, 115)" && L[0].ago.includes("undone") && !L[1].undone && (await toasts()).includes("Undone: Agent, 1 line edited"),
      "the user undoes the agent's step: it stays in the list in grey text, struck through, with the word \"undone\" (no fading: 4.5 : 1 kept); the toast names the Agent");
    await page.keyboard.press("Escape");
    check(await ev(() => document.querySelector("#hi-pop").hidden && document.activeElement === document.querySelector("#hi-list-btn")), "Esc closes the list, the focus goes back to 🕘");

    // ---- a refusal from the server as a sentence: ↷ brings the agent's step back, then the page is made to believe there
    // is one more step to redo (there is none)
    await ev(async () => { await histDo("redo"); HI.st = { ...HI.st, can_redo: true }; await histDo("redo"); });
    const tR = await toasts();
    check(tR.includes("Redone: Agent, 1 line edited") && tR.includes(I.en["code.no_redo"]) && !tR.some((x) => /no_redo|409/.test(x)),
      `↷ redoes the agent's step; one redo too many is refused with the page's sentence: "${I.en["code.no_redo"]}"`);

    // ---- locked: the translator model works on the page (🈂 Re-translate page)
    await page.waitForFunction(() => !HI.busy, null, { timeout: 10000 });
    let sawLock = null;
    if (REAL) {
      await ev(async () => { await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/redo`, { page: "001", what: "translate" }); await mgOpen(MG.job.id, true); });
      for (let k = 0; k < 40 && !sawLock; k++) {
        const g = await (await fetch(hp)).json();
        if (g.locked) { await ev(() => mgRefresh()); await sleep(100); sawLock = { g, ui: await st() }; }
        else await sleep(100);
      }
    }
    if (!sawLock) {
      if (REAL) skip("the real lock was not seen while the page was re-translated (it ended too fast): the lock is shown from a stand-in answer");
      FAKE.locked = "waiting";
      await page.route(hp, (route) => route.fulfill({ contentType: "application/json", body: J({ page: "001", cursor: 1, steps: [], can_undo: false, can_redo: false, locked: "waiting" }) }));
      await ev(() => { HI.sig = ""; HI.st = null; MG.job.pages[0].hist = undefined; histRender(); });
      await page.waitForFunction(() => HI.st && HI.st.locked, null, { timeout: 5000 });
      sawLock = { g: { locked: "waiting" }, ui: await st() };
    }
    const lockText = I.en["hist.lockedTitle"].replace("{why}", I.en["hist.lock." + sawLock.g.locked] || I.en["hist.lock.other"]);
    check(sawLock.ui.u && sawLock.ui.r && sawLock.ui.ut === lockText && sawLock.ui.rt === lockText, `a locked page (${sawLock.g.locked}): ↶ and ↷ off, their title says why: "${sawLock.ui.ut}"`);
    // (the real work can end between two looks at the page: the lock is read again in the same moment as the key; ended,
    // a stand-in lock takes its place for that moment)
    const z = await ev(() => {
      document.activeElement?.blur();
      const st0 = HI.st, was = st0?.locked || "", n0 = document.querySelectorAll("#toast div").length;
      if (!was) HI.st = { ...st0, locked: "waiting" };
      const locked = HI.st.locked;
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true, cancelable: true }));
      const sent = HI.busy;
      if (!was) HI.st = st0;
      return { locked, real: !!was, sent, said: [...document.querySelectorAll("#toast div")].slice(n0).map((d) => d.textContent) };
    });
    check(!z.sent && z.said.includes(I.en["hist.lockedTitle"].replace("{why}", I.en["hist.lock." + z.locked] || I.en["hist.lock.other"])),
      `Ctrl+Z on a locked page: the toast says why, nothing is sent (${J(z)})`);
    if (SHOTS) await page.locator(".mg-edit-head").screenshot({ path: path.join(SHOTS, "history_locked_en.png") });
    if (REAL) {
      await page.waitForFunction(() => MG.job.state === "done" && !(MG.job.redo || []).length, null, { timeout: 60000 });
      await ev(async () => { await mgOpen(MG.job.id, true); });
      await page.waitForFunction(() => HI.st && !HI.st.locked, null, { timeout: 10000 });
      await page.click("#hi-list-btn");
      await page.waitForFunction(() => HI.st?.steps && document.querySelectorAll("#hi-pop .hi-step").length >= 4, null, { timeout: 10000 });
      L = await list();
      check(L[0].who === "Gemma" && L[0].what === "page re-translated" && L[1].who === "Agent" && L[2].who === "You" && !L.some((x) => x.undone), `after 🈂 Re-translate page the newest step is the translator model's: "${L[0].who} · ${L[0].what}", below it the agent's and the user's`);
      await page.keyboard.press("Escape");
    } else {
      await page.unroute(hp); FAKE.locked = ""; await ev(() => { HI.sig = ""; histRender(); });
      skip("the translator model's step (who-label Gemma) after 🈂 Re-translate page (needs the real routes)");
    }

    // ---- 🎨 the editor: its unsaved stroke first, then the stored step
    if (REAL) {
      await ev(() => { MG.dirty.clear(); mgRender(); });
      await page.click("#dr-open");
      await page.waitForFunction(() => DR.open && DR.ed?.ready && document.querySelector("#dr-stage .dr-page")?.complete, null, { timeout: 20000 });
      await ev(() => DR.queue);
      const hash = () => ev(async () => (await drCall("info", {})).hash.top);
      const H0 = await hash();
      await ev(() => drQ(() => drStroke([[[200, 600], [400, 600]]], "brush")));
      const H1 = await hash();
      await page.click("#dr-save"); await page.waitForFunction(() => document.querySelector("#dr-status").textContent === "Saved." && !HI.busy, null, { timeout: 20000 });
      const rev1 = await ev(() => DR.ed.rev);
      await page.waitForFunction(() => HI.st?.can_undo && HI.st.steps?.length, null, { timeout: 10000 });
      check(await ev(() => DR.ed.undo.length === 0 && HI.st.steps.at(-1).what === "draw" && HI.st.steps.at(-1).who === "user"), "🎨 💾 Save: one stored step (You · drawing saved); the in-tab steps before it are let go");
      await ev(() => drQ(() => drStroke([[[200, 800], [400, 800]]], "brush")));
      const H2 = await hash();
      check(H2 !== H1 && await ev(() => !document.querySelector("#hi-undo").disabled && document.querySelector("#dr-undo").hidden && document.querySelector("#dr-redo").hidden),
        "Draw has one ↶ and one ↷: those of row 1 (no second set on the rail)");
      await page.click("#hi-undo"); await ev(() => DR.queue);
      check((await hash()) === H1 && await ev((r) => DR.ed.rev === r && DR.ed.undo.length === 0, rev1), "↶ first takes back the unsaved stroke (in the tab: the stored drawing is untouched)");
      await page.click("#hi-undo");
      await page.waitForFunction((r) => !HI.busy && DR.ed?.ready && DR.ed.rev > r, rev1, { timeout: 20000 });
      await ev(() => DR.queue);
      const H3 = await hash(), stored = await (await fetch(`${BASE}/api/projects/${jid}/draw/001`)).json();
      check(H3 === H0 && await ev(() => DR.open) && (await toasts()).includes("Undone: You, drawing saved") && !stored.layers?.top,
        `then the stored step: the saved drawing is undone on the server (rev ${rev1} → ${stored.rev}, no top layer) and the editor shows it (the layers as loaded)`);
      await page.keyboard.press("Control+Shift+z");
      await page.waitForFunction((r) => !HI.busy && DR.ed?.ready && DR.ed.rev > r, stored.rev, { timeout: 20000 });
      await ev(() => DR.queue);
      check((await hash()) === H1, "Ctrl+Shift+Z in the editor: the stored drawing step is redone (the stroke is back)");
      if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "history_editor_en.png") });
      await page.keyboard.press("Escape");
    } else skip("🎨 the editor's unsaved stroke, then the stored drawing step (needs the real routes and the drawing store's steps)");

    // ---- the rename and the buttons in three languages (screenshots of the buttons and the list)
    for (const l of ["en", "ja", "ko"]) {
      await ev((x) => { const s = document.querySelector("#ui-lang"); s.value = x; s.dispatchEvent(new Event("change", { bubbles: true })); }, l); await sleep(250);
      const w = await ev(() => ({ tr: document.querySelector("#mg-retranslate").textContent, rd: document.querySelector("#mg-reread").textContent,
        line: document.querySelector("#mg-units [data-line-redo]")?.textContent, trT: document.querySelector("#mg-retranslate").title, rdT: document.querySelector("#mg-reread").title,
        lineT: document.querySelector("#mg-units [data-line-redo]")?.title, undo: document.querySelector("#hi-undo").textContent, redo: document.querySelector("#hi-redo").textContent }));
      const R = RENAMED[l], old = [w.tr, w.rd, w.line, w.trT, w.rdT, w.lineT];
      check(w.tr === R.tr && w.rd === R.rd && w.line === R.line && old.every((x) => !R.redo.test(x)) && R.redo.test(w.redo) && w.undo === I[l]["hist.undo"],
        `${l}: ${w.tr} / ${w.rd} / ${w.line} (no "${R.redo.source}" on them); the history's ${w.undo} / ${w.redo}`);
      check(await ev(() => mgNowWhat({ redo: [{ page: "001", what: "translate" }, { page: "002", what: "read" }, { page: "003", what: "line" }] })) ===
        [I[l]["now.redoFew"], I[l]["now.rereadFew"], I[l]["now.linesFew"]].map((x, i) => x.replace("{list}", I[l]["now.page"].replace("{n}", String(i + 1)))).join(" · "),
        `${l}: ⏳ Now names the waiting work with the new words`);
      if (SHOTS) {
        await page.locator(".mg-edit-head").screenshot({ path: path.join(SHOTS, `history_bar_${l}.png`) });
        await ev(() => document.querySelector(".mg-edit-head").scrollIntoView({ block: "start" }));
        await page.click("#hi-list-btn"); await page.waitForFunction(() => document.querySelectorAll("#hi-pop .hi-step").length >= 2, null, { timeout: 10000 });
        const b = await page.locator(".mg-edit-head").boundingBox(), p = await page.locator("#hi-pop").boundingBox();
        await page.screenshot({ path: path.join(SHOTS, `history_list_${l}.png`), clip: { x: Math.min(b.x, p.x) - 4, y: b.y - 4, width: Math.max(b.width, p.x + p.width - b.x) + 8, height: p.y + p.height - b.y + 8 } });
        await page.keyboard.press("Escape");
      }
    }
    await ev((x) => { const s = document.querySelector("#ui-lang"); s.value = x; s.dispatchEvent(new Event("change", { bubbles: true })); }, "en");

    // ---- 🈂 on a page with nothing to translate (no line with an original text): said, nothing asked, sent or changed
    const layout = path.join(data, "data", "users", "local", "projects", jid, "layout", "002.json"), lay = JSON.parse(fs.readFileSync(layout, "utf8"));
    fs.writeFileSync(layout, JSON.stringify({ ...lay, units: lay.units.map((u) => ({ ...u, src: "" })) }));
    await ev(async () => { document.querySelectorAll("#toast div").forEach((x) => x.remove()); await mgAction("redo", { page: "002", what: "translate" }); });
    const stale = await toasts();   // (this tab still shows the page as it was, with its original texts)
    check(J(stale) === J(["No text found on this page."]), `Re-translate from a tab that does not know it yet: the app refuses it, the page says so in its own words (${J(stale)})`);
    await ev(async () => { await mgOpen(MG.job.id, true); MG.page = 1; mgRender(); });
    const gone = [], seenPost = (r) => { if (r.method() === "POST") gone.push(r.url()); };
    page.on("request", seenPost);
    const asked0 = dialogs.length;
    await ev(() => { document.querySelectorAll("#toast div").forEach((x) => x.remove()); document.querySelector("#mg-retranslate").click(); }); await sleep(500);
    check(await ev(() => !document.querySelector("#rp") || document.querySelector("#rp").hidden) && (await toasts()).includes("No text found on this page.")
      && dialogs.length === asked0 && !gone.some((u) => /\/redo$/.test(u)), `Re-translate on a page with nothing to translate: said, no box, no question, nothing sent (${J(await toasts())})`);
    await ev(() => ovClose("rp"));
    const noRedo = await fetch(`${BASE}/api/projects/${jid}/redo`, { method: "POST", headers: { "content-type": "application/json" }, body: J({ page: "002", what: "translate" }) });
    const noSays = await noRedo.text();
    check(noRedo.status === 400 && /nothing to translate/.test(noSays), `... and the app refuses it when it is asked all the same (${noRedo.status} ${noSays.slice(0, 100)})`);
    // (one line of it: not marked, and it says why)
    gone.length = 0;
    const lineOn = await ev(() => { document.querySelectorAll("#toast div").forEach((x) => x.remove()); const b = document.querySelector("#mg-units [data-line-redo]"); b.click(); return b.classList.contains("on"); });
    check(!lineOn && J(await toasts()) === J(["This line has no source text to translate. Fill in its source text first, or ask your AI agent."]) && !(await ev(() => MG.dirty.has(MG.page))) && !gone.length,
      `"Translate again" on one of its lines: it says why, the line is not marked, nothing sent (${J(await toasts())})`);
    page.off("request", seenPost);
    fs.writeFileSync(layout, JSON.stringify(lay));
    await ev(async () => { await mgOpen(MG.job.id, true); MG.page = 0; mgRender(); });

    // ---- markup from the server goes nowhere: a step whose who / what / id hold markup
    await page.route(hp, (route) => route.fulfill({ contentType: "application/json", body: J({ page: "001", cursor: 1, can_undo: true, can_redo: false, locked: "<b id=pwn4>x</b>",
      steps: [{ id: '"><b id="pwn1">', who: '<b id="pwn2">x</b>', what: '<b id="pwn3">x</b>', n: "<i>", t: "x", undone: false }] }) }));
    await ev(() => { HI.sig = ""; MG.job.pages[0].hist = undefined; histRender(); });
    await page.click("#hi-list-btn"); await page.waitForFunction(() => HI.st?.steps?.length === 1 && document.querySelector("#hi-pop .hi-step"), null, { timeout: 5000 });
    check(await ev(() => !document.querySelector("#pwn1, #pwn2, #pwn3, #pwn4") && document.querySelector("#hi-pop .hi-what").textContent === I18N.en["hist.what.other"]
      && document.querySelector("#hi-undo").disabled && document.querySelector("#hi-undo").title.endsWith(I18N.en["hist.lock.other"] + ".")),
      "a step whose who / what / id / lock hold markup: nothing is injected (an unknown what is \"a change\", an unknown lock \"locked right now\")");
    await page.keyboard.press("Escape"); await page.unroute(hp);


    check(csp.length === 0, "the site's Content-Security-Policy reported no violation" + (csp.length ? ": " + [...new Set(csp)].slice(0, 5).join(" | ") : ""));
    check(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
    log(REAL ? "these checks ran against the server's real history routes" : "these checks ran against a stand-in of the history routes");
    await ctx.close();
  } catch (e) {
    check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.stack);
    log("page errors:", errors.slice(0, 5).join(" | "));
  } finally {
    await browser.close();
    if (local) local.kill("SIGTERM");
    skips.forEach((s) => log("  skipped:", s));
    log(`RESULT: ${pass} passed, ${fails.length} failed, ${skips.length} skipped`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
})();

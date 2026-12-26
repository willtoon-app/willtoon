// SPDX-License-Identifier: AGPL-3.0-only
// A 320 px phone sweep of the boxes that marked lines, who translates and the My AI Agent button added, in all 15 languages of the page
// (the longest first: it, ru, fr, de, pl, uk, then the rest). For each box shown, every visible element is measured:
//   overflow  an element past the 320 px window (outside a box that scrolls on purpose), or the page scrolling sideways;
//   ellipsis  a text cut with "…" (text-overflow: ellipsis on a box narrower than its text) or a line clamp in effect
//             (not a closed preview that shows the whole text when tapped: .ac-clip, role=button, aria-expanded=false);
//   cut       a text box with overflow hidden / clip whose text is wider or taller than the box;
//   spill     a button's or label's text running out of its own box;
//   wide      a button wider than the screen;
//   overlap   two controls or text pieces drawn over each other.
// The boxes:
//   local, the real server (tests/e2e/stand_in_server.py, no model, no GPU): the marked lines (a tick on each line, the
//     comment box, the review row of a line the agent redid), the two buttons in ✎ Edit mode's Lines sheet, the panel,
//     "Redo with this app"; the top bar's ⋯ menu with the My AI Agent button (the project page, Edit mode closed);
//   local, stub routes as tests/ui_who.js: the Who-translates choice of the new-project form, a waiting project (the head,
//     the waiting lines, the page grid unfolded), a project that waits for the choice, the My AI Agent part of ⚙ Settings;
//   local, stub routes (part "atx"): 🖼 Text on the artwork in the new-project form ("Speech bubbles and narration only"
//     ticked), a piece kept as in the original in ✎ Edit mode's lines, its row in ⚙ Settings › New projects;
// "Finish the rest with this app" asks with the browser's own confirm(): the browser lays it out, so it is not measured.
// Made-up names, pictures and lines only.
// Usage: node tests/ui_phone_new.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_PHONE_SHOTS=<folder> saves a picture of every box that fails; UI_PHONE_LANGS=it,ru limits the languages;
// UI_PHONE_PARTS=marks,who,atx,hosted,tr,keep limits the parts; UI_PHONE_CSS=<file> adds those rules, to show the sweep catches a bad look)
const fs = require("fs");
const os = require("os");
const net = require("net");
const path = require("path");
const http = require("http");
const crypto = require("crypto");
const { spawn, spawnSync } = require("child_process");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));

const REPO = path.join(__dirname, "..");
const WEB = path.join(REPO, "web");
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let pass = 0; const fails = [], skips = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } return ok; };
const skip = (msg) => { skips.push(msg); log("SKIP:", msg); };
const SHOTS = process.env.UI_PHONE_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const ALL_LANGS = ["it", "ru", "fr", "de", "pl", "uk", "es", "pt", "id", "vi", "zh-hans", "zh-hant", "ja", "ko", "en"];
const LANGS = process.env.UI_PHONE_LANGS ? process.env.UI_PHONE_LANGS.split(",") : ALL_LANGS;
const PARTS = process.env.UI_PHONE_PARTS ? process.env.UI_PHONE_PARTS.split(",") : ["marks", "who", "atx"];
const PW = 320, PH = 700;
const J = (o) => JSON.stringify(o);
const EXTRA_CSS = process.env.UI_PHONE_CSS ? fs.readFileSync(process.env.UI_PHONE_CSS, "utf8") : "";
// a phone of 320 px; with UI_PHONE_CSS the extra rules join every page of it
async function phoneCtx(browser) {
  const ctx = await browser.newContext({ viewport: { width: PW, height: PH }, locale: "en-US", isMobile: true, hasTouch: true, bypassCSP: !!EXTRA_CSS });
  if (EXTRA_CSS) await ctx.addInitScript((css) => { const add = () => { const sh = new CSSStyleSheet(); sh.replaceSync(css); document.adoptedStyleSheets = [...document.adoptedStyleSheets, sh]; };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", add); else add(); }, EXTRA_CSS);
  return ctx;
}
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

// ---------------------------------------------------------------- the measure (runs in the page)
// roots: CSS selectors of the boxes; returns the problems found, each { kind, el, text, box }
const MEASURE = (roots) => {
  const vw = document.documentElement.clientWidth, out = [];
  const shown = (el) => {
    if (!el.getClientRects().length || !el.checkVisibility()) return false;   // (text in a closed fold has a place, but is not seen)
    const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2) return false;
    for (let p = el; p && p !== document.documentElement; p = p.parentElement) {
      const c = getComputedStyle(p);
      if (c.display === "none" || c.visibility === "hidden" || Number(c.opacity) === 0) return false;
      if (c.clip && c.clip !== "auto") return false;
      if (c.clipPath && /inset\(50%|circle\(0/.test(c.clipPath)) return false;
    }
    return true;
  };
  const CTRL = "button, a[href], select, summary, label, input:not([type=hidden]), textarea, .who-tile, [role=button]";
  const isCtrl = (el) => el.matches(CTRL);
  const isField = (el) => el.matches("input, textarea, select");
  const ownText = (el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
  const scroller = (el) => { for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) { const c = getComputedStyle(p);
    if (/(auto|scroll)/.test(c.overflowX) && p.scrollWidth > p.clientWidth + 1 && p.getBoundingClientRect().right <= vw + 0.5) return p; } return null; };
  const name = (el) => el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (el.classList.length ? "." + [...el.classList].slice(0, 2).join(".") : "");
  const add = (kind, el, extra) => { const r = el.getBoundingClientRect();
    out.push({ kind, el: name(el), text: (el.textContent || el.value || "").trim().replace(/\s+/g, " ").slice(0, 60),
      box: { l: Math.round(r.left), r: Math.round(r.right), w: Math.round(r.width), sw: el.scrollWidth, cw: el.clientWidth, sh: el.scrollHeight, ch: el.clientHeight }, ...extra }); };
  // the part of an element that shows: a box that scrolls or clips its content cuts the element's rectangle to its own
  const clipOf = (el) => { let c = { left: -1e9, top: -1e9, right: 1e9, bottom: 1e9 };
    for (let p = el.parentElement; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
      const s = getComputedStyle(p), q = p.getBoundingClientRect();
      if (s.overflowX !== "visible") c = { ...c, left: Math.max(c.left, q.left), right: Math.min(c.right, q.right) };
      if (s.overflowY !== "visible") c = { ...c, top: Math.max(c.top, q.top), bottom: Math.min(c.bottom, q.bottom) };
    } return c; };
  let seen = 0;
  for (const sel of roots) for (const root of document.querySelectorAll(sel)) {
    if (!shown(root)) continue;
    seen++;
    const els = [root, ...root.querySelectorAll("*")].filter(shown);
    for (const el of els) {
      const c = getComputedStyle(el), r = el.getBoundingClientRect(), text = (el.textContent || "").trim().length > 0;
      const cl = clipOf(el), vr = Math.min(r.right, cl.right), vl = Math.max(r.left, cl.left);
      if (vr - vl > 1 && (vr > vw + 0.5 || vl < -0.5) && !scroller(el)) add("overflow", el);
      if (isField(el)) { if (r.width > vw + 0.5) add("wide", el); continue; }
      if (el.closest('.ac-clip[role="button"][aria-expanded="false"]')) continue;   // a preview: one tap shows it whole
      if (c.textOverflow === "ellipsis" && el.scrollWidth > el.clientWidth + 1) add("ellipsis", el);
      if (c.webkitLineClamp && c.webkitLineClamp !== "none" && el.scrollHeight > el.clientHeight + 1) add("ellipsis", el, { clamp: c.webkitLineClamp });
      if (text && c.textOverflow !== "ellipsis" && /(hidden|clip)/.test(c.overflowX) && el.scrollWidth > el.clientWidth + 1) add("cut", el, { axis: "x" });
      if (text && /(hidden|clip)/.test(c.overflowY) && el.scrollHeight > el.clientHeight + 1) add("cut", el, { axis: "y" });
      if (text && /(auto|scroll)/.test(c.overflowX) && el.scrollWidth > el.clientWidth + 1 && !el.matches("pre, code, pre *")) add("overflow", el, { scrolls: "sideways" });
      if (isCtrl(el) && text && c.overflowX === "visible" && el.scrollWidth > el.clientWidth + 2 && el.clientWidth > 0) add("spill", el);
      if (isCtrl(el) && r.width > vw + 0.5) add("wide", el);
    }
    // overlap: controls and text pieces (not inside a control), never one inside the other
    const parts = els.filter((el) => el !== root && (isCtrl(el) || (ownText(el) && !el.closest(CTRL))) && getComputedStyle(el).position !== "fixed");
    const rects = parts.map((el) => { const c = clipOf(el); return [...el.getClientRects()].map((q) => ({ left: Math.max(q.left, c.left), right: Math.min(q.right, c.right), top: Math.max(q.top, c.top), bottom: Math.min(q.bottom, c.bottom) }))
      .filter((q) => q.right - q.left > 1 && q.bottom - q.top > 1); });
    for (let i = 0; i < parts.length; i++) for (let k = i + 1; k < parts.length; k++) {
      const a = parts[i], b = parts[k];
      if (a.contains(b) || b.contains(a)) continue;
      if ((a.tagName === "LABEL" && (a.htmlFor && a.htmlFor === b.id)) || (b.tagName === "LABEL" && b.htmlFor && b.htmlFor === a.id)) continue;
      const hit = rects[i].some((p) => rects[k].some((q) => Math.min(p.right, q.right) - Math.max(p.left, q.left) > 2 && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 2));
      if (hit) add("overlap", a, { with: name(b) + " " + (b.textContent || "").trim().slice(0, 30) });
    }
  }
  const page = document.documentElement.scrollWidth - vw;
  if (page > 1) out.push({ kind: "overflow", el: "page", text: "the page scrolls sideways by " + page + " px", box: {} });
  return { seen, problems: out };
};

// with UI_PHONE_CSS: the extra rules are in this part's page (else a green run would prove nothing)
async function extraIn(page, part) {
  if (!EXTRA_CSS) return;
  check(await page.evaluate(() => document.adoptedStyleSheets.length > 0), `${part}: the extra rules (UI_PHONE_CSS) are in the page`);
}
// one box in one language: measured, a check, a picture when it fails
async function sweep(page, lang, label, roots, opt = {}) {
  const m = await page.evaluate(MEASURE, roots);
  if (!m.seen) { check(!!opt.mayHide, `${lang} · ${label}: shown` + (opt.mayHide ? " (not offered here)" : " — the box did not show")); return m; }
  const bad = m.problems;
  if ((bad.length || process.env.UI_PHONE_ALLSHOTS) && SHOTS) {
    const f = path.join(SHOTS, `${lang}_${label.replace(/[^a-z0-9]+/gi, "_")}.png`);
    await page.evaluate((s) => { for (const sel of s) { const el = document.querySelector(sel); if (el && el.getClientRects().length) { el.scrollIntoView({ block: "start" }); break; } } }, roots).catch(() => {});
    await page.screenshot({ path: f }).catch(() => {});
  }
  check(bad.length === 0, `${lang} · ${label}: nothing cut, clipped, past ${PW} px or overlapping` + (bad.length ? ` — ${bad.length}: ` + bad.slice(0, 6).map((b) => `${b.kind} ${b.el} "${b.text}" ${J(b.box)}${b.with ? " with " + b.with : ""}${b.axis ? " " + b.axis : ""}`).join(" | ") : ""));
  return m;
}
// the language is in the page: its words loaded (a pack's too), and a word of this feature in it
const langReady = (page, l) => page.waitForFunction((c) => typeof uiLang === "function" && uiLang() === c && document.documentElement.lang === c
  && (c === "en" || (typeof I18N_PACKS === "undefined" || !i18nPackNeeded?.(c) || !!I18N_PACKS[c])), l, { timeout: 15000 }).then(() => true, () => false);

// ================================================================ part 1: marks on the real local server
async function partMarks(browser) {
  const py = appPython();
  if (!py) { skip("marks: no Python 3.11+ with aiohttp and Pillow (set TRANSAPP_PYTHON)"); return; }
  const core = await import(path.join(REPO, "mcp", "draw_core.mjs"));
  const W = 800, H = 1100, pic = core.newLayer(W, H), d = pic.data;
  const rect = (x0, y0, x1, y1, v) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const i = (y * W + x) * 4; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; } };
  rect(0, 0, W, H, 255);
  for (const [x0, y0, x1, y1] of [[100, 150, 380, 400], [420, 450, 700, 700]]) { rect(x0, y0, x1, y0 + 6, 0); rect(x0, y1 - 6, x1, y1, 0); rect(x0, y0, x0 + 6, y1, 0); rect(x1 - 6, y0, x1, y1, 0); }
  const PIC = Buffer.from(core.encodePNG(pic));
  const port = await freePort(), data = scratchDir("ui_phone_");
  const local = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", "0.2"], { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
  local.stdout.on("data", () => {}); local.stderr.on("data", () => {});
  const BASE = `http://127.0.0.1:${port}`;
  const errors = [];
  try {
    for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    const ctx = await phoneCtx(browser);
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (dl) => dl.accept());
    const ev = (f, a) => page.evaluate(f, a);
    const until = (f, a, ms = 20000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
    const ready = () => page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof mkAfterRender === "function" && !!window.AgentPresence, null, { timeout: 20000 });
    await page.goto(BASE + "/?lang=en"); await ready();
    await extraIn(page, "marks");
    const jid = await ev(async (b64) => {
      const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), fd = new FormData();
      fd.append("urls", ""); fd.append("title", "ZZ phone marks project"); fd.append("options", JSON.stringify(mgFormOptions()));
      for (const n of ["001.png", "002.png"]) fd.append("pages", new File([bin], n, { type: "image/png" }), n);
      const r = await apiUpload("/api/projects", fd); await mgLoad(); await mgOpen(r.id); return r.id;
    }, PIC.toString("base64"));
    await page.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages.every((p) => p.done && p.units.length > 0), null, { timeout: 90000 });
    const srv = async (p, body, agent) => {
      const r = await fetch(BASE + p, { method: body === undefined ? "GET" : "POST", headers: { ...(body === undefined ? {} : { "Content-Type": "application/json" }), ...(agent ? { "X-Willtoon-Who": "agent" } : {}) },
        body: body === undefined ? undefined : J(body) });
      return { status: r.status, body: await r.json().catch(() => null) };
    };
    const open = async () => { await ev(async (id) => { await mgOpen(id, MG.job?.id === id); MG.page = 0; MG.view = "tr"; mgRender(); window.topFit?.(); }, jid); await sleep(400); };
    // ✎ Edit mode with its Lines sheet (a phone): the ticks, the comment boxes and the two marks buttons are there
    const edit = async () => {
      await ev(() => window.edOn?.() || edOpen()); await sleep(300);
      if (await ev(() => edPhone() && !ED.sheet)) await page.click("#ed-lines-btn").catch(() => {});   // (a closed sheet keeps its size, unseen)
      await sleep(300);
    };
    await open(); await edit();
    const units = await ev(() => MG.job.pages[0].units.map((u) => ({ id: u.id, tr: u.tr, keep: !!u.keep, src: u.src })));
    const [L1, L2] = units.filter((u) => u.src && !u.keep).map((u) => u.id);
    const rowSel = (id) => `#mg-units .mg-unit[data-u="${id}"]`;
    await until(() => [...document.querySelectorAll("#mg-units input[data-mk]")].every((i) => !i.disabled));
    await page.click(`${rowSel(L1)} input[data-mk]`);
    await page.click(`${rowSel(L2)} input[data-mk]`);
    await until(() => document.querySelectorAll("#mg-units .mk-note").length >= 2);
    await page.fill(`${rowSel(L2)} .mk-note textarea`, "a made-up comment, long enough to wrap over two lines on a phone").catch(() => {});
    await page.locator(`${rowSel(L2)} .mk-note textarea`).blur().catch(() => {});
    await sleep(600);
    // the agent redoes line 1: its mark is finished, the line shows its review row
    const tr = units.find((u) => u.id === L1).tr;
    for (let k = 0; k < 80; k++) { const r = await srv(`/api/projects/${jid}/edit`, { page: "001", units: [{ id: L1, tr: tr + " made-up redo" }] }, true); if (r.status !== 409 && r.status !== 400) break; await sleep(250); }
    await sleep(800);
    const done = await until(() => document.querySelectorAll("#mg-units .mk-rec").length >= 1, null, 15000);
    if (!done) { await open(); await edit(); await until(() => document.querySelectorAll("#mg-units .mk-rec").length >= 1, null, 8000); }
    check(await ev(() => !!document.querySelector("#mg-units .mk-rec") && document.querySelectorAll("#mg-units .mk-note").length >= 1),
      "marks: one line redone by the agent (its review row), one still marked with its comment box");
    const enTitle = await ev(() => mkT("panel.title"));
    for (const l of LANGS) {
      await page.goto(`${BASE}/?lang=${l}`); await ready();
      const ok = await langReady(page, l);
      await open();
      await sweep(page, l, "top bar (the project page)", ["header"]);
      await page.click("#top-more").catch(() => {});
      await until(() => document.querySelector("#top-menu")?.classList.contains("open"), null, 3000);
      await sweep(page, l, "top menu with My AI Agent", ["#top-menu"]);
      await page.click("#top-more").catch(() => {});
      await sleep(150);
      await edit();
      await until(() => !document.querySelector("#mk-top")?.hidden && document.querySelectorAll("#mg-units .mk-rec, #mg-units .mk-note").length >= 2, null, 10000);
      const word = await ev(() => mkT("panel.title"));
      check(ok && (l === "en" || word !== enTitle), `${l} · marks: the page is in this language ("${word}")`);
      await sweep(page, l, "marked lines (ticks, comment box, review row)", ["#mg-units"]);
      await sweep(page, l, "the two marks buttons (✎ Edit mode's Lines sheet)", ["#mk-top"]);
      await page.click("#mk-agent");
      await until(() => !document.querySelector("#mk-pop")?.hidden, null, 5000);
      await sleep(250);
      await sweep(page, l, "marks panel", ["#mk-pop"]);
      await page.keyboard.press("Escape"); await sleep(200);
      await page.click("#mk-app").catch(() => {});
      const dlg = await until(() => !document.querySelector("#mk-dlg")?.hidden && !!document.querySelector("#mk-dlg .mk-dlg-box"), null, 4000);
      if (dlg) { await sleep(200); await sweep(page, l, "Redo with this app dialog", ["#mk-dlg .mk-dlg-box"]); await page.keyboard.press("Escape"); await ev(() => window.mkAppClose?.()); }
      else check(false, `${l} · Redo with this app dialog: shown`);
      await sleep(150);
    }
    await ctx.close();
  } finally {
    local.kill();
    check(errors.length === 0, "marks: no page error" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  }
}

// ================================================================ part 2: who translates, stub routes (as tests/ui_who.js)
const FONTS = { en_comic: "Comic (rounded hand)" };
const TT = (dir) => ({ direction: dir, directions: [dir], fonts: FONTS, size_factor: 0.9, caps: false, honorifics: false });
const WHO_FEAT = { modes: ["app", "agent", "me", "mix"], finish_rest: true, style_note: true, letter_when: "page" };
const STUB_LANGS = ["en", "ja", "ko"];
const info = () => ({
  version: "test", installed: { layout: true, lama: true, llm: true, ocr: { "manga-ocr": true, vlm: true } },
  langs: Object.fromEntries(STUB_LANGS.map((c) => [c, { name: c, native: c, source: { page_rtl: false, strip_ratio: 3, ocr: ["vlm"], honorifics: false }, target: TT("horizontal") }])),
  sources: STUB_LANGS, faces: [], pairs: [], default: { src: "ja", dst: "en" }, honorifics: ["drop", "keep"],
  features: { links: false, koharu: false, who: WHO_FEAT }, limits: { max_pages: 300 }, models: { default: { label: "m", default: true } },
});
const PG = (name, who, o) => ({ name, src: name + ".png", w: 800, h: 1200, done: false, v: 1, units: [], who, ...o });
const U = (id, src, tr, o) => ({ id, kind: "text", bbox: [10, 10 + id * 100, 60, 90 + id * 100], bubble: true, src, tr, low: false, keep: false,
  fit: { size: 40, mode: "fit", dir: "h" }, scale: null, font: null, dir: null, pending: false, src_read: null, ...o });
const ME_UNITS = [U(1, "made-up a", "made-up A"), U(2, "made-up b", "made-up B"), U(3, "made-up c", "made-up C"), U(4, "made-up d", ""), U(5, "made-up e", "")];
const AG_UNITS = [1, 2, 3, 4, 5, 6].map((i) => U(i, "made-up " + i, i < 6 ? "made-up T" + i : ""));
const AW = { agent: { pages: 2, pages_done: 0, lines: 12, filled: 9, lettered: 7 }, me: { pages: 1, pages_done: 0, lines: 5, filled: 3, lettered: 0 } };
const BASE0 = { finished: 0, reader: { rtl: false, strip: false }, urls: [], uploads: [], timings: {} };
const NAMES = Array.from({ length: 9 }, (_, i) => String(i + 1).padStart(3, "0"));
const JOBS = {
  "zz-wait": { ...BASE0, id: "zz-wait", title: "ZZ made-up project with a rather long name for a phone", state: "awaiting", note_code: "await_both", awaiting: AW,
    options: { src: "ja", dst: "en", font: "en_comic", who: "mix", style_note: "keep it casual" },
    who_pages: { "001": "app", "002": "agent", "003": "agent", "004": "me" },
    pages: [PG("001", "app", { done: true }), PG("002", "agent", { lines: { of: 6, filled: 5, lettered: 4 }, units: AG_UNITS }),
      PG("003", "agent", { lines: { of: 6, filled: 4, lettered: 3 } }), PG("004", "me", { lines: { of: 5, filled: 3, lettered: 0 }, units: ME_UNITS })] },
  "zz-mix": { ...BASE0, id: "zz-mix", title: "ZZ made-up mix", state: "awaiting", note_code: "await_choose", awaiting: { choose: 9 },
    options: { src: "ja", dst: "en", font: "en_comic", who: "mix" }, who_pages: {}, pages: NAMES.map((n) => PG(n, "choose")) },
  // 🖼 "Speech bubbles and narration only": a balloon, a piece on drawn art and a sound word left as in the original
  "zz-atx": { ...BASE0, id: "zz-atx", title: "ZZ made-up narration only", state: "done", options: { src: "ja", dst: "en", font: "en_comic", art_text: "narration" },
    pages: [PG("001", "app", { done: true, units: [U(1, "made-up a", "made-up A"), U(2, "made-up sign", "made-up SIGN", { bubble: false, keep: true, art: true }),
      U(3, "made-up bang", "made-up BANG", { kind: "sfx", bubble: false, keep: true, art: true })] })] },
};
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
async function stubPage(page) {
  page.settings = { targets: {}, sources: {}, form: {} };
  const json = (b) => ({ status: 200, body: JSON.stringify(b) });
  const answer = (p, m, body) => {
    if (p === "/api/info") return json(info());
    if (p === "/api/settings") { if (m === "PUT" && body) page.settings = body; return json(page.settings); }
    if (p === "/api/projects") return json({ jobs: Object.values(JOBS).map((j) => ({ ...j, pages: undefined, n_pages: j.pages.length, n_done: j.pages.filter((x) => x.done).length })), current: null, queue: [] });
    const act = p.match(/^\/api\/projects\/([^/]+)\/(who|finish|style_note)$/);
    if (act && m === "POST") return json(act[2] === "style_note" ? { style_note: String(body?.style_note || "") } : { who_pages: body?.pages || {}, queued: true, retranslate: [], marked: [], skipped: [] });
    const one = p.match(/^\/api\/projects\/([^/]+)$/);
    if (one && JOBS[one[1]]) return json(JOBS[one[1]]);
    if (/\/history\//.test(p)) return json({ cursor: 0, can_undo: false, can_redo: false, locked: "", queued: 0, steps: [] });
    if (p === "/api/favorites") return json({ projects: {}, order: [] });
    if (p === "/api/orders") return json({ projects: [], library: [] });
    return json({});
  };
  await page.route("**/api/**", async (route) => {
    const req = route.request(), p = new URL(req.url()).pathname, m = req.method();
    if (/\/file\/(src|out)\//.test(p)) return route.fulfill({ status: 200, contentType: "image/png", body: PNG });
    let body = null; try { body = JSON.parse((req.postDataBuffer() || Buffer.alloc(0)).toString("utf8") || "{}"); } catch (e) { body = null; }
    const r = answer(p, m, body);
    return route.fulfill({ status: r.status, contentType: "application/json", body: r.body });
  });
  await page.route(/^http:\/\/transapp\.test\/(\?.*)?$/, (r) => r.fulfill({ contentType: "text/html",
    body: fs.readFileSync(path.join(WEB, "index.html"), "utf8").replace(/\s+integrity="sha384-[^"]*"/g, "") }));
  for (const f of fs.readdirSync(WEB)) {
    const full = path.join(WEB, f);
    if (!fs.statSync(full).isFile() || !/\.(js|css|svg|png|json|webmanifest)$/.test(f)) continue;
    const type = { js: "text/javascript", css: "text/css", svg: "image/svg+xml", png: "image/png", json: "application/json", webmanifest: "application/manifest+json" }[f.split(".").pop()];
    await page.route("http://transapp.test/static/" + f, (r) => r.fulfill({ contentType: type + "; charset=utf-8", body: fs.readFileSync(full) }));
  }
  await page.route(/^http:\/\/transapp\.test\/static\/mcp\/[a-z_]+\.(mjs|json)$/, (r) => {
    const name = new URL(r.request().url()).pathname.split("/").pop(), real = path.join(WEB, "mcp", name);
    if (!fs.existsSync(real)) return r.fulfill({ status: 404, body: "" });
    return r.fulfill({ contentType: (name.endsWith(".json") ? "application/json" : "text/javascript") + "; charset=utf-8", body: fs.readFileSync(real) });
  });
  await page.route(/^http:\/\/transapp\.test\/static\/i18n\/[a-z-]+\.js$/, (r) => {
    const real = path.join(WEB, "i18n", new URL(r.request().url()).pathname.split("/").pop());
    return r.fulfill({ contentType: "text/javascript", body: fs.existsSync(real) ? fs.readFileSync(real) : "/* none */" });
  });
}
async function partWho(browser) {
  const errors = [];
  const ctx = await phoneCtx(browser);
  // an agent seen a minute ago (so the waiting lines and the 🤖 choice show their full words, not the dimmed ones)
  await ctx.addInitScript(() => { const t = setInterval(() => { const P = window.AgentPresence; if (P && P.seen) { P.seen("*", Date.now() - 60000); clearInterval(t); } }, 30); });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", (dl) => dl.dismiss());
  await stubPage(page);
  const ev = (f, a) => page.evaluate(f, a);
  const until = (f, a, ms = 6000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
  const enWait = "Waiting for translations";
  try {
    for (const l of LANGS) {
      await page.goto(`http://transapp.test/?lang=${l}`, { waitUntil: "networkidle" });
      const ok = await langReady(page, l);
      await sleep(250);
      if (l === LANGS[0]) await extraIn(page, "who");
      const formIn = () => until(() => { const f = document.querySelector("#who-form"); return !!f && !f.hidden && f.getClientRects().length > 0 && !!f.querySelector(".who-opt"); }, null, 4000);
      if (!(await formIn())) { await page.click('header a[href="#manga"]').catch(() => {}); await formIn(); }
      await sleep(150);
      // the new-project form: the four choices; the style note's box and hint shown with ✍ Me, then 🔀 Mix
      await page.click('.who-opt[data-who="me"]', { force: true }).catch(() => {});
      await sleep(150);
      await sweep(page, l, "Who-translates choice (Me)", ["#who-form"]);
      await page.click('.who-opt[data-who="mix"]', { force: true }).catch(() => {});
      await sleep(150);
      await sweep(page, l, "Who-translates choice (Mix)", ["#who-form"]);
      await page.click('.who-opt[data-who="app"]', { force: true }).catch(() => {});
      // a waiting project: the head, the waiting lines, the grid unfolded
      await ev((i) => mgOpen(i), "zz-wait");
      await until(() => MG.job?.id === "zz-wait" && !document.querySelector("#who-box")?.hidden);
      await sleep(250);
      const st = await ev(() => document.querySelector("#mg-state")?.textContent || "");
      check(ok && (l === "en" ? st.includes(enWait) : !st.includes(enWait)), `${l} · who: the page is in this language ("${st.slice(0, 40)}")`);
      await sweep(page, l, "waiting project head", ["#mg-head", "#mg-state"], { mayHide: true });
      await sweep(page, l, "waiting lines", ["#who-wait"]);
      await page.click("#who-grid-box > summary").catch(() => {});
      await until(() => document.querySelector("#who-grid-box")?.open);
      await sleep(200);
      await sweep(page, l, "page grid (waiting project)", ["#who-box"]);
      // a project that waits for the choice: the grid open from the start, nine pages, and no fold to open (web/who.js
      // whoGridHtml draws Mix before its start as a plain open box: no <details>, no <summary>), as ui_who.js checks
      await ev((i) => mgOpen(i), "zz-mix");
      await until(() => MG.job?.id === "zz-mix" && !document.querySelector("#who-box")?.hidden);
      await until(() => document.querySelector("#who-grid")?.dataset.choose === "1");
      await sleep(250);
      const mix = await ev(() => {
        const box = document.querySelector("#who-box .who-grid-box");
        return { open: !!box && box.tagName === "DIV" && box.classList.contains("open") && box.getClientRects().length > 0,
          fold: !!document.querySelector("#who-grid-box, #who-box .who-grid-box > summary"),
          tiles: document.querySelectorAll("#who-grid[data-choose='1'] .who-tile").length };
      });
      check(mix.open && !mix.fold && mix.tiles === 9,
        `${l} · who: a project waiting for the choice shows its page grid open, no fold (${mix.tiles} pages${mix.fold ? ", a fold" : ""})`);
      await sweep(page, l, "page grid (choose who translates)", ["#who-box"]);
      // the My AI Agent button (behind ⋯) opens ⚙ Settings at its part
      await page.click("#top-more").catch(() => {});
      await until(() => document.querySelector("#top-menu")?.classList.contains("open"), null, 3000);
      await sweep(page, l, "top menu with My AI Agent (who page)", ["#top-menu"]);
      await page.click("#agent-btn").catch(() => {});
      await until(() => !document.querySelector("#settings")?.hidden && !document.querySelector("#set-sec-agent")?.hidden, null, 4000);
      await sleep(250);
      await sweep(page, l, "Settings: My AI Agent part", ["#set-sec-agent"]);
      await page.keyboard.press("Escape"); await sleep(150);
    }
  } finally {
    await ctx.close();
    check(errors.length === 0, "who: no page error" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  }
}

// ================================================================ part "atx": 🖼 text on the artwork, stub routes
// The New project box with "Speech bubbles and narration only" ticked (its longer hint, the greyed sound-effects switch),
// a left piece in the lines list ("kept as in the original"), the row in ⚙ Settings › New projects.
async function partAtx(browser) {
  const errors = [];
  const ctx = await phoneCtx(browser);
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", (dl) => dl.dismiss());
  await stubPage(page);
  const ev = (f, a) => page.evaluate(f, a);
  const until = (f, a, ms = 6000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
  try {
    for (const l of LANGS) {
      await page.goto(`http://transapp.test/?lang=${l}`, { waitUntil: "networkidle" });
      const ok = await langReady(page, l);
      check(ok, `${l} · atx: the page is in this language`);
      await sleep(250);
      if (l === LANGS[0]) await extraIn(page, "atx");
      const formIn = () => until(() => { const f = document.querySelector("#mg-atx-row"); return !!f && f.getClientRects().length > 0; }, null, 4000);
      if (!(await formIn())) { await page.click('header a[href="#manga"]').catch(() => {}); await formIn(); }
      await page.click('.atx-opt[data-atx="narration"]', { force: true }).catch(() => {});
      await sleep(150);
      check(await ev(() => document.querySelector('input[name="mg-atx"][value="narration"]').checked && document.querySelector("#mg-sfx").disabled),
        `${l} · atx: narration ticked, the sound-effects switch greyed`);
      await sweep(page, l, "Text on the artwork (narration ticked)", ["#mg-atx-row"]);
      await page.click('.atx-opt[data-atx="all"]', { force: true }).catch(() => {});
      await ev((i) => mgOpen(i), "zz-atx");
      await until(() => MG.job?.id === "zz-atx" && !!document.querySelector('#mg-units [data-art-left="2"]'));
      await sleep(250);
      // (the lines are ✎ Edit mode's: on a phone in its Lines sheet)
      await ev(() => window.edOn?.() || edOpen()); await sleep(300);
      if (await ev(() => edPhone() && !ED.sheet)) await page.click("#ed-lines-btn").catch(() => {});   // (a closed sheet keeps its size, unseen)
      await sleep(300);
      await ev(() => document.querySelector('#mg-units .mg-unit[data-u="2"]')?.scrollIntoView({ block: "start" }));
      await sweep(page, l, "✎ Edit mode's lines: a piece kept as in the original", ['#mg-units .mg-unit[data-u="2"]', '#mg-units .mg-unit[data-u="3"]']);
      await ev(() => window.edOn?.() && edClose({ force: true })); await sleep(150);
      await ev(() => settingsOpen());
      await until(() => !document.querySelector("#settings").hidden && document.querySelector("#set-atx-row").getClientRects().length > 0, null, 4000);
      await ev(() => document.querySelector("#set-atx-row").scrollIntoView({ block: "center" }));
      await sleep(150);
      await sweep(page, l, "Settings: text on the artwork", ["#set-atx-row"]);
      await page.keyboard.press("Escape"); await sleep(150);
    }
  } finally {
    await ctx.close();
    check(errors.length === 0, "atx: no page error" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  }
}


(async () => {
  const browser = await chromium.launch();
  try {
    if (PARTS.includes("marks")) await partMarks(browser);
    if (PARTS.includes("who")) await partWho(browser);
    if (PARTS.includes("atx")) await partAtx(browser);
  } catch (e) {
    fails.push("the run stopped: " + (e.stack || e));
    log("FAIL: the run stopped:", e.stack || e);
  } finally {
    await browser.close().catch(() => {});
  }
  log(`RESULT: ${pass} passed, ${fails.length} failed` + (skips.length ? `, ${skips.length} skipped` : ""));
  for (const f of fails) log("FAILED:", f);
  process.exit(fails.length ? 1 : 0);
})();

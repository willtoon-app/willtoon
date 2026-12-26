// SPDX-License-Identifier: AGPL-3.0-only
// Browser test: whatever is open when the page's language changes speaks the new language at once, nothing stays in the
// old one (web/i18n.js setUiLang → applyI18n + uiRelang; tSay keeps the recipe of a sentence said at a moment).
// Against the local app (tests/e2e/stand_in_server.py: the real server with the stand-in worker, no model, no GPU) with
// one made-up project. Each case opens something in English, then the page goes to Korean, then to Japanese; each time
// THE STALE CHECK looks at every visible text on the page: a text that is an English sentence of the app's word tables
// (whole, or the fixed part of a sentence with places) whose Korean / Japanese words differ is a leftover and fails.
// The cases: the project screen; a toast still showing (toast.done, as an own project's end says it);
// ⚙ Settings; the bottom bar's boxes; the export box; the
// history list; the Find bar, its ⋯ menu and its list of proper nouns; the reader.
// The words of the toast are also checked word for word (i18n.js in the new language).
// No page error, no CSP violation.
// Usage: node tests/ui_relang.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_RELANG_SHOTS=<folder> saves a screenshot of each case in Korean)
const fs = require("fs");
const os = require("os");
const net = require("net");
const path = require("path");
const { spawn, spawnSync } = require("child_process");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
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
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } return ok; };
const skip = (msg) => { skips.push(msg); log("SKIP:", msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SHOTS = process.env.UI_RELANG_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const J = (o) => JSON.stringify(o);

const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
const CSP0 = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim();
function makePage(core) {   // a made-up page with three framed places for text (the stand-in reader finds a line in each)
  const W = 800, H = 1100, pic = core.newLayer(W, H), d = pic.data;
  const rect = (x0, y0, x1, y1, v) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const i = (y * W + x) * 4; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; } };
  rect(0, 0, W, H, 255);
  for (const [x0, y0, x1, y1] of [[100, 150, 380, 400], [420, 450, 700, 700], [80, 760, 360, 1000]]) { rect(x0, y0, x1, y0 + 6, 0); rect(x0, y1 - 6, x1, y1, 0); rect(x0, y0, x0 + 6, y1, 0); rect(x1 - 6, y0, x1, y1, 0); }
  return Buffer.from(core.encodePNG(pic));
}

// ---------------------------------------------------------------- THE STALE CHECK (run in the page)
// every visible text on the page against the English sentences of the word tables whose words in `lang` differ:
// a whole sentence (4+ characters), or the longest fixed part (8+ characters) of a sentence with {places}. Texts under
// an element marked with another language (a language's own name, a person's words) are not the page's words.
const STALE = (lang) => {
  const tables = {};
  const add = (name, tb) => { if (tb && typeof tb === "object" && tb.en) tables[name] = tb; };
  /* eslint-disable no-undef */
  if (typeof I18N !== "undefined") add("I18N", I18N);
  if (typeof ABOUT_I18N !== "undefined") add("ABOUT_I18N", ABOUT_I18N);
  if (typeof ACCESS_I18N !== "undefined") add("ACCESS_I18N", ACCESS_I18N);
  if (typeof DRAW_I18N !== "undefined") add("DRAW_I18N", DRAW_I18N);
  if (typeof EXPORTS_I18N !== "undefined") add("EXPORTS_I18N", EXPORTS_I18N);
  if (typeof FIND_I18N !== "undefined") add("FIND_I18N", FIND_I18N);
  if (typeof FRAMES_I18N !== "undefined") add("FRAMES_I18N", FRAMES_I18N);
  if (typeof LAYOUT_I18N !== "undefined") add("LAYOUT_I18N", LAYOUT_I18N);
  if (typeof LINES_I18N !== "undefined") add("LINES_I18N", LINES_I18N);
  if (typeof MARKS_I18N !== "undefined") add("MARKS_I18N", MARKS_I18N);
  if (typeof MISSED_I18N !== "undefined") add("MISSED_I18N", MISSED_I18N);
  if (typeof NOW_I18N !== "undefined") add("NOW_I18N", NOW_I18N);
  if (typeof READER_I18N !== "undefined") add("READER_I18N", READER_I18N);
  if (typeof SETTINGS_I18N !== "undefined") add("SETTINGS_I18N", SETTINGS_I18N);
  if (typeof WHO_I18N !== "undefined") add("WHO_I18N", WHO_I18N);
  /* eslint-enable no-undef */
  const plain = (s) => String(s).replace(/<[^>]*>/g, "").replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim();
  const whole = new Map(), parts = [];
  for (const [name, tb] of Object.entries(tables)) {
    for (const [k, v] of Object.entries(tb.en)) {
      if (typeof v !== "string") continue;
      const w = typeof i18nTableWord === "function" && name !== "I18N" ? i18nTableWord(name, tb, lang, k) : tb[lang]?.[k];
      if (typeof w !== "string") continue;
      const e = plain(v), x = plain(w);
      if (e === x) continue;
      if (!/\{\w+\}/.test(e)) { if (e.length >= 4) whole.set(e, name + " " + k); continue; }
      const lit = e.split(/\{\w+\}/).map((s) => s.trim()).reduce((a, b) => (b.length > a.length ? b : a), "");
      if (lit.length >= 10 && / \S/.test(lit) && !x.includes(lit)) parts.push([lit, name + " " + k]);
    }
  }
  const vis = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden" && getComputedStyle(e).opacity !== "0";
  const out = new Map();
  const seen = new Set();
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = walk.nextNode());) {
    const el = n.parentElement;
    if (!el || seen.has(el) || el.closest("script, style, template, textarea, select, [contenteditable=true], [hidden], [aria-hidden=true]") || !vis(el)) continue;
    const lg = (el.closest("[lang]")?.getAttribute("lang") || "").toLowerCase();
    if (lg && lg !== lang && !lg.startsWith(lang + "-")) continue;
    seen.add(el);
    const own = plain([...el.childNodes].filter((c) => c.nodeType === 3).map((c) => c.textContent).join(" "));
    // (a sentence written with markup inside: the element's whole text, when its children are inline words only)
    const all = [...el.children].every((c) => /^(B|I|EM|STRONG|A|CODE|KBD|SPAN|SMALL|BR)$/.test(c.tagName) && !c.children.length) ? plain(el.textContent) : own;
    const where = el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (el.className && typeof el.className === "string" ? "." + el.className.trim().split(/\s+/)[0] : "");
    for (const s of new Set([own, all])) {
      if (s.length < 4) continue;
      if (whole.has(s)) { out.set(whole.get(s), where + " " + s.slice(0, 90)); continue; }
      for (const [lit, key] of parts) if (s.includes(lit)) { out.set(key, where + " " + s.slice(0, 90)); break; }
    }
  }
  return [...out].map(([k, s]) => `${k}: "${s}"`);
};

(async () => {
  const browser = await chromium.launch();
  let local = null;
  const errors = [], csp = [];
  try {
    const py = appPython();
    if (!py) { skip("the local app (no Python 3.11+ with aiohttp and Pillow found; set TRANSAPP_PYTHON)"); return; }
    const core = await import(path.join(REPO, "mcp", "draw_core.mjs"));
    const PIC = makePage(core);
    const port = await freePort();
    local = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", scratchDir("ui_relang_"), "--port", String(port), "--delay", "0.2"],
      { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
    local.stdout.on("data", () => {}); local.stderr.on("data", (d) => { if (process.env.UI_RELANG_VERBOSE) process.stderr.write("[local] " + d); });
    const BASE = `http://127.0.0.1:${port}`;
    for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    const CSP_L = CSP0.replace(/\{\{[A-Z_]+\}\}/g, "").replace(/;\s*upgrade-insecure-requests/, "");
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: "en-US" });
    await ctx.route(BASE + "/", async (route) => {   // (the page's CSP, as the hosted app sends it)
      try { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP_L } }); } catch (e) { /* closed */ }
    });
    await ctx.exposeBinding("__cspSeen", (s, v) => { csp.push(v); });
    await ctx.addInitScript(() => { try { localStorage.setItem("transapp_ui_lang", "en"); } catch (e) { /* (none) */ }
      document.addEventListener("securitypolicyviolation", (e) => window.__cspSeen(e.violatedDirective + " " + e.blockedURI)); });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (d) => d.accept());
    await page.goto(BASE + "/");
    await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof setUiLang === "function", null, { timeout: 20000 });
    const ev = (f, a) => page.evaluate(f, a);
    // the top-left logo (an SVG) loads: the server says image/svg+xml (a wrong type is refused: nosniff)
    const logo = await ev(async () => { const i = document.querySelector(".brand img"); if (!i) return null; if (!i.complete) await new Promise((r) => { i.onload = i.onerror = r; }); return { w: i.naturalWidth, src: i.getAttribute("src") }; });
    check(!!logo && logo.w > 0, "the top-left logo loads " + J(logo));
    const lang = async (l) => { await ev((x) => setUiLang(x), l); await page.waitForFunction((x) => uiLang() === x && !I18N_WAS && document.documentElement.lang === x, l); await sleep(500); };
    const closeAll = async () => {
      await ev(() => { if (typeof FD !== "undefined" && FD.open && typeof fdClose === "function") fdClose(false); if (typeof MGR !== "undefined" && MGR.open) mgrClose();
        if (typeof ED !== "undefined" && ED.open) edClose({ force: true });
        if (typeof OV !== "undefined" && OV.open) ovClose(OV.open, false); });
      await page.keyboard.press("Escape"); await sleep(250);
    };
    // one case: opened in English, then the stale check in Korean and in Japanese (and back to English)
    const relang = async (name, openIt, extra) => {
      await closeAll(); await lang("en");
      const ok = await openIt();
      if (ok === false) { skip(`${name}: could not be opened here`); return; }
      await sleep(400);
      for (const l of ["ko", "ja"]) {
        await lang(l);
        const st = await ev(STALE, l);
        check(st.length === 0, `${name}: page language ${l}: nothing left in English ` + (st.length ? J(st.slice(0, 6)) : ""));
        if (extra) await extra(l);
        if (SHOTS && l === "ko") await page.screenshot({ path: path.join(SHOTS, `relang-${name.replace(/[^a-z0-9]+/gi, "_")}-ko.png`) });
      }
      await lang("en");
    };

    // ---- the own project: one made-up page, lettered by the stand-in; its toast
    const jid = await ev(async ([b64]) => {
      const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), fd = new FormData();
      fd.append("urls", ""); fd.append("title", "ZZ relang project"); fd.append("options", JSON.stringify(mgFormOptions()));
      fd.append("pages", new File([bin], "001.png", { type: "image/png" }), "001.png");
      const r = await apiUpload("/api/projects", fd);
      await mgLoad(); await mgOpen(r.id); return r.id;
    }, [PIC.toString("base64")]);
    // the app's own "… is done." toast (projects.js, a run's end), still showing when the page goes to Korean
    const doneToast = await page.waitForFunction(() => [...document.querySelectorAll("#toast div")].some((d) => d.textContent.includes("ZZ relang project")), null, { timeout: 90000 })
      .then(() => true, () => false);
    if (check(doneToast, "the app's own toast at the end of the project's run shows")) {
      await lang("ko");
      const tt = await ev(() => ({ toast: [...document.querySelectorAll("#toast div")].map((d) => d.textContent), want: t("toast.done", { title: "ZZ relang project" }) }));
      check(tt.toast.includes(tt.want), `the app's own "is done" toast, still showing, is worded again in Korean ("${tt.want}") ` + J(tt.toast));
      await lang("en");
    }
    await page.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages.every((p) => p.done && p.units.length > 0), null, { timeout: 90000 });
    await sleep(800);
    // the project screen in ✎ Edit mode, a toast still showing
    await relang("✎ Edit mode, a toast", async () => {
      await ev(() => { MG.view = "side"; mgRender(); const k = "toast.done", v = { title: mgName(MG.job) }; toast(typeof tLater === "function" ? tLater(t, k, v) : t(k, v), false, 60000); });
      await ev(() => edOpen());
      return true;
    }, async (l) => {
      const w = await ev(() => ({ toast: [...document.querySelectorAll("#toast div")].map((d) => d.textContent), want: t("toast.done", { title: mgName(MG.job) }) }));
      check(w.toast.includes(w.want), `a toast still showing is worded again in ${l} ("${w.want}") ` + J(w.toast));
    });
    await ev(() => { document.querySelectorAll("#toast div").forEach((d) => d.remove()); });
    await ev(() => { if (ED.open) edClose({ force: true }); }); await sleep(300);   // (⚙, the bottom bar, the ⋯ menu lie under it)
    const click = (sel) => async () => { const e = await page.$(sel); if (!e || !(await e.isVisible())) return false; await e.click(); await sleep(400); return true; };
    await relang("⚙ Settings", click("#btn-settings"));
    await relang("Why Willtoon? (the bottom bar)", async () => { if (!(await click("#ab-why")())) return false;
      return page.waitForSelector("#ww-h", { state: "visible", timeout: 15000 }).then(() => true, () => false); });
    await relang("Useful tools (the bottom bar)", click("#ab-tools"));
    await relang("the project's ⋯ menu", click("#rd-more"));
    await relang("the export box", async () => { if (!(await click("#rd-more")())) return false; return click("#ex-open")(); });
    const inEdit = async () => (await ev(() => typeof ED !== "undefined" && ED.open)) || click("#rd-edit")();   // (🔍, 🕘 and the lines: ✎ Edit mode)
    await relang("the history list", async () => (await inEdit()) && click("#hi-list-btn")());
    // a marked line (its comment box, the page tick's line) and the marks panel (web/marks.js, drawn again by mgRender)
    await relang("a marked line and the marks panel", async () => {
      if (!(await inEdit())) return false;
      const box = await page.$("#mg-units input[data-mk]");
      if (!box) return false;
      await box.click(); await sleep(600);
      const ag = await page.$("#mk-agent");
      if (ag && (await ag.isVisible())) { await ag.click(); await sleep(500); }
      return true;
    });
    await closeAll(); await inEdit();
    for (const b of await page.$$("#mg-units input[data-mk]:checked")) { await b.click(); await sleep(300); }   // (the tick taken away)
    await closeAll();
    // the new-project form (languages, who translates, the start button's words: newproject.js mgFormTexts, who.js)
    await relang("the new-project form", async () => { const b = await page.$("#mg-new"); if (b && (await b.isVisible())) await b.click(); else await ev(() => ncShow(true)); await sleep(500); return !!(await page.$("#mg-src")); });
    await ev(async (id) => { await mgOpen(id); }, jid);
    await relang("the Find bar", async () => (await inEdit()) && click("#fd-open")());
    await relang("the Find bar's ⋯ menu", async () => (await inEdit()) && (await click("#fd-open")()) && click("#fd-more")());
    await relang("the Find bar's list of proper nouns", async () => (await inEdit()) && (await click("#fd-open")()) && (await click("#fd-more")()) && click("#fd-names-sw")());
    await relang("the reader", click("#mg-read"));
    // the stale check itself sees a leftover (a toast said as finished words, the way it was before)
    await lang("en");
    await ev(() => toast(t("toast.done", { title: "ZZ" }), false, 20000));
    await lang("ko");
    const neg = await ev(STALE, "ko");
    check(neg.some((x) => x.includes("toast.done")), "the stale check sees a toast said as finished English words " + J(neg.slice(0, 3)));
    await ev(() => document.querySelectorAll("#toast div").forEach((d) => d.remove()));
    await lang("en");
    // a recipe that fails when worded again keeps its words; the other kept sentences still follow the language
    await ev(() => { toast(() => { if (uiLang() !== "en") throw new Error("made-up failure"); return "ZZ kept words"; }, false, 20000);
      toast(tLater(t, "toast.done", { title: "ZZ two" }), false, 20000); });
    await lang("ja");
    const bad = await ev(() => ({ toast: [...document.querySelectorAll("#toast div")].map((d) => d.textContent), want: t("toast.done", { title: "ZZ two" }) }));
    check(bad.toast.includes("ZZ kept words") && bad.toast.includes(bad.want), "a recipe that fails keeps its words, the next toast is worded again " + J(bad.toast));
    await ev(() => document.querySelectorAll("#toast div").forEach((d) => d.remove()));
    await lang("en");
    await ctx.close();
    check(errors.length === 0, "no page error " + J(errors.slice(0, 5)));
    check(csp.length === 0, "no CSP violation " + J(csp.slice(0, 5)));
  } catch (e) {
    fails.push("exception: " + (e.stack || e.message).split("\n").slice(0, 3).join(" | "));
    log("FAIL: exception", e.stack || e.message);
  } finally {
    await browser.close().catch(() => {});
    if (local) local.kill();
  }
  for (const f of fails) log("  failed:", f);
  log(`${pass} / ${pass + fails.length} passed${skips.length ? `, ${skips.length} skipped` : ""}`);
  process.exit(fails.length ? 1 : 0);
})();

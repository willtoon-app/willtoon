// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of 🖼 "Text on the artwork" (index.html #mg-atx / #set-atx, web/newproject.js mgAtx*, web/app.js
// settingsRender / settingsSave, web/lines.js; transapp/art_text.py; tests/test_art_text.py checks the server side):
//   1. The new-project form (local, stub routes as tests/ui_who.js): the two choices, Translate everything at first, the
//      hint per choice, the sound-effects switch greyed with its reason under "Speech bubbles and narration only", the
//      option sent with the start, the form back to the default after it, the ⚙ Settings default taken.
//   2. ⚙ Settings › New projects: the row shows the stored default; saved as form.art_text; the form follows.
//   3. The lines list of a project with "narration only": a left piece says "kept as in the original" (its tooltip says
//      why), the keep box is the existing un-keep; an un-kept piece and the balloon say nothing of it.
//   5. The words: every key the feature uses has English words; none says "chapter".
// Made-up names, pictures and lines only. Usage: node tests/ui_art_text.js   (Playwright from ~/node_modules)
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const REPO = path.join(__dirname, "..");
const WEB = path.join(REPO, "web");
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } return ok; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------- the stub server (as tests/ui_who.js)
const LANGS = ["en", "ja", "ko"];
const FONTS = { en_comic: "Comic (rounded hand)" };
const T = (dir) => ({ direction: dir, directions: [dir], fonts: FONTS, size_factor: 0.9, caps: false, honorifics: false });
const info = () => ({
  version: "test", installed: { layout: true, lama: true, llm: true, ocr: { "manga-ocr": true, vlm: true } },
  langs: Object.fromEntries(LANGS.map((c) => [c, { name: c, native: c, source: { page_rtl: false, strip_ratio: 3, ocr: ["vlm"], honorifics: false }, target: T("horizontal") }])),
  sources: LANGS, faces: [], pairs: [], default: { src: "ja", dst: "en" }, honorifics: ["drop", "keep"],
  features: { links: false, koharu: false }, limits: { max_pages: 300 }, models: { default: { label: "m", default: true } },
});
const PG = (name, o) => ({ name, src: name + ".png", w: 800, h: 1200, done: true, v: 1, units: [], ...o });
const U = (id, src, tr, o) => ({ id, kind: "text", bbox: [10, 10 + id * 100, 60, 90 + id * 100], bubble: true, src, tr, low: false, keep: false,
  art: false, fit: { size: 40, mode: "fit", dir: "h" }, scale: null, font: null, dir: null, pending: false, src_read: null, ...o });
const BASE = { finished: 0, reader: { rtl: false, strip: false }, urls: [], uploads: [], timings: {} };
const JOBS = {
  "zz-atx": { ...BASE, id: "zz-atx", title: "ZZ made-up narration only", state: "done", options: { src: "ja", dst: "en", font: "en_comic", art_text: "narration" },
    pages: [PG("001", { units: [U(1, "made-up a", "made-up A"), U(2, "made-up sign", "made-up SIGN", { bubble: false, keep: true, art: true }),
      U(3, "made-up bang", "made-up BANG", { kind: "sfx", bubble: false, keep: true, art: true }),
      U(4, "made-up badge", "made-up BADGE", { bubble: false, keep: false, art: true }),
      U(5, "made-up caption", "made-up CAPTION", { bubble: false })] })] },
  "zz-new": { ...BASE, id: "zz-new", title: "ZZ new", state: "queued", options: { src: "ja", dst: "en", font: "en_comic" }, pages: [] },
};
const json = (b, status = 200) => ({ status, body: JSON.stringify(b) });
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");

async function stubPage(page) {
  page.posts = [];
  page.settings = { targets: {}, sources: {}, form: {} };
  await page.route("**/api/**", async (route) => {
    const req = route.request(), p = new URL(req.url()).pathname, m = req.method();
    if (/\/file\/(src|out)\//.test(p)) return route.fulfill({ status: 200, contentType: "image/png", body: PNG });
    let body = null; const raw = (req.postDataBuffer() || Buffer.alloc(0)).toString("latin1");
    try { body = JSON.parse(raw || "{}"); } catch (e) { body = null; }
    if (m === "POST" || m === "PUT") page.posts.push({ path: p, method: m, body, raw });
    const r = answer(p, m, body, page);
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
function answer(p, m, body, page) {
  if (p === "/api/info") return json(info());
  if (p === "/api/settings") { if (m === "PUT" && body) page.settings = body; return json(page.settings); }
  if (p === "/api/projects" && m === "POST") return json({ id: "zz-new" });
  if (p === "/api/projects") return json({ jobs: Object.values(JOBS).map((j) => ({ ...j, pages: undefined, n_pages: j.pages.length, n_done: j.pages.filter((x) => x.done).length })), current: null, queue: [] });
  const one = p.match(/^\/api\/projects\/([^/]+)$/);
  if (one && JOBS[one[1]]) return json(JOBS[one[1]]);
  if (/\/history\//.test(p)) return json({ cursor: 0, can_undo: false, can_redo: false, locked: "", queued: 0, steps: [] });
  if (p === "/api/favorites") return json({ projects: {}, order: [] });
  if (p === "/api/orders") return json({ projects: [], library: [] });
  return json({});
}


(async () => {
  const browser = await chromium.launch();
  const errors = [];
  const ALL_HINT = "Signs, clothes and screens drawn in the art are translated";
  const NAR_HINT = "Text in the art and sound effects stay as drawn;";
  let stand = null;
  try {
    // ============================================================ 1. the form
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, locale: "en-US" });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource|EventSource|event-stream/.test(m.text())) errors.push(m.text()); });
    await stubPage(page);
    await page.goto("http://transapp.test/?lang=en", { waitUntil: "networkidle" });
    await sleep(300);
    if (!(await page.isVisible("#mg-atx-row").catch(() => false))) await page.click('header a[href="#manga"]').catch(() => {});
    await sleep(150);
    const ev = (f, a) => page.evaluate(f, a);
    const wait = async (fn, a, ms = 4000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await page.evaluate(fn, a)) return true; await sleep(50); } return false; };
    check(await ev(() => { const r = document.querySelector("#mg-atx-row"); return !!r && r.getClientRects().length > 0 && document.querySelectorAll("#mg-atx .atx-opt").length === 2; }),
      "the form shows the two choices");
    check(await ev(() => document.querySelector("#mg-atx-legend").textContent.trim() === "Text on the artwork"
      && document.querySelector('.atx-opt[data-atx="all"]').textContent.includes("Translate everything")
      && document.querySelector('.atx-opt[data-atx="narration"]').textContent.includes("Speech bubbles and narration only")), "the legend and the two choices' words");
    check(await ev(() => { const w = document.querySelector("#who-form"), a = document.querySelector("#mg-atx-row");
      return !w || !!(w.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_FOLLOWING); }), "it sits after Who translates");
    check(await ev((h) => document.querySelector('input[name="mg-atx"][value="all"]').checked && document.querySelector('.atx-opt[data-atx="all"]').classList.contains("on")
      && document.querySelector("#mg-atx-hint").textContent.startsWith(h) && mgFormOptions().art_text === "all" && !document.querySelector("#mg-sfx").disabled, ALL_HINT),
      "Translate everything is chosen at first: its hint, art_text all, the sound-effects switch free");
    await page.click('.atx-opt[data-atx="narration"]');
    await sleep(100);
    check(await ev((h) => document.querySelector('input[name="mg-atx"][value="narration"]').checked && document.querySelector('.atx-opt[data-atx="narration"]').classList.contains("on")
      && !document.querySelector('.atx-opt[data-atx="all"]').classList.contains("on") && document.querySelector("#mg-atx-hint").textContent.startsWith(h)
      && mgFormOptions().art_text === "narration", NAR_HINT), "narration chosen: the mark moves, its hint, art_text narration");
    check(await ev(() => { const s = document.querySelector("#mg-sfx"), l = s.closest("label"); return s.disabled && l.classList.contains("atx-dim") && /sound effects always stay as drawn/.test(l.title); }),
      "…the sound-effects switch is greyed with the reason as its tooltip");
    await page.click('.atx-opt[data-atx="all"]');
    check(await ev(() => !document.querySelector("#mg-sfx").disabled && !document.querySelector("#mg-sfx").closest("label").classList.contains("atx-dim")
      && document.querySelector("#mg-sfx").closest("label").title === ""), "back to everything: the switch is free again");
    await page.keyboard.press("Tab").catch(() => {});
    check(await ev(() => { const r = document.querySelector('input[name="mg-atx"][value="all"]'); r.focus(); return document.activeElement === r; }), "the choice takes the keyboard (radio buttons)");
    // the start: the option goes with the project; the form is back to the default after it
    await page.click('.atx-opt[data-atx="narration"]');
    await ev(() => { MG.files = [new File([new Uint8Array([137, 80, 78, 71])], "001.png", { type: "image/png" })]; mgRenderFiles(); });
    await ev(() => mgStart());
    await wait(() => MG.job?.id === "zz-new");
    const up = page.posts.find((x) => x.path === "/api/projects" && x.method === "POST");
    check(!!up && /"art_text":"narration"/.test(up.raw), "the start sends art_text: narration in the project's options");
    check(await ev(() => document.querySelector('input[name="mg-atx"][value="all"]').checked), "after a start the form is back to the default (everything)");
    // a ⚙ Settings default of narration: the form takes it
    await ev(() => { APP.settings.form = { ...(APP.settings.form || {}), art_text: "narration" }; mgFormDefaults(); });
    check(await ev(() => document.querySelector('input[name="mg-atx"][value="narration"]').checked && document.querySelector("#mg-sfx").disabled),
      "a Settings default of narration: the form starts there");
    await ev(() => { APP.settings.form = { ...(APP.settings.form || {}), art_text: "bogus" }; mgFormDefaults(); });
    check(await ev(() => document.querySelector('input[name="mg-atx"][value="all"]').checked), "an unknown stored value: everything");

    // ============================================================ 2. ⚙ Settings › New projects
    await ev(() => { APP.settings.form = { ...(APP.settings.form || {}), art_text: "narration" }; settingsRender(); });
    check(await ev(() => document.querySelector("#set-atx").value === "narration" && document.querySelectorAll("#set-atx option").length === 2
      && document.querySelector('label[for="set-atx"]').textContent === "Text on the artwork"), "Settings: the row shows the stored default (narration)");
    await ev(() => settingsOpen());
    await sleep(150);
    check(await ev(() => { const r = document.querySelector("#set-atx-row"); return r.getClientRects().length > 0 && !!r.closest("#set-sec-new"); }), "…in Settings › New projects");
    await ev(() => { document.querySelector("#set-atx").value = "all"; });
    await ev(() => settingsSave());
    await sleep(200);
    let put = page.posts.filter((x) => x.path === "/api/settings" && x.method === "PUT").pop();
    check(put?.body?.form?.art_text === "all" && put.body.form.finder !== undefined, "Saving sends form.art_text beside the finder's default");
    await ev(() => { document.querySelector("#set-atx").value = "narration"; });
    await ev(() => settingsSave());
    await sleep(200);
    put = page.posts.filter((x) => x.path === "/api/settings" && x.method === "PUT").pop();
    check(put?.body?.form?.art_text === "narration", "…and narration");
    check(await ev(() => document.querySelector('input[name="mg-atx"][value="narration"]').checked), "the form follows the new default at once");
    await ev(() => ovClose("settings", false));

    // ============================================================ 3. the lines list (✎ Edit mode's)
    await ev((i) => mgOpen(i), "zz-atx");
    await wait(() => MG.job?.id === "zz-atx" && !!document.querySelector('#mg-units .mg-unit[data-u="2"]'));
    await page.click("#rd-edit"); await wait(() => ED.open);
    await sleep(200);
    const row = (id) => ev((i) => { const r = document.querySelector(`#mg-units .mg-unit[data-u="${i}"]`), c = r.querySelector("[data-art-left]"), k = r.querySelector("input[data-keep]");
      return { chip: c ? c.textContent.trim() : "", tip: c ? c.title : "", keep: k.checked, keepTip: k.closest("label").title, state: r.querySelector(".ln-st").textContent.trim() }; }, id);
    const r2 = await row(2), r3 = await row(3), r4 = await row(4), r1 = await row(1), r5 = await row(5);
    check(r2.chip === "🖼 kept as in the original" && r2.keep && /translates speech bubbles and narration only/.test(r2.tip) && r2.tip === r2.keepTip,
      `a left piece on drawn art: "kept as in the original", keep ticked, the reason as tooltip (${JSON.stringify(r2)})`);
    check(r3.chip === "🖼 kept as in the original" && r3.keep, "a left sound word: the same");
    check(!r4.chip && !r4.keep && !r1.chip && !r5.chip, "an un-kept art piece, the balloon and the narration caption: no such chip");
    await page.focus('#mg-units .mg-unit[data-u="2"]'); await sleep(80);   // (the row chosen: its tools show)
    await page.click('#mg-units .mg-unit[data-u="2"] input[data-keep]');
    await sleep(150);
    check(await ev(() => !document.querySelector('#mg-units .mg-unit[data-u="2"] input[data-keep]').checked && !document.querySelector("#mg-apply").disabled),
      "un-keep is the existing keep box: unticked, 💾 Apply offered");

    await ctx.close();

    // ============================================================ 5. the words
    const i18n = fs.readFileSync(path.join(WEB, "i18n.js"), "utf8");
    const keys = ["form.artText", "form.artTextAll", "form.artTextNarration", "form.artTextAllHint", "form.artTextNarrationHint", "form.sfxNarration",
      "unit.whyArt", "unit.artLeft"];
    const enPart = i18n.slice(0, i18n.indexOf("\n  ja: {"));
    const missing = keys.filter((k) => !enPart.includes(`"${k}":`));
    check(!missing.length, `every key the feature uses has English words (${keys.length} keys${missing.length ? "; missing " + missing.join(", ") : ""})`);
    const html = fs.readFileSync(path.join(WEB, "index.html"), "utf8");
    const used = [...html.matchAll(/data-i18n(?:-html)?="(form\.artText[A-Za-z]*)"/g)].map((m) => m[1]);
    check(used.length >= 5 && used.every((k) => keys.includes(k)), `index.html uses only these keys (${[...new Set(used)].join(", ")})`);
    const words = keys.map((k) => (enPart.match(new RegExp(`"${k.replace(".", "\\.")}": "((?:[^"\\\\]|\\\\.)*)"`)) || [])[1] || "").join(" ");
    check(!/chapter/i.test(words), "no word says \"chapter\" (the name is project)");
    check(!errors.length, `no page errors (${errors.slice(0, 3).join(" | ")})`);
  } catch (e) {
    fails.push("crash: " + (e.stack || e.message));
    log("CRASH", e.stack || e.message);
  } finally {
    if (stand) stand.kill();
    await browser.close();
  }
  log(`${pass} passed, ${fails.length} failed`);
  if (fails.length) { fails.forEach((f) => log("  -", f)); process.exit(1); }
})();

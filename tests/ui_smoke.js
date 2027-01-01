// SPDX-License-Identifier: AGPL-3.0-only
// Browser smoke test of the page (web/) with every /api route stubbed: made-up projects only, no server, no models.
// Checks the language pickers, per-language form parts, the project list, the viewer in both reading directions, the lines
// editor (keep original, source text, ↕ direction), the reader (direction per project, 📜 strip) and ⚙ Settings.
// Usage: node tests/ui_smoke.js      (Playwright from ~/node_modules)
const fs = require("fs");
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const WEB = path.join(__dirname, "..", "web");
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=", "base64");
const json = (o) => ({ contentType: "application/json", body: JSON.stringify(o) });

const T = (direction, directions, fonts, size, caps = false, honorifics = false) => ({ direction, directions, fonts, default_font: Object.keys(fonts)[0],
  css: Object.fromEntries(Object.keys(fonts).map((k) => [k, [k.startsWith("ja") ? "Noto Sans CJK JP" : k.startsWith("en") ? "Lato" : "NanumSquareRound", k.includes("heavy") ? 900 : 700]])), size_factor: size, caps, honorifics });
const INFO = { version: "test", installed: { layout: true, lama: true, llm: true, ocr: { "manga-ocr": true, "paddle-ko": false, "paddle-en": false, vlm: true } },
  langs: {
    ja: { name: "Japanese", native: "日本語", source: { page_rtl: true, strip_ratio: 0, ocr: ["manga-ocr", "vlm"], honorifics: true }, target: T("vertical", ["auto", "vertical", "horizontal"], { ja_gothic: "Noto Sans JP Bold (gothic)", ja_heavy: "Noto Sans JP Black (shouts)" }, 1) },
    ko: { name: "Korean", native: "한국어", source: { page_rtl: false, strip_ratio: 3, ocr: ["paddle-ko", "vlm"], honorifics: true }, target: T("horizontal", ["horizontal"], { round: "NanumSquareRound (rounded)", heavy: "Noto Sans KR Black (shouts)" }, 1) },
    en: { name: "English", native: "English", source: { page_rtl: false, strip_ratio: 3, ocr: ["paddle-en", "vlm"], honorifics: true }, target: T("horizontal", ["horizontal"], { en_comic: "Comic (rounded hand)", en_heavy: "Lato Black (shouts)" }, 0.9, true) },
    // the newer languages read pages too: every language is both a source and a target (the real engine's nine)
    es: { name: "Spanish", native: "Español", source: { page_rtl: false, strip_ratio: 3, ocr: ["paddle-en", "vlm"], honorifics: false }, target: T("horizontal", ["horizontal"], { es_comic: "Comic (rounded hand)" }, 0.9, true, true) },
    pt: { name: "Portuguese", native: "Português", source: { page_rtl: false, strip_ratio: 3, ocr: ["paddle-en", "vlm"], honorifics: false }, target: T("horizontal", ["horizontal"], { pt_comic: "Comic (rounded hand)" }, 0.9, true, true) },
    de: { name: "German", native: "Deutsch", source: { page_rtl: false, strip_ratio: 3, ocr: ["paddle-en", "vlm"], honorifics: false }, target: T("horizontal", ["horizontal"], { de_comic: "Comic (rounded hand)" }, 0.85, true, true) },   // 0.85 = langs.py: not one of the list's steps
    ru: { name: "Russian", native: "Русский", source: { page_rtl: false, strip_ratio: 3, ocr: ["paddle-ru", "vlm"], honorifics: false }, target: T("horizontal", ["horizontal"], { ru_comic: "Comic (rounded hand)" }, 0.9, false, true) },
    "zh-hans": { name: "Chinese (Simplified)", native: "简体中文", source: { page_rtl: false, strip_ratio: 3, ocr: ["paddle-en", "vlm"], honorifics: false }, target: T("horizontal", ["auto", "horizontal", "vertical"], { zhs_round: "Rounded CN (comic)" }, 1) },
    "zh-hant": { name: "Chinese (Traditional)", native: "繁體中文", source: { page_rtl: false, strip_ratio: 3, ocr: ["paddle-en", "vlm"], honorifics: false }, target: T("vertical", ["auto", "vertical", "horizontal"], { zht_round: "Rounded TW (comic)" }, 1) } },
  // the languages the server says it can READ, in the one order the real /api/info uses (English first, then by ISO 639
  // code): transapp/langs.py SRC_LANGS. A language with a `source` profile above stands here; the fifteen written ones are
  // the keys of `langs`.
  sources: ["en", "de", "es", "ja", "ko", "pt", "ru", "zh-hans", "zh-hant"],
  faces: [{ family: "Test Face", weight: 700, style: "italic", file: "Test Face.ttf" }],
  pairs: [], default: { src: "ja", dst: "ko" }, honorifics: ["drop", "keep"], features: { links: false, koharu: false }, limits: { max_pages: 300 },
  models: { default: { label: "test model", default: true } } };
const U = (id, o) => ({ id, kind: "text", bbox: [10, 10, 50, 90], bubble: true, src: `source ${id}`, tr: `translation ${id}`, low: false, keep: false,
  fit: { size: 40, mode: "fit", dir: "h" }, scale: null, font: null, dir: null, pending: false, src_read: null, ...o });
const now = Date.now() / 1000;
const JOBS = {
  "zz-jako": { id: "zz-jako", title: "ZZ lighthouse (ja to ko)", state: "done", options: { src: "ja", dst: "ko", font: "round", sfx: false }, reader: { rtl: true, strip: false },
    urls: [], uploads: ["a.png", "b.png"], timings: {}, updated: now,
    pages: [1, 2].map((n) => ({ name: `00${n}`, src: `00${n}.png`, w: 100, h: 140, done: true, v: 1, units: [U(1), U(2, { kind: "sfx", bubble: false, keep: true })] })) },
  "zz-koja": { id: "zz-koja", title: "ZZ harbour (ko to ja)", state: "done", options: { src: "ko", dst: "ja", font: "ja_gothic", direction: "auto", sfx: false }, reader: { rtl: false, strip: false },
    urls: [], uploads: ["a.png"], timings: {}, updated: now - 10,
    pages: [1, 2, 3].map((n) => ({ name: `00${n}`, src: `00${n}.png`, w: 100, h: 140, done: true, v: 1, units: [U(1, { fit: { size: 36, mode: "fit", dir: "v" } }), U(2, { dir: "h" })] })) },
  "zz-enko": { id: "zz-enko", title: "ZZ scroll comic (en to ko)", state: "done", options: { src: "en", dst: "ko", font: "round", sfx: false }, reader: { rtl: false, strip: true },
    urls: [], uploads: ["a.png"], timings: {}, updated: now - 20,
    pages: [1, 2].map((n) => ({ name: `00${n}`, src: `00${n}.png`, w: 100, h: 900, done: true, v: 1, units: [U(1)] })) },
};
const RUN = { current: null, queue: [] };   // what the stub server is working on (a test sets it)
const LIST = () => ({ jobs: Object.values(JOBS).map((j) => ({ ...j, pages: undefined, n_pages: j.pages.length, n_done: j.pages.filter((p) => p.done).length })), ...RUN });
const NEW_JOB = (id, title, state) => ({ id, title, state, progress: null, options: { src: "ja", dst: "ko", font: "round", sfx: false }, reader: { rtl: true, strip: false },
  urls: [], uploads: ["001.png"], timings: {}, updated: Date.now() / 1000, run_started: Date.now() / 1000, redo: [],
  pages: [1, 2].map((n) => ({ name: `00${n}`, src: `00${n}.png`, w: 100, h: 140, done: false, v: 1, units: [] })) });

(async () => {
  const browser = await chromium.launch();
  // the page's language follows the browser on a first visit (web/i18n.js): this test reads the English texts
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 }, locale: "en-US" });
  const errors = []; page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", (d) => d.accept());
  const ev = (f, a) => page.evaluate(f, a);
  const posts = [];
  const file = (name, type) => (r) => r.fulfill({ contentType: type, body: fs.readFileSync(path.join(WEB, name)) });
  await page.route("http://transapp.test/", file("index.html", "text/html"));
  await page.route("http://transapp.test/static/i18n.js", file("i18n.js", "text/javascript"));
  await page.route("http://transapp.test/static/namecap.js", file("namecap.js", "text/javascript"));
  await page.route("http://transapp.test/static/app.js", file("app.js", "text/javascript"));
  await page.route("http://transapp.test/static/projects.js", file("projects.js", "text/javascript"));
  await page.route("http://transapp.test/static/lines.js", file("lines.js", "text/javascript"));
  await page.route("http://transapp.test/static/collect.js", file("collect.js", "text/javascript"));
  // the top bar's "My AI Agent" button (name + state label): its look is part of the bar's widths
  await page.route("http://transapp.test/static/agent_status.css", file("agent_status.css", "text/css"));
  await page.route("http://transapp.test/static/agent_presence.js", file("agent_presence.js", "text/javascript"));
  await page.route("http://transapp.test/static/agent_status.js", file("agent_status.js", "text/javascript"));
  // the lines table: its words and look
  await page.route("http://transapp.test/static/lines_i18n.js", file("lines_i18n.js", "text/javascript"));
  await page.route("http://transapp.test/static/lines.css", file("lines.css", "text/css"));
  await page.route("http://transapp.test/static/newproject.js", file("newproject.js", "text/javascript"));
  await page.route("http://transapp.test/static/logo.svg", file("logo.svg", "image/svg+xml"));
  // the dark look: its logo, and the light / dark choice applied in <head>
  await page.route("http://transapp.test/static/logo-dark.svg", file("logo-dark.svg", "image/svg+xml"));
  await page.route("http://transapp.test/static/theme_boot.js", file("theme_boot.js", "text/javascript"));
  // the Now button's words and styles
  await page.route("http://transapp.test/static/now_i18n.js", file("now_i18n.js", "text/javascript"));
  await page.route("http://transapp.test/static/newproject.css", file("newproject.css", "text/css"));
  await page.route("http://transapp.test/static/reader.js", file("reader.js", "text/javascript"));
  // the project screen as a reader: its words and look
  await page.route("http://transapp.test/static/reader_i18n.js", file("reader_i18n.js", "text/javascript"));
  await page.route("http://transapp.test/static/reader.css", file("reader.css", "text/css"));
  await page.route("http://transapp.test/static/style.css", file("style.css", "text/css"));
  // ▭ the frame editor (its own test: tests/ui_frames.js); loaded here so the page is tested with it in place
  await page.route("http://transapp.test/static/frames.js", file("frames.js", "text/javascript"));
  await page.route("http://transapp.test/static/frames_i18n.js", file("frames_i18n.js", "text/javascript"));
  await page.route("http://transapp.test/static/frames.css", file("frames.css", "text/css"));
  // the settings screen's words and look
  await page.route("http://transapp.test/static/settings_i18n.js", file("settings_i18n.js", "text/javascript"));
  await page.route("http://transapp.test/static/settings.css", file("settings.css", "text/css"));
  await page.route("http://transapp.test/static/lang_boot.js", file("lang_boot.js", "text/javascript"));
  // the languages loaded when they are chosen
  for (const f of fs.readdirSync(path.join(WEB, "i18n"))) await page.route("http://transapp.test/static/i18n/" + f, file("i18n/" + f, "text/javascript"));
  // the top bar's menu: its words and the bar's look
  await page.route("http://transapp.test/static/layout_i18n.js", file("layout_i18n.js", "text/javascript"));
  // the access key box (a server with an access key): its words and code (loaded in <head>)
  for (const f of ["access_i18n.js", "access.js"]) await page.route("http://transapp.test/static/" + f, file(f, "text/javascript"));
  // the bottom bar and its boxes (web/about.js), in both versions
  for (const f of ["about_i18n.js", "about.js"]) await page.route("http://transapp.test/static/" + f, file(f, "text/javascript"));
  await page.route("http://transapp.test/static/about.css", file("about.css", "text/css"));
  await page.route("http://transapp.test/api/**", (r) => {
    const u = new URL(r.request().url()), p = u.pathname, m = r.request().method();
    const body = () => { try { return JSON.parse(r.request().postData() || "{}"); } catch (e) { return {}; } };
    if (m !== "GET") posts.push({ path: p, method: m, body: body(), raw: (r.request().postDataBuffer() || Buffer.alloc(0)).toString("latin1") });
    if (p === "/api/info") return r.fulfill(json(INFO));
    if (p === "/api/settings") {
      if (m !== "PUT") return r.fulfill(json({ targets: { ja: { direction: "vertical" } }, sources: {}, form: {} }));
      // the server's own refusal (transapp/store.py, deploy/worker/src/userdata.js): `sources` names en / ja / ko only,
      // because the six newer languages are targets without a page reader. A bad body must fail here, not pass silently.
      const bad = Object.keys(body().sources || {}).filter((c) => !(INFO.sources || []).includes(c));
      if (bad.length) return r.fulfill({ status: 400, ...json({ error: `sources: unknown language ${bad[0]}` }) });
      return r.fulfill(json(body()));
    }
    if (p === "/api/llm") return r.fulfill(json({ loaded: null, loading: null, busy: false }));
    if (p === "/api/events") return r.fulfill({ contentType: "text/event-stream", body: ": hello\n\n" });
    if (p === "/api/favorites" || p === "/api/favorites/order") return r.fulfill(json({ projects: {} }));
    if (p === "/api/orders") return r.fulfill(json({ projects: [] }));
    if (p === "/api/projects" && m === "POST") { JOBS["zz-new"] = NEW_JOB("zz-new", "ZZ new one", "queued"); return r.fulfill(json({ id: "zz-new" })); }
    if (p === "/api/projects") return r.fulfill(json(LIST()));
    const mm = p.match(/^\/api\/projects\/([^/]+)(?:\/(.*))?$/);
    if (mm && JOBS[mm[1]]) {
      if (!mm[2]) return r.fulfill(json(JOBS[mm[1]]));
      if (mm[2].startsWith("file/")) return r.fulfill({ contentType: "image/png", body: PNG });
      if (mm[2] === "edit") return r.fulfill(json({ queued: 0 }));
      if (mm[2] === "reader") { Object.assign(JOBS[mm[1]].reader, body()); return r.fulfill(json({ reader: JOBS[mm[1]].reader })); }
      return r.fulfill(json({}));
    }
    return r.fulfill({ status: 404, ...json({ error: "no such route in the stub: " + p }) });
  });
  const opts = (s) => ev((q) => [...document.querySelector(q).options].map((o) => o.value), s);
  const vis = (s) => ev((q) => { const el = document.querySelector(q); return !!el && !el.hidden && el.getClientRects().length > 0; }, s);
  const txt = (s) => ev((q) => document.querySelector(q).textContent, s);
  try {
    await page.goto("http://transapp.test/");
    await page.waitForFunction(() => typeof MG !== "undefined" && MG.job && document.querySelector("#mg-units .mg-unit"), null, { timeout: 20000 });
    // ---- the Willtoon logo (icon + name in one picture, named for screen readers; no name as text) and the page's icons
    const mark = await ev(() => { const s = document.querySelector(".brand .brand-mark"), im = s?.querySelector("img.logo-l"), dk = s?.querySelector("img.logo-d");
      return { text: !!document.querySelector(".brand b"), role: s?.getAttribute("role"), label: s?.getAttribute("aria-label"), alt: im?.getAttribute("alt"), w: im?.naturalWidth || 0, h: Math.round(im?.getBoundingClientRect().height || 0),
        dark: dk ? `${dk.getAttribute("src")}|${dk.getAttribute("alt")}|${dk.getClientRects().length}` : "",
        icons: [...document.querySelectorAll('link[rel="icon"], link[rel="apple-touch-icon"]')].map((l) => l.getAttribute("href")) }; });
    check(!mark.text && mark.role === "img" && mark.label === "Willtoon" && mark.alt === "" && mark.w > 0 && mark.h === 44 && mark.dark === "/static/logo-dark.svg||0"
      && ["/static/favicon-32.png", "/static/favicon.svg", "/static/apple-touch-icon.png"].every((h) => mark.icons.includes(h)),
      `the Willtoon logo (icon + name), named "Willtoon" for screen readers (its dark-look copy not shown on the light look); the page's icons linked (${JSON.stringify(mark)})`);
    // ---- the "Add a project" screen: New project in the top bar opens it in place of the open project
    check(!(await vis("#nc-screen")) && await vis("#mg-viewer"), "a project is open: the Add a project screen is not shown");
    // on a desk the library keeps one size: the same column and covers with a project open, after New project, and with
    // nothing open; no Library tab there (New project is enough)
    const listSize = () => ev(() => { const li = document.querySelector(".mg-jobs li[data-id]"), t = document.querySelector(".mg-j-title");
      return { w: innerWidth, side: Math.round(document.querySelector(".mg-side").getBoundingClientRect().width), cover: li ? Math.round(li.getBoundingClientRect().width) : -1,
        title: t ? getComputedStyle(t).fontSize : "", lib: document.querySelector('header a[href="#mg-lib"]').getClientRects().length > 0,
        add: document.querySelector('header a[href="#manga"]').getClientRects().length > 0 }; });
    const size0 = await listSize();
    check(size0.w > 1000 && size0.side <= 300 && size0.side >= 240 && size0.cover > 0 && size0.title === "15.5px" && !size0.lib && size0.add,
      `a desk with a project open: the library a narrow column (240 - 300 px), small covers; no Library tab, New project shown (${JSON.stringify(size0)})`);
    const size1 = await ev(() => { const v = document.querySelector("#mg-viewer"), was = v.hidden; v.hidden = true; return was; });
    const sizeNone = await listSize();
    await ev((was) => { document.querySelector("#mg-viewer").hidden = was; }, size1);
    check(sizeNone.side === size0.side && sizeNone.cover === size0.cover && sizeNone.title === size0.title,
      `nothing open: the library keeps the same size (${JSON.stringify(sizeNone)})`);
    await page.click('header a[href="#manga"]');
    const sizeNew = await listSize();
    check(sizeNew.side === size0.side && sizeNew.cover === size0.cover && sizeNew.title === size0.title,
      `New project: the library keeps the same size, its covers do not grow (${JSON.stringify(sizeNew)})`);
    check(await vis("#nc-screen") && !(await vis("#mg-viewer")) && (await txt("#nc-title")) === "Add a project" && await vis("#nc-close")
      && await ev(() => document.querySelector("#nc-screen").compareDocumentPosition(document.querySelector("#mg-drop")) & 16
        && !!(document.querySelector("#mg-drop").compareDocumentPosition(document.querySelector("#mg-src")) & 4)),
      "New project opens the Add a project screen (drop zone first, then the languages); the project is out of sight; Close is offered");
    // how many pages one project can have: one quiet line under the drop field, this server's own number; without one no line
    const pagesLine = () => ev(() => { const e = document.querySelector("#nc-limit"), d = document.querySelector("#mg-drop").getBoundingClientRect(), r = e.getBoundingClientRect();
      return { text: e.textContent, seen: r.height > 0, under: r.top >= d.bottom && r.top - d.bottom < 24, plain: !e.children.length, said: document.querySelector("#mg-drop").getAttribute("aria-describedby") }; });
    const pl = await pagesLine();
    check(pl.text === "Up to 300 pages per project." && pl.seen && pl.under && pl.plain && pl.said === "nc-limit", `under the drop field: the pages a project can have, from the server's limits (${JSON.stringify(pl)})`);
    const none = await ev(() => { const was = APP.info.limits; APP.info.limits = {}; mgPagesLine(); const e = document.querySelector("#nc-limit"), o = [e.hidden, e.textContent]; APP.info.limits = was; mgPagesLine(); return [...o, e.hidden]; });
    check(none.join("|") === "true||false", `no number known: no line (${JSON.stringify(none)})`);
    // the page's keys leave the hidden project alone while the screen is in front (← → R, Alt+R, Alt+E, Ctrl+Z / Ctrl+Y)
    const SPY = ["mgGo", "mgrOpen", "rdEditSet", "histDo"];
    await ev((names) => { window.__hits = []; for (const f of names) { const o = window[f]; window["__o_" + f] = o; window[f] = function (...a) { window.__hits.push(f); return o.apply(this, a); }; }
      document.querySelector("#nc-title").focus(); }, SPY);
    for (const k of ["ArrowRight", "ArrowLeft", "r", "Alt+KeyR", "Alt+KeyE", "Control+z", "Control+y"]) await page.keyboard.press(k);
    check(await ev(() => !window.__hits.length && !MGR.open && !MG.boxes && document.querySelector(".mg-wrap").classList.contains("nc-on")),
      "Add a project in front: ← →, R, Alt+R, Alt+E and Ctrl+Z / Ctrl+Y do nothing to the project behind it");
    await ev((names) => { for (const f of names) window[f] = window["__o_" + f]; }, SPY);
    // ---- the form
    // From is the languages a project can be READ in (the nine of SRC_LANGS); Into is every language the app WRITES (all
    // fifteen). Both in the one order (English first, then by ISO 639 code). This stub server carries the nine, so Into is
    // nine here too — the point of the check is that each picker gets its own set from the engine's `source` profile,
    // which the next check proves by taking one away.
    const SRC9 = "en,de,es,ja,ko,pt,ru,zh-hans,zh-hant";
    check((await opts("#mg-src")).join() === SRC9 && (await opts("#mg-dst")).join() === SRC9,
      "From and Into list the engine's own sets in the ISO order (this stub: the nine sources for both)");
    // NOT "the same list in both": Into may hold a language with no reading profile (a written-only target), which From
    // must not offer. What must hold is that From never holds a code Into lacks, and Into never loses a readable language.
    check(await ev(() => { const src = [...document.querySelectorAll("#mg-src option")].map((o) => o.value);
      const dst = [...document.querySelectorAll("#mg-dst option")].map((o) => o.value);
      return src.every((c) => dst.includes(c)) && src.length <= dst.length; }),
      "every language From offers is also an Into option (Into may hold more: the written-only targets)");
    check(await ev(() => document.querySelector("#mg-src").value === "ja" && document.querySelector("#mg-dst").value === "en"),
      "first visit, English page: Into = English (the page's language), From = Japanese");
    await page.selectOption("#mg-dst", "ko");
    check((await opts("#mg-font")).join() === "round,heavy" && !(await vis("#mg-ocr-note")), "ja → ko: Korean fonts, no reader note (manga-ocr installed)");
    check(!(await vis("#mg-links-part")), "links are off on this server: the link box is hidden");
    await page.selectOption("#mg-dst", "ja");
    check(await ev(() => document.querySelector("#mg-src").value) !== "ja", "Into = Japanese while From was Japanese: From moved to another language");
    // 📖 reading direction and ↕ lettering direction in sight under From / Into, the fold closed
    check(await ev(() => !document.querySelector("details.mg-more").open && !document.querySelector("details.mg-more").contains(document.querySelector("#mg-order")))
      && await vis("#mg-order") && await vis("#mg-direction") && (await txt('label[for="mg-order"]')) === "Reading direction",
      "the two directions are shown under From / Into, outside the closed \"More\" fold");
    if (process.env.UI_SMOKE_SHOTS) await page.locator("aside.mg-side").screenshot({ path: path.join(process.env.UI_SMOKE_SHOTS, "form_directions.png") });
    await ev(() => { document.querySelector("details.mg-more").open = true; });
    check((await opts("#mg-font")).join() === "ja_gothic,ja_heavy" && await vis("#mg-direction-row") && !(await vis("#mg-en-row")), "Into Japanese: Japanese fonts + ↕ direction, no English options");
    check(await ev(() => document.querySelector("#mg-direction").value) === "vertical", "↕ direction starts from ⚙ Settings (vertical)");
    // the form's ↕ picker: Automatic as the Into language letters it (lines first for Simplified Chinese, columns first for
    // Japanese and Traditional Chinese)
    {
      const formAuto = async (c) => { await page.selectOption("#mg-dst", c); return ev(() => document.querySelector('#mg-direction option[value="auto"]')?.textContent || ""); };
      const AUTO = await ev(() => [t("dirOpt.auto"), t("dirOpt.autoLines")]);
      const got = [await formAuto("zh-hans"), await formAuto("zh-hant"), await formAuto("ja")];
      check(AUTO[0] !== AUTO[1] && got[0] === AUTO[1] && got[1] === AUTO[0] && got[2] === AUTO[0],
        `the form's ↕ picker: Automatic into Simplified Chinese says lines ("${got[0]}"), into Traditional Chinese and Japanese columns ("${got[2]}")`);
    }
    check(await vis("#mg-ocr-note") && (await txt("#mg-ocr-note")).includes("read by the translator model"), "From Korean / English: the note that the translator model reads the pages");
    await page.selectOption("#mg-src", "ja"); await page.selectOption("#mg-dst", "en");
    check(await vis("#mg-en-row") && !(await vis("#mg-direction-row")) && await ev(() => document.querySelector("#mg-caps").checked && document.querySelector("#mg-size").value === "0.9"),
      "Into English: ALL CAPS on, honorifics choice, size 90 %, no direction choice");
    // ALL CAPS is the target's option and the honorifics select needs the source's suffixes: one form row holds both, so a
    // source without suffixes (Spanish) must hide the select and still show ALL CAPS — and send caps, not lose it
    await page.selectOption("#mg-src", "es"); await page.selectOption("#mg-dst", "en");
    check(await vis("#mg-caps") && !(await vis("#mg-hon-group")) && await ev(() => mgFormOptions().caps === true
      && mgFormOptions().honorifics === undefined), "Spanish → English: the ALL CAPS box is there and caps is sent, the honorifics select is not");
    await page.selectOption("#mg-src", "ja");
    check(await vis("#mg-caps") && await vis("#mg-hon-group"), "Japanese → English: both the ALL CAPS box and the honorifics select");
    {   // and a target with no caps option but honorifics (Russian) shows the select alone
      await page.selectOption("#mg-dst", "ru"); await page.selectOption("#mg-src", "ja");
      check(!(await vis("#mg-caps")) && await vis("#mg-hon-group") && await ev(() => mgFormOptions().caps === undefined
        && mgFormOptions().honorifics !== undefined), "Japanese → Russian: the honorifics select alone (Russian letters no capitals)");
      await page.selectOption("#mg-src", "es");
      check(!(await vis("#mg-en-row")), "Spanish → Russian: neither option (Spanish prints no honorific suffixes, Russian has no caps option)");
      await page.selectOption("#mg-src", "en");
      check(!(await vis("#mg-caps")) && await vis("#mg-hon-group"), "English → Russian: the honorifics select alone (English prints them)");
      await page.selectOption("#mg-src", "ja");
    }
    // a chose "keep" is remembered per target and survives a trip through a source that hides the select: ja → en with
    // keep, From → es (the select is hidden), a font change, From → ja again: the select shows keep and the project sends it
    await page.selectOption("#mg-src", "ja"); await page.selectOption("#mg-dst", "en");
    await page.selectOption("#mg-honorifics", "keep");
    await page.selectOption("#mg-src", "es");
    check(!(await vis("#mg-hon-group")) && await ev(() => mgFormOptions().honorifics === undefined),
      "Spanish → English: the honorifics select is hidden and nothing is sent");
    await page.selectOption("#mg-font", "en_heavy");      // one of the target's own fields: the form is saved
    await page.selectOption("#mg-src", "ja");
    check(await vis("#mg-hon-group") && await ev(() => document.querySelector("#mg-honorifics").value === "keep"
      && mgFormOptions().honorifics === "keep"),
      'back to Japanese → English: the remembered honorifics "keep" is still there, and the project sends it');
    // back to the pair the tests below read from (Japanese → English), with the target's usual options
    await page.selectOption("#mg-dst", "en"); await page.selectOption("#mg-honorifics", "drop");
    check((await txt("#mg-go")).includes("日本語 → English"), "the button names the pair");
    // ---- 📖 The pages read (project option rtl): the source language's usual order, a change kept per source language
    const order = () => ev(() => [document.querySelector("#mg-order").value, mgFormOptions().rtl].join());
    check((await order()) === "rtl,true", "From Japanese: the pages read right to left, sent as rtl true");
    await page.selectOption("#mg-src", "ko");
    check((await order()) === "ltr,false", "From Korean: left to right, sent as rtl false");
    await page.selectOption("#mg-order", "rtl");
    await page.selectOption("#mg-src", "ja"); await page.selectOption("#mg-src", "ko");
    check((await order()) === "rtl,true", "a changed order is kept for that source language");
    await page.selectOption("#mg-order", "ltr"); await page.selectOption("#mg-src", "ja");
    check((await order()) === "rtl,true" && await ev(() => !JSON.parse(localStorage.getItem(MG_FORM)).order.ko), "back to the usual order: nothing kept");
    // ---- the shipped fonts (info.faces) become @font-face rules loaded from the server
    check(await ev(() => [...document.fonts].some((f) => f.family.replace(/["']/g, "") === "Test Face" && f.weight === "700" && f.style === "italic")
      && APP.faceUrls.some((u) => u.includes("/fonts/Test%20Face.ttf")) && !document.querySelector("head style")),
      "info.faces: one FontFace per shipped font, from /fonts/<file> (no inline <style>: the site's CSP)");
    // ---- the top bar's ⋯: open, the focus inside keeps it open; the focus moving out (Tab) closes it
    await page.click("#top-more");
    const topOpen = await ev(() => document.querySelector("#top-menu").classList.contains("open") && document.querySelector("#top-more").getAttribute("aria-expanded") === "true");
    await page.focus("#ui-lang");
    check(topOpen && await ev(() => !document.querySelector("#top-menu").classList.contains("open") && document.querySelector("#top-more").getAttribute("aria-expanded") === "false"),
      "the top bar's ⋯ menu opens, and closes when the focus leaves it (Tab)");
    // ---- list + viewer, ja → ko (right to left)
    check(await ev(() => document.querySelectorAll("#mg-jobs li[data-id]").length === 3 && [...document.querySelectorAll(".mg-j-pair")].map((e) => e.textContent).join("|") === "日本語 → 한국어|한국어 → 日本語|English → 한국어"),
      "three made-up projects, each with its language pair");
    check(await ev(() => MG.job.id === "zz-jako" && MG.rtl === true) && (await txt("#mg-dir")) === "Page turning: right to left", "ja → ko opens right to left; the button says it is the page turning");
    check(await ev(() => { const f = [...document.querySelectorAll("#mg-stage > figure")]; return f.length === 2 && f[0].classList.contains("mg-orig") && f[1].classList.contains("mg-tr") && f[0].getBoundingClientRect().right <= f[1].getBoundingClientRect().left + 1; }),
      "side by side, right to left: the original still on the left, the translation on the right (the direction turns pages only)");
    check((await txt('#mg-view button[data-v="src"]')) === "Japanese" && (await txt('#mg-view button[data-v="tr"]')) === "Korean" && (await txt(".mg-orig figcaption")).includes("Japanese") && (await txt(".mg-tr figcaption")) === "Korean", "views (both) and captions named by language");
    check(await ev(() => {
      const b = [...document.querySelectorAll("#mg-view > button")];
      return b.map((x) => x.dataset.v).join(",") === "side,src,tr" && b[0].classList.contains("on") && b[0].getAttribute("aria-pressed") === "true"
        && b[1].getAttribute("aria-pressed") === "false" && b[2].getAttribute("aria-pressed") === "false";
    }), "project view buttons: side by side, original, translated (side by side on)");
    check(await ev(() => document.querySelector(".mg-keep").textContent.trim() === "keep original" && document.querySelector(".mg-src-edit").textContent === "Correct the source" && document.querySelector(".mg-src-edit").title.includes("Japanese")), "lines: keep original, ✎ Correct the source (Japanese in its tooltip)");
    check(await ev(() => !document.querySelector('select[data-dir]')), "Korean target: no ↕ per line");
    // ---- lines table (✎ Edit mode's lines column): the language of its parts, rows by keyboard, "next to check"; the
    // project page itself only reads
    await page.click('#mg-jobs li[data-id="zz-jako"]');   // (opening the project closes the Add a project screen opened above)
    await page.waitForFunction(() => MG.job?.id === "zz-jako" && !document.querySelector("#mg-viewer").hidden && document.querySelector('#mg-units .mg-unit[data-u="2"]'));
    await page.click("#rd-edit"); await sleep(200);
    check(await ev(() => { const r = document.querySelector('#mg-units .mg-unit[data-u="1"]'), tr = r.querySelector("textarea[data-tr]");
      return r.querySelector(".mg-u-src").lang === "ja" && tr.lang === "ko" && r.getAttribute("role") === "group" && tr.getAttribute("aria-describedby") === "ln-s-1"
        && r.getAttribute("aria-labelledby").split(" ").every((id) => document.getElementById(id)); }),
      "lines table: the source line in the project's source language, the translation in its target; rows named by number, source and state");
    const lnAt = () => ev(() => { const a = document.activeElement; return (a.closest(".mg-unit")?.dataset.u || "") + ":" + a.tagName + ":" + (a.getAttribute("aria-current") || ""); });
    await ev(() => document.querySelector('#mg-units .mg-unit[data-u="1"]').focus());
    await page.keyboard.press("ArrowDown");
    check((await lnAt()) === "2:DIV:true", "↓ on a row moves to the next row (aria-current)");
    await page.keyboard.press("Enter");
    check((await lnAt()) === "2:TEXTAREA:", "Enter opens the row's translation");
    await page.keyboard.press("Escape");
    check((await lnAt()) === "2:DIV:true", "Esc goes back to the row");
    await ev((names) => { window.__hits = []; for (const f of names) { const o = window[f]; window["__o_" + f] = o; window[f] = function (...a) { window.__hits.push(f); return o.apply(this, a); }; } }, ["mgGo"]);
    await page.keyboard.press("ArrowRight"); await page.keyboard.press("ArrowLeft");
    check(!(await ev(() => window.__hits.length)) && (await lnAt()) === "2:DIV:true", "← → on a row of the lines table do not turn the page");
    await ev(() => { window.mgGo = window.__o_mgGo; });
    // a redraw of the same page (a refresh while the project is being lettered) keeps the keyboard's place
    await ev(() => mgRender());
    check((await lnAt()) === "2:DIV:true", "a redraw of the page keeps the focused row");
    await page.keyboard.press("Enter");
    const caret = await ev(() => { const ta = document.activeElement, c = Math.min(1, ta.value.length); ta.setSelectionRange(c, c); mgRender(); return c; });
    check((await lnAt()) === "2:TEXTAREA:" && await ev((c) => document.activeElement.selectionStart === c, caret), "… and the open translation field, with its caret");
    await page.keyboard.press("Escape");
    check((await lnAt()) === "2:DIV:true", "Esc goes back to the row after the redraw");
    check(await ev(() => document.querySelector("#ln-next").disabled && !document.querySelector("#ln-next").hidden), "Next to check: off while no line needs a check");
    check(await ev(() => !document.querySelector("#ln-toggle") && ![...document.querySelectorAll(".ln-dhead button")].some((b) => /Hide the lines|Show the lines/.test(b.textContent))
      && document.querySelector("#mg-units").getClientRects().length > 0 && !document.querySelector(".mg-edit").classList.contains("ln-shut")),
      "the lines list is always open: no Hide / Show the lines button in its head");
    // the project page only reads: the lines are in ✎ Edit mode only (no lines list under or beside the page, no Apply,
    // no switch, no grab bar; no place kept in the browser: a place an earlier version kept is dropped)
    await page.click("#ed-close"); await sleep(250);
    const underAt = async (w, h, shot) => {
      await page.setViewportSize({ width: w, height: h }); await sleep(250);
      const r = await ev(() => {
        document.querySelectorAll("#toast div").forEach((d) => d.remove());   // (a toast left from before would cover the picture)
        const shown = (q) => !!document.querySelector(q)?.getClientRects().length;
        return { lines: shown(".mg-edit") || shown("#mg-units"), apply: shown("#mg-apply"), two: shown("#mg-read") && shown("#rd-edit"), ed: !document.querySelector("#ed").hidden,
          side: !!document.querySelector("#ln-side"), grab: !!document.querySelector("#ln-grab"),
          kept: localStorage.getItem("willtoon.lines.place"), over: document.documentElement.scrollWidth - innerWidth }; });
      if (process.env.UI_SMOKE_SHOTS) await page.screenshot({ path: path.join(process.env.UI_SMOKE_SHOTS, shot) });
      check(!r.lines && !r.apply && r.two && !r.ed && !r.side && !r.grab && r.kept === null && r.over <= 0,
        `${w} px: the project page only reads: no lines, no Apply; Reader mode and ✎ Edit mode under the page (${JSON.stringify(r)})`);
    };
    await underAt(1440, 900, "project_page_desktop_1440.png");
    await underAt(1280, 800, "project_page_laptop_1280.png");
    await page.setViewportSize({ width: 1400, height: 900 }); await sleep(250);
    await ev(() => document.activeElement.blur());
    // ---- /lines table
    // ---- ko → ja (left to right, ↕ per line)
    await page.click('#mg-jobs li[data-id="zz-koja"]');
    await page.waitForFunction(() => MG.job.id === "zz-koja" && document.querySelector('select[data-dir="2"]'));
    check(await ev(() => MG.rtl === false) && (await txt("#mg-dir")).includes("left to right") && (await txt("#mg-next")).includes("Next"), "ko → ja opens left to right: the right button is Next");
    check(await ev(() => document.querySelector("#mg-stage figure").classList.contains("mg-orig")), "side by side, left to right: the original on the left");
    // (✎ Edit mode shows a row's tools on the chosen row only: a click in its field chooses it)
    const pickRow = async (id) => {
      if (await ev((i) => document.querySelector(`#mg-units .mg-unit[data-u="${i}"]`)?.classList.contains("sel"), id)) return;
      await page.click(`#mg-units .mg-unit[data-u="${id}"] textarea[data-tr]`); await sleep(120);
    };
    await page.click("#rd-edit"); await sleep(200);   // (the lines: ✎ Edit mode)
    check(await ev(() => document.querySelector('select[data-dir="1"]').value === "" && document.querySelector('select[data-dir="1"]').options[0].textContent.includes("vertical") && document.querySelector('select[data-dir="2"]').value === "h"),
      "↕ per line: line 1 project's (lettered vertical), line 2 horizontal");
    await pickRow(1); await page.selectOption('select[data-dir="1"]', "h"); await page.click("#mg-apply"); await sleep(500);
    const ed = posts.filter((p) => p.path.endsWith("/zz-koja/edit")).pop();
    check(ed && ed.body.units.find((u) => u.id === 1).dir === "h" && !("dir" in ed.body.units.find((u) => u.id === 2)) && ed.body.page === "001", "💾 Apply sends the direction of the line it was changed on, and of no other");
    check(ed && ed.body.units.every((u) => !("box" in u)) && !("panels" in ed.body) && await ev(() => !document.querySelector("#fr-on") && !document.querySelector("#mg-stage .fr-layer")),
      "nothing moved: 💾 Apply sends no box and no panels (no \"Edit text boxes\" switch)");
    await page.click("#ed-close"); await sleep(250);
    await page.click("#mg-dir"); await sleep(300);
    const rd = posts.filter((p) => p.path.endsWith("/zz-koja/reader")).pop();
    check(rd && rd.body.rtl === true && await ev(() => MG.rtl === true), "the direction button saves the project's direction on the server");
    await page.click("#mg-dir"); await sleep(200);
    // ---- ✎ Edit mode: the text boxes become buttons named by their line's words; a box chooses its line in the lines
    // column beside the page (tests/ui_editmode.js has the rest)
    await page.click("#rd-edit"); await sleep(200);
    check(await ev(() => ED.open && MG.boxes && !document.querySelector("#ed").hidden && document.documentElement.classList.contains("ed-on")
      && document.querySelector('#mg-stage .mg-tr .mg-box[data-u="2"]')?.getAttribute("role") === "button"
      && document.querySelector('#mg-stage .mg-tr .mg-box[data-u="2"]').getAttribute("aria-label") === "2: translation 2"),
      "✎ Edit mode: its window is open, the boxes are buttons whose names keep the line's words");
    // a double click on a box goes into its line's field in the lines column (a desk: no card); the box is marked
    await page.dblclick('#mg-stage .mg-tr .mg-box[data-u="2"]'); await sleep(150);
    check(await ev(() => document.querySelector("#rd-card").hidden && document.querySelector('#mg-units .mg-unit[data-u="2"]').classList.contains("sel")
      && document.activeElement?.matches?.('#ed-lines #mg-units textarea[data-tr="2"]') && document.querySelector('#mg-stage .mg-tr .mg-box[data-u="2"]').getAttribute("aria-current") === "true"),
      "a double click on a box goes into its line's field in the lines column (no card); the box is marked");
    await page.fill('#mg-units input[data-scale="2"]', "125"); await page.press('#mg-units input[data-scale="2"]', "Tab");
    check(await ev(() => MG.dirty.has(MG.page) && !document.querySelector("#mg-apply").disabled), "a size changed in the row: 💾 Apply is offered");
    await page.click("#mg-apply"); await sleep(500);
    const ed2 = posts.filter((p) => p.path.endsWith("/zz-koja/edit")).pop();
    check(ed2 && ed2.body.units.find((u) => u.id === 2).scale === 1.25, "💾 Apply sends the size chosen in the row");
    await page.click("#ed-close"); await sleep(250);
    check(await ev(() => !ED.open && !MG.boxes && document.querySelector("#ed").hidden && document.activeElement?.id === "rd-edit"),
      "✕ closes Edit mode (nothing left to apply: no question); the focus is back on ✎ Edit mode");
    // ---- 🔠 a line's letter size is a number in %: "Letter size [−] [100] % [+] [↺]", 60 to 200, 100 = automatic
    {
    await page.click("#rd-edit"); await sleep(200);   // (the lines: ✎ Edit mode)
    await page.waitForFunction(() => document.querySelector('#mg-units input[data-scale="1"]') && !MG.dirty.size);
    const SZ = (id) => `#mg-units .mg-unit[data-u="${id}"]`;
    const sz = (id) => ev((s) => {
      const f = document.querySelector(s + " input[data-scale]"), g = f.closest(".ln-size"), lab = g.querySelector(".ln-size-lab"), r = g.querySelector("[data-size-reset]");
      return { v: f.value, type: f.type, lab: lab?.textContent, labShown: !!lab?.getClientRects().length, reset: !r.hidden && !!r.getClientRects().length,
        aria: f.getAttribute("aria-label"), tip: g.title, changed: f.closest(".mg-unit").classList.contains("ln-changed"),
        words: f.closest(".mg-u-tools").textContent, menu: !!document.querySelector(s + " select[data-scale]"), dirty: MG.dirty.has(MG.page) };
    }, SZ(id));
    await pickRow(1); let s1 = await sz(1);
    check(s1.labShown && s1.lab === "Letter size" && s1.type === "number" && s1.v === "100" && !s1.reset && !s1.menu && !/\bauto\b|\bAa\b/i.test(s1.words)
      && s1.aria === "Letter size of line 1" && s1.tip.startsWith("Letter size of this line, 60 to 200 %. 100 % = the size that fits the bubble") && s1.tip.endsWith("\nnow 36 px"),
      "a line's letter size: the words Letter size, the number 100 for the automatic size (no ↺, no 'auto'), named per line, the hover says 100 % = the size that fits the bubble and the last lettering's px " + JSON.stringify(s1));
    if (process.env.UI_SMOKE_SHOTS) {   // (to look at: line 1 at 100, line 2 at 125 with ↺, at a desk's and a phone's width)
      await pickRow(2); await page.fill(SZ(2) + " input[data-scale]", "125"); await page.press(SZ(2) + " input[data-scale]", "Tab"); await ev(() => document.activeElement?.blur());
      await page.waitForFunction(() => !document.querySelector("#toast section > *"), null, { timeout: 9000 }).catch(() => {});   // (the earlier Apply's toasts gone)
      for (const [w, h, name] of [[1400, 900, "desktop"], [390, 844, "phone"]]) {
        await page.setViewportSize({ width: w, height: h }); await sleep(400);
        for (const id of [1, 2]) {
          await pickRow(id); await ev(() => document.activeElement?.blur());
          await page.locator(SZ(id)).scrollIntoViewIfNeeded();
          await page.locator(SZ(id)).screenshot({ path: path.join(process.env.UI_SMOKE_SHOTS, `letter_size_${name}_line${id}_${id === 1 ? "100" : "125"}.png`) });
        }
        await page.locator("#mg-units").screenshot({ path: path.join(process.env.UI_SMOKE_SHOTS, `letter_size_${name}_both_rows.png`) });
      }
      await page.setViewportSize({ width: 1400, height: 900 }); await sleep(400);
      await pickRow(2); await page.click(SZ(2) + " [data-size-reset]"); await ev(() => document.activeElement?.blur());
    }
    await pickRow(1); await page.click(SZ(1) + ' [data-size-step="5"]'); s1 = await sz(1);
    check(s1.v === "105" && s1.reset && s1.changed && s1.dirty, "+ makes it 105 %: ↺ shows, the row says Changed, 💾 Apply is offered " + JSON.stringify({ v: s1.v, reset: s1.reset, changed: s1.changed }));
    await page.click(SZ(1) + ' [data-size-step="-5"]'); await page.click(SZ(1) + ' [data-size-step="-5"]'); s1 = await sz(1);
    check(s1.v === "95" && s1.reset && s1.changed, "− twice: 95 %");
    await page.click(SZ(1) + " [data-size-reset]"); s1 = await sz(1);
    check(s1.v === "100" && !s1.reset && !s1.changed, "↺: back to 100 % (automatic), ↺ hidden, the row no longer Changed " + JSON.stringify({ v: s1.v, reset: s1.reset, changed: s1.changed }));
    await page.focus(SZ(1) + " input[data-scale]");
    await page.keyboard.press("ArrowUp"); const up = (await sz(1)).v;
    await page.keyboard.press("ArrowDown"); await page.keyboard.press("ArrowDown"); const dn = (await sz(1)).v;
    check(up === "105" && dn === "95" && await ev(() => document.activeElement?.matches?.('#mg-units input[data-scale="1"]')), `↑ / ↓ in the number step 5 (${up}, ${dn}), the focus stays in it`);
    // (Chromium steps a focused number field on a wheel turn as soon as the page has any wheel listener above it, an
    // extension's or a later feature's: never here)
    await ev(() => window.addEventListener("wheel", () => {}, { passive: true }));
    await page.hover(SZ(1) + " input[data-scale]"); await page.mouse.wheel(0, -100); await sleep(150); await page.mouse.wheel(0, -100); await sleep(150);
    check((await sz(1)).v === "95", "a mouse-wheel turn over the focused number never changes it " + JSON.stringify((await sz(1)).v));
    const typed = async (v) => { await page.fill(SZ(1) + " input[data-scale]", v); await page.press(SZ(1) + " input[data-scale]", "Tab"); return (await sz(1)).v; };
    const tHi = await typed("250"); await page.click(SZ(1) + ' [data-size-step="5"]'); const tHi2 = (await sz(1)).v;
    const tLo = await typed("10"); await page.click(SZ(1) + ' [data-size-step="-5"]'); const tLo2 = (await sz(1)).v;
    const tEmpty = await typed(""), tAny = await typed("123"), tFrac = await typed("117.6");
    check(tHi === "200" && tHi2 === "200" && tLo === "60" && tLo2 === "60" && tEmpty === "100" && tAny === "123" && tFrac === "118",
      "typed and left: 250 → 200 (+ stays 200), 10 → 60 (− stays 60), empty → 100, any whole number (123), 117.6 → 118 " + JSON.stringify({ tHi, tHi2, tLo, tLo2, tEmpty, tAny, tFrac }));
    const nPost = posts.length;
    await page.fill(SZ(1) + " input[data-scale]", "130"); await page.press(SZ(1) + " input[data-scale]", "Enter"); await sleep(300);
    check(posts.length === nPost && (await sz(1)).v === "130" && (await sz(1)).dirty && await ev(() => !document.querySelector("#mg-apply").disabled), "Enter in the number applies nothing by itself (no edit sent; 💾 Apply still offered)");
    await typed("130"); await pickRow(2); await page.fill(SZ(2) + " input[data-scale]", "85"); await page.press(SZ(2) + " input[data-scale]", "Tab");
    await page.click("#mg-apply"); await sleep(500);
    const ed3 = posts.filter((p) => p.path.endsWith("/zz-koja/edit")).pop(), e3 = (id) => ed3?.body.units.find((u) => u.id === id)?.scale;
    check(ed3 && ed3 !== ed2 && e3(1) === 1.3 && e3(2) === 0.85, `💾 Apply sends scale = the number / 100 (130 → ${e3(1)}, 85 → ${e3(2)})`);
    await page.waitForFunction(() => document.querySelector('#mg-units input[data-scale="1"]') && !MG.dirty.size);
    await pickRow(1); await page.click(SZ(1) + ' [data-size-step="5"]');
    const stepped = await ev(() => MG.dirty.has(MG.page));
    await page.click(SZ(1) + " [data-size-reset]");
    check(stepped && await ev(() => !MG.dirty.has(MG.page) && document.querySelector("#mg-apply").disabled), "a size changed and put back: nothing to apply");
    await ev(() => { mgCur().units.find((u) => u.id === 1).scale = 1.3; mgRenderUnits(); });   // (a line set larger before)
    await pickRow(1); await page.click(SZ(1) + " [data-size-reset]");
    await page.click("#mg-apply"); await sleep(500);
    const ed4 = posts.filter((p) => p.path.endsWith("/zz-koja/edit")).pop();
    check(ed4 && ed4 !== ed3 && ed4.body.units.find((u) => u.id === 1).scale === 1 && !("scale" in ed4.body.units.find((u) => u.id === 2)), "100 % is sent as scale 1 (the automatic size, as before)");
    // a stored scale of 1 (1.0) or within 1 % of it is the automatic size: 100, no ↺, no px note, not Changed
    await page.waitForFunction(() => document.querySelector('#mg-units input[data-scale="1"]') && !MG.dirty.size);
    const one = await ev(() => {
      const us = mgCur().units, was = us.map((u) => [u, "scale" in u, u.scale]);
      us.find((u) => u.id === 1).scale = 1; us.find((u) => u.id === 2).scale = 1.004; mgRenderUnits();
      const r = [1, 2].map((id) => { const g = document.querySelector(`#mg-units .mg-unit[data-u="${id}"]`), f = g.querySelector("input[data-scale]");
        return { v: f.value, reset: !g.querySelector("[data-size-reset]").hidden, note: /now \d+ px/.test(g.querySelector(".mg-u-tools").textContent), changed: g.classList.contains("ln-changed") }; });
      const dirty = MG.dirty.size;
      for (const [u, had, v] of was) { if (had) u.scale = v; else delete u.scale; }
      mgRenderUnits();
      return { r, dirty };
    });
    check(one.r.every((x) => x.v === "100" && !x.reset && !x.note && !x.changed) && !one.dirty, "a stored scale of 1 / 1.0 (or 1.004) shows 100 with no ↺ and no px note, not Changed " + JSON.stringify(one));
    await page.click("#ed-close"); await sleep(250);
    }
    // (the made-up lines share one box: line 1 is reached by the keyboard)
    await page.keyboard.press("Alt+KeyE"); await sleep(200);
    await page.focus('#mg-stage .mg-tr .mg-box[data-u="1"]'); await page.keyboard.press("Enter"); await sleep(150);
    check(await ev(() => ED.open && document.querySelector("#rd-card").hidden && document.activeElement?.matches?.('#mg-units textarea[data-tr="1"]')), "Alt+E opens Edit mode; Enter on a focused box goes into its line's field too");
    await page.keyboard.press("Escape"); await page.keyboard.press("Escape"); await sleep(150);
    check(await ev(() => document.querySelector("#rd-card").hidden && document.activeElement?.matches?.('.mg-tr .mg-box[data-u="1"]')), "Esc twice (the field, the row): the focus is back on its box");
    await page.keyboard.press("Alt+KeyE");
    check(await ev(() => !ED.open && !MG.boxes && !document.querySelector("#mg-stage .mg-box") && document.querySelector("#ed").hidden), "Alt+E again: Edit mode closed, the clean page");
    // ---- the page's size on a desk: Fit to screen (the default: the whole page in the window, no scrolling) or Fit to
    // width, kept in this browser; the line card folds the library and stays in the window; the translation box grows
    const pageFit = () => ev(() => {
      const r = [...document.querySelectorAll("#mg-stage .mg-imgwrap img")].map((im) => im.getBoundingClientRect());
      return { n: r.length, bottom: Math.round(Math.max(...r.map((x) => x.bottom))), h: Math.round(r[0]?.height || 0), ih: innerHeight, sy: scrollY,
        fit: document.querySelector("#mg-viewer").classList.contains("fit-page"), on: document.querySelector("#mg-fit button.on")?.dataset.f, shown: !document.querySelector("#mg-fit").hidden };
    });
    await ev(() => { document.activeElement?.blur(); window.scrollTo(0, 0); });
    for (const v of ["tr", "src", "side"]) {
      await page.click(`#mg-view button[data-v="${v}"]`); await sleep(150);
      const f = await pageFit();
      check(f.fit && f.shown && f.on === "page" && f.n === (v === "side" ? 2 : 1) && f.h > 300 && f.bottom <= f.ih && f.sy === 0,
        `Fit to screen (the default): the whole page in the window, view ${v} (${JSON.stringify(f)})`);
    }
    await page.click('#mg-view button[data-v="tr"]'); await page.click('#mg-fit button[data-f="width"]'); await sleep(150);
    const fw = await pageFit();
    check(!fw.fit && fw.on === "width" && fw.bottom > fw.ih && await ev(() => localStorage.getItem("transapp_page_fit_v1") === "width" && document.querySelector('#mg-fit button[data-f="width"]').getAttribute("aria-pressed") === "true"),
      `Fit to width: the page as wide as the column, past the window's bottom; the choice kept (${JSON.stringify(fw)})`);
    await page.click('#mg-fit button[data-f="page"]'); await page.click('#mg-view button[data-v="side"]'); await sleep(150);
    check(await ev(() => localStorage.getItem("transapp_page_fit_v1") === "page") && (await pageFit()).fit, "back to Fit to screen");
    await ev(() => window.scrollTo(0, 0));
    // a desk (1400 px) has no Library tab (the library sits beside the page; New project is enough)
    const libState = () => ev(() => ({ lib: document.querySelector(".mg-side").getClientRects().length > 0, focus: document.activeElement?.id || document.activeElement?.tagName,
      card: !document.querySelector("#rd-card").hidden,
      tab: document.querySelector('header a[href="#mg-lib"]').getClientRects().length > 0 }));
    let ls = await libState();
    check(ls.lib && !ls.card && !ls.tab, `a desk (1400 px): the library beside the page, no Library tab (${JSON.stringify(ls)})`);
    await ev(() => { window.roErr = 0; window.addEventListener("error", (e) => { if (/ResizeObserver/.test(e.message || "")) window.roErr++; }); });
    await underAt(390, 844, "project_page_phone_390.png");
    // ---- the line card: ✎ Edit mode's card docked at a phone's bottom (a desk has the lines column beside the page, no
    // card); its translation box grows, its letter size is its row's
    await ev(() => { scrollTo(0, 0); document.activeElement?.blur(); });
    await page.click("#rd-edit"); await sleep(250);   // (the click scrolls the button into sight: the window stays there, under Edit mode's)
    await ev(() => { window.__sy0 = scrollY; edPick(2); }); await sleep(250);
    const cardFit = await ev(() => { const c = document.querySelector("#rd-card").getBoundingClientRect();
      return { open: ED.open, card: !document.querySelector("#rd-card").hidden, line: RD.line, top: Math.round(c.top), bottom: Math.round(c.bottom), ih: innerHeight, sy: scrollY - window.__sy0 }; });
    check(cardFit.open && cardFit.card && cardFit.line === 2 && cardFit.top > cardFit.ih * 0.3 && cardFit.bottom <= cardFit.ih + 1 && cardFit.sy === 0,
      `phone, ✎ Edit mode: the chosen line's card docks at the window's bottom with the page above it; the window does not scroll (${JSON.stringify(cardFit)})`);
    const grow = await ev(() => {
      const ta = document.querySelector("#rd-card textarea[data-tr]"), keep = ta.value, h0 = ta.offsetHeight;
      ta.value = "a long translated line of words ".repeat(10); const h1 = ta.offsetHeight;
      ta.value = "line\n".repeat(30); const h2 = ta.offsetHeight, lh = parseFloat(getComputedStyle(ta).lineHeight), scrolls = ta.scrollHeight > ta.clientHeight + 2;
      ta.value = keep; return { h0, h1, h2, lh, scrolls };
    });
    check(grow.h1 > grow.h0 + 20 && grow.h2 > grow.lh * 3 && grow.scrolls && cardFit.top >= 0, `the card's translation box grows with its text, then scrolls (${JSON.stringify(grow)})`);
    check(await ev(() => [...document.querySelectorAll("#rd-card select, #mg-units select")].every((s) => getComputedStyle(s).fieldSizing === "content")),
      "the line's menus (card and table) are as wide as their chosen text (field-sizing: content)");
    {   // 🔠 the card's letter size and its row's are one value: − / + / ↺ and a typed number in the card show in the row too
      const both = () => ev(() => [document.querySelector("#rd-card .ln-size"), document.querySelector('#mg-units .mg-unit[data-u="2"] .ln-size')].map((g) => ({
        v: g?.querySelector("input[data-scale]")?.value, reset: !!g && !g.querySelector("[data-size-reset]").hidden,
        changed: !!g?.closest(".mg-unit")?.classList.contains("ln-changed") })));
      const c0 = await both();
      await page.click('#rd-card [data-size-step="5"]'); const c1 = await both();
      await page.click("#rd-card [data-size-reset]"); const c2 = await both();
      await page.fill("#rd-card input[data-scale]", "250"); await page.press("#rd-card input[data-scale]", "Tab"); const c3 = await both();
      check(c0.every((x) => x.v === "100" && !x.reset) && c1.every((x) => x.v === "105" && x.reset) && c1[1].changed
        && c2.every((x) => x.v === "100" && !x.reset) && !c2[1].changed && c3.every((x) => x.v === "200" && x.reset),
        "the line card's letter size: + / ↺ / a typed 250 (→ 200) show the same in the card and its row, with ↺ and Changed " + JSON.stringify({ c0, c1, c2, c3 }));
      await page.click("#rd-card [data-size-reset]");
      await ev(() => { MG.dirty.delete(MG.page); document.querySelector("#mg-apply").disabled = true; });   // (nothing left to apply)
    }
    // phone: Edit mode is the whole window (the tab bar waits under it); ✕ closes it and its card
    const hit = await ev(() => {
      const a = document.querySelector('header a[href="#mg-lib"]'), r = a.getBoundingClientRect();
      return { inEd: !!document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)?.closest?.("#ed"), card: !document.querySelector("#rd-card").hidden };
    });
    check(hit.inEd && hit.card, `phone: ✎ Edit mode covers the tab bar too (${JSON.stringify(hit)})`);
    await page.click("#ed-close"); await sleep(250);
    ls = await libState();
    check(await ev(() => !ED.open && !document.documentElement.classList.contains("ed-on")) && !ls.card && ls.tab, `phone: ✕ closes Edit mode and its card; the tab bar is back (${JSON.stringify(ls)})`);
    check(await ev(() => window.roErr) === 0, `no ResizeObserver loop error event on opening and closing Edit mode (${await ev(() => window.roErr)})`);
    await page.setViewportSize({ width: 1400, height: 900 }); await sleep(250);
    await ev(() => document.activeElement?.blur());
    // the project's bar at 1024 px: one row, every control named (the name of the page turning, then of the page size, then
    // of Previous / Next give way to their icons); Reader mode is not in it: one big labelled button under the page, ✎ Edit
    // mode and Download beside it (the three centred under the page)
    await page.setViewportSize({ width: 1024, height: 768 }); await sleep(250);
    const READ = () => ev(() => {
      const b = document.querySelector("#mg-read"), r = b.getBoundingClientRect(), st = document.querySelector("#mg-stage").getBoundingClientRect(), lab = b.querySelector("span").getBoundingClientRect();
      const row = ["#mg-read", "#rd-edit", "#rd-save"].map((q) => document.querySelector(q).getBoundingClientRect()).filter((k) => k.width), pl = Math.min(...row.map((k) => k.left)), pr = Math.max(...row.map((k) => k.right));
      return { inBar: !!b.closest(".mg-bar"), shown: b.getClientRects().length > 0, under: r.top >= st.bottom - 1, mid: Math.round(Math.abs((pl + pr) / 2 - (st.left + st.right) / 2)),
        pair: row.length === 3 && row.every((k) => Math.abs(k.top - row[0].top) < 2),
        w: Math.round(r.width), h: Math.round(r.height), lab: b.querySelector("span").textContent, labW: Math.round(lab.width), oneLine: lab.height < 30, inWin: r.bottom <= innerHeight + 0.5,
        fit: document.querySelector("#mg-viewer").classList.contains("fit-page"), primary: b.classList.contains("primary") };
    });
    const bar = await ev(() => {
      const b = document.querySelector("#mg-viewer .mg-bar"), r = [...b.children].filter((k) => k.getClientRects().length).map((k) => k.getBoundingClientRect());
      const ids = ["#mg-prev", "#mg-next", "#mg-dir", "#mg-view", "#mg-fit"], vis = ids.every((s) => document.querySelector(s).getClientRects().length);
      return { one: Math.max(...r.map((x) => x.top)) < Math.min(...r.map((x) => x.bottom)) - 2, vis, fold: b.dataset.fold || "0" };
    });
    const rd1 = await READ();
    check(bar.one && bar.vis && !rd1.inBar && rd1.shown && rd1.under && rd1.mid <= 2 && rd1.pair && rd1.lab === "Reader mode" && rd1.labW > 60 && rd1.oneLine && rd1.w >= 200 && rd1.h >= 48 && rd1.primary,
      `the project's bar in one row at 1024 px; Reader mode = a big labelled button under the page, ✎ Edit mode and Download beside it, the three centred (${JSON.stringify({ bar, rd1 })})`);
    await page.setViewportSize({ width: 1400, height: 900 }); await sleep(250);
    check(await ev(() => (document.querySelector("#mg-viewer .mg-bar").dataset.fold || "0") <= "1" && document.querySelector('#mg-fit button[data-f="page"] > span').getBoundingClientRect().width > 30),
      "at 1400 px the page size keeps its names in the bar");
    // "Fit to screen": the page and the Reader mode button under it both in the window (web/reader.js rdFitSize leaves room)
    await ev(() => scrollTo(0, 0)); await sleep(150);
    const rd2 = await READ();
    check(rd2.fit && rd2.shown && rd2.under && rd2.inWin, `Fit to screen at 1400 × 900: the page and the Reader mode button under it in the window (${JSON.stringify(rd2)})`);
    await page.click("#mg-read");
    check(await page.waitForFunction(() => !document.querySelector("#mg-reader").hidden, null, { timeout: 5000 }).then(() => true, () => false), "the button under the page opens Reader mode");
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.querySelector("#mg-reader").hidden, null, { timeout: 5000 }).catch(() => {});
    // ---- the top bar keeps one row at every width (web/app.js topFit), also signed in to the hosted service with a
    // five-digit page count and the agent: nothing past its right edge, the page never wider than the window
    const WIDTHS = [320, 360, 390, 522, 640, 761, 780, 800, 834, 868, 896, 1000, 1024, 1086, 1132, 1180, 1280, 1440];
    const barSweep = async () => {
      const bad = [];
      for (const w of WIDTHS) {
        await page.setViewportSize({ width: w, height: 800 }); await sleep(120);
        const m = await ev(() => {
          const h = document.querySelector("body > header"), edge = h.getBoundingClientRect().right - parseFloat(getComputedStyle(h).paddingRight);
          const right = Math.max(...[...h.children].filter((e) => e.getClientRects().length && getComputedStyle(e).position !== "fixed").map((e) => e.getBoundingClientRect().right));
          return { over: Math.round(right - edge), wide: document.documentElement.scrollWidth - innerWidth, fit: [...h.classList].join(" ") };
        });
        if (m.over > 0 || m.wide > 0) bad.push(`${w}: ${JSON.stringify(m)}`);
      }
      return bad;
    };
    let barBad = await barSweep();
    check(!barBad.length, "the top bar fits in one row at 320 - 1440 px" + (barBad.length ? ` (${barBad.join(" | ")})` : ""));
    // … and on the dark look (the same parts; chosen in the page)
    const darkLook = (on) => ev((d) => { themeSet(d ? "dark" : "system"); themeMarks(); }, on);
    await darkLook(true);
    barBad = await barSweep();
    check(!barBad.length && await ev(() => document.documentElement.dataset.theme === "dark"), "dark look: the top bar fits in one row at 320 - 1440 px" + (barBad.length ? ` (${barBad.join(" | ")})` : ""));
    await darkLook(false);
    await page.emulateMedia({ forcedColors: "active", colorScheme: "dark" }); await sleep(150);
    check(await ev(() => getComputedStyle(document.querySelector(".brand-mark")).backgroundColor === "rgb(251, 250, 247)"
      && document.querySelector(".brand-mark .logo-l").getClientRects().length > 0 && !document.querySelector(".brand-mark .logo-d").getClientRects().length),
      "a contrast theme (a dark system): the logo keeps its paper plate and its ink name (its name stays visible)");
    await page.emulateMedia({ forcedColors: "none", colorScheme: "light" });
    check(await ev(() => window.roErr) === 0, `no ResizeObserver loop error event while the bar was measured (${await ev(() => window.roErr)})`);
    await page.setViewportSize({ width: 1400, height: 900 }); await sleep(250);
    // ---- ⋯ page and project actions
    await page.click("#rd-more");
    check(await vis("#mg-rename") && await vis("#mg-download") && await ev(() => document.activeElement?.id === "mg-rename" && document.querySelector("#rd-more").getAttribute("aria-expanded") === "true"),
      "⋯ opens the page actions (rename, download …), the focus on the first");
    await page.keyboard.press("Escape");
    check(!(await vis("#rd-menu")) && await ev(() => document.activeElement?.id === "rd-more"), "Esc closes the menu; the focus is back on ⋯");
    await ev(() => document.activeElement?.blur());
    // ---- reader: Alt + R; a bare R only while the focus is in the open project (WCAG 2.1.4)
    await page.keyboard.press("r"); await sleep(150);
    check(await ev(() => !MGR.open), "a bare R with the focus outside the open project does nothing");
    await page.keyboard.press("Alt+KeyR");
    await page.waitForFunction(() => MGR.open);
    check((await txt('#mgr-view button[data-v="tr"]')) === "Japanese" && (await txt('#mgr-view button[data-v="src"]')) === "Korean", "reader views named by language");
    const readerOrder = await ev(() => [...document.querySelectorAll("#mgr-view button")].map((b) => b.dataset.v).join(","));
    const view0 = await ev(() => MGR.view);
    await page.keyboard.press("2"); await sleep(150);
    const key2 = await ev(() => ({ view: MGR.view, on: document.querySelector("#mgr-view button.on")?.dataset.v || "", label: document.querySelector('#mgr-view button[data-v="src"]').textContent }));
    await page.keyboard.press("3"); await sleep(150);
    const key3 = await ev(() => ({ view: MGR.view, on: document.querySelector("#mgr-view button.on")?.dataset.v || "", label: document.querySelector('#mgr-view button[data-v="tr"]').textContent }));
    await page.keyboard.press("1"); await sleep(150);
    check(readerOrder === "side,src,tr" && (await txt('#mgr-view button[data-v="side"]')) === "Side by side"
      && key2.view === "src" && key2.on === "src" && key2.label === "Korean"
      && key3.view === "tr" && key3.on === "tr" && key3.label === "Japanese"
      && await ev(() => MGR.view === "side"),
      "reader views in order side by side · Korean · Japanese; keys 2 = original, 3 = translation (1 = side by side)");
    await ev((v) => mgrSetView(v), view0);
    await page.keyboard.press("ArrowRight");
    check(await ev(() => MGR.page === 1), "left to right: → = next page");
    // ---- the arrow keys in each reading direction: ↑ = previous and ↓ = next everywhere; ← → follow the project's
    // direction; a page taller than the screen scrolls first on ↓ ↑ and turns only at its edge
    await page.emulateMedia({ reducedMotion: "reduce" });   // instant scrolls: a check reads the place a key ended at
    const fit0 = await ev(() => MGR.fit), pg = () => ev(() => MGR.page);
    await ev(() => mgrSetFit("page"));
    await page.keyboard.press("ArrowDown"); check((await pg()) === 2, "left to right: ↓ = next page");
    await page.keyboard.press("ArrowUp"); check((await pg()) === 1, "left to right: ↑ = previous page");
    await page.keyboard.press("ArrowLeft"); check((await pg()) === 0, "left to right: ← = previous page");
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("d"); await sleep(100);
    check(await ev(() => MGR.rtl === true), "D: the project turns right to left");
    await page.keyboard.press("ArrowLeft"); check((await pg()) === 2, "right to left: ← = next page");
    await page.keyboard.press("ArrowRight"); check((await pg()) === 1, "right to left: → = previous page");
    await page.keyboard.press("ArrowDown"); check((await pg()) === 2, "right to left: ↓ = next page");
    await page.keyboard.press("ArrowUp"); check((await pg()) === 1, "right to left: ↑ = previous page");
    await page.keyboard.press("d"); await sleep(100);
    // (every key below waits until the page's picture has its size: a check then reads the rule, not the network)
    const laid = () => page.waitForFunction(() => { const im = [...document.querySelectorAll("#mgr-stage img.mgr-img")]; return im.length && im.every((i) => i.complete); });
    await ev(() => mgrSetFit("width")); await laid(); await sleep(50);
    const stp = () => ev(() => { const s = document.querySelector("#mgr-stage"); return { top: Math.round(s.scrollTop), max: s.scrollHeight - s.clientHeight }; });
    const s0 = await stp();
    await page.keyboard.press("ArrowDown"); const s1 = await stp();
    check(s0.max > 0 && (await pg()) === 1 && s1.top > s0.top, `Fit to width: ↓ scrolls the tall page first, no turn (${s0.top} → ${s1.top} of ${s0.max})`);
    let lastDown = s1, nDown = 0;
    while ((await pg()) === 1 && nDown++ < 30) { lastDown = await stp(); await page.keyboard.press("ArrowDown"); }
    check((await pg()) === 2 && lastDown.top >= lastDown.max - 2, `… and turns only at the page's end (from ${lastDown.top} of ${lastDown.max})`);
    await laid(); await sleep(50);
    await page.keyboard.press("ArrowDown"); await page.keyboard.press("ArrowUp");
    check((await pg()) === 2 && (await stp()).top === 0, "Fit to width: ↑ scrolls back up first, no turn");
    await page.keyboard.press("ArrowUp"); await laid(); await sleep(50);
    const sBack = await stp();
    check((await pg()) === 1 && sBack.max > 0 && sBack.top >= sBack.max - 2, `… and at the page's top turns back, landing at the end of the page before (${sBack.top} of ${sBack.max})`);
    await page.keyboard.press("PageDown");
    check((await pg()) === 2, "Fit to width: PageDown at a page's end turns, as ↓ does");
    await laid(); await sleep(50);
    await page.keyboard.press("PageDown");
    check((await pg()) === 2 && (await stp()).top > 0, "Fit to width: PageDown scrolls a tall page first, as ↓ does");
    // a page whose picture has not come yet has no height: ↓ waits instead of turning past it
    let held = null;
    await page.route("http://transapp.test/zz-held.png", (r) => { held = r; });
    // (the stage as a turn leaves it for a page not loaded yet: a fresh picture with no size; on a page with one after it)
    await ev(() => mgrTo(1)); await laid();
    await ev(() => { document.querySelector("#mgr-stage").innerHTML = '<div class="mgr-one"><img class="mgr-img" src="/zz-held.png" alt=""></div>'; });
    await page.waitForFunction(() => !document.querySelector("#mgr-stage img.mgr-img").complete);
    const pHeld = await pg();
    await page.keyboard.press("ArrowDown"); await page.keyboard.press("ArrowDown");
    check((await pg()) === pHeld, "Fit to width: ↓ before the page's picture has come does nothing (no turn past an unseen page)");
    if (held) await held.abort().catch(() => {});
    await page.unroute("http://transapp.test/zz-held.png");
    await ev(() => { MGR.shown = ""; mgrRender(); }); await laid();
    await ev((f) => mgrSetFit(f), fit0);
    // the page slider keeps its own arrow keys when reached by the keyboard; after a drag it gives them back
    await ev(() => mgrSetFit("page")); await ev(() => mgrTo(1));
    await ev(() => mgrPoke()); await sleep(50);   // the bars back (they hide after a pause), so the slider takes a click
    await page.focus("#mgr-slider"); await page.keyboard.press("ArrowDown");
    check(await ev(() => MGR.page === 0 && document.querySelector("#mgr-slider").value === "1"), "the page slider, focused: ↓ steps the slider (the reader does not take the key)");
    await page.click("#mgr-slider");
    check(await ev(() => document.activeElement !== document.querySelector("#mgr-slider")), "the page slider lets go of the keys after a click or drag");
    await ev(() => mgrTo(1)); await page.keyboard.press("ArrowDown");
    check((await pg()) === 2, "… so ↓ is the next page again");
    await ev((f) => mgrSetFit(f), fit0);
    // the Keys panel fits a phone: taller than the window, it scrolls, so its last row can be read
    const vp0 = page.viewportSize();
    await page.setViewportSize({ width: 360, height: 720 });
    await ev(() => { document.querySelector("#mgr-keys").hidden = false; });
    const kp = await ev(() => {
      const b = document.querySelector(".mgr-keys-box"); b.scrollTop = b.scrollHeight;
      const rows = b.querySelectorAll("tr"), last = rows[rows.length - 1].getBoundingClientRect();
      return { box: Math.round(b.getBoundingClientRect().height), last: Math.round(last.bottom), h: innerHeight };
    });
    check(kp.box <= kp.h && kp.last <= kp.h, `the Keys panel at 360 × 720 stays inside the window and scrolls to its last row (box ${kp.box}, last row ends at ${kp.last} of ${kp.h})`);
    await ev(() => { document.querySelector("#mgr-keys").hidden = true; });
    await page.setViewportSize(vp0);
    // the Keys panel and the code name the same keys: every key the reader's handler acts on is in the panel, and every
    // key the panel shows is one the handler acts on
    const keySets = await ev(async () => {
      const src = await (await fetch("/static/reader.js")).text();
      const body = (name) => { const i = src.indexOf(`function ${name}(`); return src.slice(i, src.indexOf("\nfunction ", i + 1)); };
      const code = new Set();
      for (const m of body("mgrKey").matchAll(/\bk === "([^"]+)"/g)) code.add(m[1]);
      for (const m of body("mgrLetter").matchAll(/\ba === "([^"]+)"/g)) code.add(m[1]);
      const NAME = { "←": "ArrowLeft", "→": "ArrowRight", "↑": "ArrowUp", "↓": "ArrowDown", "Space": " ", "Shift+Space": " ", "Esc": "Escape" };
      const shown = new Set();
      for (const td of document.querySelectorAll("#mgr-keys tr > td:first-child")) {
        if (td.hasAttribute("data-i18n")) continue;   // "bars", "touch": words, not keys
        for (const part of td.textContent.split(/[\s·]+/).filter(Boolean)) shown.add(NAME[part] || (part.length === 1 ? part.toLowerCase() : part));
      }
      // fail closed: a key written in any other shape (a switch, a list, e.code) would slip past the two patterns above
      const other = (body("mgrKey") + body("mgrLetter")).match(/\bswitch\s*\(|\bcase\s+["'`]|\.includes\(\s*[ka]\s*\)|\be\.code\s*===/g) || [];
      return { n: code.size, other, codeOnly: [...code].filter((k) => !shown.has(k)), panelOnly: [...shown].filter((k) => !code.has(k)) };
    });
    check(keySets.n === 19 && !keySets.other.length && !keySets.codeOnly.length && !keySets.panelOnly.length,
      `the Keys panel and the reader's code list the same 19 keys (${keySets.n}; other shapes: ${JSON.stringify(keySets.other)}; in the code only: ${JSON.stringify(keySets.codeOnly)}; in the panel only: ${JSON.stringify(keySets.panelOnly)})`);
    await page.keyboard.press("s"); await sleep(300);
    check(await ev(() => MGR.strip === true && document.querySelectorAll(".mgr-strip-page").length === 3) && posts.some((p) => p.path.endsWith("/zz-koja/reader") && p.body.strip === true), "S = 📜 strip: all pages stacked, saved for the project");
    await page.keyboard.press("s"); await sleep(200);
    check(await ev(() => MGR.strip === false && !document.querySelector(".mgr-strip")), "S again = one page at a time");
    await page.keyboard.press("Escape");
    check(await ev(() => !MGR.open), "Esc closes the reader");
    // ---- a scroll comic opens as a strip
    await page.click('#mg-jobs li[data-id="zz-enko"]');
    await page.waitForFunction(() => MG.job.id === "zz-enko");
    check(await ev(() => !document.querySelector("#mg-viewer").classList.contains("fit-page") && document.querySelector("#mg-fit").hidden),
      "a strip project keeps fitting the width: no page-size switch");
    await page.keyboard.press("Alt+KeyR"); await page.waitForFunction(() => MGR.open);
    check(await ev(() => MGR.strip === true && document.querySelectorAll(".mgr-strip-page").length === 2), "a project marked strip opens the reader as a 📜 strip");
    // the strip reads top to bottom: ↓ and → scroll on, ↑ and ← back — also when the project is set right to left
    await sleep(150);
    const sTop = () => ev(() => Math.round(document.querySelector("#mgr-stage").scrollTop));
    const moved = async (key) => { const b0 = await sTop(); await page.keyboard.press(key); return (await sTop()) - b0; };
    check((await moved("ArrowDown")) > 0, "strip: ↓ scrolls on");
    check((await moved("ArrowUp")) < 0, "strip: ↑ scrolls back");
    check((await moved("ArrowRight")) > 0, "strip: → scrolls on");
    check((await moved("ArrowLeft")) < 0, "strip: ← scrolls back");
    await ev(() => mgrSetDir(true, true));
    check((await moved("ArrowRight")) > 0 && (await moved("ArrowLeft")) < 0, "strip set right to left: → still on, ← still back (a strip has no sideways direction)");
    check((await moved("ArrowDown")) > 0 && (await moved("ArrowUp")) < 0, "strip set right to left: ↓ on, ↑ back");
    await ev(() => mgrSetDir(false, true));
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await page.keyboard.press("Escape");
    const toasts = () => ev(() => document.querySelector("#toast").textContent);
    const pngFile = (name) => ({ name, mimeType: "image/png", buffer: PNG });
    // ---- keyboard: a project row and the drop zone work with Tab + Enter
    check(await ev(() => [...document.querySelectorAll("#mg-jobs li[data-id]")].every((li) => !li.hasAttribute("tabindex")
      && li.querySelector("button.mg-j-open")?.textContent.trim() === li.querySelector(".mg-j-title").textContent.trim()
      && document.getElementById(li.querySelector("button.mg-j-open").getAttribute("aria-describedby"))?.textContent.includes("→"))),
      "every cover is reached with Tab through its title, a button named by the project (its languages and state as its description)");
    await page.focus('#mg-jobs li[data-id="zz-koja"] .mg-j-open'); await page.keyboard.press("Enter");
    await page.waitForFunction(() => MG.job?.id === "zz-koja", null, { timeout: 5000 }).catch(() => {});
    check(await ev(() => MG.job?.id === "zz-koja" && document.activeElement?.closest("li")?.dataset?.id === "zz-koja" && document.activeElement.matches(".mg-j-open")),
      "Enter on a focused cover opens it; the focus stays on the cover");
    // the order without dragging: Alt + → moves the focused cover one place later, the focus stays on it, the new place is said
    const ord0 = await ev(() => ORD_HOOKS.projects.ids());
    await ev(() => { document.querySelector("#toast").querySelectorAll("div").forEach((d) => d.remove()); });
    await page.keyboard.press("Alt+ArrowRight"); await sleep(300);
    const ordPost = posts.filter((p) => p.path === "/api/orders").pop(), i0 = ord0.indexOf("zz-koja");
    check(ordPost && ordPost.body.kind === "projects" && ordPost.body.ids.indexOf("zz-koja") === i0 + 1
      && await ev(() => document.activeElement?.closest("li")?.dataset?.id === "zz-koja")
      && (await ev(() => document.querySelector("#toast-say").textContent)).includes(`place ${i0 + 2} of ${ord0.length}`),
      `Alt + → moves the cover one place later (${JSON.stringify(ordPost?.body?.ids)}), the focus stays on it, the place is said politely`);
    check(await ev(() => document.querySelector("#toast-say").getAttribute("role") === "status" && document.querySelector("#toast-alert").getAttribute("role") === "alert"),
      "the short messages: news in a polite status region, failures in an alert region");
    // Playwright switches on file-chooser interception when the first listener is added, asynchronously: a listener
    // added here first, so the Enter below cannot win that race (it failed about half the runs on 2026-11-24)
    page.on("filechooser", () => {}); await sleep(200);
    check(!(await vis("#nc-screen")) && await vis("#mg-viewer"), "opening a project closes the Add a project screen");
    await page.click('header a[href="#manga"]');
    const picker = await Promise.all([page.waitForEvent("filechooser", { timeout: 3000 }), page.click("#nc-pick")]).then(([c]) => c, () => null);
    check(!!picker, "the Choose files button opens the file chooser");
    await page.focus("#mg-drop");
    const chooser = await Promise.all([page.waitForEvent("filechooser", { timeout: 3000 }), page.keyboard.press("Enter")]).then(([c]) => c, () => null);
    check(!!chooser, "Enter on the focused drop zone opens the file chooser");
    // ---- 🧹 only for a translator this server starts
    check(await ev(() => { APP.llm = { mode: "external", loaded: true, busy: false }; llmRender(); const ext = document.querySelector("#llm-stop").hidden;
      APP.llm = { mode: "managed", loaded: true, busy: false }; llmRender(); const own = !document.querySelector("#llm-stop").hidden;
      APP.llm = { loaded: null }; llmRender(); return ext && own; }), "🧹 hidden for an external translator, shown for a loaded one this server started");
    // ---- Settings > Translation repeats the translator chip and 🧹 (and shows nothing in the cloud)
    check(await ev(() => { const same = () => document.querySelector("#set-llm").textContent === document.querySelector("#llm-chip").textContent
        && document.querySelector("#set-llm-stop").hidden === document.querySelector("#llm-stop").hidden;
      APP.llm = { mode: "managed", loaded: true, busy: false }; llmRender(); const a = same() && !document.querySelector("#set-llm-stop").hidden && !document.querySelector("#set-sec-tr").hidden;
      APP.llm = { mode: "managed", loaded: true, busy: true }; llmRender(); const b = same() && document.querySelector("#set-llm-stop").hidden;
      APP.llm = { mode: "cloud", loaded: true }; llmRender(); const c = document.querySelector("#set-sec-tr").hidden;
      APP.llm = { loaded: null }; llmRender(); return a && b && c && same(); }), "Settings > Translation: the same state and 🧹 as the top bar; hidden in the cloud");
    // ---- adding files: the picker, a drop on the drop zone and on the page
    await page.selectOption("#mg-src", "ja"); await page.selectOption("#mg-dst", "ko");
    await page.setInputFiles("#mg-file", [pngFile("002.png"), pngFile("001.png")]);
    check(await ev(() => MG.files.length === 2 && document.querySelector("#mg-files").textContent.includes("002.png")), "the picker adds the chosen pictures to the form");
    const drop = (sel, names) => ev(([s, n, b64]) => {
      const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), dt = new DataTransfer();
      n.forEach((x) => dt.items.add(x.endsWith(".png") ? new File([bin], x, { type: "image/png" }) : new File(["made-up text"], x, { type: "text/plain" })));
      document.querySelector(s).dispatchEvent(new DragEvent("drop", { dataTransfer: dt, bubbles: true, cancelable: true }));
    }, [sel, names, PNG.toString("base64")]);
    await drop("#mg-drop", ["003.png", "notes.txt"]);
    check(await ev(() => MG.files.length === 3 && MG.files[2].name === "003.png") && (await toasts()).includes("left out"), "a drop on the drop zone adds the picture; the .txt is left out with a toast");
    await drop("#mg-units", ["004.png"]);
    check(await ev(() => MG.files.length === 4 && MG.files[3].name === "004.png"), "a drop anywhere on the page adds it too");
    // every kind the server reads passes the page's filter and is in the picker's accept; HEIC / HEIF / JPEG XL are neither
    // (the form's files are put back as they were after each check)
    const addOnly = (names) => ev((n) => {
      const n0 = MG.files.length, said = [], real = window.toast;
      window.toast = (m) => said.push(typeof m === "function" ? m() : m);   // (a toast takes a recipe: its words now)
      try { mgAddFiles(n.map((x) => new File(["made-up"], x))); } finally { window.toast = real; }
      const took = MG.files.slice(n0).map((f) => f.name); MG.files.splice(n0); mgRenderFiles();
      return { took, said, accept: document.querySelector("#mg-file").accept.split(","), bad: t("toast.badFiles") };
    }, names);
    const KINDS = ["a.jpeg", "b.jpg", "c.webp", "d.bmp", "e.gif", "f.avif", "g.zip", "h.cbz", "i.rar", "j.cbr", "k.7z", "l.cb7",
      "m.epub", "n.pdf", "o.tif", "p.tiff", "q.psd", "r.PSB"];
    const kinds = await addOnly(KINDS);
    check(kinds.took.join() === KINDS.join() && !kinds.said.length && kinds.accept.includes("image/*")
      && KINDS.slice(6).every((x) => kinds.accept.includes(x.slice(x.lastIndexOf(".")).toLowerCase())),
      `every kind the server reads passes the page's filter and is in the picker's accept (${kinds.took.length} of ${KINDS.length})`);
    const notRead = await addOnly(["s.heic", "t.HEIF", "u.jxl"]);
    check(!notRead.took.length && notRead.said.includes(notRead.bad) && !notRead.accept.some((a) => /heic|heif|jxl/i.test(a))
      && await ev(() => MG.files.length === 4), "HEIC / HEIF / JPEG XL are left out with the toast and are not in the picker's accept");
    // ---- the server's limits, checked before any upload: nothing sent, the form keeps everything
    await page.fill("#mg-title", "ZZ new one");
    await ev(() => { APP.info.limits = { max_pages: 3, max_upload_mb: 1 }; });
    const nPosts = posts.length;
    await page.click("#mg-go"); await sleep(300);
    check(posts.length === nPosts && (await toasts()).includes("4 pages is more than 3") && await ev(() => MG.files.length === 4 && document.querySelector("#mg-title").value === "ZZ new one"),
      "more pictures than limits.max_pages: refused in the page with both numbers; files and name kept");
    await page.setInputFiles("#mg-file", [{ name: "huge.png", mimeType: "image/png", buffer: Buffer.alloc(1_300_000, 1) }]);
    check(await ev(() => MG.files.length === 4) && (await toasts()).includes("huge.png is too big: 1.2 MB (at most 1 MB)"), "a file over limits.max_upload_mb is left out by name, with its size and the limit");
    await ev(() => { APP.info.limits = { max_pages: 300 }; });
    // ---- 📖 Translate: one upload with the four pictures and the name; then the new project opens
    await page.click("#mg-go");
    await page.waitForFunction(() => MG.job?.id === "zz-new", null, { timeout: 8000 }).catch(() => {});
    const up = posts.filter((p) => p.path === "/api/projects" && p.method === "POST").pop();
    check(up && ["001.png", "002.png", "003.png", "004.png"].every((n) => up.raw.includes(`filename="${n}"`)) && up.raw.includes("ZZ new one") && await ev(() => MG.job?.id === "zz-new"),
      "📖 Translate uploads the four pictures with the name, then opens the new project");
    check(await ev(() => { const r = document.querySelector(".mg-main").getBoundingClientRect(); return r.top > -40 && r.top < innerHeight / 2; }),
      "the new project is shown from its top, not from where the button was");
    check(await ev(() => MG.files.length === 0 && document.querySelector("#mg-go").textContent === t("form.goPair", { src: "日本語", dst: "한국어" }) && !document.querySelector("#mg-go").disabled),
      "after the start: files emptied, the button shows its name again");
    check(await ev(() => MG.job.state === "queued") && !(await vis("#mg-retranslate")) && !(await vis("#mg-reread")) && await vis("#mg-stop"),
      "a project at work: no 🈂 Re-translate page / 🔎 Re-read page (they would be refused); ⏹ offered");
    // ---- a project started elsewhere (another tab, the API) shows up from its event
    JOBS["zz-api"] = NEW_JOB("zz-api", "ZZ started elsewhere", "translating"); Object.assign(JOBS["zz-api"], { progress: { step: 1, of: 2 }, work: { pct: 50, readable: false } });
    RUN.current = "zz-api";
    await ev(() => window.mgOnEvent("project", { id: "zz-api", state: "translating", progress: { step: 1, of: 2 }, work: { pct: 50, readable: false }, note: "", error: "" }));
    const seen = await page.waitForFunction(() => document.querySelector('#mg-jobs li[data-id="zz-api"]') && document.querySelector("#mg-now-body").textContent.includes("ZZ started elsewhere"), null, { timeout: 5000 }).then(() => true, () => false);
    check(seen, "a project started from the API appears in the list and in ⏳ Now (from its event, no reload)");
    // ---- ⏳ Now while busy: folded to the running project; ▸ more shows the rest
    check(await ev(() => document.querySelector("#mg-now").classList.contains("folded") && !document.querySelector("#mg-now-fold").hidden && !document.querySelector("#mg-now-body").textContent.includes("the whole project")),
      "⏳ Now busy: folded, with a ▸ more button; no 'the whole project' line");
    await page.click("#mg-now-fold");
    check(await ev(() => !document.querySelector("#mg-now").classList.contains("folded") && document.querySelector("#mg-now-fold").getAttribute("aria-expanded") === "true"), "▸ more unfolds ⏳ Now");
    // ---- the Now button in the top bar: progress of the running project; its popover names it and closes with Esc
    await page.click("#now-pill");
    check(await ev(() => document.querySelector("#now-pill").classList.contains("busy") && document.querySelector("#now-pill .now-num").textContent.startsWith("50%")
      && !document.querySelector("#now-pop").hidden && document.querySelector("#now-pop").textContent.includes("ZZ started elsewhere")
      && !!document.querySelector('#now-pop [data-nc-stop="zz-api"]') && !!document.activeElement?.closest("#now-pop")),
      "the Now button shows 50 % and opens a popover with the running project and Stop; the focus moves into it");
    await page.keyboard.press("Escape");
    check(await ev(() => document.querySelector("#now-pop").hidden && document.querySelector("#now-pill").getAttribute("aria-expanded") === "false" && document.activeElement?.id === "now-pill"),
      "Esc closes the Now popover; the focus goes back to the Now button");
    check(await ev(() => document.querySelector("#now-live").getAttribute("aria-live") === "polite" && document.querySelector("#now-live").textContent.includes("ZZ started elsewhere")
      && !document.querySelector("#mg-now").hasAttribute("aria-live")), "the running step is announced in one polite live region (not the ticking Now box)");
    // ---- small finds of the use test (2026-12-22)
    JOBS["zz-api"].work = { pct: 100, readable: false };
    await ev(() => window.mgOnEvent("project", { id: "zz-api", state: "translating", progress: { step: 2, of: 2 }, work: { pct: 100, readable: false }, note: "", error: "" }));
    check(await ev(() => document.querySelector("#now-pill .now-num").textContent.startsWith("99%")),
      "a project still at work is not finished, whatever number comes: the Now button says 99 %, not 100 %");
    const wasView = page.viewportSize(), num = [];
    for (const w of [320, 390, 430]) {
      await page.setViewportSize({ width: w, height: 844 }); await sleep(150);
      num.push(await ev(() => { const e = document.querySelector("#now-pill .now-num"), r = e.getBoundingClientRect();
        return { w: innerWidth, l: Math.round(r.left), r: Math.round(r.right), h: Math.round(r.height), page: document.documentElement.scrollWidth, t: e.textContent }; }));
    }
    await page.setViewportSize(wasView); await sleep(150);
    check(num.every((x) => x.r <= x.w && x.l >= 0 && x.h > 8 && x.h <= 20 && x.page <= x.w), `on a phone the Now number is one line inside the screen (${JSON.stringify(num)})`);
    // the bar at the bottom: three tabs of one width, so New project stands in the middle; every word inside its own tab, the longest number too
    const tabBad = []; let tabSeen = 0;
    for (const l of await ev(() => Object.keys(UI_LANG_NAMES))) {
      await ev((c) => setUiLang(c), l);
      await page.waitForFunction((c) => uiLang() === c && !i18nPackNeeded(c) && document.querySelector("#now-pill .now-lbl").textContent === ncT("pill"), l, { timeout: 15000 }).catch(() => {});
      for (const w of [320, 360, 390, 430]) {
        await page.setViewportSize({ width: w, height: 844 }); await sleep(80);
        const m = await ev(() => {
          const n = document.querySelector("#now-pill .now-num"), was = n.textContent; n.textContent = prPct(99) + " +12";
          const tabs = [...document.querySelectorAll(".topnav > *")].filter((e) => e.getClientRects().length), at = tabs.map((e) => e.getBoundingClientRect()), g = document.createRange();
          const words = tabs.map((e) => { g.selectNodeContents(e.querySelector(".now-lbl, span:not(.now-ring)")); return g.getBoundingClientRect(); }), r = n.getBoundingClientRect(), ring = document.querySelector("#now-pill .now-ring").getBoundingClientRect();
          n.textContent = was;
          return { lang: uiLang(), wide: document.documentElement.scrollWidth - innerWidth, w: at.map((q) => Math.round(q.width * 10) / 10), mid: at.map((q) => Math.round(((q.left + q.right) / 2 / innerWidth) * 1000) / 1000),
            out: words.map((q, i) => q.left < at[i].left - 0.5 || q.right > at[i].right + 0.5 || !q.width), num: { r: Math.round(innerWidth - r.right), gap: Math.round(r.left - ring.right), lines: Math.round(r.height / 16), over: r.bottom > words[2].top + 1 } };
        });
        tabSeen++;
        if (m.lang !== l || m.wide > 0 || m.w.length !== 3 || Math.max(...m.w) - Math.min(...m.w) > 1 || Math.abs(m.mid[1] - 0.5) > 0.004 || Math.abs(m.mid[0] + m.mid[2] - 1) > 0.004 || m.out.includes(true)
          || m.num.r < 0 || m.num.gap > 2 || m.num.lines !== 1 || m.num.over) tabBad.push(`${l} ${w}: ${JSON.stringify(m)}`);
      }
    }
    await ev(() => setUiLang("en")); await page.waitForFunction(() => uiLang() === "en" && document.querySelector("#now-pill .now-lbl").textContent === ncT("pill"), null, { timeout: 15000 }).catch(() => {});
    await page.setViewportSize(wasView); await sleep(150);
    check(tabSeen === 60 && !tabBad.length, `on a phone the bar's three tabs are one width, New project in the middle, words and number inside (15 languages, 320 to 430 px)` + (tabBad.length ? ` ${tabBad.length}: ${tabBad.slice(0, 6).join(" | ")}` : ""));
    const lines = await ev(() => {
      const m = document.querySelector("#rd-menu"), was = [...m.children].map((x) => x.hidden);
      const look = () => { rdMenu(true); const v = [...m.children].filter((x) => x.getClientRects().length).map((x) => (x.tagName === "HR" ? "-" : "x")).join(""); rdMenu(false); return v; };
      const all = look();
      ["mg-reread", "mg-retranslate", "mg-hide", "mg-page-delete", "mg-download", "ex-open", "mg-download-zip", "mg-download-jpg", "mg-pdf"].forEach((i) => { const e = document.getElementById(i); if (e) e.hidden = true; });
      const few = look();
      [...m.children].forEach((x, i) => { x.hidden = was[i]; });
      return { all, few };
    });
    check(![lines.all, lines.few].some((v) => v.includes("--") || v.startsWith("-") || v.endsWith("-")) && lines.few === "xx-x",
      `⋯: a dividing line only between two groups that show something (${JSON.stringify(lines)})`);
    const said = await ev(() => {
      const job = MG.job, jobs = MG.jobs, b = document.querySelector("#mg-apply"), was = b.innerHTML, out = {};
      const say = (mine, other) => { MG.job = { ...job, state: mine }; MG.jobs = [{ id: job.id, state: mine }, { id: "zz-other", state: other }]; mgApplyWord(); return b.textContent.trim(); };
      try { out.waits = say("done", "translating"); out.works = say("lettering", "translating"); out.alone = say("done", "done"); }
      finally { MG.job = job; MG.jobs = jobs; b.innerHTML = was; }
      return { ...out, wait: t("state.waiting"), letter: t("edit.lettering"), gone: srvText("Remote end closed connection without response"), goneW: t("srv.llmGone"), up: t("src.upOne", { n: 1 }) };
    });
    check(said.waits === said.wait && said.works === said.letter && said.alone === said.letter,
      `💾 Apply says that it waits for the card while another project is at work (${JSON.stringify(said)})`);
    check(said.gone === said.goneW && !/picture/.test(said.up), "a model gone in the middle of an answer is said in plain words; an upload is a file, not a picture");
    // ---- ⚙ Settings saved for a target win over the browser's remembered choice for it
    await page.click('header a[href="#manga"]');
    await page.selectOption("#mg-dst", "ko"); await page.selectOption("#mg-font", "round");
    check(await ev(() => JSON.parse(localStorage.getItem(MG_FORM)).per.ko.font === "round"), "a font picked in the form is remembered for that target");
    // ---- ⚙ settings
    await page.click("#btn-settings");
    // Defaults per language: one From → Into pair; the Into list holds every language the server publishes (langCodes(L)),
    // the half under it shows the picked one: direction only where the profile has it, caps only where it does
    const setInto = async (c) => { await page.selectOption("#set-into", c); await sleep(30); };
    const into = (c, sel) => ev(([x, s]) => !!document.querySelector(`#set-body .set-lang[data-lang="${x}"] ${s}`), [c, sel]);
    check(await ev(() => [...document.querySelectorAll("#set-into option")].map((o) => o.value).join() === langCodes(APP.info.langs).join()
      && langCodes(APP.info.langs).length === Object.keys(APP.info.langs).length
      && document.querySelectorAll("#set-body .set-lang").length === 1 && document.querySelectorAll("#set-read .set-src").length === 1),
      "⚙ Settings: one From → Into pair, the Into list with every language (the target-only ones too), one half on each side");
    await setInto("ja"); const jaDir = await into("ja", '[data-set="direction"]');
    await setInto("en"); const enCaps = await into("en", '[data-set="caps"]');
    await setInto("ko"); const koDir = await into("ko", '[data-set="direction"]');
    check(jaDir && enCaps && !koDir, "the Into half: direction only where the profile has it (ja, not ko), caps only where it does (en)");
    await setInto("zh-hans");
    check(await into("zh-hans", '[data-set="direction"]') && !await into("zh-hans", '[data-set="caps"]') && !await into("zh-hans", '[data-set="honorifics"]'),
      "a Chinese target: ↕ direction offered, no caps, no honorifics (the profile's own options)");
    // "Automatic" says what the engine does: lines first for Simplified Chinese (lettered horizontally by default), columns
    // first for Japanese and Traditional Chinese; the same in the new-project form's ↕ picker
    const autoOf = async (c) => { await setInto(c); return ev((x) => document.querySelector(`.set-lang[data-lang="${x}"] [data-set="direction"] option[value="auto"]`)?.textContent || "", c); };
    const AUTO = await ev(() => [t("dirOpt.auto"), t("dirOpt.autoLines")]);
    const setAuto = [await autoOf("zh-hans"), await autoOf("ja"), await autoOf("zh-hant")];
    check(AUTO[0] !== AUTO[1] && setAuto[0] === AUTO[1] && setAuto[1] === AUTO[0] && setAuto[2] === AUTO[0],
      `⚙ Settings: Automatic for Simplified Chinese says lines ("${setAuto[0]}"), for Japanese and Traditional Chinese columns ("${setAuto[1]}")`);
    // the reading direction is a SOURCE thing (how this language's pages are read): the From list holds each language the
    // server gives a source profile, in the ISO order — never a target that is only written
    check(await ev(() => {
      const got = [...document.querySelectorAll("#set-from option")].map((o) => o.value);
      const srcs = APP.info.sources;   // the browser's copy of what the server says it can read
      return got.join() === srcs.join() && srcs.every((c) => APP.info.langs[c] && APP.info.langs[c].source)
        && document.querySelector(`#set-read .set-src[data-lang="${document.querySelector("#set-from").value}"] [data-src="rtl"]`);
    }), "Settings > Defaults: the From list holds each language with a source profile, in order; its half has the reading direction");
    // a usual size that is not one of the steps (German 0.85): Settings shows it, marked usual, between 80 % and 90 %
    await setInto("de");
    check(await ev(() => { const s = document.querySelector('#set-body .set-lang[data-lang="de"] [data-set="size"]'), o = [...s.options].map((x) => x.value);
      return s.value === "0.85" && s.selectedOptions[0].textContent === t("set.sizeUsual", { pct: 85 }) && o.indexOf("0.85") === o.indexOf("0.8") + 1 && o.indexOf("0.9") === o.indexOf("0.85") + 1; }),
      "⚙ Settings: German's usual 85 % is in its size list, chosen and marked usual (not 70 %)");
    await setInto("ko");
    await page.selectOption('.set-lang[data-lang="ko"] [data-set="font"]', "heavy"); await page.click("#set-save"); await sleep(400);
    const put = posts.filter((p) => p.path === "/api/settings" && p.method === "PUT").pop();
    check(put && put.body.targets.de.size === 0.85, `💾 Save leaves German's untouched size at its usual 85 % (sent ${put && put.body.targets.de.size})`);
    check(put && put.body.targets.ko.font === "heavy" && put.body.sources.ja.rtl === true && put.body.sources.ko.rtl === false && put.body.targets.en.caps === true, "💾 Save sends the per-language defaults");
    check(put && Object.keys(put.body.sources).sort().join() === "de,en,es,ja,ko,pt,ru,zh-hans,zh-hant",
      "💾 Save sends a sources entry for every one of the nine languages (there is no target-only language to leave out any more)");
    check(put && Object.keys(put.body.targets).sort().join() === "de,en,es,ja,ko,pt,ru,zh-hans,zh-hant" && Object.values(put.body.targets).every((t) => Object.keys(t).length > 0),
      "💾 Save sends a targets entry for every language box, each with its own choices");
    check(await ev(() => !document.querySelector("#toast")?.classList.contains("bad")), "💾 Save on this five-language server: accepted, no failure toast");
    check(await ev(() => document.querySelector("#mg-dst").value === "ko" && document.querySelector("#mg-font").value === "heavy" && !(JSON.parse(localStorage.getItem(MG_FORM)).per || {}).ko),
      "after ⚙ 💾 Save the form shows the new Korean default (heavy); the remembered form choice for Korean is dropped");
    // the new-project form: into German, the letter size is German's usual 85 % (its own option), not 100 %; back to Korean
    // the extra option goes again
    const deForm = await ev(() => { const d = document.querySelector("#mg-dst"); d.value = "de"; d.dispatchEvent(new Event("change", { bubbles: true }));
      const s = document.querySelector("#mg-size"); return { v: s.value, label: s.selectedOptions[0]?.textContent || "" }; });
    const koForm = await ev(() => { const d = document.querySelector("#mg-dst"); d.value = "ko"; d.dispatchEvent(new Event("change", { bubbles: true }));
      return { extra: document.querySelectorAll("#mg-size option.mg-size-x").length, font: document.querySelector("#mg-font").value }; });
    check(deForm.v === "0.85" && deForm.label === await ev(() => t("set.sizeUsual", { pct: 85 })) && koForm.extra === 0 && koForm.font === "heavy",
      `the new-project form into German: letter size 85 % (usual), not 100 % (got ${deForm.v} "${deForm.label}"); into Korean again: no extra step, font heavy`);
    // ---- ⚙ by keyboard: the focus goes in, Tab stays inside, Esc closes, the focus comes back
    await page.focus("#btn-settings"); await page.keyboard.press("Enter");
    await page.waitForFunction(() => !document.querySelector("#settings").hidden, null, { timeout: 3000 }).catch(() => {});
    const inSet = () => ev(() => !!document.activeElement?.closest?.("#settings"));
    let stayed = await inSet();
    for (let i = 0; i < 30 && stayed; i++) { await page.keyboard.press(i % 7 === 6 ? "Shift+Tab" : "Tab"); stayed = await inSet(); }
    if (process.env.UI_SMOKE_SHOTS) await page.screenshot({ path: path.join(process.env.UI_SMOKE_SHOTS, "settings_directions.png") });
    await page.keyboard.press("Escape");
    check(stayed && await ev(() => document.querySelector("#settings").hidden && document.activeElement?.id === "btn-settings"),
      "⚙ by keyboard: the focus moves into the box, 30 × Tab stays inside, Esc closes it, the focus is back on ⚙");
    check(await ev(() => { settingsRender(); const s = document.querySelector("#set-into"); s.value = "ja"; s.dispatchEvent(new Event("change"));
      return document.querySelector('.set-lang[data-lang="ja"] [data-set="direction"]').closest("label").textContent.startsWith("Direction of the lettering"); }),
      "⚙: the lettering direction named as such, apart from the reading direction");
    // ---- no helper is left: no explanation block, no ❓ Explain, no tip
    check(await ev(() => !document.querySelector(".help, #btn-explain, .tip, #rd-first, #ln-keys, #set-tips-row") && typeof window.tipShow === "undefined"),
      "no explanation block, no ❓ Explain, no tip on the page (the How to use page has them)");
    // ---- ◐ light / dark (web/theme_boot.js, app.js themeStart): the language is one control, the toggle sits left of it;
    // a click shows the other look and keeps it, Settings holds the same choice, nothing chosen follows the system
    await ev(() => { if (!document.querySelector("#settings").hidden) ovClose("settings"); document.activeElement?.blur(); window.scrollTo(0, 0); });
    await page.setViewportSize({ width: 1400, height: 900 }); await sleep(200);
    const lang1 = await ev(() => {
      const box = document.querySelector(".lang-switch"), sel = document.querySelector("#ui-lang"), g = box.querySelector("svg"), r = sel.getBoundingClientRect(), gr = g.getBoundingClientRect();
      const hit = document.elementFromPoint(gr.left + gr.width / 2, gr.top + gr.height / 2);
      return { focusables: box.querySelectorAll("select, button, a, input, [tabindex]").length, inside: gr.left >= r.left && gr.right <= r.right && gr.top >= r.top && gr.bottom <= r.bottom,
        hidden: g.getAttribute("aria-hidden"), hit: hit === sel, name: sel.getAttribute("aria-label") === t("top.uiLang") };
    });
    check(lang1.focusables === 1 && lang1.inside && lang1.hidden === "true" && lang1.hit && lang1.name,
      `the page's language is one control: the globe inside the menu's pill, a click on the globe reaches the menu, one name for screen readers (${JSON.stringify(lang1)})`);
    const look = () => ev(() => {
      const b = document.querySelector("#theme-btn"), shown = (s) => document.querySelector(s).getClientRects().length > 0;
      return { attr: document.documentElement.getAttribute("data-theme"), kept: localStorage.getItem("transapp_ui_theme"), pressed: b.getAttribute("aria-pressed"), title: b.title,
        name: b.getAttribute("aria-label"), bg: getComputedStyle(document.body).backgroundColor, scheme: getComputedStyle(document.documentElement).colorScheme,
        moon: shown("#theme-btn .th-moon"), sun: shown("#theme-btn .th-sun"), logoL: shown(".brand-mark .logo-l"), logoD: shown(".brand-mark .logo-d"),
        logoW: document.querySelector(".brand-mark .logo-d").naturalWidth, logoH: Math.round(document.querySelector(".brand-mark .logo-d").getBoundingClientRect().height) };
    });
    const place = await ev(() => {
      const b = document.querySelector("#theme-btn"), l = document.querySelector(".lang-switch"), br = b.getBoundingClientRect(), lr = l.getBoundingClientRect();
      return { next: b.nextElementSibling === l, gap: Math.round(lr.left - br.right), row: Math.abs((br.top + br.bottom) / 2 - (lr.top + lr.bottom) / 2) < 3, shown: br.width > 0 };
    });
    check(place.next && place.shown && place.row && place.gap >= 0 && place.gap <= 12, `the light / dark toggle sits directly left of the language control (${JSON.stringify(place)})`);
    let lk = await look();
    check(lk.attr === null && lk.kept === null && lk.pressed === "false" && lk.title === "Switch to dark mode" && lk.name === "Dark mode" && lk.bg === "rgb(251, 250, 247)"
      && lk.scheme === "light" && lk.moon && !lk.sun && lk.logoL && !lk.logoD, `first visit on a light system: the light look, nothing kept, the toggle not pressed, its tooltip says what a click does (${JSON.stringify(lk)})`);
    await page.click("#theme-btn"); await sleep(100);
    lk = await look();
    check(lk.attr === "dark" && lk.kept === "dark" && lk.pressed === "true" && lk.title === "Switch to light mode" && lk.bg === "rgb(22, 21, 19)" && lk.scheme === "dark"
      && !lk.moon && lk.sun && !lk.logoL && lk.logoD && lk.logoW > 0 && lk.logoH === 44,
      `a click on the toggle: the dark look (kept in this browser), pressed, the sun and the light-named logo shown (${JSON.stringify(lk)})`);
    // the choice before the first paint: set in <head>, before the page's scripts (app.js held back here) have run
    const slowApp = async (r) => { await sleep(900); r.fulfill({ contentType: "text/javascript", body: fs.readFileSync(path.join(WEB, "app.js")) }); };
    await page.route("http://transapp.test/static/app.js", slowApp);
    // (this tab's last project is the one just begun, still without lines: it would open again; forgotten, as in a new tab)
    await ev(() => sessionStorage.removeItem("transapp_tab_v1"));
    await page.reload({ waitUntil: "commit" });
    const early = await page.waitForFunction(() => document.body && typeof appStart === "undefined" && document.documentElement.getAttribute("data-theme") === "dark"
      && getComputedStyle(document.body).backgroundColor === "rgb(22, 21, 19)", null, { timeout: 5000 }).then(() => true, () => false);
    await page.waitForFunction(() => typeof MG !== "undefined" && MG.job && document.querySelector("#mg-units .mg-unit"), null, { timeout: 20000 });
    await page.unroute("http://transapp.test/static/app.js", slowApp);
    lk = await look();
    check(early && lk.attr === "dark" && lk.pressed === "true" && lk.title === "Switch to light mode" && lk.logoD,
      `the dark choice survives a reload, on before the page's scripts run (no light flash) (${JSON.stringify({ early, ...lk })})`);
    // Settings > Interface: Match the system / Light / Dark next to the page's language, the same choice
    await page.click("#btn-settings"); await page.waitForFunction(() => !document.querySelector("#settings").hidden);
    const setTh = () => ev(() => [...document.querySelectorAll("#set-theme [data-ui-theme]")].map((b) => b.dataset.uiTheme + ":" + b.getAttribute("aria-pressed")).join(" "));
    check(await ev(() => { const row = document.querySelector("#set-theme")?.closest(".set-row");
      return !!row && row.previousElementSibling?.contains(document.querySelector("#set-ui-lang")) && row.closest("#set-sec-iface") && document.querySelector("#set-theme").getAttribute("role") === "group"
        && [...row.querySelectorAll("button")].map((b) => b.textContent).join("|") === "Match the system|Light|Dark"; })
      && (await setTh()) === "system:false light:false dark:true",
      "Settings > Interface: Light or dark (Match the system · Light · Dark) right under the page's language, Dark marked (the toggle's choice)");
    await page.click('#set-theme [data-ui-theme="light"]'); await sleep(100);
    lk = await look();
    check(lk.attr === "light" && lk.kept === "light" && lk.pressed === "false" && lk.bg === "rgb(251, 250, 247)" && (await setTh()) === "system:false light:true dark:false",
      `Settings Light: the light look, kept; the toggle follows (${JSON.stringify(lk)})`);
    await page.click('#set-theme [data-ui-theme="system"]'); await sleep(100);
    lk = await look();
    check(lk.attr === null && lk.kept === null && lk.pressed === "false" && (await setTh()) === "system:true light:false dark:false"
      && await ev(() => document.querySelector("#set-theme-now").textContent === t("setx.themeNowLight")),
      `Settings Match the system: nothing kept, the light system's look, Settings says what the system asks for now (${JSON.stringify(lk)})`);
    await page.emulateMedia({ colorScheme: "dark" }); await sleep(150);
    lk = await look();
    check(lk.attr === null && lk.kept === null && lk.pressed === "true" && lk.title === "Switch to light mode" && lk.bg === "rgb(22, 21, 19)" && lk.scheme === "dark" && lk.logoD
      && await ev(() => document.querySelector("#set-theme-now").textContent === t("setx.themeNowDark")) && (await setTh()) === "system:true light:false dark:false",
      `Match the system follows the system turning dark (emulated): the dark look, the toggle pressed, Settings updated (${JSON.stringify(lk)})`);
    await page.click("#set-close");
    await page.click("#theme-btn"); await sleep(100);
    lk = await look();
    check(lk.attr === "light" && lk.kept === "light" && lk.pressed === "false" && lk.bg === "rgb(251, 250, 247)",
      `on a dark system the toggle chooses light (the other look than the one shown) (${JSON.stringify(lk)})`);
    await page.emulateMedia({ colorScheme: "light" });
    await ev(() => { themeSet("system"); themeMarks(); });
    // the toggle's words in the page's language
    await page.selectOption("#ui-lang", "ko"); await sleep(150);
    check(await ev(() => { const b = document.querySelector("#theme-btn"); return b.getAttribute("aria-label") === I18N.ko["lay.dark"] && b.title === I18N.ko["lay.toDark"]
      && document.querySelector("#theme-item span").textContent === I18N.ko["lay.dark"]; }), "ko: the toggle's name and tooltip in Korean");
    await page.selectOption("#ui-lang", "en"); await sleep(150);
    // a phone: light / dark in the ⋯ list with its name; a ✓ while dark is on
    await page.setViewportSize({ width: 390, height: 844 }); await sleep(250);
    await page.click("#top-more"); await sleep(100);
    check(await ev(() => !document.querySelector("#theme-btn").getClientRects().length && document.querySelector("#theme-item").getClientRects().length > 0
      && document.querySelector("#top-menu").contains(document.querySelector("#theme-item"))), "phone: light / dark is behind ⋯, in its list with its name");
    await page.click("#theme-item"); await sleep(100);
    await page.click("#top-more"); await sleep(100);
    check(await ev(() => document.documentElement.dataset.theme === "dark" && document.querySelector("#theme-item").getAttribute("aria-pressed") === "true"
      && getComputedStyle(document.querySelector("#theme-item"), "::after").content.includes("✓")), "phone: Dark mode in the list turns the dark look on; the list marks it with ✓");
    await page.keyboard.press("Escape");
    // paper: the dark choice prints with the light look (ink on white, the ink-named logo)
    await page.emulateMedia({ media: "print" }); await sleep(100);
    check(await ev(() => getComputedStyle(document.body).backgroundColor === "rgb(251, 250, 247)" && getComputedStyle(document.body).color === "rgb(22, 22, 26)"
      && document.querySelector(".brand-mark .logo-l").getClientRects().length > 0), "dark chosen, printed: the light look on paper");
    await page.emulateMedia({ media: "screen" });
    await ev(() => { themeSet("system"); themeMarks(); });
    await page.setViewportSize({ width: 1400, height: 900 }); await sleep(200);
    check(await ev(() => typeof CLOUD === "undefined" && !document.body.classList.contains("cloud")), "this build: no hosted service module and no hosted look on the page");
    // the bottom bar (web/about.js) shows on your own PC too: Why Willtoon? and Useful tools
    const barSt = await ev(() => ({ hidden: document.querySelector("#legal-foot").hidden, own: document.querySelector("#legal-foot").classList.contains("ab-own"),
      shown: ["#ab-why", "#ab-tools"].map((s) => document.querySelector(s).getClientRects().length > 0),
      disp: getComputedStyle(document.querySelector("#legal-foot")).display, body: document.body.className }));
    check(!barSt.hidden && barSt.own && barSt.shown.every(Boolean), "local server: the bottom bar shows Why Willtoon? and Useful tools " + JSON.stringify(barSt));
    // ---- your own PC deletes nothing: no "download now?" box (even asked by hand), no deletion date on a cover, no in-page
    // .zip item in ⋯ (there the pages as pictures are an Export kind the server lists)
    check(await ev(() => { mgRenderJobs(); if (MG.job) mgRenderHead(); return MG.jobs.some((j) => j.state === "done") && !document.querySelector("#mg-jobs .mg-j-keep") && !document.querySelector(".mg-keep-head, .keep-cd, [data-keep-at], .keep-warn, .keep-crit"); }), "a finished project gets no deletion date or countdown");
    // ---- the From picker offers every language the engine reads: all nine, because a language is never target-only now
    check(await ev(() => {
      document.querySelector("#mg-src").innerHTML = ""; document.querySelector("#mg-dst").innerHTML = "";
      mgFillOptions();
      const opts = [...document.querySelectorAll("#mg-src option")].map((o) => o.value);
      const srcs = APP.info.sources;   // APP is a top-level const: reachable by name, not on window
      return opts.join() === srcs.join() && opts.length === srcs.length
        && document.querySelector("#mg-dst").value !== "" && mgFormOptions().src !== "";
    }), "a local server: the From picker offers every readable language in order, and From and To are always both filled");
    check(await ev(() => {
      // a remembered From of a readable language is kept, and its To is still a different language
      localStorage.setItem(MG_FORM, JSON.stringify({ src: "es", dst: "es" }));
      document.querySelector("#mg-src").innerHTML = ""; document.querySelector("#mg-dst").innerHTML = "";
      mgFillOptions();
      return document.querySelector("#mg-src").value === "es" && document.querySelector("#mg-dst").value !== "es"
        && mgFormOptions().src === "es";
    }), "a remembered From of Spanish is kept, and To steps aside so the pair is never the same language twice");
    check(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  } catch (e) { check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.message); }
  finally {
    await browser.close();
    log(`RESULT: ${pass} passed, ${fails.length} failed`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
})();

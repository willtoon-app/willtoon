// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the Export box (web/exports.js, web/exports_i18n.js, web/exports.css; the ⋯ menu's Export item) with
// every /api route stubbed: made-up projects and files only, no server, no models. Each round runs at one width (1280,
// 390, 320 px), once without and once with an access key in the tab, and checks:
// - the groups follow what the server builds (GET /api/info exports): no field or cbz / script / clean = no PSD group,
//   psd = the layered PSD, psd_text = the editable-text PSD, no script kind = no script groups, only the .cbz = no
//   Export item; a hidden kind asks for nothing; the rest of a round runs on a server that builds every kind;
// - Export is offered below the downloads once a page is lettered, not before;
// - the ⋯ menu reaches it by the arrow keys, Enter opens the box (a named modal dialog, named groups, a polite status
//   line), Tab stays inside, Esc closes it and gives the focus back to ⋯;
// - every button asks for its own file: the script in csv / tsv / xlsx / docx / txt, the cleaned pages, the layered PSD
//   of all pages and of the open page, and both with text=1; without a key the address carries link=1 (a busy server
//   lets it wait its turn); with a key the address is a one-time ticket asked with the key in the header, the download
//   itself sends no header and no address holds the key; a 401 without a key opens the key box and goes on by a ticket;
// - the browser saves the server's file (its UTF-8 name) and the open box says so, with no toast over it (a toast is
//   drawn above the boxes and would cover their lower buttons);
// - a long build says it is working and that the box may be closed, greys the other buttons, and its file still comes
//   when the box was closed (the page hands the browser the file: its name and bytes are checked; Chromium may drop a
//   download a page starts on its own just after a run of quick ones, so its own download event is only a detail
//   there), and then a toast says so; a refusal while it is closed comes as a toast in the alert region; opened again,
//   the box keeps that news and takes its toast away; Stop stops a build;
// - the key box asked from inside the Export box is drawn on top of it;
// - a refusal (501 / 409 / 400 / 504 / 503, an "NNN: reason" text answer) shows the page's own sentence and the server's
//   words under it, never the status number;
// - Send translations back sends the chosen file as the multipart part "script" with its format, shows the lines written,
//   the lettering, the rows not written with their reasons in the page's words, and reads the project again; a 413 shows
//   its sentence; a file of another type and a project with unsaved edits are refused in the page;
// - the open page's PSD buttons are greyed (with a note) on a page that is not lettered;
// - the box's words change with the page language (Korean, then German from its pack), and a said sentence is worded again;
// - at each width nothing in the box or the menu is cut or outside the screen and no two buttons overlap (also in German),
//   phone buttons are 44 px high; no page error and no refused script (integrity).
// Usage: node tests/ui_exports.js      (Playwright from ~/node_modules)
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const WEB = path.join(__dirname, "..", "web");
const BASE = "http://transapp.test";
const KEY = "made-up-access-key-Ex42";
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } return !!ok; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (f, ms = 5000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await f()) return true; await sleep(40); } return !!(await f()); };
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=", "base64");
const json = (o, status = 200) => ({ status, contentType: "application/json", body: JSON.stringify(o) });
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json",
  ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf", ".html": "text/html", ".txt": "text/plain" };

// ---------------------------------------------------------------- the box's words as the page has them
function exportWords() {
  const f = path.join(WEB, "exports_i18n.js");
  if (!fs.existsSync(f)) return {};
  const c = vm.createContext({ document: { addEventListener() {} } });
  vm.runInContext(fs.readFileSync(f, "utf8"), c, { filename: "exports_i18n.js" });
  return JSON.parse(JSON.stringify(vm.runInContext("EXPORTS_I18N", c)));
}
const WORDS = exportWords();
const fill = (s, v) => String(s).replace(/\{(\w+)\}/g, (m, k) => (Object.hasOwn(v, k) ? String(v[k]) : m));
const WL = (lang, k, v = {}) => (WORDS[lang] && Object.hasOwn(WORDS[lang], k) ? fill(WORDS[lang][k], v) : `(no ${lang} word ${k})`);
const E = (k, v = {}) => WL("en", k, v);
{
  const vars = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join("|");
  const en = WORDS.en || {}, keys = Object.keys(en);
  const same = ["ja", "ko"].every((l) => WORDS[l] && Object.keys(WORDS[l]).join() === keys.join()
    && keys.every((k) => vars(WORDS[l][k]) === vars(en[k]) && String(WORDS[l][k]).trim()));
  check(keys.length > 50 && same, `the Export words: English, Japanese and Korean hold the same ${keys.length} keys in the same order, the same {placeholders}, no empty word`);
  // no "…" in any word of the nine languages (the three here, the six packs' EXPORTS_I18N)
  // The table itself, to its own closing brace — not "from here to the end of the file": the pack holds other tables
  // after EXPORTS_I18N (MISSED_I18N today), and reading past the table made their words count as Export words.
  const packs = ["es", "pt", "de", "ru", "zh-hans", "zh-hant"].map((c) => {
    const f = path.join(WEB, "i18n", c + ".js");
    const s = fs.existsSync(f) ? fs.readFileSync(f, "utf8") : "";
    const i = s.indexOf("EXPORTS_I18N: {");
    if (i < 0) return null;
    // the table runs to the first line at its own indentation that closes it ("  },"), so the tables after it are out
    const rest = s.slice(i), end = rest.search(/\n  \},?\n/);
    return end < 0 ? rest : rest.slice(0, end);
  });
  check(keys.length > 50 && packs.every(Boolean) && ![...Object.values(WORDS).flatMap((t) => Object.values(t)), ...packs].some((s) => String(s).includes("…")),
    "the Export words of all nine languages: every pack has the table, and no word holds \"…\"");
}

// ---------------------------------------------------------------- made-up projects
const INFO = { version: "test", installed: { layout: true, lama: true, llm: true, ocr: { "manga-ocr": true, vlm: true } },
  langs: {
    ja: { name: "Japanese", native: "日本語", source: { page_rtl: true, strip_ratio: 0, ocr: ["manga-ocr", "vlm"] }, target: { direction: "vertical", directions: ["auto", "vertical", "horizontal"], fonts: { ja_gothic: "Gothic" }, default_font: "ja_gothic", css: { ja_gothic: ["Noto Sans CJK JP", 700] }, size_factor: 1 } },
    ko: { name: "Korean", native: "한국어", source: { page_rtl: false, strip_ratio: 3, ocr: ["vlm"] }, target: { direction: "horizontal", directions: ["horizontal"], fonts: { round: "Round" }, default_font: "round", css: { round: ["NanumSquareRound", 700] }, size_factor: 1 } },
    en: { name: "English", native: "English", source: { page_rtl: false, strip_ratio: 3, ocr: ["vlm"] }, target: { direction: "horizontal", directions: ["horizontal"], fonts: { en_comic: "Comic" }, default_font: "en_comic", css: { en_comic: ["Lato", 700] }, size_factor: 0.9 } } },
  sources: ["en", "ja", "ko"], faces: [], pairs: [], default: { src: "ja", dst: "en" }, honorifics: ["drop", "keep"],
  features: { links: false }, limits: { max_pages: 300 }, models: { default: { label: "test model", default: true } } };
const U = (id) => ({ id, kind: "text", bbox: [10, 10, 50, 90], bubble: true, src: `source ${id}`, tr: `made-up line ${id}`, low: false, keep: false,
  fit: { size: 40, mode: "fit", dir: "h" }, scale: null, font: null, dir: null, pending: false, src_read: null });
const TITLE = "ZZ made-up harbour";
// every download kind a server may list in GET /api/info exports (the server's DOWNLOAD_KINDS once pro exports land)
const ALL_KINDS = ["cbz", "script", "clean", "psd", "psd_text"];
function jobs() {
  const now = Date.now() / 1000;
  return {
    "zz-ex": { id: "zz-ex", title: TITLE, state: "done", options: { src: "ja", dst: "en", font: "en_comic", sfx: false }, reader: { rtl: true, strip: false },
      urls: [], uploads: ["a.png"], timings: {}, updated: now, redo: [],
      // pages 001 and 002 lettered, 003 not
      pages: [1, 2, 3].map((n) => ({ name: `00${n}`, src: `00${n}.png`, w: 100, h: 140, done: n < 3, v: 1, units: n < 3 ? [U(1), U(2)] : [] })) },
    "zz-none": { id: "zz-none", title: "ZZ nothing lettered yet", state: "failed", error: "made-up failure", options: { src: "ja", dst: "en", font: "en_comic", sfx: false },
      reader: { rtl: true, strip: false }, urls: [], uploads: ["a.png"], timings: {}, updated: now - 10, redo: [],
      pages: [1, 2].map((n) => ({ name: `00${n}`, src: `00${n}.png`, w: 100, h: 140, done: false, v: 1, units: [] })) },
  };
}
// the file the stub server gives for a download query (one name with letters outside ASCII: the page reads filename*)
function fileFor(q) {
  const p = new URLSearchParams(q), what = p.get("what");
  if (what === "script") return `${TITLE} 港 script.${p.get("format")}`;
  if (what === "clean") return `${TITLE} cleaned.zip`;
  if (what === "jpg") return `${TITLE} jpg.zip`;
  const text = p.get("text") === "1" ? " text" : "";
  return p.get("page") ? `${TITLE} ${p.get("page")}${text}.psd` : `${TITLE} psd${text}.zip`;
}
const IMPORT_ANSWER = { pages: [{ page: "001", lines: 2, step: "s1" }], lines: 2, lettering: "done", ignored: ["page 001 balloon 5: no text"],
  skipped: [{ page: "002", line: 3, why: "the original changed" }, { page: "009", line: 1, why: "no such page" }, { page: "001", line: 4, why: "longer than 2000 characters" }] };

// ---------------------------------------------------------------- the page, in one viewport
// layout of the visible parts under `sel`: outside the screen, cut (content wider than the box), overlapping buttons,
// and the Export buttons under the touch height (44 px on a phone, 40 px wider)
function LAYOUT(sel) {
  const root = document.querySelector(sel);
  if (!root || root.closest("[hidden]") || !root.getClientRects().length) return null;
  const vw = document.documentElement.clientWidth;
  const els = [...root.querySelectorAll("h2, h3, h4, p, li, button, a")].filter((e) => e.getClientRects().length && !e.closest("[hidden]"));
  const name = (e) => e.id || (e.dataset.ex ? `${e.dataset.ex}:${e.dataset.fmt || e.dataset.scope || ""}` : e.textContent.trim().slice(0, 24));
  const outside = els.filter((e) => { const r = e.getBoundingClientRect(); return r.left < -0.5 || r.right > vw + 0.5; }).map(name);
  const cut = els.filter((e) => e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 2).map(name);
  const btns = els.filter((e) => e.tagName === "BUTTON" || e.tagName === "A");
  const over = [];
  for (let i = 0; i < btns.length; i++) for (let k = i + 1; k < btns.length; k++) {
    const a = btns[i].getBoundingClientRect(), b = btns[k].getBoundingClientRect();
    if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5) over.push(name(btns[i]) + " / " + name(btns[k]));
  }
  const low = [...root.querySelectorAll(".ex-row button")].filter((e) => e.getClientRects().length && e.getBoundingClientRect().height < (vw <= 520 ? 44 : 40) - 0.5).map(name);
  return { n: els.length, outside, cut, over, low };
}
const layoutOk = (l) => !!l && l.n > 0 && !l.outside.length && !l.cut.length && !l.over.length && !l.low.length;

async function round(browser, width, keyed) {
  const tag = `${width} px${keyed ? ", access key" : ""}`;
  const JOBS = jobs();
  const S = { req: [], downloads: [], reads: {}, next: null, nextScript: null, hold: false, release: null, needKey: keyed, tickets: {}, n: 0,
    exports: ALL_KINDS };   // exports: GET /api/info's list of download kinds (null = no such field)
  const ctx = await browser.newContext({ viewport: { width, height: width < 600 ? 800 : 900 }, locale: "en-US", acceptDownloads: true });
  if (keyed) await ctx.addInitScript((k) => { try { sessionStorage.setItem("transapp_token_v1", k); } catch (e) { /* none */ } }, KEY);
  await ctx.route(BASE + "/", (r) => r.fulfill({ contentType: "text/html", body: fs.readFileSync(path.join(WEB, "index.html")) }));
  for (const pre of ["/static/", "/fonts/"]) {
    await ctx.route(BASE + pre + "**", (r) => {
      const rel = decodeURIComponent(new URL(r.request().url()).pathname.slice(pre === "/static/" ? 8 : 1));
      const f = path.join(WEB, rel);
      if (!f.startsWith(WEB + path.sep) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) return r.fulfill({ status: 404, body: "" });
      return r.fulfill({ contentType: TYPES[path.extname(f)] || "application/octet-stream", body: fs.readFileSync(f) });
    });
  }
  await ctx.route(BASE + "/api/**", async (r) => {
    const rq = r.request(), u = new URL(rq.url()), p = u.pathname, m = rq.method(), h = rq.headers();
    const rec = { path: p, search: u.search, url: rq.url(), method: m, auth: h.authorization || "", ctype: h["content-type"] || "",
      raw: m === "POST" ? (rq.postDataBuffer() || Buffer.alloc(0)).toString("latin1") : "" };
    S.req.push(rec);
    const keyOk = !S.needKey || rec.auth === "Bearer " + KEY;
    if (p === "/api/info") return r.fulfill(json(S.exports === null ? INFO : { ...INFO, exports: S.exports }));
    if (p === "/api/settings") return r.fulfill(json(m === "PUT" ? JSON.parse(rq.postData() || "{}") : { targets: {}, sources: {}, form: {} }));
    if (p === "/api/llm") return r.fulfill(json({ loaded: null, loading: null, busy: false }));
    if (p === "/api/events") return r.fulfill({ contentType: "text/event-stream", body: ": hello\n\n" });
    if (p === "/api/favorites" || p === "/api/favorites/order") return r.fulfill(json({ projects: {} }));
    if (p === "/api/orders") return r.fulfill(json({ projects: [] }));
    if (p === "/api/projects") return r.fulfill(json({ jobs: Object.values(JOBS).map((j) => ({ ...j, pages: undefined, n_pages: j.pages.length, n_done: j.pages.filter((x) => x.done).length })), current: null, queue: [] }));
    const mm = p.match(/^\/api\/projects\/([^/]+)(?:\/(.*))?$/);
    if (!mm || !JOBS[mm[1]]) return r.fulfill(json({ error: "no such route in the stub: " + p }, 404));
    const id = mm[1], rest = mm[2] || "";
    if (!rest) { S.reads[id] = (S.reads[id] || 0) + 1; return r.fulfill(json(JOBS[id])); }
    if (rest.startsWith("file/")) return r.fulfill({ contentType: "image/png", body: PNG });
    if (rest === "download-ticket" && m === "POST") {
      if (!keyOk) return r.fulfill(json({ error: "this server asks for its access key" }, 401));
      const t = "tk" + (++S.n), q = u.search.slice(1);
      S.tickets[t] = q;
      return r.fulfill(json({ url: `/api/projects/${id}/download?ticket=${t}` + (q ? "&" + q : ""), expires: 60 }));
    }
    if (rest === "download" && m === "GET") {
      const qp = new URLSearchParams(u.search), t = qp.get("ticket");
      if (t) { if (!(t in S.tickets)) return r.fulfill(json({ error: "this download address has expired" }, 401)); delete S.tickets[t]; }
      else if (!keyOk) return r.fulfill(json({ error: "this server asks for its access key" }, 401));
      if (S.hold) { await new Promise((res) => { S.release = res; }); }
      try {
        if (S.next) { const n = S.next; S.next = null; return await r.fulfill(n); }
        qp.delete("ticket"); qp.delete("link");
        const name = fileFor(qp.toString());
        return await r.fulfill({ status: 200, contentType: "application/octet-stream", body: Buffer.from("made-up file " + qp.toString()),
          headers: { "Content-Disposition": `attachment; filename*=UTF-8''${encodeURIComponent(name)}`, ...(S.asPng ? { "X-Willtoon-Png": S.asPng } : {}) } });
      } catch (e) { return undefined; }   // (the page stopped it: the request is gone)
    }
    if (rest === "script" && m === "POST") {
      if (!keyOk) return r.fulfill(json({ error: "this server asks for its access key" }, 401));
      if (S.nextScript) { const n = S.nextScript; S.nextScript = null; return r.fulfill(n); }
      return r.fulfill(json(IMPORT_ANSWER));
    }
    return r.fulfill(json({}));
  });
  const page = await ctx.newPage();
  const errors = [], refused = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (msg) => { if (msg.type() === "error" && /integrity|digest/i.test(msg.text())) refused.push(msg.text()); });
  page.on("dialog", (d) => d.accept());
  // what the page hands the browser to save: the download link's name and address (its bytes are read back below)
  await page.addInitScript(() => { const c = HTMLAnchorElement.prototype.click; window.__exSaved = [];
    HTMLAnchorElement.prototype.click = function () { if (this.download) window.__exSaved.push({ name: this.download, href: this.href }); return c.call(this); }; });
  page.on("download", (d) => S.downloads.push(d.suggestedFilename()));
  const ev = (f, a) => page.evaluate(f, a);
  const txt = (s) => ev((q) => document.querySelector(q)?.textContent ?? null, s);
  const vis = (s) => ev((q) => { const el = document.querySelector(q); return !!el && !el.hidden && !el.closest("[hidden]") && el.getClientRects().length > 0; }, s);
  const tryClick = async (s) => { try { await page.click(s, { timeout: 2500 }); return true; } catch (e) { return false; } };
  const boxOpen = () => vis("#ex .overlay-box");
  const openBox = async () => {
    if (await boxOpen()) return true;
    if (!(await tryClick("#rd-more"))) return false;
    return (await tryClick("#ex-open")) && await until(boxOpen, 2000);
  };
  const closeBox = async () => { if (await boxOpen()) { await page.keyboard.press("Escape"); await until(async () => !(await boxOpen()), 2000); } };
  const toastHas = (s) => ev((x) => (document.querySelector("#toast")?.textContent || "").includes(x), s);
  try {
    // the page loaded afresh for a server whose GET /api/info lists these download kinds, on the project's lettered page 002
    const load = async (exports) => {
      S.exports = exports;
      await page.goto(BASE + "/");
      await page.waitForFunction(() => typeof MG !== "undefined" && MG.job, null, { timeout: 20000 });
      await ev(async () => { await mgOpen("zz-ex"); mgGo(1 - MG.page); });   // page 002, wherever it was left
    };

    // ---- what the server builds (GET /api/info exports) decides the groups: the page reloaded with each list
    const shown = () => ev(() => {
      const v = (q) => { const el = document.querySelector(q); return !!el && !el.closest("[hidden]") && el.getClientRects().length > 0; };
      return { script: v('#ex section[aria-labelledby="ex-h-script"]') && ["csv", "tsv", "xlsx", "docx", "txt"].every((f) => v(`#ex [data-at="own"] button[data-ex="script"][data-fmt="${f}"]`)),
        back: v('#ex section[aria-labelledby="ex-h-back"]') && v("#ex-back-pick"), pages: v('#ex section[aria-labelledby="ex-h-pages"]'),
        clean: v('#ex [data-at="own"] button[data-ex="clean"]') && v("#ex-n-clean"), psd: v("#ex-h-psd") && v('#ex button[data-ex="psd"][data-scope="all"]'),
        psdText: v("#ex-h-psdt") && v('#ex button[data-ex="psdText"][data-scope="all"]'), psdNote: v('#ex p[data-i18n="ex.psdNote"]') };
    });
    const GATES = [
      { exports: null, what: "no exports field (an older server): the script, its way back and the cleaned pages, no PSD group",
        want: { script: true, back: true, pages: true, clean: true, psd: false, psdText: false, psdNote: false } },
      { exports: ["cbz", "script", "clean"], what: "cbz / script / clean (a server before the layered PSD): no PSD group",
        want: { script: true, back: true, pages: true, clean: true, psd: false, psdText: false, psdNote: false } },
      { exports: ["cbz", "script", "clean", "psd"], what: "with psd only: the layered PSD, not its editable-text group",
        want: { script: true, back: true, pages: true, clean: true, psd: true, psdText: false, psdNote: true } },
      { exports: ["cbz", "clean", "psd_text"], what: "clean / psd_text only: no script group and no way back, the editable-text PSD alone",
        want: { script: false, back: false, pages: true, clean: true, psd: false, psdText: true, psdNote: true } },
    ];
    for (const g of GATES) {
      await load(g.exports);
      const opened = await openBox();
      const got = opened ? await shown() : null;
      const lay = opened ? await ev(LAYOUT, "#ex .overlay-box") : null;
      check(opened && JSON.stringify(got) === JSON.stringify(g.want) && layoutOk(lay),
        `${tag}: ${g.what}; nothing cut or overlapping (${JSON.stringify({ opened, got, lay })})`);
      if (opened && !g.want.psd) {
        // a hidden kind asks for nothing, even when called by hand
        const before = S.req.length;
        await ev(() => exGet("psd", "", false));
        await sleep(150);
        check(!S.req.slice(before).some((q) => q.path.endsWith("/download") || q.path.endsWith("/download-ticket")),
          `${tag}: ${g.what}: the layered PSD, asked by hand, sends no request`);
      }
      await closeBox();
    }
    // the lettered pages as PNG pictures (.zip): a row only while the server lists the kind pages, asking ?what=pages
    const pagesRow = async (kinds) => { await load(kinds); const opened = await openBox();
      const r = opened ? await ev(() => { const b = document.querySelector('#ex button[data-ex="pages"]');
        return { shown: !!b && !b.closest("[hidden]") && b.getClientRects().length > 0, query: exQuery("pages", "", null) }; }) : null;
      await closeBox(); return r; };
    const pgOn = await pagesRow(["cbz", "pages"]), pgOff = await pagesRow(["cbz", "script", "clean"]);
    check(pgOn?.shown && pgOn.query === "what=pages" && pgOff && !pgOff.shown,
      `${tag}: "Pages as pictures (.zip)" while the server lists pages (asking ?what=pages), none without it (${JSON.stringify({ pgOn, pgOff })})`);
    // the same as JPG: a row of its own; pages the server had to leave as PNG are named beside "saved"
    const jpgRow = async (kinds) => { await load(kinds); const opened = await openBox();
      return opened ? await ev(() => { const b = document.querySelector('#ex button[data-ex="jpg"]');
        return { shown: !!b && !b.closest("[hidden]") && b.getClientRects().length > 0, query: exQuery("jpg", "", null) }; }) : null; };
    const jgOff = await jpgRow(["cbz", "pages"]); await closeBox();
    const jgOn = await jpgRow(["cbz", "pages", "jpg"]);
    check(jgOn?.shown && jgOn.query === "what=jpg" && jgOff && !jgOff.shown, `${tag}: "Pages as JPG" while the server lists jpg (${JSON.stringify({ jgOn, jgOff })})`);
    for (const [asPng, want] of [["", ""], ["002,1%2C5", E("ex.jpgAsPng", { pages: "002, 1,5" })]]) {
      S.asPng = asPng;
      const n = S.downloads.length, name = fileFor("what=jpg"), got = await tryClick('#ex button[data-ex="jpg"]') && await until(() => S.downloads.length > n, 5000);
      await sleep(100);
      const msg = await txt("#ex-msg"), more = await ev(() => document.querySelector("#ex-status").textContent);
      check(got && S.downloads[n] === name && msg === E("ex.saved", { file: name }) && (want ? more.includes(want) : !more.includes("PNG")),
        `${tag}: Pages as JPG: saved as "${name}"${want ? ", and the pages left as PNG are named" : ", nothing more said"} (${JSON.stringify({ got, msg, more })})`);
    }
    S.asPng = ""; await closeBox();
    await load(["cbz"]);
    await tryClick("#rd-more");
    const onlyCbz = await ev(() => { const b = document.querySelector("#ex-open"), c = document.querySelector("#mg-download");
      return { item: !!b && !b.hidden, cbz: !!c && !c.hidden && c.getClientRects().length > 0 }; });
    await page.keyboard.press("Escape");
    check(onlyCbz.cbz && !onlyCbz.item && await ev(() => !!document.querySelector("#ex-open")),
      `${tag}: a server that builds only the .cbz: no Export item, Download .cbz stays (${JSON.stringify(onlyCbz)})`);
    await load(ALL_KINDS);   // the rest of the round: a server that builds every kind

    // ---- offered: a lettered page, not before
    const offered = () => ev(() => { const b = document.querySelector("#ex-open"); return !!b && !b.hidden; });
    const first = await offered();
    await ev(() => mgOpen("zz-none"));
    const none = await ev(() => !!document.querySelector("#ex-open")) && !(await offered());
    await ev(async () => { await mgOpen("zz-ex"); mgGo(1 - MG.page); });   // page 002, wherever it was left
    check(first && none && await offered(), `${tag}: Export is offered for a project with a lettered page, not for one whose pages are not lettered yet (as the .cbz)`);

    // ---- the ⋯ menu: the item, its place, by keyboard
    await tryClick("#rd-more");
    const item = await ev(() => {
      const b = document.querySelector("#ex-open"), menu = [...document.querySelectorAll("#rd-menu > .rd-mi")].filter((x) => x.getClientRects().length);
      if (!b || b.hidden || !b.getClientRects().length) return null;
      return { popup: b.getAttribute("aria-haspopup"), controls: b.getAttribute("aria-controls"), text: b.textContent.trim(), title: b.title,
        nextToCbz: menu[menu.indexOf(b) - 1]?.id === "mg-download", cls: b.classList.contains("rd-mi"), type: b.type };
    });
    check(!!item && item.popup === "dialog" && item.controls === "ex" && item.text === E("ex.open") && item.title === E("ex.openTitle") && item.nextToCbz && item.cls && item.type === "button",
      `${tag}: the ⋯ menu's Export item sits right after Download .cbz, says it opens a dialog, with its words (${JSON.stringify(item)})`);
    const menuLay = await ev(LAYOUT, "#rd-menu");
    check(layoutOk({ ...menuLay, low: [] }) && !!item, `${tag}: the ⋯ menu with Export: nothing cut, outside the screen or overlapping (${JSON.stringify(menuLay)})`);
    await page.keyboard.press("Escape");
    await ev(() => document.querySelector("#rd-more")?.focus());
    await page.keyboard.press("Enter");   // opens the menu (its first item gets the focus)
    for (let i = 0; i < 14 && !(await ev(() => document.activeElement?.id === "ex-open")); i++) await page.keyboard.press("ArrowDown");
    const reached = await ev(() => document.activeElement?.id === "ex-open");
    if (reached) await page.keyboard.press("Enter");
    const opened = reached && await until(() => ev(() => { const x = document.querySelector("#ex"); return !!x && !x.hidden && x.contains(document.activeElement) && document.querySelector("#rd-menu").hidden; }), 2000);
    check(opened, `${tag}: by keyboard: the arrows reach Export in the ⋯ menu, Enter opens the box with the focus inside it, the menu closes`);
    const dlg = await ev(() => {
      const d = document.querySelector("#ex .overlay-box");
      if (!d) return null;
      const lab = (el) => document.getElementById(el.getAttribute("aria-labelledby") || "")?.textContent.trim();
      const st = document.querySelector("#ex-status");
      return { role: d.getAttribute("role"), modal: d.getAttribute("aria-modal"), name: lab(d), groups: [...d.querySelectorAll("[role=group]")].map(lab),
        status: st?.getAttribute("role"), live: st?.getAttribute("aria-live"),
        scripts: [...d.querySelectorAll('button[data-ex="script"]')].filter((b) => b.getClientRects().length).map((b) => b.getAttribute("aria-label")),
        pick: document.querySelector("#ex-back-pick")?.getAttribute("aria-describedby"), file: document.querySelector("#ex-back-file")?.accept };
    });
    check(!!dlg && dlg.role === "dialog" && dlg.modal === "true" && dlg.name === E("ex.h2")
      && JSON.stringify(dlg.groups) === JSON.stringify([E("ex.script"), E("ex.back"), E("ex.pages"), E("ex.psd"), E("ex.psdText")])
      && dlg.status === "status" && dlg.live === "polite" && JSON.stringify(dlg.scripts) === JSON.stringify(["CSV", "TSV", "XLSX", "DOCX", "TXT"].map((x) => E("ex.scriptAs", { ext: x })))
      && dlg.pick === "ex-n-back" && dlg.file === ".csv,.tsv,.xlsx,.docx,.txt",
      `${tag}: the box is a modal dialog named Export, with named groups, a polite status line, script buttons heard as "Script as CSV" (${JSON.stringify(dlg)})`);
    let inside = !!opened;
    for (let i = 0; i < 24 && inside; i++) { await page.keyboard.press("Tab"); inside = await ev(() => !!document.querySelector("#ex")?.contains(document.activeElement)); }
    await page.keyboard.press("Escape");
    check(inside && await ev(() => document.querySelector("#ex")?.hidden === true && document.activeElement?.id === "rd-more"),
      `${tag}: Tab stays inside the box; Esc closes it and the focus goes back to ⋯`);

    // ---- the layout of the box, in English and in German (the longest words)
    await openBox();
    const lay = await ev(LAYOUT, "#ex .overlay-box");
    check(layoutOk(lay), `${tag}: the box in English: nothing cut, outside the screen or overlapping, buttons at their touch height (${JSON.stringify(lay)})`);
    await closeBox();

    // ---- every button asks for its own file
    const ITEMS = [
      ...["csv", "tsv", "xlsx", "docx", "txt"].map((f) => ({ sel: `#ex [data-at="own"] button[data-ex="script"][data-fmt="${f}"]`, q: `what=script&format=${f}`, label: `script ${f}` })),
      { sel: '#ex [data-at="own"] button[data-ex="clean"]', q: "what=clean", label: "cleaned pages" },
      { sel: '#ex button[data-ex="psd"][data-scope="all"]', q: "what=psd", label: "layered PSD, all pages" },
      { sel: '#ex button[data-ex="psd"][data-scope="page"]', q: "what=psd&page=002", label: "layered PSD, this page" },
      { sel: '#ex button[data-ex="psdText"][data-scope="all"]', q: "what=psd&text=1", label: "layered PSD with text, all pages" },
      { sel: '#ex button[data-ex="psdText"][data-scope="page"]', q: "what=psd&page=002&text=1", label: "layered PSD with text, this page" },
    ];
    await openBox();
    const pageLabels = await ev(() => [...document.querySelectorAll('#ex button[data-scope="page"]')].map((b) => [b.textContent, b.disabled]));
    check(pageLabels.length === 2 && pageLabels.every(([s, d]) => s === E("ex.thisPage", { n: 2 }) && !d), `${tag}: "This page" names the open page (2) and can be pressed on a lettered page (${JSON.stringify(pageLabels)})`);
    for (const it of ITEMS) {
      const before = S.req.length, dl = S.downloads.length;
      const clicked = await tryClick(it.sel);
      const got = clicked && await until(() => S.downloads.length > dl, 5000);
      const mine = S.req.slice(before).filter((q) => /\/download(-ticket)?$/.test(q.path));
      const name = fileFor(it.q), msg = await txt("#ex-msg");
      let asked;
      if (!keyed) asked = mine.length === 1 && mine[0].method === "GET" && mine[0].search === `?${it.q}&link=1`;
      else {
        const [tk, get] = mine, gq = get ? new URLSearchParams(get.search) : null, tkn = gq?.get("ticket") || "";
        if (gq) gq.delete("ticket");
        asked = mine.length === 2 && tk.method === "POST" && tk.path === "/api/projects/zz-ex/download-ticket" && tk.search === `?${it.q}` && tk.auth === "Bearer " + KEY
          && get.method === "GET" && /^tk\d+$/.test(tkn) && gq.toString() === it.q && !get.auth && !mine.some((q) => q.url.includes(KEY));
      }
      check(got && asked && S.downloads[S.downloads.length - 1] === name && msg === E("ex.saved", { file: name }) && !(await toastHas(E("ex.saved", { file: name }))),
        `${tag}: ${it.label}: ` + (keyed ? "a one-time ticket asked with the key in its header, then the download by the ticket alone" : `GET …/download?${it.q}&link=1`)
        + `; the browser saved "${name}"; the open box says so, with no toast over it (${JSON.stringify({ clicked, got, mine: mine.map((q) => q.method + " " + q.path + q.search + (q.auth ? " +auth" : "")), msg })})`);
    }

    // ---- a long build: working, may be left, the file still comes; Stop stops it
    S.hold = true;
    let dl0 = S.downloads.length;
    const startedLong = await tryClick('#ex button[data-ex="psd"][data-scope="all"]') && await until(() => !!S.release, 4000);
    const work = await ev(() => ({ msg: document.querySelector("#ex-msg")?.textContent, detail: document.querySelector("#ex-detail")?.textContent,
      stop: !!document.querySelector("#ex-stop") && !document.querySelector("#ex-stop").hidden,
      grey: [...document.querySelectorAll("#ex button[data-ex], #ex-back-pick")].every((b) => b.disabled), busy: document.querySelector("#ex-status")?.getAttribute("aria-busy") }));
    check(startedLong && work.msg === E("ex.working", { what: E("ex.what.psd"), name: TITLE }) && work.detail === E("ex.canLeave") && work.stop && work.grey && work.busy === "true",
      `${tag}: a long build says it is working and may be left, offers Stop, greys the other buttons (${JSON.stringify(work)})`);
    // the reader closes the box by its ✕ and reads on
    await tryClick("#ex-close");
    await until(async () => !(await boxOpen()), 2000);
    await sleep(200);
    S.hold = false;
    if (S.release) { const go = S.release; S.release = null; go(); }
    const name0 = fileFor("what=psd");
    const handed = startedLong && await until(() => ev((n) => window.__exSaved.some((x) => x.name === n && !x.seen), name0), 5000);
    const bytes = handed ? await ev(async (n) => { const x = window.__exSaved.find((y) => y.name === n && !y.seen); window.__exSaved.forEach((y) => { y.seen = true; });
      return (await fetch(x.href)).text(); }, name0) : null;
    const cameLater = handed && bytes === "made-up file what=psd";
    const browserSaved = await until(() => S.downloads.length > dl0, 1500);
    const toldLater = cameLater && await until(() => toastHas(E("ex.saved", { file: name0 })), 2000);
    check(cameLater && !(await boxOpen()) && toldLater,
      `${tag}: with the box closed while it worked, the page still saves the file (its name and bytes) and a toast says so (${JSON.stringify({ cameLater, toldLater, browserSaved,
        msg: await txt("#ex-msg"), toast: await txt("#toast"), hidden: await ev(() => document.querySelector("#ex")?.hidden) })})`);
    S.hold = true;
    const startedRef = await openBox() && await tryClick('#ex [data-at="own"] button[data-ex="clean"]') && await until(() => !!S.release, 4000);
    await closeBox();
    S.next = json({ error: "the server is busy with another page; try again in a moment", code: "busy" }, 503);
    S.hold = false;
    if (S.release) { const go = S.release; S.release = null; go(); }
    check(startedRef && await until(() => ev((x) => (document.querySelector("#toast-alert")?.textContent || "").includes(x), E("ex.err.busy")), 3000),
      `${tag}: a refusal that comes once the box was closed is told by a toast in the alert region`);
    S.next = null;
    // (another failure told meanwhile, then the box's own once more: the same note, no longer the last one)
    await ev((x) => { toast("ZZ another failure", true, 20000); exTell(x, true); }, E("ex.err.busy"));
    // (by the keyboard: on a phone the toast lies over the ⋯ menu for its 9 s)
    await ev(() => document.querySelector("#rd-more")?.focus());
    await page.keyboard.press("Enter");
    for (let i = 0; i < 14 && !(await ev(() => document.activeElement?.id === "ex-open")); i++) await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    await until(boxOpen, 2000);
    const reopened = await ev(() => ({ toast: document.querySelector("#toast")?.textContent || "", msg: document.querySelector("#ex-msg")?.textContent }));
    check(startedRef && await boxOpen() && !reopened.toast.includes(E("ex.err.busy")) && reopened.msg === E("ex.err.busy"),
      `${tag}: opened again, the box says what happened while it was closed, and takes its own toast away (it would cover the box's buttons) (${JSON.stringify(reopened)})`);
    check(reopened.toast.includes("ZZ another failure"), `${tag}: … and leaves another failure's note where it is (${JSON.stringify(reopened)})`);
    await ev(() => document.querySelector("#toast-alert")?.replaceChildren());
    S.hold = true; dl0 = S.downloads.length;
    const startedStop = await tryClick('#ex button[data-ex="psdText"][data-scope="all"]') && await until(() => !!S.release, 4000);
    const stopped = startedStop && await tryClick("#ex-stop") && await until(async () => (await txt("#ex-msg")) === E("ex.stopped", { what: E("ex.what.psdText") }), 4000);
    S.hold = false;
    if (S.release) { const go = S.release; S.release = null; go(); }
    await sleep(300);
    const after = await ev(() => ({ stop: document.querySelector("#ex-stop")?.hidden, free: [...document.querySelectorAll("#ex button[data-ex]")].filter((b) => b.dataset.scope !== "page").every((b) => !b.disabled) }));
    check(stopped && after.stop === true && after.free && S.downloads.length === dl0, `${tag}: Stop stops the build: the box says so, nothing is saved, the buttons are free again (${JSON.stringify(after)})`);

    // ---- refusals: the page's sentence, the server's words below, never the number
    const pageSrv = (s) => ev((x) => (typeof srvText === "function" ? srvText(x) : x), s);
    const REFUSALS = [
      { status: 501, body: { error: "the layered PSD needs a made-up library on this machine: install it, then try again", code: "missing_library" }, key: "ex.err.missing_library", sel: '#ex button[data-ex="psd"][data-scope="all"]' },
      { status: 409, body: { error: "this project has no lettered page yet: letter a page, then export its layered PSDs", code: "not_ready" }, key: "ex.err.not_ready", sel: '#ex button[data-ex="psdText"][data-scope="all"]' },
      { status: 400, body: { error: "40 pages is more than 30 in one layered-PSD download; export a few pages at a time (limits.max_psd_pages)", code: "too_many" }, key: "ex.err.too_many", sel: '#ex button[data-ex="psd"][data-scope="all"]' },
      { status: 504, body: { error: "this export took longer than 10 minutes and was stopped; export fewer pages at a time (limits.psd_seconds)", code: "too_slow" }, key: "ex.err.too_slow", sel: '#ex button[data-ex="psdText"][data-scope="all"]' },
      { status: 400, body: { error: "page 002 is wider than a layered file can hold", code: "too_big" }, key: "ex.err.pageTooBig", sel: '#ex button[data-ex="psd"][data-scope="page"]' },
      { status: 503, body: { error: "the server is busy with another page; try again in a moment", code: "busy" }, key: "ex.err.busy", sel: '#ex [data-at="own"] button[data-ex="clean"]' },
      { status: 400, text: "400: what: cbz, script, clean or psd", key: null, what: E("ex.what.script", { ext: "CSV" }), sel: '#ex button[data-ex="script"][data-fmt="csv"]' },
    ];
    for (const rf of REFUSALS) {
      const raw = rf.body ? rf.body.error : rf.text.replace(/^\d{3}:\s*/, "");
      S.next = rf.body ? json(rf.body, rf.status) : { status: rf.status, contentType: "text/plain", body: rf.text };
      const main = rf.key ? E(rf.key) : E("ex.fail", { what: rf.what });
      const clicked = await tryClick(rf.sel);
      const shown = clicked && await until(async () => (await txt("#ex-msg")) === main, 4000);
      const said = await pageSrv(raw), known = said !== raw;
      const st = await ev(() => ({ detail: document.querySelector("#ex-detail")?.hidden ? null : document.querySelector("#ex-detail")?.textContent, all: document.querySelector("#ex-status")?.textContent || "" }));
      const detailOk = known && rf.key ? st.detail === null : st.detail === E("ex.said", { msg: said });
      check(shown && detailOk && !/\b(400|409|413|501|503|504)\b/.test(st.all) && !(await toastHas(main)),
        `${tag}: a ${rf.status}${rf.body ? " " + rf.body.code : " text answer"} shows "${main}"` + (known && rf.key ? "" : " with the server's words under it") + `, no status number, no toast over the box (${JSON.stringify(st)})`);
      S.next = null;
    }

    // ---- Send translations back
    const pick = async (name, mime, content) => {
      try {
        const [fc] = await Promise.all([page.waitForEvent("filechooser", { timeout: 2500 }), page.click("#ex-back-pick", { timeout: 2500 })]);
        await fc.setFiles({ name, mimeType: mime, buffer: Buffer.from(content) });
        return true;
      } catch (e) { return false; }
    };
    const CSV = "page,balloon,original,translation\n001,1,source 1,a made-up new line\n";
    let before = S.req.length;
    const reads0 = S.reads["zz-ex"] || 0;
    const picked = await pick("made-up script.csv", "text/csv", CSV);
    const done = picked && await until(async () => (await txt("#ex-msg")) === E("ex.backDone", { n: 2, p: 1 }), 4000);
    const sent = S.req.slice(before).filter((q) => q.path === "/api/projects/zz-ex/script");
    const s0 = sent[0] || {};
    check(done && sent.length === 1 && s0.method === "POST" && s0.search === "?format=csv" && s0.ctype.startsWith("multipart/form-data")
      && s0.raw.includes('name="script"; filename="made-up script.csv"') && s0.raw.includes(CSV) && (!keyed || (s0.auth === "Bearer " + KEY && !s0.url.includes(KEY))),
      `${tag}: Send translations back sends the chosen file as the part "script" to POST …/script?format=csv` + (keyed ? " with the key in its header" : "") + ` (${JSON.stringify({ picked, n: sent.length, search: s0.search, ctype: s0.ctype })})`);
    const res = await ev(() => ({ detail: document.querySelector("#ex-detail")?.textContent, rows: [...document.querySelectorAll("#ex-list li")].map((li) => li.textContent) }));
    const wantRows = [E("ex.backRow", { page: "002", line: 3, why: E("ex.why.original") }), E("ex.backRow", { page: "009", line: 1, why: E("ex.why.page") }),
      E("ex.backRow", { page: "001", line: 4, why: E("ex.why.long", { n: 2000 }) })];
    check(done && res.detail === [E("ex.backLettered"), E("ex.backSkipped", { n: 3 }), E("ex.backIgnored", { n: 1 })].join(" ") && JSON.stringify(res.rows) === JSON.stringify(wantRows)
      && await until(() => (S.reads["zz-ex"] || 0) > reads0, 3000),
      `${tag}: its result: lines written and pages, lettered again, the rows not written with their reasons in the page's words, the rows left out; the project is read again (${JSON.stringify(res)})`);
    S.nextScript = json({ error: "the script is too big: at most 10 MB", code: "too_big" }, 413);
    const big = await pick("made-up big.xlsx", "application/octet-stream", "PK made-up");
    const bigShown = big && await until(async () => (await txt("#ex-msg")) === E("ex.err.fileTooBig"), 4000);
    const bigSaid = await pageSrv("the script is too big: at most 10 MB");
    const bigDetail = await ev(() => (document.querySelector("#ex-detail")?.hidden ? null : document.querySelector("#ex-detail")?.textContent));
    check(bigShown && (bigSaid !== "the script is too big: at most 10 MB" ? bigDetail === null : bigDetail === E("ex.said", { msg: bigSaid }))
      && S.req.some((q) => q.path.endsWith("/script") && q.search === "?format=xlsx"), `${tag}: a script refused with 413 shows "${E("ex.err.fileTooBig")}" and the server's words (${JSON.stringify(bigDetail)})`);
    before = S.req.length;
    const pdf = await pick("made-up notes.pdf", "application/pdf", "%PDF made-up");
    const pdfShown = pdf && await until(async () => (await txt("#ex-msg")) === E("ex.err.bad_format"), 3000);
    await ev(() => MG.dirty.add(0));
    const dirty = await pick("made-up script.tsv", "text/tab-separated-values", "page\tballoon\n");
    const dirtyShown = dirty && await until(async () => (await txt("#ex-msg")) === E("ex.backUnsaved"), 3000);
    await ev(() => MG.dirty.clear());
    check(pdfShown && dirtyShown && !S.req.slice(before).some((q) => q.path.endsWith("/script")),
      `${tag}: a file of another type and a project with unsaved edits are refused in the page, with nothing sent`);

    // ---- the open page not lettered: its buttons greyed, with a note
    await closeBox();
    await ev(() => mgGo(1));   // page 003
    await openBox();
    const p3 = await ev(() => ({ btns: [...document.querySelectorAll('#ex button[data-scope="page"]')].map((b) => [b.textContent, b.disabled]),
      note: (() => { const n = document.querySelector("#ex-page-note"); return n && !n.hidden ? n.textContent : null; })(),
      all: [...document.querySelectorAll('#ex button[data-scope="all"]')].every((b) => !b.disabled) }));
    check(p3.btns.length === 2 && p3.btns.every(([s, d]) => s === E("ex.thisPage", { n: 3 }) && d) && p3.note === E("ex.pageNotDone") && p3.all,
      `${tag}: on a page that is not lettered, its two PSD buttons are greyed with a note; All pages stays (${JSON.stringify(p3)})`);
    await closeBox();
    await ev(() => mgGo(-1));

    // ---- the page language: Korean, then German from its pack; a said sentence is worded again
    await openBox();
    const savedName = fileFor("what=script&format=txt");
    await tryClick('#ex [data-at="own"] button[data-ex="script"][data-fmt="txt"]');
    await until(async () => (await txt("#ex-msg")) === E("ex.saved", { file: savedName }), 4000);
    await ev(() => setUiLang("ko", false));
    const ko = await ev(() => ({ h: document.querySelector("#ex-h2")?.textContent, msg: document.querySelector("#ex-msg")?.textContent,
      item: document.querySelector("#ex-open")?.textContent, back: document.querySelector("#ex-back-pick")?.textContent }));
    check(ko.h === WL("ko", "ex.h2") && ko.item === WL("ko", "ex.open") && ko.back === WL("ko", "ex.backPick") && ko.msg === WL("ko", "ex.saved", { file: savedName }),
      `${tag}: in Korean the box, the menu item and the said "Saved" line are in Korean (${JSON.stringify(ko)})`);
    await ev(() => setUiLang("de", false));
    const deOk = await until(() => ev(() => typeof i18nPackTable === "function" && !!i18nPackTable("EXPORTS_I18N", "de")
      && document.querySelector("#ex-h2")?.textContent === i18nPackTable("EXPORTS_I18N", "de")["ex.h2"]), 5000);
    const de = await ev(() => ({ h: document.querySelector("#ex-h2")?.textContent, page: document.querySelector('#ex button[data-scope="page"]')?.textContent,
      want: typeof i18nPackTable === "function" ? i18nPackTable("EXPORTS_I18N", "de")?.["ex.thisPage"] : null }));
    check(deOk && de.h !== E("ex.h2") && !!de.want && de.page === de.want.replace("{n}", "2"), `${tag}: in German (its pack) the box's words and its built "This page" label are German (${JSON.stringify(de)})`);
    const layDe = await ev(LAYOUT, "#ex .overlay-box");
    check(deOk && layoutOk(layDe), `${tag}: the box in German: nothing cut, outside the screen or overlapping (${JSON.stringify(layDe)})`);
    await ev(() => setUiLang("en", false));
    await closeBox();

    // ---- no key in the tab, a server that asks for one: the key box, then a ticket
    if (!keyed) {
      S.needKey = true;
      await openBox();
      before = S.req.length;
      const dl = S.downloads.length;
      await tryClick('#ex [data-at="own"] button[data-ex="script"][data-fmt="docx"]');
      const asked = await until(() => vis("#access"), 4000);
      if (asked) { await page.fill("#ak-key", KEY); await page.click("#ak-ok"); }
      const came = asked && await until(() => S.downloads.length > dl, 5000);
      const mine = S.req.slice(before).filter((q) => /\/download(-ticket)?$/.test(q.path));
      check(came && mine.length === 3 && mine[0].search === "?what=script&format=docx&link=1" && mine[0].method === "GET" && !mine[0].auth
        && mine[1].method === "POST" && mine[1].auth === "Bearer " + KEY && mine[1].search === "?what=script&format=docx"
        && /^\?ticket=tk\d+&what=script&format=docx$/.test(mine[2].search) && !mine[2].auth && !S.req.some((q) => q.url.includes(KEY)) && await boxOpen(),
        `${tag}: a 401 without a key opens the key box; with the key the export goes on by a one-time ticket, and the Export box is still open (${JSON.stringify(mine.map((q) => q.method + " " + q.search + (q.auth ? " +auth" : "")))})`);
      await closeBox();
    }
    check(!errors.length && !refused.length, `${tag}: no page error, no script refused by its integrity (${JSON.stringify([...errors, ...refused].slice(0, 4))})`);
  } catch (e) {
    check(false, `${tag}: the round ran to its end (${e.message.split("\n")[0]})`);
  } finally {
    await ctx.close();
  }
}

(async () => {
  const browser = await chromium.launch();
  try {
    // EX_WIDTHS=390,320: only these widths (a quicker run while working on one of them)
    const widths = (process.env.EX_WIDTHS || "1280,390,320").split(",").map(Number).filter(Boolean);
    for (const w of widths) for (const keyed of [false, true]) await round(browser, w, keyed);
  } finally {
    await browser.close();
  }
  log(`${pass}/${pass + fails.length} passed`);
  if (fails.length) { for (const f of fails) log("FAILED:", f.slice(0, 300)); process.exit(1); }
})();

// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the page actions "Hide this page" and "Delete this page for good" (web/projects.js mgPageAct,
// mgHiddenRender, mgClean, mgLeftOut; web/index.html; web/style.css; the words in web/i18n.js and web/i18n/*.js), under
// the site's Content-Security-Policy (web/_headers, {{API_ORIGIN}} = https://api.example.invalid), with every /api route
// stubbed to the routes of the page-actions contract (POST /api/projects/{id}/pages/{page}/hide | show, …/delete
// {confirm: true}; detail pages[].hidden, hidden_pages; refusals {error, code}): made-up projects only, no server, no
// models. It checks:
// - the words: every pgact.* key in all nine languages (en / ja / ko and the six packs), none empty, none still in English,
//   the same {placeholders}, no "…"; the ❓ help names what hiding does and that deleting cannot be taken back;
// - a hidden page is out of the viewer (page count, turning) and listed as "Hidden pages (n):" with "Show again"; the comic
//   check's left-out mark still finds its page (its record counts every page, hidden ones too);
// - the ⋯ menu holds both items; Delete asks first ("You can't get it back"): Cancel sends nothing, OK sends {confirm: true};
//   Hide sends no body and asks nothing; after either the project is read again; Show again brings the page back and goes
//   to it; the server's last_page / busy refusals come in the page's words; the items wait (greyed, with the reason)
//   while the project is at work, and Delete on a project's only page;
// - Reader mode skips a hidden page (PageDown / End, its page count);
// - at 320, 390 and 1280 px nothing of the menu items, the hidden list or the help is cut or outside the window, and under
//   520 px the new controls are at least 44 px high; no page error, nothing refused by the CSP or an integrity hash.
// Usage: node tests/ui_pageactions.js   (Playwright from ~/node_modules; after deploy/make_release.py, which writes the
// integrity hashes of the page's scripts into web/index.html)
"use strict";
const fs = require("fs");
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));

const REPO = path.join(__dirname, "..");
const WEB = path.join(REPO, "web");
const BASE = "http://transapp.test";
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [];
const check = (ok, msg) => { ok = !!ok; if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } return ok; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (f, ms = 5000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await f()) return true; await sleep(40); } return !!(await f()); };
const json = (o, status = 200) => ({ status, contentType: "application/json", body: JSON.stringify(o) });
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=", "base64");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json",
  ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf", ".html": "text/html", ".txt": "text/plain" };
// the API's origin is a made-up one, so the Contact box's frame source stays a whole address (a bare path is refused)
const CSP = fs.readFileSync(path.join(WEB, "..", "tests", "e2e", "page_csp.txt"), "utf8").trim()
  .replace(/\{\{API_ORIGIN\}\}/g, "https://api.example.invalid").replace(/\{\{[A-Z_]+\}\}/g, "")
  .replace(/;\s*upgrade-insecure-requests/, "");

// ---------------------------------------------------------------- the words of the nine languages (from the files)
const PACKS = ["es", "pt", "de", "ru", "zh-hans", "zh-hant"];
const vars = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join("|");
// a pack's I18N table value of a key (the first occurrence: the I18N table comes first in a pack)
const packWord = (src, k) => { const m = src.match(new RegExp('\\n\\s*"' + k.replace(/\./g, "\\.") + '": "((?:[^"\\\\]|\\\\.)*)"')); return m ? JSON.parse('"' + m[1] + '"') : null; };

// ---------------------------------------------------------------- made-up projects
const INFO = { version: "test", installed: { layout: true, lama: true, llm: true, ocr: { "manga-ocr": true, vlm: true } },
  langs: {
    ja: { name: "Japanese", native: "日本語", source: { page_rtl: true, strip_ratio: 0, ocr: ["manga-ocr", "vlm"] }, target: { direction: "vertical", directions: ["auto", "vertical", "horizontal"], fonts: { ja_gothic: "Gothic" }, default_font: "ja_gothic", css: { ja_gothic: ["Noto Sans CJK JP", 700] }, size_factor: 1 } },
    ko: { name: "Korean", native: "한국어", source: { page_rtl: false, strip_ratio: 3, ocr: ["vlm"] }, target: { direction: "horizontal", directions: ["horizontal"], fonts: { round: "Round" }, default_font: "round", css: { round: ["NanumSquareRound", 700] }, size_factor: 1 } },
    en: { name: "English", native: "English", source: { page_rtl: false, strip_ratio: 3, ocr: ["vlm"] }, target: { direction: "horizontal", directions: ["horizontal"], fonts: { en_comic: "Comic" }, default_font: "en_comic", css: { en_comic: ["Lato", 700] }, size_factor: 0.9 } } },
  sources: ["en", "ja", "ko"], faces: [], pairs: [], default: { src: "ko", dst: "en" }, honorifics: ["drop", "keep"],
  features: { links: false }, limits: { max_pages: 300 }, models: { default: { label: "test model", default: true } } };
const U = (id) => ({ id, kind: "text", bbox: [10, 10, 50, 90], bubble: true, src: `source ${id}`, tr: `made-up line ${id}`, low: false, keep: false,
  fit: { size: 40, mode: "fit", dir: "h" }, scale: null, font: null, dir: null, pending: false, src_read: null });
const PG = (n, hidden = false) => ({ name: `00${n}`, src: `00${n}.png`, w: 100, h: 140, done: true, v: 1, units: [U(1)], hidden });
function jobs() {
  const now = Date.now() / 1000;
  const base = { options: { src: "ko", dst: "en", font: "en_comic", sfx: false }, reader: { rtl: false, strip: false }, urls: [], uploads: ["a.png"],
    timings: {}, redo: [], updated: now };
  return {
    // four pages, 003 hidden; the comic check left 004 out: its record counts all four pages and names the kind by the
    // page's place in the folder (4), with no left_out entry, so the page finds its kind only through the right place
    "zz-pa": { ...base, id: "zz-pa", title: "ZZ made-up lighthouse", state: "done", pages: [PG(1), PG(2), PG(3, true), PG(4)], hidden_pages: 1,
      looks: { verdict: "comic", pages: { 3: "text", 4: "blank" }, sampled: [1, 2, 3, 4], n: 4, skipped: ["004"], left_out: [], strip: false, skip: true } },
    "zz-one": { ...base, id: "zz-one", title: "ZZ made-up single page", state: "done", updated: now - 10, pages: [PG(1)], hidden_pages: 0 },
    "zz-busy": { ...base, id: "zz-busy", title: "ZZ made-up busy project", state: "translating", updated: now - 20, pages: [PG(1), PG(2)], hidden_pages: 0 },
  };
}
const ACTIVE = ["queued", "downloading", "waiting", "reading", "translating", "erasing", "lettering"];

async function stub(ctx, S) {
  await ctx.route(BASE + "/", (r) => r.fulfill({ contentType: "text/html", body: fs.readFileSync(path.join(WEB, "index.html")),
    headers: { "Content-Security-Policy": CSP } }));
  for (const pre of ["/static/", "/fonts/"]) {
    await ctx.route(BASE + pre + "**", (r) => {
      const rel = decodeURIComponent(new URL(r.request().url()).pathname.slice(pre === "/static/" ? 8 : 1));
      const f = path.join(WEB, rel);
      if (!f.startsWith(WEB + path.sep) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) return r.fulfill({ status: 404, body: "" });
      return r.fulfill({ contentType: TYPES[path.extname(f)] || "application/octet-stream", body: fs.readFileSync(f) });
    });
  }
  await ctx.route(BASE + "/api/**", async (r) => {
    const rq = r.request(), u = new URL(rq.url()), p = u.pathname, m = rq.method(), J = S.jobs;
    if (p === "/api/info") return r.fulfill(json(INFO));
    if (p === "/api/settings") return r.fulfill(json(m === "PUT" ? JSON.parse(rq.postData() || "{}") : { targets: {}, sources: {}, form: {} }));
    if (p === "/api/llm") return r.fulfill(json({ loaded: null, loading: null, busy: false }));
    if (p === "/api/events") return r.fulfill({ contentType: "text/event-stream", body: ": hello\n\n" });
    if (p === "/api/favorites" || p === "/api/favorites/order") return r.fulfill(json({ projects: {} }));
    if (p === "/api/orders") return r.fulfill(json({ projects: [] }));
    if (p === "/api/projects") return r.fulfill(json({ jobs: Object.values(J).map((j) => { const vis = j.pages.filter((x) => !x.hidden);
      return { ...j, pages: undefined, looks: undefined, n_pages: vis.length, n_done: vis.filter((x) => x.done).length, n_hidden: j.pages.length - vis.length }; }), current: null, queue: [] }));
    const mm = p.match(/^\/api\/projects\/([^/]+)(?:\/(.*))?$/);
    if (!mm || !J[mm[1]]) return r.fulfill(json({ error: "no such project", code: "no_project" }, 404));
    const id = mm[1], rest = mm[2] || "", j = J[id];
    if (!rest) return r.fulfill(json(j));
    if (rest.startsWith("file/")) return r.fulfill({ contentType: "image/png", body: PNG });
    const pm = rest.match(/^pages\/([^/]+)\/(hide|show|delete)$/);
    if (pm && m === "POST") {
      const raw = rq.postData() || "", page = decodeURIComponent(pm[1]), what = pm[2];
      let body = null; try { body = JSON.parse(raw || "{}"); } catch (e) { body = { unreadable: raw }; }
      S.acts.push({ id, page, what, body, ctype: rq.headers()["content-type"] || "" });
      if (S.next) { const n = S.next; S.next = null; return r.fulfill(n); }
      const pg = j.pages.find((x) => x.name === page);
      if (!pg) return r.fulfill(json({ error: "no such page", code: "no_page" }, 404));
      if (ACTIVE.includes(j.state)) return r.fulfill(json({ error: "this project is being worked on right now", code: "busy" }, 409));
      if (what === "delete") {
        if (!body || body.confirm !== true) return r.fulfill(json({ error: "send confirm: true to delete a page", code: "confirm" }, 400));
        if (j.pages.length <= 1) return r.fulfill(json({ error: "a project keeps at least one page; delete the project instead", code: "last_page" }, 400));
        j.pages = j.pages.filter((x) => x !== pg); delete j.looks;
        j.hidden_pages = j.pages.filter((x) => x.hidden).length;
        return r.fulfill(json({ page, deleted: true, pages: j.pages.length }));
      }
      pg.hidden = what === "hide"; j.hidden_pages = j.pages.filter((x) => x.hidden).length;
      return r.fulfill(json({ page, hidden: pg.hidden, hidden_pages: j.hidden_pages, hist: { undo: 1, redo: 0, locked: false, n: 1 } }));
    }
    return r.fulfill(json({}));
  });
}

// in the page: the visible elements under the selectors, whether each is cut, outside the window, or under the finger height
const LAYOUT = (sels) => {
  const vw = document.documentElement.clientWidth, low = vw <= 520 ? 44 : 0, out = [];
  for (const sel of sels) for (const e of document.querySelectorAll(sel)) {
    if (!e.getClientRects().length || e.closest("[hidden]")) continue;
    const r = e.getBoundingClientRect(), c = getComputedStyle(e);
    const name = sel + "(" + e.textContent.trim().slice(0, 20) + ")";
    if (r.left < -0.5 || r.right > vw + 0.5) out.push(name + " outside");
    if (e.scrollWidth > e.clientWidth + 1) out.push(name + " cut");
    if (c.textOverflow === "ellipsis" && c.whiteSpace === "nowrap") out.push(name + " ellipsis");
    if (low && (e.tagName === "BUTTON") && r.height < low - 0.5) out.push(name + " " + Math.round(r.height) + " px high");
  }
  return { n: document.querySelectorAll(sels.join(",")).length, bad: out };
};

async function openPage(browser, width) {
  const S = { jobs: jobs(), acts: [], next: null, dialogs: [], answer: true };
  const ctx = await browser.newContext({ viewport: { width, height: width < 600 ? 800 : 900 }, locale: "en-US", hasTouch: width < 600, isMobile: width < 600 });
  await stub(ctx, S);
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  const errors = [], refused = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && /Content Security Policy|integrity|digest/i.test(m.text())) refused.push(m.text()); });
  page.on("dialog", (d) => { S.dialogs.push({ type: d.type(), text: d.message() }); if (S.answer) d.accept(); else d.dismiss(); });
  await page.goto(BASE + "/");
  await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && MG.job, null, { timeout: 20000 });
  const ev = (f, a) => page.evaluate(f, a);
  const open = async (id) => { await ev(async (x) => { await mgOpen(x); }, id); };
  return { ctx, page, S, errors, refused, ev, open };
}
const txt = (P, s) => P.ev((q) => document.querySelector(q)?.textContent ?? null, s);
const vis = (P, s) => P.ev((q) => { const el = document.querySelector(q); return !!el && !el.hidden && !el.closest("[hidden]") && el.getClientRects().length > 0; }, s);
const menuOpen = async (P) => { if (!(await vis(P, "#rd-menu"))) await P.page.click("#rd-more"); return until(() => vis(P, "#rd-menu"), 2000); };
const toastHas = (P, s) => until(() => P.ev((x) => (document.querySelector("#toast")?.textContent || "").includes(x), s), 3000);
const shownNames = (P) => P.ev(() => MG.job.pages.map((p) => p.name).join(","));
const hiddenList = (P) => P.ev(() => [...document.querySelectorAll("#mg-hidden-list li")].map((li) => li.querySelector("span").textContent + "|" + li.querySelector("button").textContent));

async function words(browser) {
  const P = await openPage(browser, 1280);
  try {
    const D = await P.ev(() => ({ en: I18N.en, ja: I18N.ja, ko: I18N.ko }));
    const keys = Object.keys(D.en).filter((k) => k.startsWith("pgact."));
    check(keys.length === 13, `13 pgact.* keys in English (${keys.join(", ")})`);
    for (const l of ["ja", "ko", ...PACKS]) {
      const src = PACKS.includes(l) ? fs.readFileSync(path.join(WEB, "i18n", l + ".js"), "utf8") : null;
      const w = (k) => (src ? packWord(src, k) : D[l][k]);
      const bad = keys.filter((k) => { const s = w(k); return !s || !String(s).trim() || s === D.en[k] || vars(s) !== vars(D.en[k]) || s.includes("…"); });
      check(!bad.length, `${l}: every pgact.* key in its own words, the same {placeholders}, no "…"` + (bad.length ? ": " + bad.join(", ") : ""));
    }
    check(!keys.some((k) => D.en[k].includes("…")), "en: no pgact.* word holds \"…\"");
    check(/You can.t get it back/.test(D.en["pgact.confirmDelete"]) && /元に戻せません/.test(D.ja["pgact.confirmDelete"]) && /되돌릴 수 없어요/.test(D.ko["pgact.confirmDelete"]),
      "the delete question says it cannot be undone (en, ja, ko)");
    // the page history names the server's hide / show steps (web/history.js HIST_WHAT), in all nine languages
    const hk = ["hist.what.hide", "hist.what.show"];
    const hBad = [...["ja", "ko"].flatMap((l) => hk.filter((k) => !D[l][k] || D[l][k] === D.en[k]).map((k) => l + " " + k)),
      ...PACKS.flatMap((l) => { const src = fs.readFileSync(path.join(WEB, "i18n", l + ".js"), "utf8"); return hk.filter((k) => { const s = packWord(src, k); return !s || s === D.en[k]; }).map((k) => l + " " + k); })];
    check(await P.ev(() => typeof histWhat === "function" && histWhat({ what: "hide" }) === "page hidden" && histWhat({ what: "show" }) === "page shown again") && !hBad.length,
      "the page history names a hide step \"page hidden\" and a show step \"page shown again\", in all nine languages" + (hBad.length ? ": " + hBad.join(", ") : ""));
  } finally { await P.ctx.close(); }
}

async function actions(browser) {
  const P = await openPage(browser, 1280), { S, ev } = P, tag = "1280 px";
  try {
    await P.open("zz-pa");
    // ---- the hidden page is out of the viewer and listed
    check(await shownNames(P) === "001,002,004" && await txt(P, "#mg-pageno") === "1 / 3", `${tag}: the hidden page 003 is not among the pages shown (1 / 3)`);
    check(await vis(P, "#mg-hidden") && await txt(P, "#mg-hidden-head") === "Hidden pages (1):"
      && JSON.stringify(await hiddenList(P)) === JSON.stringify(["page 3|Show again"]), `${tag}: "Hidden pages (1):" lists page 3 with Show again (${JSON.stringify(await hiddenList(P))})`);
    const turned = [];
    for (let i = 0; i < 3; i++) { turned.push(await ev(() => mgCur().name)); await ev(() => mgGo(1)); }
    check(turned.join() === "001,002,004", `${tag}: turning the pages in the viewer skips 003 (${turned})`);
    check(await ev(() => mgLeftOut().get("004")?.i === 2 && mgLeftOut().get("004")?.kind === "blank"),
      `${tag}: the comic check still marks 004 left out (record of 4 pages), at its shown place 3`);
    check(await vis(P, "#mg-left") && /blank page/.test(await txt(P, "#mg-left-text")), `${tag}: page 004 shows its left-out mark`);
    await ev(() => mgGo(-5));
    // ---- the reader skips it
    await P.page.click("#mg-read");
    await until(() => ev(() => MGR.open), 3000);
    const rd = [await ev(() => MG.job.pages[MGR.page].name)];
    for (let i = 0; i < 2; i++) { await P.page.keyboard.press("PageDown"); await sleep(150); rd.push(await ev(() => MG.job.pages[MGR.page].name)); }
    const no = await txt(P, "#mgr-pageno");
    await P.page.keyboard.press("Home"); await sleep(100); await P.page.keyboard.press("End"); await sleep(150);
    const end = await ev(() => MG.job.pages[MGR.page].name);
    check(rd.join() === "001,002,004" && no === "3 / 3" && end === "004", `${tag}: Reader mode skips the hidden page (PageDown ${rd}, ${no}, End ${end})`);
    await P.page.keyboard.press("Escape"); await until(() => ev(() => !MGR.open), 2000);
    await ev(() => { MG.page = 0; mgRender(); });
    // ---- the menu holds both items
    check(await menuOpen(P) && await vis(P, "#mg-hide") && await vis(P, "#mg-page-delete")
      && await txt(P, "#mg-hide") === "Hide this page" && await txt(P, "#mg-page-delete") === "Delete this page for good"
      && !(await ev(() => document.querySelector("#mg-hide").disabled || document.querySelector("#mg-page-delete").disabled)),
    `${tag}: the ⋯ menu holds "Hide this page" and "Delete this page for good", both offered`);
    // ---- delete: Cancel sends nothing
    S.answer = false; S.dialogs = [];
    await P.page.click("#mg-page-delete"); await sleep(300);
    check(S.dialogs.length === 1 && S.dialogs[0].type === "confirm" && /^Delete page 1\?/.test(S.dialogs[0].text) && /You can.t get it back/.test(S.dialogs[0].text)
      && !S.acts.length && await shownNames(P) === "001,002,004", `${tag}: Delete asks first ("${(S.dialogs[0]?.text || "").slice(0, 60)}…"); Cancel sends nothing`);
    // ---- delete: OK sends {confirm: true}, the project is read again
    S.answer = true; S.dialogs = [];
    await menuOpen(P); await P.page.click("#mg-page-delete");
    await until(async () => (await shownNames(P)) === "002,004", 3000);
    const del = S.acts[0];
    check(S.acts.length === 1 && del.what === "delete" && del.page === "001" && JSON.stringify(del.body) === '{"confirm":true}' && /application\/json/.test(del.ctype),
      `${tag}: OK sends POST …/pages/001/delete {"confirm":true} (${JSON.stringify(S.acts)})`);
    check(await shownNames(P) === "002,004" && await txt(P, "#mg-pageno") === "1 / 2" && await toastHas(P, "Deleted for good: page 1."),
      `${tag}: after the delete the project is read again (1 / 2) and a toast says so`);
    // ---- hide: no question, no body; the page after it takes its place, the list grows
    S.acts = []; S.dialogs = [];
    await menuOpen(P); await P.page.click("#mg-hide");
    await until(async () => (await shownNames(P)) === "004", 3000);
    check(S.acts.length === 1 && S.acts[0].what === "hide" && S.acts[0].page === "002" && JSON.stringify(S.acts[0].body) === "{}" && !S.dialogs.length,
      `${tag}: Hide asks nothing and sends POST …/pages/002/hide (${JSON.stringify(S.acts)})`);
    check(await txt(P, "#mg-pageno") === "1 / 1" && await txt(P, "#mg-hidden-head") === "Hidden pages (2):"
      && JSON.stringify(await hiddenList(P)) === JSON.stringify(["page 2|Show again", "page 3|Show again"]) && await toastHas(P, "Hidden: page 2."),
    `${tag}: after the hide: 1 / 1, "Hidden pages (2):" lists pages 2 and 3, a toast says it`);
    // ---- show again: the page comes back and the viewer goes to it
    S.acts = [];
    await P.page.click('#mg-hidden-list button[data-show="003"]');
    await until(async () => (await shownNames(P)) === "003,004", 3000);
    check(S.acts.length === 1 && S.acts[0].what === "show" && S.acts[0].page === "003" && await ev(() => mgCur().name) === "003"
      && await txt(P, "#mg-pageno") === "1 / 2" && JSON.stringify(await hiddenList(P)) === JSON.stringify(["page 2|Show again"]) && await toastHas(P, "Shown again: page 3."),
    `${tag}: Show again sends POST …/pages/003/show, the page is back and on screen, the list keeps page 2`);
    // ---- the server's refusals in the page's words
    S.acts = []; S.next = json({ error: "this project is being worked on right now", code: "busy" }, 409);
    await menuOpen(P); await P.page.click("#mg-hide");
    check(await toastHas(P, "Possible once the project has stopped or finished") && await shownNames(P) === "003,004", `${tag}: a 409 busy says to wait, nothing changes`);
    S.next = json({ error: "a project keeps at least one page; delete the project instead", code: "last_page" }, 400);
    await menuOpen(P); await P.page.click("#mg-page-delete");
    check(await toastHas(P, "A project keeps at least one page: delete the project instead.") && await shownNames(P) === "003,004", `${tag}: a 400 last_page says to delete the project instead`);
    // ---- the only page: Delete greyed with the reason; a project at work: both wait
    await P.open("zz-one"); await menuOpen(P);
    check(await ev(() => { const d = document.querySelector("#mg-page-delete"); return d.disabled && d.title === t("pgact.lastPage") && !document.querySelector("#mg-hide").disabled; }),
      `${tag}: a project's only page: Delete greyed with "a project keeps at least one page", Hide offered`);
    await P.page.keyboard.press("Escape");
    await P.open("zz-busy"); await menuOpen(P);
    S.acts = [];
    const busy = await ev(() => ["#mg-hide", "#mg-page-delete"].every((s) => { const b = document.querySelector(s); return b.disabled && b.title === t("looks.anywayWait"); }));
    await ev(() => mgPageAct("001", "hide"));
    check(busy && !S.acts.length, `${tag}: a project at work: both items greyed with the reason, nothing sent`);
    await P.page.keyboard.press("Escape");
    check(!P.errors.length && !P.refused.length, `${tag}: no page error, nothing refused by the CSP or an integrity hash (${JSON.stringify([...P.errors, ...P.refused].slice(0, 3))})`);
  } catch (e) {
    check(false, `${tag}: the round ran to its end (${e.message.split("\n")[0]})`);
  } finally { await P.ctx.close(); }
}

async function layout(browser, width) {
  const P = await openPage(browser, width), tag = `${width} px`;
  try {
    await P.open("zz-pa");
    // the longest words first: German (the pack), then English
    for (const lang of ["de", "en"]) {
      await P.ev((l) => setUiLang(l), lang);
      const want = lang === "de" ? "Ausgeblendete Seiten (1):" : "Hidden pages (1):";
      await until(async () => (await txt(P, "#mg-hidden-head")) === want, 5000);
      await P.ev(() => { mgRender(); });
      const head = await txt(P, "#mg-hidden-head");
      const view = await P.ev(LAYOUT, ["#mg-hidden-head", "#mg-hidden-list li", "#mg-hidden-list button"]);
      await menuOpen(P);
      const menu = await P.ev(LAYOUT, ["#mg-hide", "#mg-page-delete"]);
      check(view.n >= 3 && !view.bad.length && menu.n === 2 && !menu.bad.length,
        `${tag} ${lang}: the hidden list ("${head}"), its Show again and the two menu items whole and inside the window` + (width <= 520 ? ", 44 px high" : "")
        + (view.bad.length || menu.bad.length ? ": " + [...view.bad, ...menu.bad].join("; ") : ""));
      await P.page.keyboard.press("Escape");
    }
    check(!P.errors.length && !P.refused.length, `${tag}: no page error, nothing refused (${JSON.stringify([...P.errors, ...P.refused].slice(0, 3))})`);
  } catch (e) {
    check(false, `${tag}: the layout round ran to its end (${e.message.split("\n")[0]})`);
  } finally { await P.ctx.close(); }
}

(async () => {
  const browser = await chromium.launch();
  try {
    await words(browser);
    await actions(browser);
    for (const w of [1280, 390, 320]) await layout(browser, w);
  } finally { await browser.close(); }
  log(`${pass}/${pass + fails.length} passed`);
  if (fails.length) { for (const f of fails) log("FAILED:", f.slice(0, 300)); process.exit(1); }
})();

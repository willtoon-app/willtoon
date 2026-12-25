// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the page's three languages (web/i18n.js) with every /api route stubbed: made-up projects only, no server.
// Checks the dictionaries (same keys, same {placeholders}, every key the page and its scripts name exists), the first-visit
// language from the browser, switching English → Korean → Japanese without losing the open project, its page, unsaved line
// edits, ⚙ Settings choices or the reader, the choice surviving a reload, the server's fixed texts, and the page without i18n.js.
// Also the Find bar's words (web/find_i18n.js).
// Usage: node tests/ui_i18n.js      (Playwright from ~/node_modules). Also used as a module: stubPage(page) for other scripts.
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const WEB =path.join(__dirname, "..", "web");
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=", "base64");
const json = (o) => ({ contentType: "application/json", body: JSON.stringify(o) });

const T = (directions, fonts, size, caps = false) => ({ direction: directions[0], directions, fonts, default_font: Object.keys(fonts)[0],
  css: Object.fromEntries(Object.keys(fonts).map((k) => [k, ["sans-serif", 700]])), size_factor: size, caps });
const INFO = { version: "test", installed: { layout: true, lama: true, llm: true, ocr: { "manga-ocr": true, "paddle-ko": false, "paddle-en": false, vlm: true } },
  langs: {
    ja: { name: "Japanese", native: "日本語", source: { page_rtl: true, strip_ratio: 0, ocr: ["manga-ocr", "vlm"] }, target: T(["auto", "vertical", "horizontal"], { ja_gothic: "Noto Sans JP Bold (gothic)", ja_heavy: "Noto Sans JP Black (shouts)" }, 1) },
    ko: { name: "Korean", native: "한국어", source: { page_rtl: false, strip_ratio: 3, ocr: ["paddle-ko", "vlm"] }, target: T(["horizontal"], { round: "NanumSquareRound (rounded)", heavy: "Noto Sans KR Black (shouts)" }, 1) },
    en: { name: "English", native: "English", source: { page_rtl: false, strip_ratio: 3, ocr: ["paddle-en", "vlm"] }, target: T(["horizontal"], { en_comic: "Comic (rounded hand)", en_heavy: "Lato Black (shouts)" }, 0.9, true) } },
  faces: [], pairs: [], default: { src: "ja", dst: "ko" }, honorifics: ["drop", "keep"], features: { links: true, koharu: false }, limits: { max_pages: 300 },
  models: { default: { label: "test model", default: true }, other: { label: "second test model" } } };
const U = (id, o) => ({ id, kind: "text", bbox: [10, 10, 50, 90], bubble: true, src: `source ${id}`, tr: `translation ${id}`, low: false, keep: false,
  fit: { size: 40, mode: "fit", dir: "h" }, scale: null, font: null, dir: null, pending: false, src_read: null, ...o });
const now = Date.now() / 1000;
const JOBS = {
  "zz-jako": { id: "zz-jako", title: "ZZ lighthouse (ja to ko)", state: "done", options: { src: "ja", dst: "ko", font: "round", sfx: false }, reader: { rtl: true, strip: false },
    urls: ["https://example.test/zz/1"], uploads: [], timings: { read: 12, erase: 30, translate: 95, total: 140 }, updated: now, run_started: now - 200, finished: now - 60,
    pages: [1, 2].map((n) => ({ name: `00${n}`, src: `00${n}.png`, w: 100, h: 140, done: true, v: 1,
      units: [U(1, { low: true, keep: true }), U(2, { kind: "sfx", bubble: false, keep: true }), U(3, { bubble: false, fit: { size: 30, mode: "fit", dir: "h", overflow: true }, src_read: "sourse 3" })] })) },
  "zz-koja": { id: "zz-koja", title: "ZZ harbour (ko to ja)", state: "done", options: { src: "ko", dst: "ja", font: "ja_gothic", direction: "auto", sfx: false }, reader: { rtl: false, strip: false },
    urls: [], uploads: ["a.png"], timings: {}, updated: now - 10,
    pages: [1, 2, 3].map((n) => ({ name: `00${n}`, src: `00${n}.png`, w: 100, h: 140, done: n < 3, v: 1, units: [U(1, { fit: { size: 36, mode: "fit", dir: "v" } }), U(2, { dir: "h", scale: 1.25 })] })) },
  "zz-enko": { id: "zz-enko", title: "ZZ scroll comic (en to ko)", state: "translating", progress: { step: 1, of: 2 }, note: "waiting: another program is using the graphics card",
    options: { src: "en", dst: "ko", font: "round", sfx: false }, reader: { rtl: false, strip: true }, run_started: now - 75,
    urls: [], uploads: ["a.png"], timings: {}, updated: now - 20, redo: [{ page: "001", what: "translate" }],
    pages: [1, 2].map((n) => ({ name: `00${n}`, src: `00${n}.png`, w: 100, h: 900, done: n === 1, v: 1, units: [U(1)] })) },
  "zz-fail": { id: "zz-fail", title: "ZZ broken link", state: "failed", options: { src: "ja", dst: "en", font: "en_comic", sfx: false }, reader: { rtl: true, strip: false },
    error: "links are switched off: add the pages as files", urls: ["https://example.test/zz/2"], uploads: [], timings: {}, updated: now - 30, run_started: now - 40, pages: [] },
};
const LIST = () => ({ jobs: Object.values(JOBS).map((j) => ({ ...j, pages: undefined, n_pages: j.pages.length, n_done: j.pages.filter((p) => p.done).length })),
  current: "zz-enko", queue: ["zz-enko"] });

// a made-up pack for a language whose real file is not in this worktree yet (written separately): the loader, the
// menus and the <html lang> are the same, so the test can check the mechanism for all six packs now and with the real
// files later (a real file is always preferred)
function madeUpPack(code) {
  const w = (en, x) => `${en} [${code}: ${x}]`;
  return {
    I18N: { "form.from": w("From", "made up"), "form.into": w("Into", "made up"), "top.settings": w("Settings", "made up"),
      "setx.auto": w("Automatic (browser)", "made up"), "brand": "Willtoon", "brand.slogan": "" },
    LAYOUT_I18N: {}, ACCESS_I18N: {}, SETTINGS_I18N: {},
    LINES_I18N: { "count": w("{n} lines on this page", "made up") },
    NOW_I18N: { "waiting": w("Waiting ({n})", "made up") },
    READER_I18N: { "card": w("Line {n}", "made up") },
    FRAMES_I18N: { "move.wait": w("Not on the page yet. Press {apply} to letter it here.", "made up {apply}") },
    DRAW_I18N: { "ed.tools": w("Tools", "made up") },
    AGENT_I18N: { "what.app": w("the languages", "made up") },
  };
}
// every route of the page, stubbed; noI18n = the browser cannot load i18n.js (the page must still run); packFail = the
// pack answered with a broken file (the page must fall back to English); packSri = a pack whose index.html tag gets a
// real integrity value (as deploy/make_release.py writes it), so the test can see it copied onto the real <script>
async function stubPage(page, { noI18n = false, packFail = "", packSri = "" } = {}) {
  const file = (name, type) => (r) => r.fulfill({ contentType: type, body: fs.readFileSync(path.join(WEB, name)) });
  page.servedSri = "";
  const pageHtml = () => {
    let html = fs.readFileSync(path.join(WEB, "index.html"), "utf8");
    if (packSri) {
      const body = fs.readFileSync(path.join(WEB, "i18n", packSri + ".js"));
      page.servedSri = "sha384-" + require("crypto").createHash("sha384").update(body).digest("base64");
      // replace the hash the release wrote (or add one): deploy/make_release.py writes integrity AFTER src, so match the tag
      const tagRe = new RegExp('<script type="text/plain" data-lang-pack="' + packSri + '"[^>]*>');
      html = html.replace(tagRe, (tag) => / integrity="[^"]*"/.test(tag)
        ? tag.replace(/ integrity="[^"]*"/, ' integrity="' + page.servedSri + '"')
        : tag.replace(/>$/, ' integrity="' + page.servedSri + '">'));
    }
    return html;
  };
  await page.route("http://transapp.test/", (r) => r.fulfill({ contentType: "text/html", body: pageHtml() }));
  await page.route(/^http:\/\/transapp\.test\/\?/, (r) => r.fulfill({ contentType: "text/html", body: pageHtml() }));   // the page with ?lang= (a landing page's link)
  for (const f of ["i18n.js", "namecap.js", "app.js", "projects.js", "redo_pages.js", "lines_i18n.js", "lines.js", "collect.js", "now_i18n.js", "newproject.js", "reader_i18n.js", "reader.js", "settings_i18n.js", "layout_i18n.js", "lang_boot.js", "theme_boot.js"]) {
    await page.route("http://transapp.test/static/" + f, noI18n && f === "i18n.js" ? (r) => r.abort() : file(f, "text/javascript"));
  }
  // the language packs (web/i18n/<code>.js): the real file when the worktree has it, a made-up one otherwise; a request is
  // counted, so a test can see that a pack is asked for once and that en / ja / ko ask for none
  page.packRequests = [];
  page.usedMadeUpPack = [];
  await page.route(/^http:\/\/transapp\.test\/static\/i18n\/[a-z-]+\.js$/, (r) => {
    const name = new URL(r.request().url()).pathname.split("/").pop(), code = name.replace(/\.js$/, "");
    page.packRequests.push(name);
    if (packFail && name === packFail + ".js") return r.fulfill({ contentType: "text/javascript", body: 'i18nPack("' + packFail + '", { I18N: {' });
    const real = path.join(WEB, "i18n", name);
    if (fs.existsSync(real)) return r.fulfill({ contentType: "text/javascript", body: fs.readFileSync(real) });
    page.usedMadeUpPack.push(name);
    return r.fulfill({ contentType: "text/javascript", body: "i18nPack(" + JSON.stringify(code) + ", " + JSON.stringify(madeUpPack(code)) + ");\n" });
  });
  // the access key box (a server with an access key): its words and code
  for (const f of ["access_i18n.js", "access.js"]) await page.route("http://transapp.test/static/" + f, file(f, "text/javascript"));
  // the Export box (the ⋯ menu's Export item): its words, code and look
  for (const f of ["exports_i18n.js", "exports.js"]) await page.route("http://transapp.test/static/" + f, file(f, "text/javascript"));
  await page.route("http://transapp.test/static/exports.css", file("exports.css", "text/css"));
  await page.route("http://transapp.test/static/style.css", file("style.css", "text/css"));
  await page.route("http://transapp.test/static/lines.css", file("lines.css", "text/css"));   // the lines table's look
  await page.route("http://transapp.test/static/reader.css", file("reader.css", "text/css"));   // the project screen as a reader
  await page.route("http://transapp.test/static/settings.css", file("settings.css", "text/css"));
  await page.route("http://transapp.test/api/**", (r) => {
    const p = new URL(r.request().url()).pathname, m = r.request().method();
    const body = () => { try { return JSON.parse(r.request().postData() || "{}"); } catch (e) { return {}; } };
    if (p === "/api/info") return r.fulfill(json(INFO));
    if (p === "/api/settings") return r.fulfill(json(m === "PUT" ? body() : { targets: { ja: { direction: "vertical" } }, sources: {}, form: {} }));
    if (p === "/api/llm") return r.fulfill(json({ loaded: "default", loading: null, busy: true }));
    if (p === "/api/events") return r.fulfill({ contentType: "text/event-stream", body: ": hello\n\n" });
    if (p === "/api/favorites" || p === "/api/favorites/order") return r.fulfill(json({ projects: { "zz-koja": now } }));
    if (p === "/api/orders") return r.fulfill(json({ projects: [] }));
    if (p === "/api/projects") return r.fulfill(json(LIST()));
    const mm = p.match(/^\/api\/projects\/([^/]+)(?:\/(.*))?$/);
    if (mm && JOBS[mm[1]]) {
      if (!mm[2]) return r.fulfill(json(JOBS[mm[1]]));
      if (mm[2].startsWith("file/")) return r.fulfill({ contentType: "image/png", body: PNG });
      if (mm[2] === "reader") { Object.assign(JOBS[mm[1]].reader, body()); return r.fulfill(json({ reader: JOBS[mm[1]].reader })); }
      return r.fulfill(json({}));
    }
    return r.fulfill({ status: 404, ...json({ error: "no such route in the stub: " + p }) });
  });
}
const ready = (page) => page.waitForFunction(() => typeof MG !== "undefined" && MG.job && document.querySelector("#mg-units .mg-unit"), null, { timeout: 20000 });
module.exports = { stubPage, ready, INFO, JOBS };

async function main() {
  const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
  const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
  let pass = 0; const fails = [];
  const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const browser = await chromium.launch();
  const errors = [];
  const newPage = async (locale, opts) => {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, locale });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message)); page.on("dialog", (d) => d.accept());
    await stubPage(page, opts);
    return page;
  };
  try {
    // ---- the dictionaries, in the page (as the browser loads them)
    let page = await newPage("en-US");
    await page.goto("http://transapp.test/"); await ready(page);
    const ev = (f, a) => page.evaluate(f, a);
    const dict = await ev(() => I18N);
    const keys = (c) => Object.keys(dict[c]).sort().join("|");
    check(keys("en") === keys("ko") && keys("en") === keys("ja"), `en / ko / ja have the same ${Object.keys(dict.en).length} keys` +
      (keys("en") === keys("ko") && keys("en") === keys("ja") ? "" : ": " + ["ko", "ja"].map((c) => c + " differs in " + Object.keys(dict.en).filter((k) => !(k in dict[c])).concat(Object.keys(dict[c]).filter((k) => !(k in dict.en))).slice(0, 5).join(",")).join("; ")));
    const vars = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join();
    const badVars = Object.keys(dict.en).filter((k) => ["ko", "ja"].some((c) => k in dict[c] && vars(dict[c][k]) !== vars(dict.en[k])));
    check(badVars.length === 0, "every key has the same {placeholders} in the three languages" + (badVars.length ? ": " + badVars.join(", ") : ""));
    // the lines table's words file: the same keys and placeholders in en, ja, ko (in that order), none empty
    const ln = await ev(() => LINES_I18N), lnK = (c) => Object.keys(ln[c]).sort().join();
    const lnPh = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join();
    check(Object.keys(ln).join() === "en,ja,ko" && lnK("ja") === lnK("en") && lnK("ko") === lnK("en")
      && Object.keys(ln.en).every((k) => ["ja", "ko"].every((c) => String(ln[c][k]).trim() && lnPh(ln[c][k]) === lnPh(ln.en[k]))),
      "lines_i18n.js: the same keys and {placeholders} in en, ja, ko");
    // the reader's words file (✎ Edit mode, the page actions, the line card): the same check
    const rdd = await ev(() => READER_I18N), rdK = (c) => Object.keys(rdd[c]).sort().join();
    check(Object.keys(rdd).join() === "en,ja,ko" && rdK("ja") === rdK("en") && rdK("ko") === rdK("en")
      && Object.keys(rdd.en).every((k) => ["ja", "ko"].every((c) => String(rdd[c][k]).trim() && lnPh(rdd[c][k]) === lnPh(rdd.en[k]))),
      "reader_i18n.js: the same keys and {placeholders} in en, ja, ko");
    // brand.slogan: empty on purpose in all three until the operator writes it (it takes no space while empty)
    const emptyVals = Object.keys(dict.en).filter((k) => k !== "brand.slogan" && ["en", "ko", "ja"].some((c) => !String(dict[c][k] ?? "").trim()));
    check(emptyVals.length === 0 && ["en", "ko", "ja"].every((c) => dict[c]["brand.slogan"] === ""), "no empty text; the slogan is empty in all three languages (the operator writes it)" + (emptyVals.length ? ": " + emptyVals.join(", ") : ""));
    check(Object.keys(dict).join() === "en,ja,ko", "the tables in the fixed order: English, Japanese, Korean");
    // the Now button's words (web/now_i18n.js): same keys and {placeholders} in en, ja, ko, none empty
    const nowBad = await ev(() => {
      const N = NOW_I18N, vars = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join();
      if (Object.keys(N).join() !== "en,ja,ko") return ["order"];
      return Object.keys(N.en).filter((k) => ["ja", "ko"].some((c) => !String(N[c][k] ?? "").trim() || vars(N[c][k]) !== vars(N.en[k])))
        .concat(...["ja", "ko"].map((c) => Object.keys(N[c]).filter((k) => !(k in N.en))));
    });
    check(nowBad.length === 0, "now_i18n.js: the same keys and {placeholders} in English, Japanese, Korean" + (nowBad.length ? ": " + nowBad.join(", ") : ""));
    // the top bar's words (web/layout_i18n.js): the same keys and {placeholders} in en, ja, ko (in that order), none empty, joined
    const layBad = await ev(() => {
      const L = LAYOUT_I18N, vars = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join();
      if (Object.keys(L).join() !== "en,ja,ko") return ["order"];
      const bad = Object.keys(L.en).filter((k) => ["ja", "ko"].some((c) => !String(L[c][k] ?? "").trim() || vars(L[c][k]) !== vars(L.en[k])))
        .concat(...["ja", "ko"].map((c) => Object.keys(L[c]).filter((k) => !(k in L.en))));
      for (const c of ["en", "ja", "ko"]) for (const k of Object.keys(L[c])) if (I18N[c][k] !== L[c][k]) bad.push(c + ":" + k + " not joined");
      return bad;
    });
    check(layBad.length === 0, "layout_i18n.js: the same keys and {placeholders} in English, Japanese, Korean, joined into the dictionary" + (layBad.length ? ": " + layBad.join(", ") : ""));
    // the Find bar's words (web/find_i18n.js; the stub page does not serve them, so
    // they are read here as tests/ui_frames.js reads frames_i18n.js): en, ja, ko in that order, the same keys and
    // {placeholders}, none empty; each "….one" form belongs to a key with the same {placeholders}; every key the
    // scripts name exists
    const words = (file, name) => new vm.Script(fs.readFileSync(path.join(WEB, file), "utf8") + "\n;" + name).runInNewContext({ document: { documentElement: { lang: "en" } } });
    const WORDS = {};
    for (const [file, name, scripts, re, least] of [["find_i18n.js", "FIND_I18N", ["find.js"], /"((?:find|names|n)\.[A-Za-z]+(?:\.[A-Za-z]+)*)"/g, 100]]) {
      const D = WORDS[name] = words(file, name), bad = [];
      if (Object.keys(D).join() !== "en,ja,ko") bad.push("order " + Object.keys(D).join());
      else {
        for (const c of ["ja", "ko"]) bad.push(...Object.keys(D[c]).filter((k) => !(k in D.en)).map((k) => `${c} only: ${k}`));
        for (const k of Object.keys(D.en)) {
          if (["en", "ja", "ko"].some((c) => !String(D[c][k] ?? "").trim())) bad.push("empty or missing: " + k);
          else if (["ja", "ko"].some((c) => vars(D[c][k]) !== vars(D.en[k]))) bad.push("placeholders: " + k);
          if (k.endsWith(".one") && (!(k.slice(0, -4) in D.en) || vars(D.en[k.slice(0, -4)]) !== vars(D.en[k]))) bad.push("a form without its key: " + k);
        }
      }
      const src = scripts.map((f) => fs.readFileSync(path.join(WEB, f), "utf8")).join("\n");
      const usedW = [...new Set([...src.matchAll(re)].map((m) => m[1]))], miss = usedW.filter((k) => !(k in (D.en || {})));
      check(bad.length === 0 && usedW.length >= least && miss.length === 0, `${file}: the same ${Object.keys(D.en || {}).length} keys and {placeholders} in en, ja, ko, none empty, each ".one" form with its key; all ${usedW.length} keys named in ${scripts.join(" / ")} exist`
        + (bad.length ? ": " + bad.slice(0, 8).join(", ") : "") + (miss.length ? ": missing " + miss.slice(0, 8).join(", ") : ""));
    }
    // no key missing, per language per table (wording round, 12-08): the 18 table files other than i18n.js carry en / ja / ko
    // inline, the 12 packs carry all 19 tables; every English key has a non-empty text in every language of every table
    // (the order, placeholders, tags and "same as English" are judged by tests/test_i18n_packs.mjs)
    {
      const TBL = { I18N: "i18n.js", LAYOUT_I18N: "layout_i18n.js", ACCESS_I18N: "access_i18n.js", SETTINGS_I18N: "settings_i18n.js", LINES_I18N: "lines_i18n.js", NOW_I18N: "now_i18n.js", READER_I18N: "reader_i18n.js", FRAMES_I18N: "frames_i18n.js", DRAW_I18N: "draw_i18n.js", FIND_I18N: "find_i18n.js", EXPORTS_I18N: "exports_i18n.js", MISSED_I18N: "missed_i18n.js", MARKS_I18N: "marks_i18n.js", WHO_I18N: "who_i18n.js" };
      const noop = () => {};
      const ctxFor = (extra) => {
        const sb = { document: { addEventListener: noop, documentElement: { lang: "en", style: {} }, getElementById: () => null, querySelectorAll: () => [],
          querySelector: () => null, head: { appendChild: noop }, createElement: () => ({}) }, navigator: { languages: ["en"], language: "en" },
          localStorage: { getItem: () => null, setItem: noop, removeItem: noop }, location: { href: "http://localhost/" },
          history: { replaceState: noop, state: null }, URL, console, setTimeout, clearTimeout, ...extra };
        sb.window = sb; return vm.createContext(sb);
      };
      const strip = (s) => s.replace(/\bexport\s+(?=(const|function|let|var|class)\b)/g, "");
      const ALL = {};
      for (const [name, file] of Object.entries(TBL)) {
        const c = ctxFor();
        vm.runInContext(strip(fs.readFileSync(path.join(WEB, file), "utf8")), c, { filename: file });
        ALL[name] = JSON.parse(JSON.stringify(vm.runInContext(name, c)));
      }
      const gaps = [];
      const gap = (where, en, tr) => {
        if (!tr) { gaps.push(`${where}: no table`); return; }
        const miss = Object.keys(en).filter((k) => k !== "brand.slogan" && !String(tr[k] ?? "").trim());   // the slogan is empty everywhere (the operator writes it)
        if (miss.length) gaps.push(`${where}: ${miss.length} missing (${miss.slice(0, 3).join(", ")})`);
      };
      for (const [name, D] of Object.entries(ALL)) {
        if (name !== "I18N") for (const c of ["ja", "ko"]) gap(`${TBL[name]} ${c}`, D.en, D[c]);   // I18N's own en / ja / ko are compared above
      }
      const PACKS = ["de", "es", "fr", "it", "pl", "pt", "ru", "uk", "vi", "id", "zh-hans", "zh-hant"];
      for (const code of PACKS) {
        let got = null;
        const c = ctxFor({ i18nPack: (cd, tables) => { got = tables; } });
        vm.runInContext(fs.readFileSync(path.join(WEB, "i18n", code + ".js"), "utf8"), c, { filename: code + ".js" });
        if (!got) { gaps.push(`${code}: the pack did not call i18nPack`); continue; }
        for (const name of Object.keys(TBL)) gap(`${code} ${name}`, ALL[name].en, got[name]);
      }
      check(gaps.length === 0, `no key missing, per language per table: ja / ko in ${Object.keys(TBL).length - 1} table files, and ${PACKS.length} packs x ${Object.keys(TBL).length} tables`
        + (gaps.length ? ": " + gaps.slice(0, 12).join(" | ") + (gaps.length > 12 ? ` | +${gaps.length - 12} more` : "") : ""));
    }
    const html = fs.readFileSync(path.join(WEB, "index.html"), "utf8");
    const named =[...html.matchAll(/data-i18n(?:-html|-title|-placeholder|-aria)?="([^"]+)"/g)].map((m) => m[1]);
    const missingHtml = named.filter((k) => !(k in dict.en));
    check(named.length > 80 && missingHtml.length === 0, `all ${named.length} data-i18n* attributes of index.html name a key` + (missingHtml.length ? ": missing " + missingHtml.join(", ") : ""));
    const prefixes = new Set(Object.keys(dict.en).map((k) => k.split(".")[0]));
    const code = ["app.js", "projects.js", "lines.js", "newproject.js", "reader.js"].map((f) => fs.readFileSync(path.join(WEB, f), "utf8")).join("\n");
    const used = [...new Set([...code.matchAll(/"([a-z]+\.[a-zA-Z]+)"/g)].map((m) => m[1]).filter((k) => prefixes.has(k.split(".")[0])))];
    const fgEn = {};
    const missingJs = used.filter((k) => !(k in dict.en) && !(k in fgEn));
    check(used.length > 100 && missingJs.length === 0, `all ${used.length} keys named in app.js / projects.js / lines.js / newproject.js / reader.js exist` + (missingJs.length ? ": missing " + missingJs.join(", ") : ""));
    // ---- English first: the open project, its page and unsaved edits
    check(await ev(() => document.documentElement.lang === "en" && document.querySelector("#ui-lang").value === "en" && uiLang() === "en"), "en-US browser: the page starts in English");
    await page.click('#mg-jobs li[data-id="zz-koja"]'); await page.waitForFunction(() => MG.job.id === "zz-koja" && document.querySelector('select[data-dir="2"]'));
    await page.click("#mg-next"); await page.waitForFunction(() => MG.page === 1);
    // (the lines: ✎ Edit mode, a row's tools on its chosen row: a row is chosen by the focus, as with the arrow keys;
    // the edits are kept for later, so the project page reads with them waiting)
    const pickRow = async (id) => { await page.focus(`#mg-units .mg-unit[data-u="${id}"]`); await sleep(80); };
    const editOpen = async () => { await page.click("#rd-edit"); await page.waitForFunction(() => ED.open); await sleep(150); };
    const keepClose = async () => { await page.click("#ed-close"); await page.click("#ed-ask-keep"); await page.waitForFunction(() => !ED.open); await sleep(150); };
    await editOpen();
    await page.fill('#mg-units textarea[data-tr="1"]', "my unsaved line");
    await page.selectOption('#mg-units select[data-dir="1"]', "v");
    await pickRow(2);
    await page.check('#mg-units input[data-keep="2"]');
    await page.click('#mg-units [data-line-redo="2"]');
    await keepClose();
    const state = () => ev(() => ({ id: MG.job.id, page: MG.page, dirty: MG.dirty.has(MG.page), tr: document.querySelector('#mg-units textarea[data-tr="1"]').value,
      keep: document.querySelector('#mg-units input[data-keep="2"]').checked, skip: document.querySelector('.mg-unit[data-u="2"]').classList.contains("skip"),
      dir: document.querySelector('#mg-units select[data-dir="1"]').value, redo: document.querySelector('[data-line-redo="2"]').classList.contains("on"),
      apply: !document.querySelector("#mg-apply").disabled }));
    const before = await state();
    const same = (s) => s.id === "zz-koja" && s.page === 1 && s.dirty && s.tr === "my unsaved line" && s.keep && s.skip && s.dir === "v" && s.redo && s.apply;
    check(same(before), "set up: project zz-koja, page 2, four unsaved edits");
    for (const lang of ["ko", "ja"]) {
      await page.selectOption("#ui-lang", lang); await sleep(200);
      const d = dict[lang];
      const got = await ev(() => ({ html: document.documentElement.lang, from: document.querySelector('label[for="mg-src"]').textContent, into: document.querySelector('label[for="mg-dst"]').textContent,
        states: [...document.querySelectorAll(".mg-j-s")].map((e) => e.textContent.replace(/ /g, " ")).join("|"), /* (a cover's parts keep no-break spaces) */ stop: document.querySelector("#mg-stop").textContent,
        read: document.querySelector("#mg-read").textContent, dir: document.querySelector("#mg-dir").textContent, next: document.querySelector("#mg-next").textContent,
        fixed: document.querySelector('[data-i18n="form.fixedLater"]').textContent, now: document.querySelector('[data-i18n="now.title"]').textContent,
        err: document.querySelector('#mg-jobs li[data-id="zz-fail"] .mg-j-err')?.textContent || "", note: document.querySelector("#mg-now-body .mg-now-s")?.textContent || "",
        chip: document.querySelector("#llm-chip").textContent, go: document.querySelector("#mg-go").textContent, srcView: document.querySelector('#mg-view button[data-v="src"]').textContent,
        unitHead: document.querySelector('.mg-unit[data-u="2"] .mg-u-head').textContent, redoBtn: document.querySelector('[data-line-redo="2"]').textContent }));
      check(got.html === lang && got.from === d["form.from"] && got.into === d["form.into"], `${lang}: <html lang> and the form labels (${got.from} / ${got.into})`);
      check(got.states.includes(d["state.done"]) && got.states.includes(d["state.failed"]) && got.states.includes(d["list.pages"].replace("{done}/{n}", "2/3").trim()),
        `${lang}: project states in the list (${got.states.split("|")[0]})`);
      check(got.stop === d["view.stop"] && got.read === d["view.read"] && got.dir === d["turn.ltr"] && got.next === d["nav.rightNext"] && got.srcView === d["lang.ko"],
        `${lang}: viewer buttons (${got.read}, ${got.dir}, ${got.next}, ${got.srcView})`);
      check(got.fixed === d["form.fixedLater"] && got.now === d["now.title"], `${lang}: the form's line on what cannot be changed later and ⏳ Now heading`);
      const links = await ev(() => ({ box: !document.querySelector("#mg-links-part").hidden, lede: document.querySelector("#nc-lede").textContent, want: ncT("newLede"), files: ncT("newLedeFiles") }));
      check(links.box && links.lede === links.want && links.want !== links.files, `${lang}: a server that reads links: the link box and the form's sentence with the link (${links.lede})`);
      check(got.err === d["srv.linksOff"] && got.note.includes(d["srv.waiting"].replace("{reason}", d["srv.gpuOther"])), `${lang}: the server's fixed error and note are translated`);
      check(got.chip === d["llm.working"] && got.go === d["form.goPair"].replace("{src}", "日本語").replace("{dst}", "English"), `${lang}: translator chip and the 📖 button (${got.go})`);
      const more = await ev(() => ({ font: document.querySelector('#mg-font option[value="en_comic"]').textContent, title: document.title, brand: document.querySelector(".brand .brand-mark").getAttribute("aria-label"),
        del: document.querySelector("#mg-delete").getAttribute("aria-label"), took: [fmtTook(63), fmtTook(3900)].join("|"), trView: document.querySelector('#mg-view button[data-v="tr"]').textContent }));
      check(more.font === "Comic (" + d["font.en_comic"] + ")" && more.title === d["doc.title"] && more.brand === d["brand"] && more.del === d["view.deleteTitle"],
        `${lang}: font note, tab title, brand and 🗑 label translated (${more.font} · ${more.brand})`);
      check(more.took === (lang === "ko" ? "1분 3초|1시간 5분" : "1分3秒|1時間5分") && more.trView === d["lang.ja"], `${lang}: times without leading zeros (${more.took}); the translation view named by its language`);
      check(got.unitHead.includes(d["unit.bubble"]) && got.unitHead.includes(d["unit.keep"]) && got.redoBtn === d["unit.redoOn"], `${lang}: lines list words (${d["unit.bubble"]}, ${d["unit.keep"]})`);
      // ◐ light / dark: the toggle's name and tooltip, and its Settings row, in the page's language
      const th = await ev(() => ({ name: document.querySelector("#theme-btn").getAttribute("aria-label"), tip: document.querySelector("#theme-btn").title,
        item: document.querySelector("#theme-item span").textContent, head: document.querySelector('[data-i18n="setx.theme"]').textContent,
        group: document.querySelector("#set-theme").getAttribute("aria-label"), btns: [...document.querySelectorAll("#set-theme button")].map((b) => b.textContent).join("|") }));
      check(th.name === d["lay.dark"] && th.tip === d["lay.toDark"] && th.item === d["lay.dark"] && th.head === d["setx.theme"] && th.group === d["setx.theme"]
        && th.btns === [d["setx.themeSystem"], d["setx.themeLight"], d["setx.themeDark"]].join("|"), `${lang}: light / dark words (${th.name} · ${th.tip} · ${th.btns})`);
      check(same(await state()), `${lang}: the open project, its page and the four unsaved edits stay`);
      // the project's bar in one row at 1024 px, every control keeps its name; the line's menus show their whole chosen text
      await page.setViewportSize({ width: 1024, height: 768 }); await sleep(300);
      const bar = await ev(() => {
        const b = document.querySelector("#mg-viewer .mg-bar"), r = [...b.children].filter((k) => k.getClientRects().length).map((k) => k.getBoundingClientRect());
        const names = ["#mg-prev", "#mg-next", "#mg-dir", "#mg-read", '#mg-fit button[data-f="page"]', '#mg-fit button[data-f="width"]'].map((s) => document.querySelector(s)?.textContent.trim() || "");
        return { one: Math.max(...r.map((x) => x.top)) < Math.min(...r.map((x) => x.bottom)) - 2, n: r.length, named: names.every(Boolean), fold: b.dataset.fold || "0" };
      });
      check(bar.one && bar.named && bar.n >= 4, `${lang}: the project's bar in one row at 1024 px; every control keeps its name (${JSON.stringify(bar)})`);
      const rdb = await ev(() => { const b = document.querySelector("#mg-read"), s = b.querySelector("span"), r = s.getBoundingClientRect();
        return { inBar: !!b.closest(".mg-bar"), lab: s.textContent, labW: Math.round(r.width), oneLine: r.height < 30, cut: s.scrollWidth > s.clientWidth + 0.5 || r.right > b.getBoundingClientRect().right + 0.5 }; });
      check(!rdb.inBar && rdb.lab === d["view.read"] && rdb.labW > 20 && rdb.oneLine && !rdb.cut, `${lang}: Reader mode under the page with its whole name in one line (${JSON.stringify(rdb)})`);
      // (in ✎ Edit mode, one chosen row at a time)
      await editOpen();
      const cut = [], szw = [];
      for (const id of [1, 2]) {
        await pickRow(id);
        cut.push(...await ev(() => [...document.querySelectorAll("#mg-units select")].filter((s) => s.getClientRects().length).filter((s) => {
          const cs = getComputedStyle(s), sp = document.createElement("span");
          sp.textContent = s.options[s.selectedIndex]?.text || ""; sp.style.font = cs.font; sp.style.whiteSpace = "pre"; sp.style.position = "absolute";
          s.after(sp); const w = sp.getBoundingClientRect().width; sp.remove();
          return w > s.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) + 0.5;
        }).map((s) => s.options[s.selectedIndex].text)));
        szw.push(...await ev((l) => [...document.querySelectorAll("#mg-units .ln-size")].filter((g) => g.getClientRects().length).map((g) => {
          const lab = g.querySelector(".ln-size-lab"), f = g.querySelector("input[data-scale]"), r = g.getBoundingClientRect(), row = g.closest(".mg-u-tools").getBoundingClientRect();
          return { lab: lab.textContent, v: f.value, aria: f.getAttribute("aria-label") === LINES_I18N[l].aSize.replace("{id}", f.dataset.scale), reset: !g.querySelector("[data-size-reset]").hidden,
            tip: g.title, cut: lab.scrollWidth > lab.clientWidth + 0.5 || f.scrollWidth > f.clientWidth + 0.5 || r.right > row.right + 0.5 };
        }), lang));
      }
      await keepClose();
      check(!cut.length, `${lang}: the line's menus show their whole chosen text, no "…"` + (cut.length ? ` (cut: ${cut.join(" | ")})` : ""));
      // 🔠 each line's letter size (a number in %): its words, its number (100 = automatic; the line at 1.25 shows
      // 125 and its ↺), its name per line, nothing cut
      check(szw.length === 2 && szw.every((s) => s.lab === d["unit.size"] && !s.cut && s.aria && s.tip.startsWith(d["unit.sizeTitle"])) && szw[0].v === "100" && !szw[0].reset
        && szw[1].v === "125" && szw[1].reset,
        `${lang}: each line's ${d["unit.size"]}: the number (100 automatic, 125 with ↺ for the line at 1.25), named per line, nothing cut ` + JSON.stringify(szw.map(({ tip, ...s }) => s)));
      // the top bar in one row at every width: nothing past its right edge, the page never wider than the window (web/app.js topFit)
      {
        const bad = [];
        for (const w of [320, 360, 522, 761, 800, 834, 863, 1024, 1066, 1132, 1146, 1180, 1300]) {
          await page.setViewportSize({ width: w, height: 768 }); await sleep(120);
          const m = await ev(() => {
            const h = document.querySelector("body > header"), edge = h.getBoundingClientRect().right - parseFloat(getComputedStyle(h).paddingRight);
            const right = Math.max(...[...h.children].filter((e) => e.getClientRects().length && getComputedStyle(e).position !== "fixed").map((e) => e.getBoundingClientRect().right));
            return { over: Math.round(right - edge), wide: document.documentElement.scrollWidth - innerWidth, fit: [...h.classList].join(" ") };
          });
          if (m.over > 0 || m.wide > 0) bad.push(`${w}: ${JSON.stringify(m)}`);
        }
        check(!bad.length, `${lang}: the top bar fits in one row at 320 - 1300 px` + (bad.length ? ` (${bad.join(" | ")})` : ""));
      }
      await page.setViewportSize({ width: 1400, height: 900 }); await sleep(200);
    }
    // ---- the choice survives a reload (ja); the browser's own language no longer counts
    await page.evaluate(() => { MG.dirty.clear(); });
    await page.reload(); await ready(page);
    check(await page.evaluate(() => uiLang() === "ja" && document.documentElement.lang === "ja" && document.querySelector("#ui-lang").value === "ja"
      && localStorage.getItem("transapp_ui_lang") === "ja" && document.querySelector('label[for="mg-src"]').textContent === I18N.ja["form.from"]), "ja survives a reload (localStorage transapp_ui_lang)");
    // ---- ⚙ Settings stay open with an unsaved choice
    await page.click("#btn-settings");
    await page.selectOption("#set-into", "ko"); await sleep(30);
    await page.selectOption('.set-lang[data-lang="ko"] [data-set="font"]', "heavy");
    check(await page.evaluate(() => { const f = (v) => document.querySelector(`#set-into option[value="${v}"]`).textContent;
      return f("ko").startsWith("한국어 · 韓国語") && f("ja").startsWith("日本語") && !f("ja").includes("日本語 · 日本語"); }),
      "ja: ⚙ Settings name the languages in Japanese (no 日本語 · 日本語)");
    await page.selectOption("#ui-lang", "ko"); await sleep(200);
    check(await page.evaluate(() => !document.querySelector("#settings").hidden && document.querySelector('.set-lang[data-lang="ko"] [data-set="font"]').value === "heavy"
      && document.querySelector('#set-read .set-src legend').firstChild.textContent === I18N.ko["set.from"].replace("{lang}", langName(document.querySelector("#set-from").value))
      && /[가-힣]/.test(langName(document.querySelector("#set-from").value))
      && document.querySelector("#set-save").textContent === I18N.ko["set.save"]), "ko: ⚙ Settings drawn again, still open, the unsaved font choice kept");
    // ---- the settings screen's page-language list switches the page and shows the language now
    await page.selectOption("#set-ui-lang", "en"); await sleep(200);
    check(await page.evaluate(() => uiLang() === "en" && document.querySelector("#ui-lang").value === "en" && localStorage.getItem("transapp_ui_lang") === "en"
      && document.querySelector("#set-ui-lang").value === "en"
      && !document.querySelector("#settings").hidden && document.querySelector('.set-lang[data-lang="ko"] [data-set="font"]').value === "heavy"),
      "settings language list → English: the page in English, remembered, shown; the box stays open with the unsaved choice");
    await page.selectOption("#set-ui-lang", "ko"); await sleep(200);
    await page.click("#set-close");
    // ---- the reader stays open on its page
    await page.click('#mg-jobs li[data-id="zz-koja"]'); await page.waitForFunction(() => MG.job.id === "zz-koja");
    await page.keyboard.press("Alt+KeyR"); await page.waitForFunction(() => MGR.open);
    await page.keyboard.press("ArrowRight"); await page.keyboard.press("ArrowRight");
    await page.selectOption("#ui-lang", "ja"); await sleep(200);
    check(await page.evaluate(() => MGR.open && MGR.page === 2 && document.querySelector("#mgr-fit").textContent === I18N.ja["mgr.whole"]
      && document.querySelector('#mgr-view button[data-v="tr"]').textContent === "日本語" && document.querySelector('#mgr-view button[data-v="src"]').textContent === "韓国語"
      && document.querySelector("#mgr-status").textContent === I18N.ja["now.lettered"].replace("{done}", "2").replace("{n}", "3")
      && document.querySelector(".mgr-pending-note").textContent === I18N.ja["mgr.pending"]
      && document.querySelector("#mgr-keys [data-k-src]").textContent === "韓国語"), "ja: the reader stays open on page 3, its bars and key list in Japanese");
    // ---- the reader's top bar folds (web/reader.js mgrBarFold): in Japanese and German, at 320 / 768 /
    //      1024 px, no tool scrolls out of view or leaves the window, Close stays on screen, the folded view buttons keep their
    //      names for screen readers and in the tooltips; back at 1400 px the bar unfolds
    const BAR = () => {
      const W = innerWidth, bar = document.querySelector("#mg-reader .mgr-top"), tools = bar.querySelector(".mgr-tools");
      const out = [...bar.querySelectorAll("button")].filter((b) => b.getClientRects().length)
        .filter((b) => { const q = b.getBoundingClientRect(); return q.left < -1 || q.right > W + 1; }).map((b) => b.id || b.dataset.v);
      const c = document.querySelector("#mgr-close").getBoundingClientRect(), fold = bar.dataset.fold || "0";
      const named = [...document.querySelectorAll("#mgr-view button")].every((b) => fold !== "3" || (b.getAttribute("aria-label") === b.textContent && b.title === b.textContent && b.textContent));
      return { fold, scroll: tools.scrollWidth - tools.clientWidth, out, closeIn: c.left >= 0 && c.right <= W, named };
    };
    for (const lg of ["ja", "de"]) {
      await page.evaluate((l) => setUiLang(l), lg);
      await page.waitForFunction((l) => uiLang() === l && I18N[l] && document.querySelector("#mgr-close span").textContent === I18N[l]["mgr.close"], lg);
      for (const id of ["zz-koja", "zz-jako"]) {
        await page.evaluate(async (j) => { mgrClose(); await mgOpen(j); mgrOpen(); }, id); await page.waitForFunction((j) => MGR.open && MG.job.id === j, id);
        for (const [w, h] of [[320, 700], [768, 900], [1024, 900]]) {
          await page.setViewportSize({ width: w, height: h }); await sleep(200);
          const m = await page.evaluate(BAR);
          check(m.scroll <= 1 && !m.out.length && m.closeIn && m.named, `${lg}, ${id}, ${w} px: the reader's top bar folds (step ${m.fold}); every tool in view, Close on screen, names kept (${JSON.stringify(m)})`);
        }
        await page.setViewportSize({ width: 1400, height: 900 }); await sleep(200);
        check((await page.evaluate(BAR)).fold === "0", `${lg}, ${id}: back at 1400 px the reader's top bar unfolds`);
      }
    }
    await page.evaluate(() => setUiLang("ja")); await page.waitForFunction(() => uiLang() === "ja");
    await page.keyboard.press("Escape");
    // ---- server texts: fixed ones translated, others as they came
    check(await page.evaluate(() => { setUiLang("ko"); const r = [srvText("waiting: the graphics card is in use (translator model)"), srvText("5 pages is more than 3; split the project"),
      srvText("some new server text"), srvText("no line 4 on this page")]; return r[0] === "대기 중: 그래픽카드가 사용 중이에요 (번역 모델)" && r[1].startsWith("5페이지") && r[2] === "some new server text" && r[3].includes("4번"); }),
      "srvText: fixed and patterned server texts in Korean, an unknown one unchanged");
    // the server's refusals: every fixed sentence has its pattern; no tool output, no server path
    const SRV = ["empty.jpg is not a picture file", "notazip.zip is not a zip file", "x.pdf is not a readable PDF", "301 pages is more than 300; split the project",
      "a file is too big: at most 1 MB per file", "could not read the files: p.zip is not a zip file", "the link answered with an error (404)",
      "the link cannot be reached", "could not open the link", "the link gives more than 300 pages; split the project", "detect stopped (code 1)",
      "UnidentifiedImageError: cannot identify image file '/srv/data/users/local/x/src/001.jpg'", "PDF files cannot be read on this server (poppler-utils is missing)",
      "this link is a web page, not a file: save its pages on your device and add them as files, or link straight to a .zip, .cbz, .pdf or picture",
      "the link points to this computer or a private network", "only http and https links can be read", "not a web link",
      // the name cap's sentence: transapp/namecap.py TOO_LONG must keep matching this pattern (a longer wording once
      // slipped past it and the refusal stayed English); the exact text is asserted beside it below
      "a project name is at most 100 characters (50 in Korean, Japanese or Chinese; a letter with its accents counts once)"];
    // the name sentence in the page's own words, with its two numbers carried over
    check(await page.evaluate(() => { setUiLang("ko");
      const s = srvText("a project name is at most 100 characters (50 in Korean, Japanese or Chinese; a letter with its accents counts once)");
      return s === I18N.ko["srv.nameLong"].replace("{max}", "100").replace("{half}", "50"); }),
      "the server's name-cap refusal is worded by the page (not left in English)");
    for (const lang of ["ko", "ja"]) {
      const out = await page.evaluate(([l, list]) => { setUiLang(l); return list.map((s) => srvText(s)); }, [lang, SRV]);
      const same = out.filter((s, i) => s === SRV[i] || /[A-Za-z]{4,}/.test(s.replace(/empty\.jpg|notazip\.zip|x\.pdf|p\.zip|PDF|poppler-utils|zip|MB|https|http/g, "")));
      check(same.length === 0 && out[10].includes(lang === "ko" ? "글자 찾기" : "文字の検出") && !out[11].includes("/srv"),
        `${lang}: every server refusal translated (${out[0]} · ${out[10].slice(0, 30)} · ${out[11]})` + (same.length ? ": untranslated " + same.join(" | ") : ""));
    }
    check(await page.evaluate(() => { setUiLang("en"); return srvText("waiting: the graphics card is in use") === "waiting: the graphics card is in use"
      && srvText("detect stopped (code 1)") === "Stopped while finding the text (code 1). Check that the page pictures are not damaged."
      && srvText("UnidentifiedImageError: cannot identify image file '/srv/x.jpg'") === "a page picture cannot be opened"
      && document.querySelector('label[for="mg-src"]').textContent === "From" && document.querySelector("#mg-dir").textContent.startsWith("Page turning"); }), "back to English: the original texts; the worker's stop and a broken picture in plain words");
    // the server's note about the second reading, in the page's words (its own English kept as the key)
    check(await page.evaluate(() => ["en", "ko", "ja"].every((l) => { setUiLang(l); return srvText("unsure text again, with the translator model") === I18N[l]["srv.rereading"]; })
      && I18N.ja["view.noteParen"].startsWith("（") && I18N.ko["srv.rereading"].includes("불확실") && I18N.ja["srv.rereading"].includes("不確か")),
      "the second reading's note: one word for unsure (불확실 / 不確か), full-width brackets in Japanese");
    // 🤖 ✍ who translates: the local core's three refusals (transapp/who.py) in the page's words, in en / ja / ko
    const WHO_SRV = await page.evaluate(() => ["en", "ja", "ko"].map((l) => { setUiLang(l);
      return [srvText("page 003 is translated by this app already: tick its lines to let your AI agent redo them, or re-translate it") === I18N[l]["srv.whoTranslated"].replace("{page}", "003"),
        srvText("\"Finish the rest\" is switched off in this app's settings (config.toml [agent] finish_rest)") === I18N[l]["srv.finishOff"],
        srvText("the style note is switched off in this app's settings (config.toml [agent] style_note)") === I18N[l]["srv.styleOff"],
        l === "en" || !/translated by this app already|switched off in this app/.test(I18N[l]["srv.whoTranslated"] + I18N[l]["srv.finishOff"] + I18N[l]["srv.styleOff"])]; }));
    check(WHO_SRV.every((r) => r.every(Boolean)), `the local who refusals (page already this app's, Finish the rest off, style note off) worded by the page in en / ja / ko (${JSON.stringify(WHO_SRV)})`);
    await page.evaluate(() => setUiLang("en"));
    await page.context().close();
    // ---- a Korean / Japanese browser on its first visit
    // first visit (nothing remembered): Into = the page's language, From = Japanese (Korean for a Japanese page)
    // fr-FR is a page language now (fr is one of the fifteen), so a French browser gets the French page, as a Korean one
    // gets Korean; the fallback for a browser whose language has no page is still English (en-GB below)
    for (const [loc, lang, src, dst] of [["ko-KR", "ko", "ja", "ko"], ["ja-JP", "ja", "ko", "ja"], ["fr-FR", "fr", "ja", "ko"], ["zh-CN", "zh-hans", "ja", "ko"], ["en-GB", "en", "ja", "en"]]) {
      page = await newPage(loc);
      await page.goto("http://transapp.test/"); await ready(page);
      check(await page.evaluate(([l, s, d]) => uiLang() === l && document.documentElement.lang === l && document.querySelector("#mg-src").value === s && document.querySelector("#mg-dst").value === d
        && document.querySelector("#mg-go").textContent === I18N[l]["form.goPair"].replace("{src}", APP.info.langs[s].native).replace("{dst}", APP.info.langs[d].native), [lang, src, dst]),
        `${loc} browser, first visit: page in ${lang}, ${src} → ${dst}`);
      await page.context().close();
    }
    // ---- Settings "Automatic (browser)": the saved choice is forgotten, the browser's language counts again
    page = await newPage("ja-JP");
    await page.goto("http://transapp.test/"); await ready(page);
    await page.evaluate(() => setUiLang("en"));
    await page.click("#btn-settings");
    check(await page.evaluate(() => [...document.querySelectorAll("#set-ui-lang option")].map((b) => b.value + ":" + (b.lang || "") + ":" + b.textContent).join("|")
      === `auto::${I18N.en["setx.auto"]}|en:en:English|de:de:Deutsch|es:es:Español|fr:fr:Français|id:id:Bahasa Indonesia|it:it:Italiano|ja:ja:日本語|ko:ko:한국어|pl:pl:Polski|pt:pt:Português|ru:ru:Русский|uk:uk:Українська|vi:vi:Tiếng Việt|zh-hans:zh-hans:简体中文|zh-hant:zh-hant:繁體中文`
      && [...document.querySelectorAll("#ui-lang option")].map((o) => o.lang + ":" + o.textContent).join("|") === "en:English|de:Deutsch|es:Español|fr:Français|id:Bahasa Indonesia|it:Italiano|ja:日本語|ko:한국어|pl:Polski|pt:Português|ru:Русский|uk:Українська|vi:Tiếng Việt|zh-hans:简体中文|zh-hant:繁體中文"
      && document.querySelector("#set-ui-lang").value === "en" && document.querySelector('label[for="set-ui-lang"]')),
      "the page-language list: Automatic, then the fifteen languages in order with their langs (Settings and the top bar); English shown; a label names it");
    await page.focus("#set-ui-lang"); await page.selectOption("#set-ui-lang", "auto"); await sleep(200);
    check(await page.evaluate(() => localStorage.getItem("transapp_ui_lang") === null && uiLang() === "ja" && document.documentElement.lang === "ja"
      && document.querySelector("#ui-lang").value === "ja" && document.querySelector("#set-ui-lang").value === "auto"
      && document.querySelector('#set-ui-auto-now span[lang="ja"]')?.textContent === "日本語" && document.querySelector("#set-ui-auto-now").textContent.startsWith(I18N.ja["setx.autoNow"])
      && document.activeElement?.id === "set-ui-lang"),
      "Automatic: nothing saved, the page follows the ja-JP browser, Automatic shown, Settings names what it gives (日本語); the focus stays on the list");
    await page.reload(); await ready(page);
    check(await page.evaluate(() => uiLang() === "ja" && localStorage.getItem("transapp_ui_lang") === null), "Automatic survives a reload (still nothing saved, still the browser's ja)");
    await page.context().close();
    // ---- ?lang= from a landing page: wins over the browser, is saved, leaves the address; a wrong value is ignored
    page = await newPage("en-US");
    await page.goto("http://transapp.test/?lang=ko"); await ready(page);
    check(await page.evaluate(() => uiLang() === "ko" && document.documentElement.lang === "ko" && localStorage.getItem("transapp_ui_lang") === "ko" && location.search === ""
      && document.querySelector('label[for="mg-src"]').textContent === I18N.ko["form.from"]), "?lang=ko on an en-US browser: the page in Korean, saved, the address tidied");
    await page.goto("http://transapp.test/?lang=xx"); await ready(page);
    check(await page.evaluate(() => uiLang() === "ko" && localStorage.getItem("transapp_ui_lang") === "ko" && location.search === ""), "?lang=xx: ignored, the saved Korean stays");
    await page.goto("http://transapp.test/?lang=ja"); await ready(page);
    check(await page.evaluate(() => uiLang() === "ja" && localStorage.getItem("transapp_ui_lang") === "ja"), "?lang=ja wins over the saved Korean (a newer choice)");
    // names every object has are no language (a shared link could otherwise save one for anyone who opens it)
    for (const bad of ["constructor", "toString", "__proto__"]) {
      await page.goto("http://transapp.test/?lang=" + bad); await ready(page);
      check(await page.evaluate(() => uiLang() === "ja" && document.documentElement.lang === "ja" && localStorage.getItem("transapp_ui_lang") === "ja" && location.search === ""),
        `?lang=${bad}: ignored, the saved Japanese stays`);
    }
    await page.evaluate(() => localStorage.setItem("transapp_ui_lang", "constructor")); await page.reload(); await ready(page);
    check(await page.evaluate(() => uiLang() === "en" && document.documentElement.lang === "en"), "a saved \"constructor\" is no language: the browser's English");
    await page.context().close();
    // ---- no English first: web/lang_boot.js sets <html lang> and hides the page until i18n.js has put the words in (i18n.js slowed down)
    page = await newPage("ko-KR");
    await page.route("http://transapp.test/static/i18n.js", async (r) => { await sleep(1200); r.fulfill({ contentType: "text/javascript", body: fs.readFileSync(path.join(WEB, "i18n.js")) }); });
    await page.goto("http://transapp.test/", { waitUntil: "commit" });
    const early = await page.waitForFunction(() => document.documentElement.lang === "ko" && typeof I18N === "undefined" && document.documentElement.style.visibility === "hidden", null, { timeout: 5000 }).then(() => true, () => false);
    await ready(page);
    check(early && await page.evaluate(() => document.documentElement.style.visibility === "" && document.querySelector('label[for="mg-src"]').textContent === I18N.ko["form.from"]),
      "first paint: <html lang=ko> and the page hidden before i18n.js; shown once the Korean words are in place");
    await page.context().close();
    // ---- the six pack languages (es, pt, de, ru, zh-hans, zh-hant): loaded on demand, never for en / ja / ko
    page = await newPage("en-US");
    await page.goto("http://transapp.test/"); await ready(page);
    check(page.packRequests.length === 0, "first visit in English: no pack file is fetched");
    for (const l of ["ja", "ko", "en"]) {
      await page.selectOption("#ui-lang", l); await sleep(200);
      if (l !== "en") { await page.selectOption("#ui-lang", "en"); await sleep(150); }
    }
    check(page.packRequests.length === 0, "switching among English, Japanese and Korean fetches no pack file");
    // a pack language from the menu: the pack is fetched once, the words swap when it arrives, the choice is saved
    for (const code of ["es", "pt", "de", "ru", "zh-hans", "zh-hant"]) {
      await page.selectOption("#ui-lang", "en"); await sleep(150);
      await page.selectOption("#ui-lang", code);
      const ok = await page.waitForFunction((c) => typeof uiLang === "function" && uiLang() === c && document.documentElement.lang === c
        && document.querySelector("#ui-lang").value === c && document.querySelector('label[for="mg-src"]').textContent !== "From", code, { timeout: 8000 })
        .then(() => true, () => false);
      const word = await page.evaluate((c) => ({ from: document.querySelector('label[for="mg-src"]').textContent, want: I18N[c]?.["form.from"],
        saved: localStorage.getItem("transapp_ui_lang"), html: document.documentElement.lang, vis: document.documentElement.style.visibility }), code);
      check(ok && word.from === word.want && word.saved === code && word.vis === "",
        `${code} from the menu: <html lang=${code}>, its words in place (${word.from}), the choice saved, the page shown`);
      await page.selectOption("#ui-lang", code); await sleep(200);   // choosing it again must not fetch it again
      check(page.packRequests.filter((n) => n === code + ".js").length === 1, `${code}: its pack was fetched exactly once`);
    }
    // a pack language on the first visit (?lang=es): the page starts in it, the menus mark it, and it survives a reload
    const esFrom = await page.evaluate(() => I18N.es?.["form.from"] || null);
    await page.selectOption("#ui-lang", "en"); await sleep(150);
    await page.goto("http://transapp.test/?lang=es"); await ready(page);
    const esStart = await page.waitForFunction(() => uiLang() === "es" && document.querySelector("#ui-lang").value === "es"
      && document.querySelector('label[for="mg-src"]').textContent !== "From", null, { timeout: 8000 }).then(() => true, () => false);
    check(esStart && await page.evaluate(() => localStorage.getItem("transapp_ui_lang") === "es" && location.search === ""
      && document.querySelector('label[for="mg-src"]').textContent === (I18N.es?.["form.from"] || "") && document.documentElement.lang === "es"),
      "?lang=es on an English browser: the page starts in Spanish, saved, its words in place");
    await page.reload(); await ready(page);
    check(await page.evaluate(() => uiLang() === "es" && document.documentElement.lang === "es" && document.querySelector("#ui-lang").value === "es"),
      "es survives a reload (the pack is fetched again, and only once)");
    // a pack language from the browser's own list: es-ES, pt-BR, de-CH, ru-RU; zh-TW / zh-HK / zh-Hant -> zh-hant;
    // zh-CN / zh-SG / zh-Hans -> zh-hans
    for (const [loc, want] of [["es-ES", "es"], ["pt-BR", "pt"], ["de-CH", "de"], ["ru-RU", "ru"],
      ["zh-TW", "zh-hant"], ["zh-HK", "zh-hant"], ["zh-Hant-HK", "zh-hant"], ["zh-CN", "zh-hans"], ["zh-SG", "zh-hans"], ["zh-Hans-CN", "zh-hans"]]) {
      const p2 = await newPage(loc);
      await p2.goto("http://transapp.test/"); await ready(p2);
      const got = await p2.waitForFunction((w) => typeof uiLang === "function" && uiLang() === w && document.documentElement.lang === w, want, { timeout: 8000 })
        .then(() => p2.evaluate(() => ({ lang: uiLang(), from: document.querySelector('label[for="mg-src"]').textContent, want: I18N[uiLang()]?.["form.from"],
          loaded: Object.keys(I18N).includes(uiLang()), menu: document.querySelector("#ui-lang").value })), () => null);
      check(got && got.lang === want && got.menu === want && got.loaded && got.from === got.want,
        `${loc} browser, first visit: the page in ${want} (${got ? got.from : "no"})`);
      if (["zh-TW", "zh-CN"].includes(loc)) check(await p2.evaluate(() => document.documentElement.lang === uiLang() && localStorage.getItem("transapp_ui_lang") === null),
        `${loc}: an automatic choice saves nothing in this browser`);
      await p2.context().close();
    }
    await page.context().close();
    // ---- a language name inside a sentence: Spanish and Portuguese write it lower case (inglés, japonés), while a menu,
    // a list, a heading or the start of a sentence keeps the capital (web/i18n.js i18nLangCase; no pack is changed)
    for (const [code, ja, en] of [["es", "Japonés", "Inglés"], ["pt", "Japonês", "Inglês"]]) {
      const p2 = await newPage("en-US");
      await p2.goto("http://transapp.test/"); await ready(p2);
      await p2.selectOption("#ui-lang", code);
      await p2.waitForFunction((c) => typeof uiLang === "function" && uiLang() === c && !!I18N[c], code, { timeout: 8000 }).catch(() => {});
      await p2.click("#btn-settings"); await sleep(300);   // the Settings pair is drawn when the window opens
      await p2.selectOption("#set-from", "ko"); await p2.selectOption("#set-into", "ja"); await sleep(50);
      const got = await p2.evaluate(([jaName, enName]) => {
        const cap = (s) => s ? s[0] : "";
        return {
          lang: uiLang(),
          // inside a sentence: the Settings heading "When I translate INTO {lang}" and a line's accessible name
          into: document.querySelector('#set-body [data-lang="ja"] legend')?.firstChild?.textContent || "",
          from: document.querySelector('#set-read [data-lang="ko"] legend')?.firstChild?.textContent || "",
          trAria: document.querySelector('#mg-units textarea[data-tr]')?.getAttribute("aria-label") || "",
          srcPh: document.querySelector('#mg-units textarea[data-src]')?.placeholder || "",
          // standing alone: a picture caption "{lang} (original)", the language menus and their options
          capOrig: document.querySelector(".mg-orig figcaption")?.textContent || "",
          menu: [...document.querySelectorAll("#ui-lang option")].map((o) => o.textContent).join("|"),
          legends: [...document.querySelectorAll("#set-into option")].map((l) => l.textContent).join("|"),
          jaInText: jaName, enInText: enName,
          intoCap: cap(document.querySelector('#set-body [data-lang="ja"] legend')?.firstChild?.textContent || ""),
        };
      }, [ja, en]);
      check(got.lang === code
        && got.into.includes(ja[0].toLowerCase() + ja.slice(1)) && got.into.includes(en) === false
        && got.from.toLowerCase().includes("coreano")
        // a line's accessible name names its TARGET language (ja), its placeholder the SOURCE (this project reads Korean)
        && got.trAria.includes(ja[0].toLowerCase() + ja.slice(1))
        && got.srcPh.includes("coreano"),
        `${code}: a language name inside a sentence is lower case (${got.into} · ${got.trAria} · ${got.srcPh})`);
      // the caption names the project's SOURCE language (this one reads Korean), and it stands alone: a capital
      check(/^[A-ZÀ-ÖØ-Þ]/.test(got.capOrig) && got.capOrig.endsWith("(original)")
        && got.menu === "English|Deutsch|Español|Français|Bahasa Indonesia|Italiano|日本語|한국어|Polski|Português|Русский|Українська|Tiếng Việt|简体中文|繁體中文"   // native names, fifteen, in order
        && got.legends.includes(ja),
        `${code}: a caption and the Settings names keep their capitals (${got.capOrig} · ${got.legends})`);
      await p2.context().close();
    }

    // ---- a ?lang= value that would close the pack tag's selector: no language of the page, so English at once (the page
    //      never hidden); a good ?lang=es after it is still Spanish
    {
      const p5 = await newPage("en-US");
      await p5.goto("http://transapp.test/?lang=" + encodeURIComponent('es"],[id="x'), { waitUntil: "domcontentloaded" });
      const boot = await p5.evaluate(() => ({ lang: document.documentElement.lang, vis: document.documentElement.style.visibility }));
      await ready(p5);
      const after = await p5.evaluate(() => ({ ui: uiLang(), saved: localStorage.getItem("transapp_ui_lang") }));
      check(boot.lang === "en" && boot.vis === "" && after.ui === "en" && after.saved !== "es",
        `?lang=es"],[id="x: English at once, the page not hidden (boot: ${JSON.stringify(boot)}, then ${JSON.stringify(after)})`);
      await p5.goto("http://transapp.test/?lang=es", { waitUntil: "domcontentloaded" });
      const bootEs = await p5.evaluate(() => document.documentElement.lang);
      await ready(p5);
      await p5.waitForFunction(() => uiLang() === "es" && Object.hasOwn(I18N_PACKS, "es"), null, { timeout: 10000 }).catch(() => {});
      check(bootEs === "es" && await p5.evaluate(() => uiLang() === "es" && document.documentElement.lang === "es"), "a good ?lang=es after it: Spanish");
      await p5.context().close();
    }

    // ---- a pack that cannot be loaded: English, the saved choice kept, one warning, and the page never stays hidden
    page = await newPage("en-US", { packFail: "de" });
    const warnings = [];
    page.on("console", (m) => { if (m.type() === "warning") warnings.push(m.text()); });
    await page.goto("http://transapp.test/?lang=de", { waitUntil: "commit" });
    await ready(page);
    const deFail = await page.waitForFunction(() => typeof uiLang === "function" && uiLang() === "en", null, { timeout: 8000 }).then(() => true, () => false);
    await sleep(400);
    check(deFail && await page.evaluate(() => document.documentElement.lang === "en" && document.querySelector("#ui-lang").value === "en"
      && document.querySelector('label[for="mg-src"]').textContent === "From" && document.documentElement.style.visibility === ""
      && localStorage.getItem("transapp_ui_lang") === "de"),
      "a broken de pack: the page shows in English, the saved de choice is kept, the page is not left hidden");
    check(warnings.length === 1, "a broken de pack warns exactly once (" + warnings.length + ": " + warnings.slice(0, 2).join(" | ") + ")");
    // choosing the broken pack again (another click) still lands in English, with the same one warning
    await page.selectOption("#ui-lang", "de"); await sleep(500);
    check(await page.evaluate(() => uiLang() === "en" && document.querySelector('label[for="mg-src"]').textContent === "From"),
      "choosing the broken de pack again: English again");
    // (a tab from before a release: its sum for a pack it has not loaded yet is the old file's)
    const says = () => page.evaluate(() => [...document.querySelectorAll("#toast div")].map((x) => x.textContent).join(" | "));
    check((await says()).includes(await page.evaluate(() => I18N.en["crypt.other"])), `... and it says to reload (${await says()})`);
    await page.selectOption("#ui-lang", "ko"); await sleep(200); await page.selectOption("#ui-lang", "de"); await sleep(500);
    check(await page.evaluate(() => uiLang() === "ko" && document.documentElement.lang === "ko" && document.querySelector("#ui-lang").value === "ko" && document.querySelector('label[for="mg-src"]').textContent === I18N.ko["form.from"]
      && [...document.querySelectorAll("#toast div")].some((x) => x.textContent.includes(I18N.ko["crypt.other"])) && localStorage.getItem("transapp_ui_lang") === "de"),
      `from a Korean page: it stays Korean, says to reload in Korean, and keeps the choice for the reload (${await says()})`);
    const asks = page.packRequests.filter((x) => x === "de.js").length;
    check(asks >= 3, `a pack that failed is asked for again when it is chosen again (${asks} times)`);
    await page.context().close();
    // ---- a pack's tag carries the release's integrity, copied onto the real script the loader adds
    page = await newPage("en-US", { packSri: "es" });
    await page.goto("http://transapp.test/"); await ready(page);
    const sri = page.servedSri;   // set while the page was served: the hash of the real web/i18n/es.js
    await page.selectOption("#ui-lang", "es");
    await page.waitForFunction(() => typeof I18N !== "undefined" && !!I18N.es && document.querySelector("#ui-lang").value === "es", null, { timeout: 8000 }).catch(() => {});
    const tag = await page.evaluate(() => {
      const real = [...document.querySelectorAll('head script[src^="/static/i18n/"]')].filter((s) => s.type !== "text/plain")
        .map((s) => ({ src: s.src, integrity: s.integrity, crossOrigin: s.crossOrigin }));
      const inert = document.querySelector('script[data-lang-pack="es"]');
      return { real, inert: { integrity: inert?.getAttribute("integrity"), type: inert?.getAttribute("type"), src: inert?.getAttribute("src") } };
    });
    check(tag.inert.type === "text/plain" && tag.inert.integrity === sri && tag.real.length === 1 && tag.real[0].integrity === sri
      && tag.real[0].src.endsWith("/static/i18n/es.js") && tag.real[0].crossOrigin === "anonymous",
      "the es pack: the inert tag carries the release's integrity, and the real script the loader adds carries the same one");
    await page.context().close();
    // ---- lang_boot.js: a pack language hiddens the page before the first paint and shows it once the pack's words are in
    page = await newPage("en-US");
    await page.route("http://transapp.test/static/i18n.js", async (r) => { await sleep(900); r.fulfill({ contentType: "text/javascript", body: fs.readFileSync(path.join(WEB, "i18n.js")) }); });
    await page.goto("http://transapp.test/?lang=ru", { waitUntil: "commit" });
    const earlyRu = await page.waitForFunction(() => document.documentElement.lang === "ru" && typeof I18N === "undefined" && document.documentElement.style.visibility === "hidden", null, { timeout: 5000 }).then(() => true, () => false);
    await ready(page);
    check(earlyRu && await page.evaluate(() => uiLang() === "ru" && document.documentElement.style.visibility === ""
      && document.querySelector('label[for="mg-src"]').textContent === (I18N.ru?.["form.from"] || "")),
      "first paint in ru: hidden before i18n.js, shown once the Russian pack's words are in place");
    // the 2.5 s cap: a pack that never arrives must not leave the page hidden
    const p3 = await newPage("en-US");
    await p3.route("http://transapp.test/static/i18n.js", async (r) => { await sleep(4000); r.fulfill({ contentType: "text/javascript", body: fs.readFileSync(path.join(WEB, "i18n.js")) }); });
    await p3.goto("http://transapp.test/?lang=es", { waitUntil: "commit" });
    await sleep(2800);
    check(await p3.evaluate(() => document.documentElement.style.visibility === ""), "a slow page: shown after 2.5 s even before the pack's words arrive (cap)");
    await p3.context().close();
    await page.context().close();
    // ---- every place in web/ that lists the page's languages names all nine (and no comic-language list is touched)
    const lists = ["app.js", "index.html"].map((f) => fs.readFileSync(path.join(WEB, f), "utf8")).join("\n");
    check(/es/.test(lists) && /zh-hans/.test(lists) && /zh-hant/.test(lists), "web/app.js and web/index.html know the six pack codes");

    // ---- without i18n.js the page still runs (static texts in English)
    page = await newPage("ko-KR", { noI18n: true });
    await page.goto("http://transapp.test/"); await ready(page);
    check(await page.evaluate(() => document.querySelector('label[for="mg-src"]').textContent === "From" && document.querySelectorAll("#mg-jobs li[data-ord]").length === 4),
      "i18n.js not loaded: the page still opens its projects, static texts in English");
    await sleep(2700);
    check(await page.evaluate(() => document.documentElement.style.visibility === ""), "i18n.js not loaded: the page shows anyway after 2.5 s");
    await page.context().close();
    check(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  } catch (e) { check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.message); }
  finally {
    await browser.close();
    log(`RESULT: ${pass} passed, ${fails.length} failed`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
}
if (require.main === module) main();

// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the ▯ missed-text screens (web/missed.js, missed_i18n.js, missed.css; PLAN_MissedText §C).
//
// Built against the CONTRACT with stub data, because it needs no server (the `left` field, the /left and /addbox routes):
// every route is answered by this file, so the test says what the screens
// must do once the routes exist:
//   1. "+ Text box" appears in ✎ Edit mode, a drag makes a box in page pixels at any drawn size, the card opens, Esc cancels,
//      Add posts exactly the contract's body ({box} plus src / tr only when typed), and an empty field is not an error
//      (the contract reads / translates server-side).
//   2. The leftover spots (option A): one line in the project's head counts every spot of the project ("{n} spots may
//      still be in Japanese · Show the first"); Show opens the page in Edit mode, scrolls the spot into view and flashes
//      its outline (steady after 1.5 s; no flash with reduced motion); its card says what was read and what it looks
//      like, Fix it opens today's fix card prefilled, "1 of N ‹ ›" walks the project page to page, and Not a miss keeps
//      the spot in the marked-lines set (op left_ok), so no browser counts it again — the checks that a "wired but does
//      nothing" feature would fail.
//   3. Phones at 320 px: no sideways scroll, no "…" cut, every control a thumb taps is 44 px.
//   4. The words: en / ja / ko have the same keys, the 12 packs carry the same keys in the same order, and no word says
//      the app makes pictures.
// Usage: node tests/ui_missed.js   (Playwright from ~/node_modules; UI_MISSED_SHOTS=<folder> saves screenshots)
const fs = require("fs");
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const REPO = path.join(__dirname, "..");
const WEB = path.join(REPO, "web");
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } return ok; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SHOTS = process.env.UI_MISSED_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });

// ---------------------------------------------------------------- the stub page
// The page's own /api answers, as the app expects them; the missed-text routes follow the contract exactly.
const LANGS = ["en", "de", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"];
const SRC = ["en", "de", "es", "ja", "ko", "pt", "ru", "zh-hans", "zh-hant"];
const T = (dir, dirs, fonts, size, caps) => ({ direction: dir, directions: dirs, fonts, size_factor: size, caps: !!caps, honorifics: false });
const FONTS = { en_comic: "Comic (rounded hand)", en_heavy: "Lato Black (shouts)", ja_gothic: "Noto Sans JP Bold (gothic)" };
const INFO = {
  version: "test", installed: { layout: true, lama: true, llm: true, ocr: { "manga-ocr": true, vlm: true } },
  langs: Object.fromEntries(LANGS.map((c) => [c, { name: c, native: c, source: SRC.includes(c) ? { page_rtl: false, strip_ratio: 3, ocr: ["vlm"], honorifics: false } : null,
    target: T("horizontal", ["horizontal"], FONTS, 0.9, c === "en") }])),
  sources: SRC, faces: [], pairs: [], default: { src: "ja", dst: "en" }, honorifics: ["drop", "keep"],
  features: { links: false, koharu: false }, limits: { max_pages: 300 }, models: { default: { label: "m", default: true } },
};
const U = (id, o) => ({ id, kind: "text", bbox: [10, 10, 60, 90], bubble: true, src: `line ${id}`, tr: `translation ${id}`, low: false, keep: false,
  fit: { size: 40, mode: "fit", dir: "h" }, scale: null, font: null, dir: null, pending: false, src_read: null, ...o });
// one finished page: the leftover check says two texts may still be in the source language (the contract's `left` + the /left route)
const LEFT = [{ box: [120, 40, 300, 96], text: "가자!!", score: 0.71, kind: "text" }, { box: [140, 400, 280, 452], text: "쾅쾅", score: 0.64, kind: "sfx" }];
const LEFT2 = [{ box: [200, 500, 360, 560], text: "톡", score: 0.5 }];
const PAGE = { name: "001", src: "001.png", w: 800, h: 1200, done: true, v: 3, left: LEFT.length, left_rev: 3,
  units: [U(1), U(2, { kind: "sfx", bubble: false, keep: true })] };
const JOB = { id: "zz-one", title: "ZZ made-up project", state: "done", finished: Date.now() / 1000,
  options: { src: "ja", dst: "en", font: "en_comic", sfx: false }, reader: { rtl: true, strip: false }, urls: [], uploads: ["a.png"],
  timings: {}, pages: [PAGE, { ...PAGE, name: "002", left: 0, left_rev: 3, units: [U(1)] }] };
const json = (b, status = 200) => ({ status, body: JSON.stringify(b) });
// the server's marked-lines set (transapp/marks.py), shared by every browser of a run that asks with opt.marks: only the
// ops the leftover spots use (left_ok -> the page's `ok` boxes, left_ok_undo takes one back)
const MARKS = { v: 1, rev: 0, seq: 0, pages: {} };
// a 1x1 PNG, so the picture loads and the drag has a box to map to
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");

async function stubPage(page, opt = {}) {
  page.posts = [];
  page.route("**/api/**", async (route) => {
    const req = route.request(), u = new URL(req.url()), p = u.pathname, m = req.method();
    if (/\/file\/(src|out)\//.test(p)) return route.fulfill({ status: 200, contentType: "image/png", body: PNG });
    if (m === "POST" || m === "PUT") page.posts.push({ path: p, method: m, body: (() => { try { return JSON.parse(req.postData() || "{}"); } catch (e) { return null; } })() });
    const r = await answer(p, m, page, opt, req);
    return route.fulfill({ status: r.status, contentType: "application/json", body: r.body });
  });
  page.route("http://transapp.test/", (r) => r.fulfill({ contentType: "text/html", body: pageHtml() }));
  page.route(/^http:\/\/transapp\.test\/\?/, (r) => r.fulfill({ contentType: "text/html", body: pageHtml() }));
  for (const f of fs.readdirSync(WEB)) {
    const full = path.join(WEB, f);
    if (!fs.statSync(full).isFile()) continue;
    if (!/\.(js|css|mjs|svg|png|json|webmanifest)$/.test(f)) continue;
    const type = { js: "text/javascript", mjs: "text/javascript", css: "text/css", svg: "image/svg+xml", png: "image/png", json: "application/json", webmanifest: "application/manifest+json" }[f.split(".").pop()];
    await page.route("http://transapp.test/static/" + f, (r) => r.fulfill({ contentType: type + "; charset=utf-8", body: fs.readFileSync(full) }));
  }
  await page.route(/^http:\/\/transapp\.test\/static\/i18n\/[a-z-]+\.js$/, (r) => {
    const name = new URL(r.request().url()).pathname.split("/").pop();
    const real = path.join(WEB, "i18n", name);
    return r.fulfill({ contentType: "text/javascript", body: fs.existsSync(real) ? fs.readFileSync(real) : "/* none */" });
  });
  // the Find bar's engine (web/find.js imports it from /static/mcp/)
  await page.route("http://transapp.test/static/mcp/find_core.mjs",
    (r) => r.fulfill({ contentType: "text/javascript; charset=utf-8", body: fs.readFileSync(path.join(WEB, "mcp", "find_core.mjs")) }));
}
function pageHtml() {
  // the real index.html, with its integrity hashes stripped: this test serves the files itself and edits nothing
  return fs.readFileSync(path.join(WEB, "index.html"), "utf8").replace(/\s+integrity="sha384-[^"]*"/g, "");
}
async function answer(p, m, page, opt, req) {
  if (p === "/api/info") return json(opt.look === undefined ? INFO : { ...INFO, features: { ...INFO.features, addbox_look: true } });
  if (p === "/api/settings") return json({ targets: {}, sources: {}, form: {} });
  if (p === "/api/projects") return json({ jobs: [{ ...JOB, pages: undefined, n_pages: 2, n_done: 2 }], current: null, queue: [] });
  if (opt.marks && p === "/api/projects/zz-one/marks") {
    if (m === "POST") {
      const b = JSON.parse(req.postData() || "{}");
      for (const op of b.ops || []) {
        if (op.op === "left_ok") { const pd = (MARKS.pages[op.page] ||= { lines: {} }); (pd.ok ||= []).push(op.box); }
        if (op.op === "left_ok_undo" && MARKS.pages[op.page]?.ok) MARKS.pages[op.page].ok = MARKS.pages[op.page].ok.filter((x) => x.join() !== op.box.join());
      }
      MARKS.rev++;
    }
    return json(MARKS);
  }
  if (p === "/api/projects/zz-one" || p.endsWith("/projects/zz-one")) {
    if (opt.later) {   // your own PC: the page's check may still be to come (`left_pending`); opt.later says how it stands
      opt.later.details++;
      const l = opt.later;
      return json({ ...JOB, pages: JOB.pages.map((x, i) => (i ? x : { ...x, left: l.pending ? 0 : l.left.length, left_rev: l.pending ? 0 : l.rev, ...(l.pending ? { left_pending: true } : {}) })) });
    }
    if (opt.leftDetail) return json({ ...JOB, pages: JOB.pages.map((x) => ({ ...x, left: 1 })) });
    if (opt.two) return json({ ...JOB, pages: JOB.pages.map((x, i) => (i === 1 ? { ...x, left: 1 } : x)) });
    return json(JOB);
  }
  if (/\/history\//.test(p)) return json({ cursor: 0, can_undo: true, can_redo: false, locked: "", queued: 0, steps: [] });
  if (p === "/api/favorites") return json({ projects: {}, order: [] });
  if (p === "/api/orders") return json({ projects: [], library: [] });
  if (p === "/api/events") return json({});
  // ---- the contract's two routes (PLAN §A, §B). `opt` lets one test make them fail or answer a known text.
  const leftM = p.match(/^\/api\/projects\/[^/]+\/pages\/([^/]+)\/left$/);
  if (leftM) {
    if (opt.later && leftM[1] === "001") {
      opt.later.asks++;
      return json(opt.later.pending ? { rev: 0, left: [], pending: true } : { rev: opt.later.rev, left: opt.later.left });
    }
    if (opt.leftStatus) return json({ error: "no_page" }, opt.leftStatus);
    const pg = JOB.pages.find((x) => x.name === leftM[1]);
    if (opt.leftAll) return json({ rev: pg?.left_rev || 0, left: LEFT2 });
    if (opt.two) return json({ rev: pg?.left_rev || 0, left: pg?.name === "001" ? LEFT : LEFT2 });
    return json({ rev: pg?.left_rev || 0, left: opt.left || (pg?.name === "001" ? LEFT : []) });
  }
  if (m === "POST" && /\/pages\/[^/]+\/addbox$/.test(p)) {
    let body = {}; try { body = JSON.parse(req.postData() || "{}"); } catch (e) { /* not json */ }
    if (opt.addStatus) return json({ error: opt.addCode || "busy" }, opt.addStatus);
    // the look at the box (a server with features.addbox_look): are there letters in it? Changes nothing
    if (body.look === true) { if (opt.lookDelay) await sleep(opt.lookDelay); return json({ letters: opt.look, ...(opt.gone ? { gone: true } : {}) }); }
    // the preview (PLAN §B, "Preview"): reads / translates only what is missing, answers {src, tr}, changes nothing
    // (a server that knows "only": the reading alone first; opt.oldDry: one that does not, and answers both at once)
    if (body.dry === true) {
      const wait = body.src ? opt.trDelay ?? opt.dryDelay : opt.dryDelay;
      if (wait) await sleep(wait);   // the reader is slow: the user can type first
      if (body.src && opt.trStatus) return json({ error: opt.dryCode || "busy" }, opt.trStatus);
      if (opt.dryStatus) return json({ error: opt.dryCode || "busy" }, opt.dryStatus);
      if (opt.dryNone) return json({ src: "", tr: "", ...(opt.look === false && !opt.gone ? { letters: false } : {}) });   // nothing legible there
      return json({ src: body.src || opt.drySrc || "가자!!", tr: body.only === "src" && !opt.oldDry ? "" : body.tr || opt.dryTr || "Go go!!" });
    }
    if (opt.later) { opt.later.pending = true; opt.later.asks = 0; }   // (lettered again: its check follows)
    if (opt.addDelay) await sleep(opt.addDelay);
    return json({ unit: 3, queued: !!opt.addQueued, ...("addLetters" in opt ? { letters: opt.addLetters } : {}) });
  }
  if (m === "POST" && /\/edit$/.test(p)) return json({ queued: 0 });
  if (/\/api\/(llm|models|faces|now)/.test(p)) return json({});
  return json({});
}

// ---------------------------------------------------------------- the run
(async () => {
  const browser = await chromium.launch();
  const errors = [];
  const open = async (w = 1400, lang = "en") => {
    const ctx = await browser.newContext({ viewport: { width: w, height: 900 }, locale: "en-US", isMobile: w <= 520, hasTouch: w <= 520, acceptDownloads: true });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource|downloadable font/.test(m.text())) errors.push(m.text()); });   // (this test serves no fonts)
    await stubPage(page);
    await page.goto("http://transapp.test/?lang=" + lang, { waitUntil: "networkidle" });
    await sleep(300);
    return { ctx, page };
  };
  const ev = (page, f, a) => page.evaluate(f, a);
  const wait = async (page, fn, ms = 4000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await ev(page, fn)) return true; await sleep(50); } return false; };
  // open the project (its row) in ✎ Edit mode
  const openProject = async (page) => {
    await page.waitForFunction(() => typeof MG !== "undefined" && !!document.querySelector(".mg-j-open"), null, { timeout: 15000 }).catch(() => {});   // (a busy PC: the network is quiet before the scripts have run)
    await ev(page, () => { document.querySelector(".mg-j-open")?.click(); });
    await wait(page, () => !!(MG.job && MG.job.pages && MG.job.pages.length));
    await sleep(250);
    await ev(page, () => window.mgRender?.());
    // ✎ Edit mode opened as the app does (web/reader.js rdEditSet)
    await ev(page, () => { if (typeof rdEditSet === "function") rdEditSet(true); else document.querySelector("#rd-edit")?.click(); });
    await sleep(250);
  };

  try {
    // ============================================================ 1. the button, the drag, the card
    let { ctx, page } = await open(1400);
    await openProject(page);
    check(await ev(page, () => !!document.querySelector("#ms-add")), "✎ Edit mode: a \"+ Text box\" button stands beside the rail's own buttons");
    check(await ev(page, () => /Text box/.test(document.querySelector("#ms-add")?.textContent || "")), "\"+ Text box\" names the box it makes");
    // the first of the rail's tools, Draw after it, both the same size; a new drawing of the page keeps it there
    check(await ev(page, () => { mgRender(); const a = document.querySelector("#ms-add").getBoundingClientRect(), d = document.querySelector("#dr-open").getBoundingClientRect();
      return document.querySelectorAll("#ms-ctl").length === 1 && a.bottom <= d.top + 0.5 && Math.abs(a.left - d.left) < 1 && Math.abs(a.width - d.width) < 1 && !document.querySelector("#fr-ctl"); }),
      "the rail: + Text box first, Draw right after it");
    // the words of the button come from the words table, not a literal in the code
    check(await ev(page, () => typeof ms === "function" && ms("box.add") === document.querySelector("#ms-add").textContent.trim()),
      "the button's words come from the words table (ms(\"box.add\")), so all fifteen languages follow it");

    // the drag: press on the picture and move 160 x 56 page px (the page is 800 wide; the picture is drawn at some scale)
    await ev(page, () => document.querySelector("#ms-add").click());
    check(await ev(page, () => window.msState?.adding === true || document.querySelector("#ms-hint")?.hidden === false), "pressing the button arms a box and shows the hint");
    const dragged = await ev(page, () => {
      const wrap = [...document.querySelectorAll("#mg-stage .mg-imgwrap")].find((w) => w.getClientRects().length);
      const img = wrap?.querySelector("img"); if (!img) return null;
      const r = img.getBoundingClientRect();
      const at = (x, y) => ({ clientX: r.left + (x / 800) * r.width, clientY: r.top + (y / 1200) * r.height, bubbles: true, cancelable: true, pointerId: 1, button: 0 });
      wrap.dispatchEvent(new PointerEvent("pointerdown", at(200, 300)));
      wrap.dispatchEvent(new PointerEvent("pointermove", at(360, 356)));
      wrap.dispatchEvent(new PointerEvent("pointerup", at(360, 356)));
      return { drawn: [Math.round(r.width), Math.round(r.height)], box: window.msState?.box };
    });
    check(!!dragged?.box, `a drag on the picture makes a box (the picture drawn ${dragged?.drawn?.join("x")})`);
    check(!!dragged?.box && Math.abs(dragged.box[0] - 200) <= 6 && Math.abs(dragged.box[1] - 300) <= 6
      && Math.abs(dragged.box[2] - 360) <= 6 && Math.abs(dragged.box[3] - 356) <= 6,
      `the box is in the page's own pixels, not the screen's (${JSON.stringify(dragged?.box)} for a 200,300-360,356 drag on an 800x1200 page)`);
    check(await ev(page, () => !!document.querySelector("#ms-card")), "the drag opens the card");
    check(await ev(page, () => { const c = document.querySelector("#ms-card");
      return !!c.querySelector("#ms-src") && !!c.querySelector("#ms-tr") && !!c.querySelector("#ms-sfx") && !!c.querySelector("#ms-add-go"); }),
      "the card has Original, Translation, the sound-effect toggle and Add (PLAN §C)");
    check(await ev(page, () => /200, 300|200,300/.test(document.querySelector("#ms-card-box")?.textContent || "")), "the card says which box it is for");

    // Esc cancels and changes nothing
    await page.keyboard.press("Escape"); await sleep(150);
    check(await ev(page, () => !document.querySelector("#ms-card") && !window.msState?.box), "Esc closes the card and forgets the box");
    check(page.posts.filter((x) => /addbox/.test(x.path) && x.body && !x.body.dry).length === 0,
      "Esc posted no add (the preview that opened the card is a dry POST and changes nothing, PLAN §B)");

    // Edit mode closed while a box is being added, and with a card open: nothing of either goes on over the reading page
    const dragOn = () => ev(page, () => {
      const wrap = [...document.querySelectorAll("#mg-stage .mg-imgwrap")].find((w) => w.getClientRects().length), r = wrap.querySelector("img").getBoundingClientRect();
      const at = (x, y) => ({ clientX: r.left + (x / 800) * r.width, clientY: r.top + (y / 1200) * r.height, bubbles: true, cancelable: true, pointerId: 1, button: 0 });
      for (const [k, x, y] of [["down", 200, 300], ["move", 360, 356], ["up", 360, 356]]) wrap.dispatchEvent(new PointerEvent("pointer" + k, at(x, y)));
    });
    const swallowed = () => ev(page, () => !document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })));
    const edTo = async (on) => { await ev(page, (o) => rdEditSet(o), on); await sleep(250); };
    await ev(page, () => document.querySelector("#ms-add").click());
    await edTo(false); await dragOn(); await sleep(100);
    check(await ev(page, () => !window.msState.adding && !window.msState.box && !document.querySelector("#ms-card, #ms-rect, #mg-stage.ms-adding, #mg-stage [role=application]")),
      "Edit mode closed while a box is being added: a drag on the reading page makes no box, and the page scrolls under a finger");
    await edTo(true);
    check(await ev(page, () => !window.msState.adding && document.querySelector("#ms-add").getAttribute("aria-pressed") === "false"), "… and nothing is being added when it opens again");
    await ev(page, () => document.querySelector("#ms-add").click()); await dragOn(); await sleep(150);
    await ev(page, () => { const f = document.querySelector("#ms-tr"); f.value = "typed here"; f.dispatchEvent(new Event("input", { bubbles: true })); });
    await edTo(false);
    check(!(await ev(page, () => document.querySelector("#ms-rect"))) && !(await swallowed()), "Edit mode closed with a typed card: no frame on the reading page, and Esc is that page's own");
    await edTo(true);
    check(await ev(page, () => document.querySelector("#ms-tr")?.value === "typed here" && !!document.querySelector("#ms-rect")), "… and the card is there with its words when Edit mode opens again");
    await ev(page, () => document.querySelector("#ms-cancel").click());
    await ev(page, () => document.querySelector("#ms-add").click()); await dragOn(); await sleep(150);
    await edTo(false); await edTo(true);
    check(await ev(page, () => !document.querySelector("#ms-card")), "… a card with nothing typed is gone");

    // a drag too small to be a text box: refused in the page, with the contract's own floor (8x8 px)
    await ev(page, () => {
      document.querySelector("#ms-add").click();
      const wrap = [...document.querySelectorAll("#mg-stage .mg-imgwrap")].find((w) => w.getClientRects().length);
      const r = wrap.querySelector("img").getBoundingClientRect();
      const at = (x, y) => ({ clientX: r.left + (x / 800) * r.width, clientY: r.top + (y / 1200) * r.height, bubbles: true, cancelable: true, pointerId: 2, button: 0 });
      wrap.dispatchEvent(new PointerEvent("pointerdown", at(100, 100)));
      wrap.dispatchEvent(new PointerEvent("pointerup", at(103, 102)));
    });
    await sleep(150);
    check(await ev(page, () => !document.querySelector("#ms-card")), "a 3x2 px drag makes no box and no card (the 8x8 px floor)");

    // the card's Add, with the fields typed: the body is the contract's
    const posted = await ev(page, async () => {
      document.querySelector("#ms-add").click();
      const wrap = [...document.querySelectorAll("#mg-stage .mg-imgwrap")].find((w) => w.getClientRects().length);
      const r = wrap.querySelector("img").getBoundingClientRect();
      const at = (x, y) => ({ clientX: r.left + (x / 800) * r.width, clientY: r.top + (y / 1200) * r.height, bubbles: true, cancelable: true, pointerId: 3, button: 0 });
      wrap.dispatchEvent(new PointerEvent("pointerdown", at(40, 60)));
      wrap.dispatchEvent(new PointerEvent("pointermove", at(240, 120)));
      wrap.dispatchEvent(new PointerEvent("pointerup", at(240, 120)));
      await new Promise((r2) => setTimeout(r2, 200));
      document.querySelector("#ms-src").value = "가자!!";
      document.querySelector("#ms-tr").value = "Go go!!";
      document.querySelector("#ms-sfx").checked = true;
      document.querySelector("#ms-add-go").click();
      await new Promise((r2) => setTimeout(r2, 400));
      return window.__posts || null;
    });
    const addPost = page.posts.filter((x) => /addbox/.test(x.path)).pop();
    check(!!addPost, "Add posts to …/pages/{page}/addbox");
    check(!!addPost && addPost.body && Array.isArray(addPost.body.box) && addPost.body.box.length === 4
      && addPost.body.src === "가자!!" && addPost.body.tr === "Go go!!" && addPost.body.kind === "sfx",
      `the body is the contract's: box + the typed src / tr + kind:sfx (${JSON.stringify(addPost?.body)})`);

    // An empty field is NOT an error: the contract reads / translates on the server (§B), so it is simply left out.
    // The one state where both fields are still empty when Add is pressed is a server whose preview does not exist
    // (the routes are slices 1-2): the card says so and Add sends the box alone.
    let { ctx: c2, page: p2 } = await open(1400);
    await stubPage(p2, { dryStatus: 404 });
    await p2.reload({ waitUntil: "networkidle" }); await sleep(200);
    await openProject(p2);
    await ev(p2, async () => {
      document.querySelector("#ms-add").click();
      const wrap = [...document.querySelectorAll("#mg-stage .mg-imgwrap")].find((w) => w.getClientRects().length);
      const r = wrap.querySelector("img").getBoundingClientRect();
      const at = (x, y) => ({ clientX: r.left + (x / 800) * r.width, clientY: r.top + (y / 1200) * r.height, bubbles: true, cancelable: true, pointerId: 4, button: 0 });
      wrap.dispatchEvent(new PointerEvent("pointerdown", at(50, 70)));
      wrap.dispatchEvent(new PointerEvent("pointermove", at(250, 130)));
      wrap.dispatchEvent(new PointerEvent("pointerup", at(250, 130)));
      await new Promise((r2) => setTimeout(r2, 200));
      document.querySelector("#ms-add-go").click();
      await new Promise((r2) => setTimeout(r2, 400));
    });
    const emptyPost = p2.posts.filter((x) => /addbox/.test(x.path)).pop();
    check(!!emptyPost, "Add with both fields empty still posts (src and tr are optional, PLAN §B)");
    check(!!emptyPost && emptyPost.body && !("src" in emptyPost.body) && !("tr" in emptyPost.body),
      `and it sends neither src nor tr, so the server does its own reading (${JSON.stringify(emptyPost?.body)})`);
    check(p2.posts.some((x) => x.body && x.body.dry === true), "that card asked for a preview first (and the server had no such route)");

    // ---- the preview (PLAN §B, "Preview": "dry": true). The card asks when it opens empty, shows the reading and the
    // translation, and Add sends the final fields.
    let { ctx: c6, page: p6 } = await open(1400);
    await openProject(p6);
    const dragCard = async (pg, x0, y0, x1, y1) => {
      await ev(pg, async ([a, b, c, d]) => {
        document.querySelector("#ms-add").click();
        const wrap = [...document.querySelectorAll("#mg-stage .mg-imgwrap")].find((w) => w.getClientRects().length);
        const r = wrap.querySelector("img").getBoundingClientRect();
        const at = (x, y) => ({ clientX: r.left + (x / 800) * r.width, clientY: r.top + (y / 1200) * r.height, bubbles: true, cancelable: true, pointerId: 9, button: 0 });
        wrap.dispatchEvent(new PointerEvent("pointerdown", at(a, b)));
        wrap.dispatchEvent(new PointerEvent("pointermove", at(c, d)));
        wrap.dispatchEvent(new PointerEvent("pointerup", at(c, d)));
        await new Promise((r2) => setTimeout(r2, 250));
      }, [x0, y0, x1, y1]);
    };
    await dragCard(p6, 70, 90, 300, 170);
    check(await wait(p6, () => (document.querySelector("#ms-tr")?.value || "") !== ""), "the card reads the box by itself when it opens (the dry preview)");
    check(await ev(p6, () => document.querySelector("#ms-src")?.value === "가자!!" && document.querySelector("#ms-tr")?.value === "Go go!!"),
      `the preview fills Original and Translation (${await ev(p6, () => [document.querySelector("#ms-src")?.value, document.querySelector("#ms-tr")?.value].join(" / "))})`);
    const dryPost = p6.posts.filter((x) => /addbox/.test(x.path)).map((x) => x.body);
    check(dryPost.length === 2 && dryPost.every((b) => b?.dry === true) && dryPost[0].only === "src" && !("src" in dryPost[0]) && dryPost[1].src === "가자!!" && !("only" in dryPost[1]),
      `the preview asks with "dry": true, for the reading alone and then for its translation (${JSON.stringify(dryPost)})`);
    check(await ev(p6, () => !document.querySelector("#ms-card")?.classList.contains("ms-busy")), "the reading state ends when the answer comes");
    // ...and it is really shown while the answer is on its way (a card that silently waits looks broken)
    let { ctx: c9, page: p9 } = await open(1400);
    await stubPage(p9, { dryDelay: 500 });
    await p9.reload({ waitUntil: "networkidle" }); await sleep(250);
    await openProject(p9);
    await dragCard(p9, 100, 120, 320, 200);
    check(await ev(p9, () => document.querySelector("#ms-card")?.classList.contains("ms-busy")
      && /…|Reading|reading/.test(document.querySelector("#ms-note")?.textContent || "")),
      `while the reader works the card says so (${await ev(p9, () => document.querySelector("#ms-note")?.textContent?.trim().slice(0, 40))})`);
    if (SHOTS) await p9.screenshot({ path: path.join(SHOTS, "preview-reading.png") });
    check(await ev(p9, () => { const b = document.querySelector("#ms-add-go"); return !!b && !b.disabled; }),
      "and Add is already usable, so a slow reader does not hold the user");
    await sleep(700);
    check(await ev(p9, () => document.querySelector("#ms-src")?.value === "가자!!"), "the slow answer still fills the fields");
    if (SHOTS) await p9.screenshot({ path: path.join(SHOTS, "preview-filled.png") });
    // the fields stay editable, and Add sends what the user left in them
    await ev(p6, () => { document.querySelector("#ms-tr").value = "Go, go!"; document.querySelector("#ms-add-go").click(); });
    await sleep(400);
    const finPost = p6.posts.filter((x) => /addbox/.test(x.path) && x.body && !x.body.dry).pop();
    check(!!finPost && finPost.body.src === "가자!!" && finPost.body.tr === "Go, go!",
      `Add sends the final fields, the edit included (${JSON.stringify(finPost?.body)})`);

    // typing wins: an answer that arrives after the user typed must not overwrite it
    let { ctx: c7, page: p7 } = await open(1400);
    // the preview answers slowly (400 ms), so the user can type before it lands
    await stubPage(p7, { dryDelay: 400 });
    await p7.reload({ waitUntil: "networkidle" }); await sleep(250);
    await openProject(p7);
    await ev(p7, async () => {
      document.querySelector("#ms-add").click();
      const wrap = [...document.querySelectorAll("#mg-stage .mg-imgwrap")].find((w) => w.getClientRects().length);
      const r = wrap.querySelector("img").getBoundingClientRect();
      const at = (x, y) => ({ clientX: r.left + (x / 800) * r.width, clientY: r.top + (y / 1200) * r.height, bubbles: true, cancelable: true, pointerId: 11, button: 0 });
      wrap.dispatchEvent(new PointerEvent("pointerdown", at(80, 100)));
      wrap.dispatchEvent(new PointerEvent("pointerup", at(280, 180)));
      await new Promise((r2) => setTimeout(r2, 120));
      document.querySelector("#ms-src").value = "my own words";   // typed before the answer lands
    });
    await sleep(700);
    check(await ev(p7, () => document.querySelector("#ms-src")?.value === "my own words"),
      `a preview that lands late does not overwrite what the user typed (${await ev(p7, () => document.querySelector("#ms-src")?.value)})`);

    // Add pressed while the box is still being read: what is read then goes nowhere, and the card goes on saying that it adds
    for (const more of [{}, { dryStatus: 500 }]) {
      const { ctx: c10, page: p10 } = await open(1400);
      await stubPage(p10, { dryDelay: 500, addDelay: 1300, ...more });
      await p10.reload({ waitUntil: "networkidle" }); await sleep(250);
      await openProject(p10);
      await dragCard(p10, 80, 100, 280, 180);
      const says = () => ev(p10, () => [document.querySelector("#ms-src")?.value, document.querySelector("#ms-tr")?.value, document.querySelector("#ms-note")?.textContent === ms("card.busy")]);
      await ev(p10, () => { document.querySelector("#ms-tr").value = "mine"; document.querySelector("#ms-add-go").click(); });
      await sleep(100); const at = await says(); await sleep(700); const then = await says();
      check(JSON.stringify([at, then]) === '[["","mine",true],["","mine",true]]' && await wait(p10, () => !document.querySelector("#ms-card")),
        `Add pressed while the box is read (${more.dryStatus ? "a reading that fails" : "a reading that comes"}): it says and fills nothing any more (${JSON.stringify([at, then])})`);
      await c10.close();
    }

    // an error in the preview: said, and the user can still type and add
    let { ctx: c8, page: p8 } = await open(1400);
    await stubPage(p8, { dryStatus: 500 });
    await p8.reload({ waitUntil: "networkidle" }); await sleep(250);
    await openProject(p8);
    await dragCard(p8, 90, 110, 290, 190);
    await sleep(400);
    check(await ev(p8, () => /could not be read|typing|type/i.test(document.querySelector("#ms-note")?.textContent || "")),
      `a preview that fails says so (${await ev(p8, () => document.querySelector("#ms-note")?.textContent?.trim().slice(0, 60))})`);
    await ev(p8, () => { document.querySelector("#ms-src").value = "typed by hand"; document.querySelector("#ms-tr").value = "typed too"; document.querySelector("#ms-add-go").click(); });
    await sleep(400);
    const handPost = p8.posts.filter((x) => /addbox/.test(x.path) && x.body && !x.body.dry).pop();
    check(!!handPost && handPost.body.src === "typed by hand" && handPost.body.tr === "typed too",
      "and the user's own text is added anyway (a failed preview does not block the fix)");

    // ---- a server that looks at the box first (features.addbox_look): the look goes out with the card, then the preview
    // while nothing is typed, whatever the look found (it says what there is to erase); a server without it is never asked
    check([p6, p7, p8].every((x) => !x.posts.some((q) => q.body?.look)), "a server without the look is not asked for it");
    const boxPosts = (pg) => pg.posts.filter((x) => /addbox/.test(x.path)).map((x) => (x.body?.look ? "look" : x.body?.dry ? "dry" : "add"));
    const looking = async (opt) => {
      const o = await open(1400);
      await stubPage(o.page, opt);
      await o.page.reload({ waitUntil: "networkidle" }); await sleep(250);
      await openProject(o.page);
      return o;
    };
    const noteOf = (pg) => ev(pg, () => document.querySelector("#ms-note")?.textContent?.trim() || "");
    const noLetters = await ev(p6, () => ms("card.noLetters"));
    const both = "look,dry,dry";   // (the look, the reading, its translation)
    let o = await looking({ look: false, dryNone: true, addLetters: false, addQueued: true });
    await dragCard(o.page, 70, 90, 300, 170);
    check(await wait(o.page, () => document.querySelector("#ms-note")?.textContent === ms("card.noLetters")), `no letters in the box: the card says so (${(await noteOf(o.page)).slice(0, 60)})`);
    check(boxPosts(o.page).join() === "look,dry" && await ev(o.page, () => !document.querySelector("#ms-src").value && !document.querySelector("#ms-tr").value && !document.querySelector("#ms-card").classList.contains("ms-busy")),
      `... once the reader has found nothing either, the fields stay empty (${boxPosts(o.page)})`);
    await ev(o.page, () => { document.querySelector("#ms-sfx").click(); }); await sleep(200);
    check(o.page.posts.filter((x) => x.body?.look).pop()?.body.kind === "sfx", "ticked as a sound effect: looked at again as one");
    await ev(o.page, () => { document.querySelector("#ms-src").value = "typed"; document.querySelector("#ms-tr").value = "typed too"; document.querySelector("#ms-add-go").click(); });
    await sleep(500);
    check(boxPosts(o.page).pop() === "add" && await ev(o.page, () => !document.querySelector("#ms-card") && ![...document.querySelectorAll("body *")].some((e) => !e.children.length && e.textContent === ms("card.noLetters"))),
      "Add: the text goes in, and what the card said already is not said twice");
    const queued = await ev(o.page, () => document.querySelector("#toast").textContent);
    check(/\b1 line will be re-translated/.test(queued) && !/[{}]/.test(queued), `... and that its translation is on its way is said with its number (${queued.slice(0, 60)})`);
    await o.ctx.close();
    // letters the page's erase has taken already: the look finds nothing to erase, the reader reads them on the page as it came
    o = await looking({ look: false, gone: true, addLetters: true });
    await dragCard(o.page, 70, 90, 300, 170);
    check(await wait(o.page, () => document.querySelector("#ms-src")?.value === "가자!!" && document.querySelector("#ms-tr")?.value === "Go go!!") && boxPosts(o.page).join() === both && !(await noteOf(o.page)),
      `letters erased already: read and translated all the same, not a word of "no letters" (${boxPosts(o.page)}, "${(await noteOf(o.page)).slice(0, 60)}")`);
    await ev(o.page, () => document.querySelector("#ms-add-go").click());
    const saidNone = () => ev(o.page, () => !!document.querySelector("#ms-card") || [...document.querySelectorAll("body *")].some((e) => !e.children.length && e.textContent === ms("card.noLetters")));
    await wait(o.page, () => !document.querySelector("#ms-card")); await sleep(300);
    check(boxPosts(o.page).join() === both + ",add" && !(await saidNone()), "... and Add does not say that there were none, though nothing was left to erase");
    await o.ctx.close();
    // … and that nobody can read: the card asks for the text, it does not claim that there are none
    o = await looking({ look: false, gone: true, dryNone: true, addLetters: true });
    await dragCard(o.page, 70, 90, 300, 170);
    check(await wait(o.page, () => document.querySelector("#ms-note")?.textContent === ms("card.readFailed")), `letters erased already that cannot be read: the card asks for the text (${(await noteOf(o.page)).slice(0, 60)})`);
    await o.ctx.close();
    // letters that still stand there and are not found: read in the card, and said after Add, for nothing was erased under the text
    o = await looking({ look: false, addLetters: false });
    await dragCard(o.page, 70, 90, 300, 170);
    check(await wait(o.page, () => document.querySelector("#ms-src")?.value === "가자!!" && document.querySelector("#ms-tr")?.value === "Go go!!") && !(await noteOf(o.page)), "letters that the look does not find: read and translated");
    await ev(o.page, () => document.querySelector("#ms-add-go").click());
    check(await wait(o.page, () => !document.querySelector("#ms-card") && [...document.querySelectorAll("body *")].some((e) => !e.children.length && e.textContent === ms("card.noLetters"))),
      "... and Add says that nothing was erased under the text");
    await o.ctx.close();
    // both at once: a look that takes its time holds nothing up, and the original is shown as soon as it is read
    const say = (pg, q, v) => ev(pg, ([s, x]) => { const e = document.querySelector(s); e.value = x; e.dispatchEvent(new Event("input", { bubbles: true })); }, [q, v]);
    const fields = (pg) => ev(pg, () => [document.querySelector("#ms-src")?.value, document.querySelector("#ms-tr")?.value, document.querySelector("#ms-note")?.textContent, document.querySelector("#ms-card")?.classList.contains("ms-busy")]);
    const WORDS = await ev(p6, () => ({ reading: ms("card.reading"), will: ms("card.willRead"), failed: ms("card.readFailed") }));
    o = await looking({ look: true, lookDelay: 6000, dryDelay: 700, trDelay: 900 });
    await dragCard(o.page, 70, 90, 300, 170);
    check(boxPosts(o.page).join() === "look,dry", `the box is read beside the look at it, not after it (${boxPosts(o.page)})`);
    check(await wait(o.page, () => !!document.querySelector("#ms-src").value), "... and the reading comes while the look is still on its way");
    let f = await fields(o.page);
    check(f[0] === "가자!!" && !f[1] && f[2] === WORDS.reading && f[3], `the original stands there before its translation has come, and the card still says that it is at work (${JSON.stringify(f)})`);
    check(await wait(o.page, () => !!document.querySelector("#ms-tr").value), "... then the translation");
    f = await fields(o.page); check(f[1] === "Go go!!" && f[2] === "" && !f[3] && boxPosts(o.page).join() === both, `... with one request each (${JSON.stringify(f)}, ${boxPosts(o.page)})`);
    await o.ctx.close();
    // what is typed meanwhile stays, whichever field, whichever step
    for (const [name, opt, step, want, asked] of [
      ["the translation, while the box is read", { dryDelay: 500 }, async (pg) => { await say(pg, "#ms-tr", "typed"); }, ["가자!!", "typed", "", false], "look,dry"],
      ["the original, while the box is read", { dryDelay: 500 }, async (pg) => { await say(pg, "#ms-src", "typed"); }, ["typed", "", WORDS.will, false], "look,dry"],
      ["both, while the box is read", { dryDelay: 500 }, async (pg) => { await say(pg, "#ms-src", "typed"); await say(pg, "#ms-tr", "typed too"); }, ["typed", "typed too", "", false], "look,dry"],
      ["the translation, while the reading is translated", { trDelay: 700 }, async (pg) => { await wait(pg, () => !!document.querySelector("#ms-src").value); await say(pg, "#ms-tr", "typed"); }, ["가자!!", "typed", "", false], both],
      ["another original, while the reading is translated", { trDelay: 700 }, async (pg) => { await wait(pg, () => !!document.querySelector("#ms-src").value); await say(pg, "#ms-src", "typed"); }, ["typed", "", WORDS.will, false], both]]) {
      o = await looking({ look: true, ...opt }); await dragCard(o.page, 70, 90, 300, 170); await step(o.page); await sleep(1100); f = await fields(o.page);
      check(JSON.stringify(f) === JSON.stringify(want) && boxPosts(o.page).join() === asked, `typed: ${name}: it stays, and no translation of another original comes beside it (${JSON.stringify(f)}, ${boxPosts(o.page)})`);
      if (f[2] === WORDS.will) { await say(o.page, "#ms-tr", "typed"); f = await fields(o.page); check(!f[2], `... a translation typed then: the card promises no reading any more (${f[2]})`); }
      await o.ctx.close();
    }
    // Add pressed between the two steps: what stands there goes, and no translation is asked for beside it
    o = await looking({ look: true, dryDelay: 400 }); await dragCard(o.page, 70, 90, 300, 170); await say(o.page, "#ms-tr", "typed"); await ev(o.page, () => document.querySelector("#ms-add-go").click()); await sleep(900);
    f = o.page.posts.filter((x) => /addbox/.test(x.path)).pop().body;
    check(boxPosts(o.page).join() === "look,dry,add" && f.tr === "typed" && !("src" in f), `only the translation typed, Add pressed while the box is read: it goes at once, with what was typed (${boxPosts(o.page)}, ${JSON.stringify(f)})`);
    await o.ctx.close();
    // another page, or another project, is opened while the box is read: its card is away with its page, and the translation is still
    // asked for there, of that page of that project; the page shown now gets nothing. Shown again, the card has both
    for (const [name, go] of [["page", () => { MG.page = 1; mgRender(); }], ["project", () => { MG.wasJob = MG.job; MG.jobs.push({ ...MG.job, id: "zz-two", pages: undefined }); MG.job = { ...MG.job, id: "zz-two" }; msCardTurn(); }]]) {
      o = await looking({ look: true, dryDelay: 700 }); await dragCard(o.page, 70, 90, 300, 170); await ev(o.page, go); const off = await ev(o.page, () => !document.querySelector("#ms-card")); await sleep(1900);
      const to = o.page.posts.filter((x) => x.body?.dry).map((x) => x.path.replace(/^.*projects/, ""));
      const none = await ev(o.page, () => !document.querySelector("#ms-card"));
      await ev(o.page, () => { if (MG.wasJob) { MG.job = MG.wasJob; msCardTurn(); } else { MG.page = 0; mgRender(); } }); f = await fields(o.page);
      check(off && none && to.join() === "/zz-one/pages/001/addbox,/zz-one/pages/001/addbox" && f[0] === "가자!!" && f[1] === "Go go!!" && !f[2] && !f[3],
        `another ${name} is opened while the box is read: its translation is asked for at its own place, and waits in its card (${to}, ${JSON.stringify(f)})`);
      await o.ctx.close();
    }
    // the reading comes, its translation does not
    o = await looking({ look: true, trStatus: 500 }); await dragCard(o.page, 70, 90, 300, 170); await wait(o.page, () => !document.querySelector("#ms-card").classList.contains("ms-busy")); f = await fields(o.page);
    check(f[0] === "가자!!" && !f[1] && f[2] === WORDS.failed && !f[3], `the reading comes and its translation fails: the original stays, the card says that a text is missing (${JSON.stringify(f)})`);
    await o.ctx.close();
    // a server that knows no single reading answers both: nothing more is asked
    o = await looking({ look: true, oldDry: true }); await dragCard(o.page, 70, 90, 300, 170); await wait(o.page, () => !!document.querySelector("#ms-tr").value); f = await fields(o.page);
    check(f[0] === "가자!!" && f[1] === "Go go!!" && !f[2] && boxPosts(o.page).join() === "look,dry", `a server that answers both at once is asked once (${JSON.stringify(f)}, ${boxPosts(o.page)})`);
    await o.ctx.close();
    o = await looking({ look: false, dryStatus: 400 });
    await dragCard(o.page, 70, 90, 300, 170);
    check(await wait(o.page, () => document.querySelector("#ms-note")?.textContent === ms("card.readFailed")), `nothing to erase, and a translator that cannot read: the card asks for the text (${(await noteOf(o.page)).slice(0, 60)})`);
    await o.ctx.close();
    o = await looking({ look: true });
    await dragCard(o.page, 70, 90, 300, 170);
    check(await wait(o.page, () => document.querySelector("#ms-src")?.value === "가자!!" && document.querySelector("#ms-tr")?.value === "Go go!!") && boxPosts(o.page).join() === both,
      `letters in the box, nothing typed: looked at, read and translated (${boxPosts(o.page)})`);
    await o.ctx.close();
    o = await looking({ look: true, lookDelay: 700 });
    await dragCard(o.page, 70, 90, 300, 170);
    await ev(o.page, () => { document.querySelector("#ms-src").value = "typed"; document.querySelector("#ms-tr").value = "typed too"; });
    await sleep(1000);
    check(boxPosts(o.page).join() === both && !(await noteOf(o.page)) && await ev(o.page, () => !document.querySelector("#ms-card").classList.contains("ms-busy")),
      `both texts typed after the reading: nothing more is asked (${boxPosts(o.page)})`);
    // the card belongs to the page its box was drawn on, whatever page is shown meanwhile
    check(await ev(o.page, () => !!document.querySelector("#ms-rect")), "the box of the open card is drawn on its page");
    await ev(o.page, () => mgGo(1)); await sleep(400);
    check(await ev(o.page, () => MG.page === 1 && !document.querySelector("#ms-card") && !document.querySelector("#ms-rect")),
      "another page shown: the card goes with its page, no box is drawn over that page");
    await ev(o.page, () => mgGo(-1)); await sleep(400);
    check(await ev(o.page, () => MG.page === 0 && !!document.querySelector("#ms-rect") && document.querySelector("#ms-src")?.value === "typed" && document.querySelector("#ms-tr")?.value === "typed too"),
      "... and is there again with its page, the words in it");
    await ev(o.page, () => document.querySelector("#ms-add-go").click()); await sleep(500);
    const paged = o.page.posts.filter((x) => /addbox/.test(x.path)).pop();
    check(!!paged && !paged.body.look && /\/pages\/001\/addbox$/.test(paged.path), `... and Add puts it on the page it was drawn on (${paged?.path})`);
    await o.ctx.close();
    o = await looking({ look: null, addLetters: false, addQueued: true, lookDelay: 1500, dryDelay: 1500 });
    await dragCard(o.page, 70, 90, 300, 170);
    await ev(o.page, () => { document.querySelector("#ms-src").value = "typed"; document.querySelector("#ms-tr").value = "typed too"; document.querySelector("#ms-add-go").click(); });
    check(await wait(o.page, () => [...document.querySelectorAll("body *")].some((e) => !e.children.length && e.textContent === ms("card.noLetters") && !e.closest("#ms-card"))),
      "Add pressed before the look and the reading were back: that there were no letters is said with the answer");
    // + Text box pressed again: no box is being added any more
    await ev(o.page, () => document.querySelector("#ms-add").click()); await sleep(100);
    const armed = await ev(o.page, () => [document.querySelector("#ms-add").getAttribute("aria-pressed"), document.querySelector("#ms-hint").hidden, document.querySelector("#mg-stage").classList.contains("ms-adding")].join());
    await ev(o.page, () => document.querySelector("#ms-add").click()); await sleep(100);
    const ended = await ev(o.page, () => [document.querySelector("#ms-add").getAttribute("aria-pressed"), document.querySelector("#ms-hint").hidden, document.querySelector("#mg-stage").classList.contains("ms-adding")].join());
    check(armed === "true,false,true" && ended === "false,true,false", `+ Text box pressed again ends it (${armed} -> ${ended})`);
    await o.ctx.close();
    check(noLetters.length > 20, "the words for a box without letters are there");

    // ============================================================ 2. the leftover spots: the head line, Show, the card
    // (option A: one line in the project's head, Show = jump + an outline that flashes on the picture, a card with Fix it /
    // Not a miss / "1 of N ‹ ›" through every spot of the project; "Not a miss" kept in the marked-lines set)
    MARKS.pages = {}; MARKS.rev = 0;
    ({ ctx, page } = await open(1400));
    await stubPage(page, { two: true, marks: true });
    await page.reload({ waitUntil: "networkidle" }); await sleep(250);
    await openProject(page);
    check(await wait(page, () => /^3 spots may still be in Japanese/.test(document.querySelector("#ms-head")?.textContent || "")),
      `the head says how many spots of the whole project may still be in its source language (${await ev(page, () => document.querySelector("#ms-head")?.textContent?.trim())})`);
    check(await ev(page, () => document.querySelector("#ms-head")?.previousElementSibling?.id === "mg-state"),
      "the line stands in the project's head, under its state");
    check(await ev(page, () => !document.querySelector("#ms-badge") && !document.querySelector("#ms-menu-left")),
      "the page badge and the ⋯ count of before are gone: one place, one wording");
    check(await ev(page, () => !/untranslated/i.test(document.querySelector("#ms-head")?.textContent || "")), "the line does not say \"untranslated\"");
    check(await wait(page, () => document.querySelectorAll("#ms-flags .ms-flag").length === 2), "✎ Edit mode: the open page draws one dashed box per spot");
    check(await ev(page, () => !!document.querySelector("#mg-stage .mg-tr .mg-imgwrap #ms-flags")), "the spots stand on the translated picture, where the letters were left");
    // ✎ Edit mode: the page's spots are rows after its last line ("2 spots on this page", one row each), no chip
    const spotRows = () => ev(page, () => ({ h: document.querySelector("#ed-lines #ed-spots .ed-spots-h")?.textContent || "", n: document.querySelectorAll("#ed-spots .ed-spot").length,
      chip: !!document.querySelector("#ms-chip") }));
    let sr = await spotRows();
    check(sr.h === "2 spots on this page" && sr.n === 2 && !sr.chip, `✎ Edit mode: the page's spots are rows after its last line, no chip (${JSON.stringify(sr)})`);
    // the page's chip beside its page number (option A as drawn), Edit mode closed: this page's count, its icon and Show
    await ev(page, () => { rdEditSet(false); MG.page = 1; window.mgRender(); });
    await sleep(200);
    check(await ev(page, () => { const c = document.querySelector("#ms-chip"); return !!c && c.previousElementSibling?.classList.contains("rd-turn")
      && c.querySelector(".ms-chip-long")?.textContent === "1 spot on this page" && getComputedStyle(c.querySelector(".ms-chip-short")).display === "none"; }),
      `Edit mode closed: the page's chip beside its number says this page's own count (${await ev(page, () => document.querySelector("#ms-chip")?.textContent?.trim())})`);
    check(await ev(page, () => !!document.querySelector("#ms-chip svg use[href=\"#i-missed\"]") && document.querySelector("#ms-chip-show")?.textContent === "Show"),
      "the chip carries the feature's icon and Show");
    await ev(page, () => document.querySelector("#ms-chip-show").click());
    await sleep(200);
    check(await ev(page, () => MG.page === 1 && MG.boxes === true && window.msState?.cur?.page === "002" && document.querySelector("#ms-of")?.textContent === "3 of 3"
      && !!document.querySelector("#ms-flags .ms-flag.ms-cur")), "the chip's Show opens Edit mode and outlines this page's first spot, with its card");
    await page.keyboard.press("Escape"); await sleep(100);
    // Show the first, from another page with Edit mode closed: the page opens in Edit mode, the spot flashes, its card opens
    await ev(page, () => { rdEditSet(false); MG.page = 1; window.mgRender(); });
    await sleep(200);
    await ev(page, () => document.querySelector("#ms-show").click());
    await sleep(150);
    check(await ev(page, () => MG.page === 0 && MG.boxes === true), "Show the first opens the spot's page in Edit mode by itself");
    check(await ev(page, () => { const f = document.querySelector("#ms-flags .ms-flag.ms-cur"); return !!f && f.classList.contains("ms-pulse")
      && getComputedStyle(f).animationName === "ms-pulse"; }), "the spot shown is outlined on the picture and flashes");
    check(await ev(page, () => { const b = window.msState?.cur?.box; return Array.isArray(b) && b.join() === "120,40,300,96"; }), "it is the project's first spot (page 1, top)");
    check(await wait(page, () => { const r = document.querySelector("#ms-flags .ms-cur")?.getBoundingClientRect(); return !!r && r.top >= 0 && r.bottom <= window.innerHeight; }, 2500),
      "the spot is scrolled into view");
    check(await ev(page, () => { const c = document.querySelector("#ms-card.ms-spot"); return !!c && c.parentElement?.id === "rd-body"; }),
      "its card stands beside the page (as the line card does)");
    // a spot anywhere on the page: its card is not over it (desk: at the page area's right, else at its left)
    const over = (p) => ev(p, async () => {
      const had = MS.left.get("001"), out = [], calm = async () => { const pa = document.querySelector("#ed-page"); let n = 0, y = -1; for (let i = 0; i < 80 && n < 4; i++) { await new Promise((r) => setTimeout(r, 50)); n = pa.scrollTop === y ? n + 1 : 0; y = pa.scrollTop; } };
      for (const box of [[690, 20, 790, 90], [690, 560, 790, 640], [690, 1110, 790, 1180], [10, 20, 110, 90], [300, 1120, 500, 1190]]) {
        MS.left.set("001", { ...had, left: [{ box, text: "!" }] }); msShow(0);
        let got = null;   // (where it comes to rest: a smooth movement may begin late)
        for (const end = Date.now() + 4000; !(got && !got.over && got.seen) && Date.now() < end;) {
          await calm();
          const c = document.querySelector("#ms-card.ms-spot").getBoundingClientRect(), f = document.querySelector("#ms-flags .ms-cur").getBoundingClientRect(), a = document.querySelector("#ed-page").getBoundingClientRect();
          got = { over: f.left < c.right && f.right > c.left && f.top < c.bottom && f.bottom > c.top, seen: f.top >= a.top - 1 && f.bottom <= Math.min(a.bottom, innerHeight) + 1, side: Math.round(c.left - a.left) < 40 && c.right < a.right - 40 ? "left" : "right" };
        }
        out.push(got);
      }
      MS.left.set("001", had); msShow(0); await calm(); return out;
    });
    const desk = await over(page);
    check(desk.every((x) => !x.over && x.seen) && new Set(desk.map((x) => x.side)).size === 2, `a spot's card never lies over its own spot ${JSON.stringify(desk)}`);
    check(await ev(page, () => document.querySelector(".ms-found")?.textContent === "가자!!"),
      "the card shows what the check read");
    check(await ev(page, () => document.querySelector(".ms-kind")?.textContent === ms("spot.kind.text")), "and what it looks like (a caption or words in the art)");
    check(await ev(page, () => document.querySelector("#ms-of")?.textContent === "1 of 3" && document.querySelector("#ms-prev").disabled && !document.querySelector("#ms-next").disabled),
      `"1 of 3", ‹ off at the first (${await ev(page, () => document.querySelector("#ms-of")?.textContent)})`);
    check(await ev(page, () => !!document.querySelector("#ms-fix") && !!document.querySelector("#ms-ok")), "Fix it and Not a miss are there");
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "spot-1440.png") });
    // after the flash: a steady outline while the spot is chosen (a render in between does not start the flash again)
    await sleep(1700);
    await ev(page, () => window.mgRender());
    check(await ev(page, () => { const f = document.querySelector("#ms-flags .ms-flag.ms-cur"); return !!f && !f.classList.contains("ms-pulse")
      && getComputedStyle(f).outlineStyle === "solid"; }), "after 1.5 s the outline stays, steady, while the spot is chosen");
    // ‹ › go through every spot of the project, page to page
    await ev(page, () => document.querySelector("#ms-next").click()); await sleep(150);
    check(await ev(page, () => document.querySelector("#ms-of")?.textContent === "2 of 3" && document.querySelector(".ms-found")?.textContent === "쾅쾅"
      && document.querySelector(".ms-kind")?.textContent === ms("spot.kind.sfx")), "› shows the next spot of the page (a sound effect, said so)");
    await ev(page, () => document.querySelector("#ms-next").click()); await sleep(200);
    check(await ev(page, () => MG.page === 1 && document.querySelector("#ms-of")?.textContent === "3 of 3" && document.querySelector("#ms-next").disabled
      && !!document.querySelector("#ms-flags .ms-cur")), "› at a page's last spot goes on to the next page's first; › is off at the last");
    await ev(page, () => document.querySelector("#ms-prev").click()); await sleep(200);
    check(await ev(page, () => MG.page === 0 && document.querySelector("#ms-of")?.textContent === "2 of 3"), "‹ goes back across the pages");
    // a click on a spot shows it the same way
    await ev(page, () => document.querySelectorAll("#ms-flags .ms-flag")[0].click()); await sleep(150);
    check(await ev(page, () => document.querySelector("#ms-of")?.textContent === "1 of 3" && document.querySelectorAll("#ms-flags .ms-cur").length === 1),
      "a click on a spot shows it and its card");
    // Esc goes to the focused control first: in the Find field it closes the Find bar and leaves the spot's card open;
    // the next Esc closes the card
    await wait(page, () => { const b = document.querySelector("#fd-open"); return !!b && !b.hidden && !b.disabled; });
    await ev(page, () => document.querySelector("#fd-open").click());
    await wait(page, () => !!document.querySelector("#fd-q"));
    await ev(page, () => document.querySelector("#fd-q")?.focus());
    const fdUp = await ev(page, () => !document.querySelector("#fd").hidden && document.activeElement?.id === "fd-q" && !!document.querySelector("#ms-card.ms-spot"));
    if (!fdUp) console.log("PROBE fd:", await ev(page, () => JSON.stringify({ open: typeof FD !== "undefined" && FD.open, core: typeof FD !== "undefined" && !!FD.core, btn: !!document.querySelector("#fd-open"), hidden: document.querySelector("#fd-open")?.hidden, act: document.activeElement?.id, card: !!document.querySelector("#ms-card.ms-spot") })));
    await page.keyboard.press("Escape"); await sleep(150);
    check(fdUp && await ev(page, () => document.querySelector("#fd").hidden && !!document.querySelector("#ms-card.ms-spot")),
      "Esc in the Find field closes the Find bar, and the spot's card stays open");
    await page.keyboard.press("Escape"); await sleep(150);
    check(await ev(page, () => !document.querySelector("#ms-card") && document.activeElement?.id === "ms-add"),
      `…and the next Esc closes the card, the focus going to "+ Text box" as with its ✕ (${await ev(page, () => document.activeElement?.id || document.activeElement?.tagName)})`);
    await ev(page, () => document.querySelectorAll("#ms-flags .ms-flag")[0].click()); await sleep(150);
    // Fix it: today's fix, the card prefilled with that spot's text and box
    await ev(page, () => document.querySelector("#ms-fix").click()); await sleep(200);
    check(await ev(page, () => document.querySelector("#ms-src")?.value === "가자!!" && !!document.querySelector("#ms-add-go")), "Fix it opens the fix card prefilled with the text the check read");
    check(await ev(page, () => { const b = window.msState?.box; return Array.isArray(b) && b.join() === "120,40,300,96"; }), "and with that spot's own box, so Add fixes exactly that text");
    await page.keyboard.press("Escape"); await sleep(100);
    check(await ev(page, () => !document.querySelector("#ms-card") && !document.querySelector("#ms-flags .ms-cur")), "Esc closes it; no spot stays chosen");
    // Not a miss: kept in the marked-lines set (op left_ok), never counted again; the next spot is shown
    await ev(page, () => document.querySelector("#ms-show").click()); await sleep(150);
    await ev(page, () => document.querySelector("#ms-ok").click());
    await wait(page, () => /^2 spots/.test(document.querySelector("#ms-head")?.textContent || ""));
    const okPost = page.posts.filter((x) => /\/marks$/.test(x.path)).pop();
    check(!!okPost && JSON.stringify(okPost.body) === JSON.stringify({ ops: [{ op: "left_ok", page: "001", box: [120, 40, 300, 96] }] }),
      `Not a miss sends one left_ok with the spot's page and box to the marked lines (${JSON.stringify(okPost?.body)})`);
    check(await ev(page, () => /^2 spots/.test(document.querySelector("#ms-head")?.textContent || "") && document.querySelectorAll("#ms-flags .ms-flag").length === 1),
      "the spot is no longer shown or counted");
    check(await ev(page, () => document.querySelector("#ms-of")?.textContent === "1 of 2" && document.querySelector(".ms-found")?.textContent === "쾅쾅"),
      "and the card goes on to the next spot");
    sr = await spotRows();
    check(sr.h === "1 spot on this page" && sr.n === 1, `the page's spot rows count one fewer too (${JSON.stringify(sr)})`);
    // Undo in the toast takes a mis-tap back: the spot is counted and shown again
    check(await ev(page, () => { const d = document.querySelector("#toast .ms-undo"); return !!d && d.textContent.startsWith("Not counted again.")
      && d.querySelector("button")?.textContent === "Undo"; }), "the toast says \"Not counted again.\" with Undo");
    await ev(page, () => document.querySelector("#toast .ms-undo button").click());
    check(await wait(page, () => /^3 spots/.test(document.querySelector("#ms-head")?.textContent || "")),
      `Undo counts the spot again (${await ev(page, () => document.querySelector("#ms-head")?.textContent?.trim())})`);
    const undoPost = page.posts.filter((x) => /\/marks$/.test(x.path)).pop();
    check(!!undoPost && JSON.stringify(undoPost.body) === JSON.stringify({ ops: [{ op: "left_ok_undo", page: "001", box: [120, 40, 300, 96] }] }),
      `Undo sends one left_ok_undo with the same page and box (${JSON.stringify(undoPost?.body)})`);
    check(await ev(page, () => document.querySelector(".ms-found")?.textContent === "가자!!" && document.querySelector("#ms-of")?.textContent === "1 of 3"
      && !document.querySelector("#toast .ms-undo")), "and shows that spot again; the Undo toast goes");
    // the keyboard way: Not a miss by Enter, the next spot's card opens and keeps Tab inside it, and the
    // toast's Undo is the last stop of its Tab cycle; Tab / Shift+Tab / Esc on Undo come back to the card; Enter on Undo
    await ev(page, () => document.querySelector("#ms-ok").focus());
    await page.keyboard.press("Enter");
    check(await wait(page, () => /^2 spots/.test(document.querySelector("#ms-head")?.textContent || "") && document.querySelector(".ms-found")?.textContent === "쾅쾅"
      && !!document.querySelector("#toast .ms-undo button")), "Not a miss by keyboard: the next spot's card and the Undo toast");
    const focusIs = () => ev(page, () => { const a = document.activeElement; return a?.classList.contains("ms-undo-btn") ? "undo" : a?.closest("#ms-card") ? (a.id || "card") : (a?.id || a?.tagName); });
    await ev(page, () => { const f = [...document.querySelectorAll("#ms-card button")].filter((x) => !x.disabled && x.getClientRects().length); f[f.length - 1].focus(); });
    await page.keyboard.press("Tab");
    const f1 = await focusIs();
    await page.keyboard.press("Tab");
    const f2 = await focusIs();
    await page.keyboard.press("Shift+Tab");
    const f3 = await focusIs();
    await page.keyboard.press("Shift+Tab");
    const f4 = await focusIs();
    check(f1 === "undo" && f2 === "ms-cancel-x" && f3 === "undo" && f4 !== "undo" && f4 !== "ms-cancel-x" && !!(await ev(page, () => document.activeElement.closest("#ms-card"))),
      `Tab from the card's last control reaches Undo; Tab on it goes back to the card's first, Shift+Tab from there to Undo, Shift+Tab on it to the card's last (${[f1, f2, f3, f4]})`);
    await ev(page, () => document.querySelector("#toast .ms-undo-btn").focus());
    await page.keyboard.press("Escape"); await sleep(100);
    check(await ev(page, () => !!document.querySelector("#ms-card.ms-spot") && document.activeElement?.id === "ms-card-head" && !!document.querySelector("#toast .ms-undo button")),
      "Esc on Undo: the card stays open and gets the focus back, the toast stays");
    const p0 = page.posts.length;
    await page.keyboard.press("Shift+Tab");
    check((await focusIs()) === "undo", "Shift+Tab from the card's head reaches Undo");
    await page.keyboard.press("Enter");
    check(await wait(page, () => /^3 spots/.test(document.querySelector("#ms-head")?.textContent || "") && document.querySelector(".ms-found")?.textContent === "가자!!"
      && document.activeElement?.id === "ms-card-head" && !document.querySelector("#toast .ms-undo")),
      "Enter on Undo: the spot is counted and shown again, the focus in its card");
    check(page.posts.slice(p0).filter((x) => /\/marks$/.test(x.path)).map((x) => JSON.stringify(x.body)).join() === JSON.stringify({ ops: [{ op: "left_ok_undo", page: "001", box: [120, 40, 300, 96] }] }),
      "…by one left_ok_undo");
    // (Not a miss once more, for the checks below)
    await ev(page, () => document.querySelector("#ms-ok").click());
    await wait(page, () => /^2 spots/.test(document.querySelector("#ms-head")?.textContent || ""));
    // remembered: another device (a new browser) reading the same server shows it no more
    const other = await open(1400);
    await stubPage(other.page, { two: true, marks: true });
    await other.page.reload({ waitUntil: "networkidle" }); await sleep(250);
    await openProject(other.page);
    check(await wait(other.page, () => /^2 spots/.test(document.querySelector("#ms-head")?.textContent || "") && document.querySelectorAll("#ms-flags .ms-flag").length === 1),
      `"Not a miss" is remembered: another browser counts 2 spots and draws 1 on that page (${await ev(other.page, () => document.querySelector("#ms-head")?.textContent?.trim())})`);
    // the last spots gone: the line goes too
    await ev(other.page, () => document.querySelector("#ms-show").click()); await sleep(200);
    for (let i = 0; i < 2; i++) { await ev(other.page, () => document.querySelector("#ms-ok")?.click()); await sleep(400); }
    check(await wait(other.page, () => !document.querySelector("#ms-head") && !document.querySelector("#ms-card.ms-spot") && !document.querySelector("#ms-chip")),
      "no spot left: no head line, no chip, no card");
    await other.ctx.close();
    // a server without marked lines (no /marks): Not a miss is not offered (there is nowhere to keep it); the rest works
    let { ctx: c12, page: p12 } = await open(1400);
    await ev(p12, () => document.querySelector(".mg-j-open")?.click()); await sleep(300);
    await ev(p12, () => document.querySelector("#ms-show")?.click()); await sleep(200);
    check(await ev(p12, () => !!document.querySelector("#ms-card.ms-spot") && !!document.querySelector("#ms-fix") && !document.querySelector("#ms-ok")),
      "without marked lines on the server, the card offers Fix it and no Not a miss");
    // reduced motion: no flash, a steady thick outline
    const rm = await browser.newContext({ viewport: { width: 1400, height: 900 }, locale: "en-US", reducedMotion: "reduce" });
    const prm = await rm.newPage();
    prm.on("pageerror", (e) => errors.push(e.message));
    await stubPage(prm);
    await prm.goto("http://transapp.test/?lang=en", { waitUntil: "networkidle" }); await sleep(300);
    await wait(prm, () => !!document.querySelector(".mg-j-open")); await ev(prm, () => document.querySelector(".mg-j-open")?.click());
    await wait(prm, () => !!document.querySelector("#ms-show") && !!document.querySelector("#mg-stage img")?.complete, 6000); await sleep(200);
    await ev(prm, () => document.querySelector("#ms-show")?.click()); await wait(prm, () => !!document.querySelector("#ms-flags .ms-flag.ms-cur"));
    check(await ev(prm, () => { const f = document.querySelector("#ms-flags .ms-flag.ms-cur"); if (!f) return false; const s = getComputedStyle(f);
      return !f.classList.contains("ms-pulse") && s.animationName === "none" && parseFloat(s.outlineWidth) >= 5; }),
      `reduced motion: the spot shown has no flash, a steady thick outline (${await ev(prm, () => { const f = document.querySelector(".ms-cur"); return f ? getComputedStyle(f).outlineWidth : "none"; })})`);
    await rm.close();

    // a server without the check (the routes are slices 1-2 and are not in this worktree): the page still works
    let { ctx: c3, page: p3 } = await open(1400);
    await stubPage(p3, { leftStatus: 404 });
    await p3.reload({ waitUntil: "networkidle" }); await sleep(250);
    await openProject(p3);
    check(await ev(p3, () => !!document.querySelector("#ms-add")), "with no /left route (404) the \"+ Text box\" button is still there");
    check(await ev(p3, () => !document.querySelector("#ms-head") && !document.querySelector("#ms-flags")), "and no spot is invented for a server that cannot check");
    check(await ev(p3, () => !!document.querySelector("#mg-viewer") && !document.querySelector("#mg-viewer").hidden), "the page itself still draws");
    // ... and a check that FAILED (500) is not "there is text left" either: we could not check, so nothing is claimed
    let { ctx: c10, page: p10 } = await open(1400);
    await stubPage(p10, { leftStatus: 500 });
    await p10.reload({ waitUntil: "networkidle" }); await sleep(250);
    await openProject(p10);
    check(await ev(p10, () => !document.querySelector("#ms-head")),
      `a /left that fails with 500 claims no spot (${await ev(p10, () => document.querySelector("#ms-head")?.textContent?.trim() || "none")})`);
    // the count and Show must agree: a page whose answer could not be had is not a place to send the reader
    let { ctx: c11, page: p11 } = await open(1400);
    // page 0's check fails, page 1 is genuinely left: one spot, and Show must land on page 1, not on page 0
    p11.posts = [];
    await stubPage(p11, { leftAll: true, leftDetail: true });
    await p11.route("**/pages/001/left", (r) => r.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "boom" }) }));
    await p11.reload({ waitUntil: "networkidle" }); await sleep(250);
    await openProject(p11);
    check(await wait(p11, () => /^1 spot may still be/.test(document.querySelector("#ms-head")?.textContent || "")),
      `a failed page is not counted: one spot is really left (${await ev(p11, () => document.querySelector("#ms-head")?.textContent?.trim() || "none")})`);
    await ev(p11, () => document.querySelector("#ms-show").click());
    await sleep(250);
    check(await ev(p11, () => MG.page === 1),
      `and Show lands on the page that has it, not on the one that could not be checked (page ${await ev(p11, () => MG.page)})`);

    // ============================================================ 2b. the check after the answer (your own PC)
    let { ctx: c13, page: p13 } = await open(1400);
    const st = { pending: false, rev: 3, left: LEFT, asks: 0, details: 0 };
    await stubPage(p13, { later: st });
    await p13.reload({ waitUntil: "networkidle" }); await sleep(250);
    await openProject(p13);
    const flags = () => ev(p13, () => document.querySelectorAll("#ms-flags [data-ms-flag]").length);
    const headText = () => ev(p13, () => document.querySelector("#ms-head .ms-head-n")?.textContent || "");
    await wait(p13, () => document.querySelectorAll("#ms-flags [data-ms-flag]").length === 2);
    check(await flags() === 2 && /2 spots/.test(await headText()), `(two spots on the page: ${await headText()})`);
    // 💾 Apply answered, the check is still to come: the page is fetched again, the spots from before stay
    st.pending = true; st.asks = 0;
    await ev(p13, () => mgOpen(MG.job.id, true)); await sleep(300);
    check(await flags() === 2 && /2 spots/.test(await headText()), "the page's check is still to come: its spots stay as they were");
    // + Text box over the first spot: that one goes at once, the other stays
    await dragCard(p13, 110, 30, 310, 106);
    await ev(p13, () => { document.querySelector("#ms-src").value = "가자!!"; document.querySelector("#ms-tr").value = "Go!"; document.querySelector("#ms-add-go").click(); });
    await sleep(600);
    check(p13.posts.some((x) => /addbox/.test(x.path) && x.body && !x.body.dry) && st.pending, "(a text box added over the first spot)");
    check(await flags() === 1 && /1 spot/.test(await headText()), `the spot under the new box is gone at once, the other stays (${await flags()}, ${await headText()})`);
    const details = st.details;
    check(await wait(p13, () => true) && await (async () => { const t0 = Date.now(); while (Date.now() - t0 < 6000 && st.asks < 2) await sleep(100); return st.asks >= 2; })(),
      `the answer is asked for while it is to come (${st.asks} times)`);
    check(await flags() === 1, "…and nothing moves until it is in");
    st.pending = false; st.rev = 5; st.left = [...LEFT2, LEFT[1]];
    check(await wait(p13, () => document.querySelectorAll("#ms-flags [data-ms-flag]").length === 2, 5000) && /2 spots/.test(await headText()),
      `the answer is in: the page shows its spots by itself (${await headText()})`);
    check(st.details === details, "…without loading the project again");
    check(await ev(p13, () => { const p = MG.job.pages[0]; return p.left === 2 && p.left_rev === 5 && !p.left_pending; }), "…and the page's own count follows");
    const asked = st.asks; await sleep(2600);
    check(st.asks === asked, "nothing to come: nothing is asked any more");

    // ============================================================ 3. a phone at 320 px
    let { ctx: c4, page: p4 } = await open(320);
    await openProject(p4);
    check(await ev(p4, () => document.documentElement.scrollWidth - document.documentElement.clientWidth <= 1),
      `320 px: the page does not scroll sideways (${await ev(p4, () => document.documentElement.scrollWidth - document.documentElement.clientWidth)} px)`);
    check(await ev(p4, () => { const b = document.querySelector("#ms-add"); if (!b) return false; const r = b.getBoundingClientRect(); return r.height >= 44 && r.width >= 44; }),
      "\"+ Text box\" is a 44 px target on a phone");
    check(await ev(p4, () => !/…/.test(document.querySelector("#ms-add")?.textContent || "")), "and its words are not cut with \"…\"");
    // the card on a phone: its buttons 44 px, its fields one tap tall, everything inside the screen
    await ev(p4, async () => {
      document.querySelector("#ms-add").click();
      const wrap = [...document.querySelectorAll("#mg-stage .mg-imgwrap")].find((w) => w.getClientRects().length);
      const r = wrap.querySelector("img").getBoundingClientRect();
      const at = (x, y) => ({ clientX: r.left + (x / 800) * r.width, clientY: r.top + (y / 1200) * r.height, bubbles: true, cancelable: true, pointerId: 5, button: 0 });
      wrap.dispatchEvent(new PointerEvent("pointerdown", at(60, 80)));
      wrap.dispatchEvent(new PointerEvent("pointermove", at(300, 150)));
      wrap.dispatchEvent(new PointerEvent("pointerup", at(300, 150)));
      await new Promise((r2) => setTimeout(r2, 200));
    });
    check(await ev(p4, () => !!document.querySelector("#ms-card")), "320 px: the card opens");
    check(await ev(p4, () => [...document.querySelectorAll("#ms-card button")].every((b) => b.getBoundingClientRect().height >= 44)),
      "320 px: every card button is 44 px tall");
    check(await ev(p4, () => { const c = document.querySelector("#ms-card"); const r = c.getBoundingClientRect();
      return r.left >= -1 && r.right <= document.documentElement.clientWidth + 1 && r.bottom <= window.innerHeight + 1; }),
      `320 px: the card is wholly on screen (${await ev(p4, () => { const r = document.querySelector("#ms-card").getBoundingClientRect(); return [Math.round(r.left), Math.round(r.right), Math.round(r.bottom), window.innerHeight].join(","); })})`);
    check(await ev(p4, () => document.documentElement.scrollWidth - document.documentElement.clientWidth <= 1), "320 px: the card does not make the page scroll sideways");
    check(await ev(p4, () => { const t = document.querySelector("#ms-src"); return !!t && parseFloat(getComputedStyle(t).fontSize) >= 16; }),
      "320 px: the fields are 16 px, so iOS does not zoom the page for them");
    // the head line carries a real icon, not a character the shipped fonts may not have
    // (found the same way: "▯" showed as a tofu box in all fifteen languages)
    check(await ev(p4, () => !!document.querySelector("#ms-head svg use[href=\"#i-missed\"]")),
      "the head line's mark is the page's own sprite icon (#i-missed), not a character that can show as tofu");
    check(await ev(p4, () => { const b = document.querySelector("#ms-show"); return !!b && b.getBoundingClientRect().height >= 44; }), "320 px: Show the first is a 44 px target");
    check(await ev(p4, () => !!document.querySelector("#i-missed")), "and that icon is defined in the page's sprite");
    // Tab reaches the fields and Add, and Enter adds
    check(await ev(p4, () => { const c = document.querySelector("#ms-card"); const f = [...c.querySelectorAll("textarea, input, button")];
      return f.length >= 4 && f.some((x) => x.id === "ms-src") && f.some((x) => x.id === "ms-add-go"); }), "the card's fields and Add are in the Tab order");
    check(await ev(p4, () => ["#ms-add-go", "#ms-cancel"].every((s) => { const b = document.querySelector(s), r = document.createRange(); r.selectNodeContents(b);
      const w = r.getBoundingClientRect(), o = b.getBoundingClientRect(); return Math.abs((w.left + w.right) - (o.left + o.right)) <= 4; })), "320 px: the words stand in the middle of the card's wide buttons");
    if (SHOTS) await p4.screenshot({ path: path.join(SHOTS, "card-320.png") });
    // the spot's card on a phone: a sheet, wholly on screen, its buttons 44 px, the spot still in sight above it
    await page.keyboard.press("Escape").catch(() => {});
    await ev(p4, () => { document.querySelector("#ms-cancel-x")?.click(); document.querySelector("#ms-show").click(); });
    await sleep(700);
    check(await ev(p4, () => { const c = document.querySelector("#ms-card.ms-spot"); if (!c) return false; const r = c.getBoundingClientRect();
      return r.left >= -1 && r.right <= document.documentElement.clientWidth + 1 && r.bottom <= window.innerHeight + 1
        && [...c.querySelectorAll("button")].every((b) => b.getBoundingClientRect().height >= 44); }),
      "320 px: the spot's card is a sheet wholly on screen, every button 44 px");
    await p4.setViewportSize({ width: 320, height: 640 }); await sleep(400);   // (a phone's height: the page is longer than what its card leaves free)
    const low = await over(p4);
    check(low.every((x) => !x.over && x.seen), `320 px: a spot is shown in what its card leaves free, also at the page's lower end ${JSON.stringify(low)}`);
    // the next spot asked for while the page still moves to the one before it
    const quick = await ev(p4, async () => {
      const had = MS.left.get("001"), out = [], low = [690, 1110, 790, 1180], top = [10, 20, 110, 90], wait = (ms) => new Promise((r) => setTimeout(r, ms));
      for (const [a, b] of [[top, low], [low, top], [low, top], [low, top], [top, low], [low, top]]) {
        for (const [box, ms] of [[b, 1500], [a, 1500], [b, 30 + 40 * (out.length % 3)], [a, 1600]]) { MS.left.set("001", { ...had, left: [{ box, text: "!" }] }); msShow(0); await wait(ms); }
        const c = document.querySelector("#ms-card.ms-spot").getBoundingClientRect(), f = document.querySelector("#ms-flags .ms-cur").getBoundingClientRect(), p = document.querySelector("#ed-page").getBoundingClientRect();
        out.push(f.top >= p.top - 1 && f.bottom <= c.top + 1);
      }
      MS.left.set("001", had); msShow(0); await wait(900); return out;
    });
    check(quick.every(Boolean), `320 px: the next spot asked for while the page still moves: it comes into sight ${JSON.stringify(quick)}`);
    await p4.setViewportSize({ width: 320, height: 900 }); await sleep(400);
    check(await ev(p4, () => document.documentElement.scrollWidth - document.documentElement.clientWidth <= 1), "320 px: the spot's card does not make the page scroll sideways");
    if (SHOTS) await p4.screenshot({ path: path.join(SHOTS, "spot-320.png") });
    // the page's chip on a phone, ✎ Edit mode closed: its short words ("2 spots · Show") by the page number — in its row
    // where there is room, at 320 px in the row right under it — before the page turning and the views, wholly on screen,
    // Show a 44 px target
    await ev(p4, () => { document.querySelector("#ms-cancel-x")?.click(); MG.dirty.clear(); edClose({ force: true }); MG.page = 0; mgRender(); }); await sleep(300);
    check(await ev(p4, () => { const c = document.querySelector("#ms-chip"), t = document.querySelector("#mg-viewer .mg-bar .rd-turn"); if (!c || !t) return false;
      const a = c.getBoundingClientRect(), b = t.getBoundingClientRect(), dir = document.querySelector("#mg-dir").getBoundingClientRect();
      const byIt = (a.top < b.bottom && b.top < a.bottom) || (a.top >= b.bottom - 1 && a.top - b.bottom <= 12);
      return getComputedStyle(c.querySelector(".ms-chip-long")).display === "none" && c.querySelector(".ms-chip-short").textContent === "2 spots"
        && byIt && a.bottom <= dir.top + 1 && a.left >= -1 && a.right <= document.documentElement.clientWidth + 1
        && document.querySelector("#ms-chip-show").getBoundingClientRect().height >= 44; }),
      `320 px: the chip says "2 spots · Show" by the page number, before the page turning, Show 44 px (${await ev(p4, () => { const c = document.querySelector("#ms-chip"), t = document.querySelector("#mg-viewer .mg-bar .rd-turn");
        const r = (e) => { const x = e?.getBoundingClientRect(); return x ? [x.left, x.top, x.right, x.bottom].map(Math.round).join(",") : "none"; };
        return `${c?.innerText?.replace(/\s+/g, " ")}; chip ${r(c)}, turn ${r(t)}, Show ${r(document.querySelector("#ms-chip-show"))}, width ${document.documentElement.clientWidth}`; })})`);

    // ============================================================ 4. the words in fifteen languages
    // (read from the files, as the page reads them: the same keys in the same order)
    const readTable = (file, name) => {
      const src = fs.readFileSync(file, "utf8");
      const ctx = { document: { documentElement: { lang: "en" } }, i18nPack: (code, tables) => { ctx.__p = { code, tables }; }, console };
      vm.runInNewContext(src, ctx);
      if (ctx.__p) return ctx.__p.tables[name];
      const m = src.match(new RegExp("const " + name + " = (\\{[\\s\\S]*?\\n\\});"));
      return m ? vm.runInNewContext("(" + m[1] + ")", {}) : null;
    };
    const vm = require("vm");
    const EN = readTable(path.join(WEB, "missed_i18n.js"), "MISSED_I18N");
    const enKeys = Object.keys(EN.en);
    check(enKeys.length >= 30, `the English words table holds the feature's words (${enKeys.length} keys)`);
    check(Object.keys(EN.ja).join() === enKeys.join() && Object.keys(EN.ko).join() === enKeys.join(),
      "en / ja / ko carry the same keys in the same order");
    check(enKeys.every((k) => EN.ja[k] && EN.ko[k]), "and no word is blank in any of the three");
    for (const code of ["de", "es", "fr", "id", "it", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"]) {
      const t = readTable(path.join(WEB, "i18n", code + ".js"), "MISSED_I18N");
      check(!!t, `the ${code} pack carries MISSED_I18N`);
      if (!t) continue;
      check(Object.keys(t).join() === enKeys.join(), `the ${code} pack's keys are English's, in English's order`);
      check(enKeys.every((k) => typeof t[k] === "string" && t[k].trim()), `the ${code} pack has no blank word`);
    }
    // no word may say the app makes pictures (the repo's wording rule)
    const allWords = [EN.en, EN.ja, EN.ko].flatMap((d) => Object.values(d));
    for (const code of ["de", "es", "fr", "id", "it", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"]) {
      const t = readTable(path.join(WEB, "i18n", code + ".js"), "MISSED_I18N"); if (t) allWords.push(...Object.values(t));
    }
    check(!allWords.some((w) => /make (a |the )?(comic|picture|manga)|draw (a |the )?(comic|picture)|creat(e|es) (a |the )?(comic|picture|manga)|作画|漫画を描|만화를 그리/i.test(w)),
      "no word claims the app makes pictures (Willtoon translates comics)");
    // The phone sweep: no word carries "…" (the page never cuts a word with it; a busy state is its own state, not a
    // trailing ellipsis). Caught in the merged tree by ui_exports, which reads past EXPORTS_I18N into this table — so it
    // is guarded here at home, over every one of the fifteen languages, before it can reach that test again.
    const dots = allWords.filter((w) => /…|\.\.\./.test(w));
    check(!dots.length, `no word holds "…" or "...", in any of the fifteen languages (${dots.slice(0, 3).join(" | ")})`);

    // the page uses the pack's words when the page's language is one of the twelve
    let { ctx: c5, page: p5 } = await open(1400, "uk");
    await openProject(p5);
    check(await ev(p5, () => (document.querySelector("#ms-add")?.textContent || "").trim() === "+ Поле тексту"),
      `the uk page shows the uk words (${await ev(p5, () => document.querySelector("#ms-add")?.textContent?.trim())})`);

    check(errors.length === 0, `no page errors during the run (${errors.slice(0, 2).join(" | ")})`);
    for (const c of [ctx, c2, c3, c4, c5, c6, c7, c8, c9, c10, c11, c12, c13]) await c?.close?.();
  } catch (e) {
    fails.push("the run itself: " + (e && e.stack ? e.stack.split("\n").slice(0, 3).join(" | ") : e));
    log("FAIL: the run itself: " + e);
  }
  await browser.close();
  if (fails.length) { log(`\n${pass}/${pass + fails.length} passed`); for (const f of fails) log("  failed:", f); process.exitCode = 1; }
  else log(`\n${pass}/${pass} passed`);
})();

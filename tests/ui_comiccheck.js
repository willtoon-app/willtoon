// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the comic check in the page (web/newproject.js, projects.js, reader.js, style.css; the server side is
// transapp/looks.py and jobs.py), under the site's Content-Security-Policy (web/_headers), on phones of 320 and 390 px
// and a desktop of 1280 px:
// 1. the switch "Leave blank and text-only pages out of the reading" in "More for this project": off by default, named
//    by its label, its one-line hint shown and tied to it, nothing cut, it takes the tap; ticked, it is sent as
//    options.skip_plain = true with the new project and remembered in the browser;
// 2. a real run on the stand-in server with the switch on (a made-up page and a blank one): the blank page is left out;
//    the project's note lists it as a button to the page, the page shows the mark with its kind and "Translate it
//    anyway"; so does Reader mode, also with its bars away; nothing cut or overlapping; the button sends the page redo
//    {page, what: "translate"}, the mark goes at once and stays gone after the run (the record no longer lists it);
// 3. the verdict (the project's record set in the answer the page reads): a calm note for "document" saying what was
//    found, that it runs all the same and what can be done (the switch was on / add it again with the switch on), none
//    for "comic" or "unknown"; a text page left out says "text page"; a record judged on other pages marks nothing; the
//    button waits while the project is at work; pressed with the keyboard it sends the right request and the mark goes.
// The local app: the real server (tests/e2e/stand_in_server.py: the stand-in worker and translator model, no model, no
// GPU). Every page and name is made up.
// Usage: node tests/ui_comiccheck.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_COMICCHECK_SHOTS=<folder> saves a screenshot of each view)
const fs = require("fs");
const os = require("os");
const net = require("net");
const path = require("path");
const zlib = require("zlib");
const { spawn, spawnSync } = require("child_process");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));

const REPO = path.join(__dirname, "..");
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
let pass = 0; const fails = [];
const check = (ok, msg) => { ok = !!ok; if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } return ok; };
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
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
// the API's origin is a made-up one, so the Contact box's frame source stays a whole address (a bare path is refused)
const CSP = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim()
  .replace(/\{\{API_ORIGIN\}\}/g, "https://api.example.invalid").replace(/\{\{[A-Z_]+\}\}/g, "")
  .replace(/;\s*upgrade-insecure-requests/, "");
const SHOTS = process.env.UI_COMICCHECK_SHOTS || "";

// the page's English words this test expects (web/i18n.js)
const EN = {
  label: "Leave blank and text-only pages out of the reading",
  hint: "Such pages stay as they came, untranslated.",
  doc: "This project does not look like a comic: most of its pages are plain text. It is translated all the same.",
  docOn: "Blank and text-only pages are left out and kept as they came.",
  docOff: "To leave such pages out, add the project again with “Leave blank and text-only pages out of the reading” on, under “More for this project”.",
  left: "Pages left out:",
  markBlank: "Left out (blank page): kept as it came, not translated.",
  markText: "Left out (text page): kept as it came, not translated.",
  anyway: "Translate it anyway",
  anywayTitle: "Read, erase, translate and letter this page like the others",
  anywayWait: "Possible once the project has stopped or finished",
};

// a plain white page: the comic check reads it as blank
function blankPng(w, h, crc32) {
  const chunk = (type, data) => {
    const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
    const td = Buffer.concat([Buffer.from(type, "latin1"), data]);
    const crc = Buffer.alloc(4); crc.writeUInt32BE(crc32(td));
    return Buffer.concat([len, td, crc]);
  };
  const row = Buffer.alloc(1 + w * 3, 255); row[0] = 0;
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr),
    chunk("IDAT", zlib.deflateSync(Buffer.concat(Array.from({ length: h }, () => row)))), chunk("IEND", Buffer.alloc(0))]);
}

// in the page (run by the test driver, not by the page): an element's box, whether it shows its whole text unclipped
// inside the window, whether a tap at its middle reaches it
const MEASURE = (sel) => [...document.querySelectorAll(sel)].filter((el) => el.getClientRects().length > 0).map((el) => {
  const cs = getComputedStyle(el), r = el.getBoundingClientRect();
  const cut = (e) => { const c = getComputedStyle(e); return c.textOverflow === "ellipsis" && c.overflowX !== "visible" && c.whiteSpace === "nowrap"; };
  return { sel, text: el.textContent, sw: el.scrollWidth, cw: el.clientWidth, sh: el.scrollHeight, ch: el.clientHeight, ellipsis: cut(el),
    clamp: (cs.webkitLineClamp && cs.webkitLineClamp !== "none") ? cs.webkitLineClamp : "", left: r.left, right: r.right, top: r.top, bottom: r.bottom,
    vw: document.documentElement.clientWidth, vh: window.innerHeight };
});
const BOX = (sel) => { const e = document.querySelector(sel); if (!e || !e.getClientRects().length) return null; const r = e.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom }; };
const HIT = (sel) => {
  const e = document.querySelector(sel); if (!e || !e.getClientRects().length) return false;
  const r = e.getBoundingClientRect(), x = Math.min(Math.max(r.left + r.width / 2, 1), document.documentElement.clientWidth - 1);
  const t = document.elementFromPoint(x, r.top + r.height / 2); return !!t && (t === e || e.contains(t));
};
const whole = (m) => !!m && m.sw <= m.cw + 1 && m.sh <= m.ch + 1 && !m.ellipsis && !m.clamp && m.left >= -0.5 && m.right <= m.vw + 0.5;
const why = (m) => m ? JSON.stringify({ sw: m.sw, cw: m.cw, sh: m.sh, ch: m.ch, ellipsis: m.ellipsis, clamp: m.clamp, left: Math.round(m.left), right: Math.round(m.right), vw: m.vw }) : "not shown";
const meets = (a, b) => !!a && !!b && a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;

async function openPage(browser, BASE, width, height) {
  const ctx = await browser.newContext({ viewport: { width, height }, locale: "en-US", hasTouch: width < 600, isMobile: width < 600 });
  await ctx.route(BASE + "/", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP } }); });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  const errors = [], csp = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && /Content Security Policy|integrity/i.test(m.text())) csp.push(m.text()); });
  await page.goto(BASE + "/");
  await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready, null, { timeout: 20000 });
  await page.evaluate(["__measure = " + MEASURE, "__box = " + BOX, "__hit = " + HIT, "__view = " + VIEW, "__reader = " + READER].map((s) => "window." + s).join("; "));
  return { ctx, page, errors, csp, ev: (f, a) => page.evaluate(f, a), has: (sel) => page.evaluate((s) => !!document.querySelector(s), sel) };
}
// waits for an async check in the page (page.waitForFunction takes a Promise as a yes at once)
async function until(ev, f, arg, ms) {
  const end = Date.now() + ms;
  while (Date.now() < end) { if (await ev(f, arg).catch(() => false)) return true; await sleep(400); }
  return false;
}
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name + ".png") }); } };

// the project view's comic-check parts as they stand (in the page)
const VIEW = () => {
  const q = (s) => document.querySelector(s), shown = (e) => !!e && e.getClientRects().length > 0, b = q("#mg-left-go");
  return { note: shown(q("#mg-looks")), role: q("#mg-looks")?.getAttribute("role") || "", text: shown(q("#mg-looks-text")) ? q("#mg-looks-text").textContent : "",
    label: shown(q("#mg-looks-left")) ? q("#mg-looks-left span")?.textContent || "" : "",
    items: shown(q("#mg-looks-left")) ? [...q("#mg-looks-left").querySelectorAll("button")].map((x) => x.textContent) : [],
    current: q("#mg-looks-left button[aria-current]")?.textContent || "", page: MG.page,
    mark: shown(q("#mg-left")), markText: shown(q("#mg-left")) ? q("#mg-left-text")?.textContent || "" : "",
    btn: b?.textContent || "", disabled: b ? b.disabled : null, title: b?.title || "", described: b?.getAttribute("aria-describedby") || "" };
};
// Reader mode's mark as it stands (in the page)
const READER = () => {
  const q = (s) => document.querySelector(s), pill = q("#mgr-left"), b = q("#mgr-left-go");
  return { shown: !!pill && pill.getClientRects().length > 0, opacity: pill ? getComputedStyle(pill).opacity : "", text: q("#mgr-left-text")?.textContent || "",
    btn: b?.textContent || "", disabled: b ? b.disabled : null, described: b?.getAttribute("aria-describedby") || "",
    m: window.__measure("#mgr-left")[0] || null, hit: window.__hit("#mgr-left-go"), pill: window.__box("#mgr-left"),
    top: window.__box("#mg-reader .mgr-top"), bottom: window.__box("#mg-reader .mgr-bottom"), prev: window.__box("#mgr-prev"), next: window.__box("#mgr-next"),
    calm: q("#mg-reader").classList.contains("calm"), page: MGR.page };
};

(async () => {
  const py = appPython();
  if (!py) { console.log("SKIP: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); process.exit(0); }
  const { makePage, crc32 } = await import(path.join(REPO, "tests", "e2e", "png.mjs"));
  const port = await freePort(), data = scratchDir("ui_comiccheck_"), BASE = `http://127.0.0.1:${port}`;
  const proc = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", "0"], { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
  proc.stdout.on("data", () => {}); proc.stderr.on("data", (d) => { if (process.env.UI_COMICCHECK_VERBOSE) process.stderr.write("[local] " + d); });
  for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
  const browser = await chromium.launch();
  let LAST_ID = null;   // the project the width passes made: the passes after the loop use the last one
  const comic = makePage(400, 560, [236, 232, 220], 1).toString("base64"), blank = blankPng(400, 560, crc32).toString("base64");
  try {
    for (const [w, h] of [[320, 640], [390, 844], [1280, 800]]) {
      const S = await openPage(browser, BASE, w, h);
      const { page, ev } = S;
      // the page's first load done (with projects there, it opens the top one: that must not close the box opened below)
      await until(ev, () => !!MG.info && (!MG.jobs.length || !!MG.job), null, 15000);
      await sleep(300);
      // ---- 1. the switch in "More for this project"
      const sw = await ev(() => {
        ncShow(true);
        const fold = document.querySelector("details.mg-more"); if (fold) fold.open = true;
        const cb = document.querySelector("#mg-skip"), hint = document.querySelector("#mg-skip-hint"), o = mgFormOptions();
        cb?.scrollIntoView({ block: "center" });
        return { has: !!cb, checked: cb ? cb.checked : null, sent: "skip_plain" in o ? o.skip_plain : "not sent", described: cb?.getAttribute("aria-describedby") || "",
          hint: hint && hint.getClientRects().length ? hint.textContent.trim() : "" };
      });
      const named = await page.getByRole("checkbox", { name: EN.label, exact: true }).count();
      check(sw.has && sw.checked === false && sw.sent === false && named === 1 && sw.described === "mg-skip-hint" && sw.hint === EN.hint,
        `${w} px, the switch: off by default (skip_plain false), named by its label, its one-line hint shown and tied to it (${JSON.stringify({ ...sw, named })})`);
      await sleep(150);
      const sl = await ev(() => ({ row: window.__measure("#mg-skip-row")[0] || null, hint: window.__measure("#mg-skip-hint")[0] || null,
        rowBox: window.__box("#mg-skip-row"), hintBox: window.__box("#mg-skip-hint"), sfx: document.querySelector("#mg-sfx")?.closest("label") ? (() => { const r = document.querySelector("#mg-sfx").closest("label").getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom }; })() : null,
        hit: window.__hit("#mg-skip"), size: [document.querySelector("#mg-skip"), document.querySelector("#mg-sfx")].map((e) => e ? Math.round(e.getBoundingClientRect().width) : 0) }));
      check(whole(sl.row) && whole(sl.hint) && !meets(sl.rowBox, sl.hintBox) && !meets(sl.rowBox, sl.sfx) && sl.hit && sl.size[0] > 0 && sl.size[0] === sl.size[1],
        `${w} px, the switch and its hint show whole, overlap neither each other nor the sound-effects switch, the box is as big as the other boxes and takes the tap (${why(sl.row)} ${why(sl.hint)} hit ${sl.hit} box ${sl.size})`);
      await shot(page, `switch_${w}`);
      if (await S.has("#mg-skip")) await page.locator("#mg-skip").click();
      const ticked = await ev(() => {
        let saved = null; try { saved = JSON.parse(localStorage.getItem(MG_FORM) || "null"); } catch (e) { /* none */ }
        return { checked: !!document.querySelector("#mg-skip")?.checked, sent: mgFormOptions().skip_plain, saved: saved ? saved.skip_plain : null };
      });
      const posts = [];
      const onReq = (r) => { if (r.method() === "POST" && new URL(r.url()).pathname === "/api/projects") posts.push(r.postDataBuffer()); };
      page.on("request", onReq);
      const id = await ev(async ([pics, name]) => {
        MG.files = pics.map((b, i) => new File([Uint8Array.from(atob(b), (c) => c.charCodeAt(0))], `00${i + 1}.png`, { type: "image/png" }));
        mgRenderFiles(); $("#mg-title").value = name;
        await mgStart();
        return MG.job?.id || null;
      }, [[comic, blank], `A made-up comic check ${w}`]);
      page.off("request", onReq);
      if (id) LAST_ID = id;
      const opts = (() => {
        const s = posts[0] ? posts[0].toString("latin1") : "", m = s.match(/name="options"\r\n\r\n([^\r]*)\r\n/);
        try { return m ? JSON.parse(Buffer.from(m[1], "latin1").toString("utf8")) : null; } catch (e) { return null; }
      })();
      check(ticked.checked && ticked.sent === true && ticked.saved === true && opts && opts.skip_plain === true && id,
        `${w} px, the switch ticked: sent with the new project as options.skip_plain true, remembered in this browser (${JSON.stringify({ ...ticked, options: opts ? opts.skip_plain : "none", project: !!id })})`);
      if (!id) { await S.ctx.close(); continue; }

      // ---- 2. the real run with the switch on
      await until(ev, async (jid) => { await mgLoad(); return MG.jobs.find((j) => j.id === jid)?.state === "done"; }, id, 90000);
      await ev((jid) => mgOpen(jid), id);
      const rec = await ev(() => ({ names: MG.job.pages.map((p) => p.name), state: MG.job.state,
        looks: MG.job.looks ? { verdict: MG.job.looks.verdict, skip: MG.job.looks.skip, skipped: MG.job.looks.skipped, left_out: MG.job.looks.left_out } : null }));
      const [P1, P2] = rec.names;
      check(rec.looks && rec.looks.skip === true && JSON.stringify(rec.looks.skipped) === JSON.stringify([P2]) && rec.looks.left_out?.[0]?.page === P2 && rec.looks.left_out[0].kind === "blank",
        `${w} px, the run with the switch on: the blank page, and only it, is left out with its kind (${rec.state}: ${JSON.stringify(rec.looks)})`);
      const v1 = await ev(() => { MG.page = 0; mgRender(); return window.__view(); });
      check(v1.note && v1.role === "note" && !v1.text && v1.label === EN.left && JSON.stringify(v1.items) === JSON.stringify(["page 2 (blank page)"]) && !v1.mark,
        `${w} px, the project on page 1: the note lists page 2 (blank page) as a button, says nothing of a verdict (a comic), no mark on page 1 (${JSON.stringify(v1)})`);
      if (await S.has("#mg-looks-left button")) await page.locator("#mg-looks-left button").first().click();
      await sleep(200);
      const v2 = await ev(() => window.__view());
      check(v2.page === 1 && v2.mark && v2.markText === EN.markBlank && v2.btn === EN.anyway && v2.disabled === false && v2.title === EN.anywayTitle
        && v2.described === "mg-left-text" && v2.current === "page 2 (blank page)",
        `${w} px, the list's button turns to page 2: the mark says it was left out as a blank page, "Translate it anyway" ready and tied to those words (${JSON.stringify(v2)})`);
      const l2 = await ev(() => {
        document.querySelector("#mg-left")?.scrollIntoView({ block: "center" });
        const m = (s) => window.__measure(s)[0] || null, b = window.__box;
        return { parts: ["#mg-looks", "#mg-looks-left", "#mg-left", "#mg-left-text", "#mg-left-go"].map(m), hit: window.__hit("#mg-left-go"),
          note: b("#mg-looks"), mark: b("#mg-left"), head: b("#mg-viewer .mg-head"), bar: b("#mg-viewer .mg-bar"), body: b("#rd-body") };
      });
      check(l2.parts.every(whole) && l2.note && l2.mark && l2.head && l2.bar && l2.body && !meets(l2.note, l2.head) && !meets(l2.note, l2.bar)
        && !meets(l2.mark, l2.body) && !meets(l2.mark, l2.bar) && l2.hit,
        `${w} px, the project view: the note and the mark show whole inside the window, overlap neither the head, the page bar nor the page, the button takes the tap (${l2.parts.map(why).join(" ")} hit ${l2.hit})`);
      await shot(page, `project_left_${w}`);
      // Reader mode on page 2
      await ev(() => mgrOpen());
      await page.waitForFunction(() => !document.querySelector("#mg-reader").hidden, null, { timeout: 10000 });
      await sleep(400);
      const r1 = await ev(() => window.__reader());
      check(r1.shown && r1.page === 1 && r1.text === EN.markBlank && r1.btn === EN.anyway && r1.disabled === false && r1.described === "mgr-left-text" && whole(r1.m)
        && !meets(r1.pill, r1.top) && !meets(r1.pill, r1.bottom) && !meets(r1.pill, r1.prev) && !meets(r1.pill, r1.next) && r1.hit,
        `${w} px, Reader mode on page 2: the mark and "Translate it anyway" show whole under the top bar, overlap no bar or turning button, the button takes the tap (${why(r1.m)} ${JSON.stringify({ pill: r1.pill, top: r1.top, hit: r1.hit })})`);
      await shot(page, `reader_left_${w}`);
      await ev(() => mgrCalm());
      await sleep(450);
      const r2 = await ev(() => window.__reader());
      check(r2.calm && r2.shown && r2.opacity === "1" && r2.pill && r2.pill.top <= 20 && whole(r2.m) && r2.hit,
        `${w} px, Reader mode with the bars away: the mark stays, moves up to the top and still takes the tap (${JSON.stringify({ calm: r2.calm, opacity: r2.opacity, pill: r2.pill, hit: r2.hit })})`);
      const turns = await ev(() => { mgrTo(0); const a = window.__reader().shown; mgrTo(1); const b = window.__reader().shown; return { page1: a, page2: b }; });
      check(turns.page2 && !turns.page1, `${w} px, Reader mode: the mark follows the page (none on page 1, back on page 2) (${JSON.stringify(turns)})`);
      const redo = [];
      const onRedo = (r) => { if (r.method() === "POST" && /\/redo$/.test(new URL(r.url()).pathname)) { try { redo.push(r.postDataJSON()); } catch (e) { redo.push(null); } } };
      page.on("request", onRedo);
      if (await S.has("#mgr-left-go")) await page.locator("#mgr-left-go").click();
      await page.waitForFunction(() => document.querySelector("#mgr-left")?.hidden === true, null, { timeout: 15000 }).catch(() => {});
      page.off("request", onRedo);
      const gone = await ev(() => ({ pill: document.querySelector("#mgr-left")?.hidden === true, open: MGR.open, focus: document.activeElement?.id || "" }));
      check(r1.shown && redo.length === 1 && redo[0] && redo[0].page === P2 && redo[0].what === "translate" && Object.keys(redo[0]).length === 2 && gone.pill && gone.open,
        `${w} px, "Translate it anyway" in Reader mode: it sends the page redo {page: page 2, what: translate} and the mark goes at once, the reader stays open (${JSON.stringify({ redo, ...gone })})`);
      await until(ev, async ([jid, p2]) => {
        const j = await api(`/api/projects/${encodeURIComponent(jid)}`);
        return j.state === "done" && !(j.redo || []).length && !(j.looks?.skipped || []).includes(p2) && !!j.pages?.[1]?.done;
      }, [id, P2], 60000);
      const after = await ev(async (jid) => {
        await mgOpen(jid, MG.job?.id === jid); if (MGR.open) mgrSync();
        const q = (s) => document.querySelector(s);
        return { skipped: MG.job.looks?.skipped || null, lettered: !!MG.job.pages[1]?.done, mark: !!q("#mg-left") && !q("#mg-left").hidden,
          note: !!q("#mg-looks") && !q("#mg-looks").hidden, pill: !!q("#mgr-left") && !q("#mgr-left").hidden };
      }, id);
      check(v2.mark && r1.shown && Array.isArray(after.skipped) && !after.skipped.includes(P2) && after.lettered && !after.mark && !after.note && !after.pill,
        `${w} px, after the run: the record no longer lists page 2, the page is lettered, and the mark, the note and the reader's mark that were shown are gone (${JSON.stringify(after)})`);
      await ev(() => mgrClose());

      // ---- 3. the verdict, set in the project's answer
      const FAKE = { looks: null, state: null, redo: null };
      await S.ctx.route((u) => u.pathname === `/api/projects/${id}`, async (route) => {
        if (route.request().method() !== "GET" || !FAKE.looks) return route.continue();
        const r = await route.fetch(), j = await r.json();
        j.looks = FAKE.looks; if (FAKE.state) j.state = FAKE.state; if (FAKE.redo) j.redo = FAKE.redo;
        return route.fulfill({ response: r, json: j });
      });
      const sentRedo = [];
      await S.ctx.route((u) => u.pathname === `/api/projects/${id}/redo`, async (route) => {
        try { sentRedo.push(route.request().postDataJSON()); } catch (e) { sentRedo.push(null); }
        FAKE.redo = [{ page: P1, what: "translate" }];   // as the server records it: the page asked back, the run not there yet
        return route.fulfill({ status: 200, json: { ok: true } });
      });
      const as = async (looks, state = null) => {
        FAKE.looks = looks; FAKE.state = state;
        await ev(async (jid) => { MG.page = 0; mgpSave(mgpUser(), (m) => { delete m[jid]; }); await mgOpen(jid, MG.job?.id === jid); }, id);
        await sleep(150);
        return ev(() => window.__view());
      };
      const docOff = await as({ verdict: "document", skip: false, skipped: [], n: 2, pages: { 1: "text", 2: "text" } });
      const ln = await ev(() => { const m = (s) => window.__measure(s)[0] || null, b = window.__box;
        return { note: m("#mg-looks"), text: m("#mg-looks-text"), box: b("#mg-looks"), head: b("#mg-viewer .mg-head"), bar: b("#mg-viewer .mg-bar") }; });
      await shot(page, `project_document_${w}`);
      const comicV = await as({ verdict: "comic", skip: false, skipped: [], n: 2, pages: { 1: "comic", 2: "comic" } });
      const unknownV = await as({ verdict: "unknown", skip: false, skipped: [], n: 2, pages: { 1: "unknown", 2: "unknown" } });
      check(docOff.note && docOff.role === "note" && docOff.text === EN.doc + " " + EN.docOff && !docOff.items.length && !docOff.mark && !comicV.note && !unknownV.note,
        `${w} px, the verdict: "document" (the switch off) gives the calm note with what was found, that it runs and what to do; "comic" and "unknown" give none (${JSON.stringify({ docOff: docOff.text, comic: comicV.note, unknown: unknownV.note })})`);
      check(whole(ln.note) && whole(ln.text) && !meets(ln.box, ln.head) && !meets(ln.box, ln.bar),
        `${w} px, the document note shows whole inside the window, between the head and the page bar (${why(ln.note)} ${why(ln.text)})`);
      const looksOn = { verdict: "document", skip: true, skipped: [P1], left_out: [{ page: P1, kind: "text" }], n: 2, pages: { 1: "text", 2: "comic" } };
      const docOn = await as(looksOn);
      check(docOn.note && docOn.text === EN.doc + " " + EN.docOn && JSON.stringify(docOn.items) === JSON.stringify(["page 1 (text page)"]) && docOn.mark && docOn.markText === EN.markText
        && docOn.disabled === false,
        `${w} px, "document" with the switch on and page 1 left out as text: the note says so, lists page 1 (text page), the page's mark says text page (${JSON.stringify(docOn)})`);
      await shot(page, `project_document_left_${w}`);
      const stale = await as({ ...looksOn, n: 3 });
      check(docOn.mark && stale.note && !stale.mark && !stale.items.length,
        `${w} px, a record judged on another number of pages: the note stays, no page is marked (${JSON.stringify({ mark: stale.mark, items: stale.items })})`);
      const busy = await as(looksOn, "translating");
      check(busy.mark && busy.disabled === true && busy.title === EN.anywayWait,
        `${w} px, while the project is at work: "Translate it anyway" waits, with the reason (${JSON.stringify({ disabled: busy.disabled, title: busy.title })})`);
      const ready = await as(looksOn);
      if (await S.has("#mg-left-go")) { await page.focus("#mg-left-go"); await page.keyboard.press("Enter"); }
      await page.waitForFunction(() => document.querySelector("#mg-left")?.hidden === true, null, { timeout: 15000 }).catch(() => {});
      const end = await ev(() => window.__view());
      check(ready.mark && sentRedo.length === 1 && sentRedo[0] && sentRedo[0].page === P1 && sentRedo[0].what === "translate" && !end.mark && !end.items.length && end.text === EN.doc + " " + EN.docOn,
        `${w} px, "Translate it anyway" pressed with the keyboard: it sends the page redo {page: page 1, what: translate}, the mark and the list entry go, the verdict note stays (${JSON.stringify({ sentRedo, mark: end.mark, items: end.items })})`);
      await S.ctx.unroute((u) => u.pathname === `/api/projects/${id}`).catch(() => {});
      check(S.errors.length === 0 && S.csp.length === 0, `${w} px: no page error, nothing the security policy refused (${JSON.stringify([...S.errors, ...S.csp]).slice(0, 300)})`);
      await S.ctx.close();
    }

    // (the width passes left the project's own record in place: no fake above is still routing it)

    // ---- the same page in a long-word language and in the dark: the words are the pack's own, and nothing is cut
    // (the record is set here, not taken from the width passes: their last project had its blank page re-translated by
    //  the "translate it anyway" pass above, so its `skipped` is rightly empty now)
    for (const [lang, dark] of [["de", false], ["ja", true]]) {
      const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: lang === "ja" ? "ja-JP" : "de-DE",
        colorScheme: dark ? "dark" : "light", hasTouch: true, isMobile: true });
      await ctx.route(BASE + "/", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP } }); });
      const page = await ctx.newPage(); page.setDefaultTimeout(10000);
      const errors = [], csp = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => { if (m.type() === "error" && /Content Security Policy|integrity/i.test(m.text())) csp.push(m.text()); });
      const LOOKS = { verdict: "comic", skip: true, skipped: ["002"], n: 2, left_out: [{ page: "002", kind: "blank" }], pages: { 1: "comic", 2: "blank" } };
      await ctx.route((u) => u.pathname === `/api/projects/${LAST_ID}`, async (route) => {
        if (route.request().method() !== "GET") return route.continue();
        const r = await route.fetch(), j = await r.json();
        j.looks = LOOKS;
        return route.fulfill({ response: r, json: j });
      });
      await page.goto(BASE + "/?lang=" + lang);
      await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready, null, { timeout: 20000 });
      await page.evaluate(["__measure = " + MEASURE, "__box = " + BOX, "__hit = " + HIT].map((x) => "window." + x).join("; "));
      const ev2 = (f, a) => page.evaluate(f, a);
      const got = await ev2(async (jid) => {
        await mgOpen(jid, MG.job?.id === jid);
        MG.page = 1; mgRender();
        await new Promise((r) => setTimeout(r, 250));   // let any refresh from the route land first
        MG.page = 1; mgRender(); mgLooksRender();        // then draw the looks on that page
        await new Promise((r) => setTimeout(r, 100));
        document.querySelector("#mg-left")?.scrollIntoView({ block: "center" });
        const w = window.__measure;
        const vis = (s) => { const e = document.querySelector(s); return !!e && e.getClientRects().length > 0; };
        return { lang: uiLang(), scheme: matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light",
                 mark: document.querySelector("#mg-left-text")?.textContent || "",
                 label: document.querySelector("#mg-looks-left span")?.textContent || "",
                 btn: document.querySelector("#mg-left-go")?.textContent || "",
                 shown: { box: vis("#mg-left"), list: vis("#mg-looks"), btn: vis("#mg-left-go") },
                 m: w("#mg-left")[0] || null, mb: w("#mg-left-text")[0] || null, bb: w("#mg-left-go")[0] || null,
                 lm: w("#mg-looks")[0] || null, lb: w("#mg-looks-left")[0] || null };
      }, LAST_ID);
      // the pack's own words, not English, and every part whole in the window
      const pack = await ev2((l) => ({ left: I18N[l]["looks.left"], mark: I18N[l]["looks.mark"].replace("{kind}", I18N[l]["looks.kind.blank"]), any: I18N[l]["looks.anyway"] }), got.lang);
      check(got.lang === lang && got.scheme === (dark ? "dark" : "light") && got.label === pack.left && got.btn === pack.any && got.mark === pack.mark
        && got.shown.box && got.shown.btn && (!got.m || whole(got.m)) && (!got.mb || whole(got.mb)) && (!got.bb || whole(got.bb)),
        `${lang}${dark ? " (dark)" : ""}: the page's own words, the mark and its button whole (${JSON.stringify({ lang: got.lang, scheme: got.scheme, label: got.label, btn: got.btn, mark: got.mark, m: why(got.m), shown: got.shown })})`);
      check(errors.length === 0 && csp.length === 0, `${lang}${dark ? " (dark)" : ""}: no page error, nothing the security policy refused (${JSON.stringify([...errors, ...csp]).slice(0, 200)})`);
      if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `mark_${lang}_${dark ? "dark" : "light"}.png`) });
      await ctx.close();
    }


    // ---- the left-out list past 12 pages: the page on screen keeps its own button and aria-current
    {
      const S3 = await openPage(browser, BASE, 390, 844);
      const { page, ev } = S3;
      const names = Array.from({ length: 20 }, (_, i) => String(i + 1).padStart(3, "0"));   // pages 1..20 of 22
      const many = { verdict: "comic", skip: true, skipped: names, n: 22,
                     left_out: names.map((p) => ({ page: p, kind: "blank" })), pages: Object.fromEntries(names.map((p, i) => [i + 1, "blank"])) };
      // the record on the job the page holds, 22 pages in all, then re-render (no server round-trip needed: the list is
      // pure rendering of job.looks + MG.page)
      await ev(async (jid) => { await mgOpen(jid, MG.job?.id === jid); }, LAST_ID);   // the page needs a project to draw a list from
      const listAt = async (i) => ev(async ([pg, lk]) => {
        MG.job.looks = lk; MG.job.pages = Array.from({ length: 22 }, (_, k) => ({ name: String(k + 1).padStart(3, "0") }));
        MG.page = pg; mgLooksRender();
        const box = document.querySelector("#mg-looks-left");
        const btns = [...box.querySelectorAll("button")];
        return { shown: btns.length, texts: btns.map((b) => b.textContent), current: box.querySelector("button[aria-current]")?.textContent || "",
                 plus: [...box.querySelectorAll("span")].map((s) => s.textContent).join("|"), hasCurrent: !!box.querySelector("button[aria-current]") };
      }, [i, many]);
      const first = await listAt(0);
      const far = await listAt(19);   // page 20: the last left-out one, past the 12 drawn
      check(first.shown === 12 && first.plus.includes("+8") && first.hasCurrent && first.current.startsWith("page 1 "),
        `20 left out from page 1: 12 buttons, +8, the first marked current (${JSON.stringify(first)})`);
      check(far.shown === 12 && far.plus.includes("+8") && far.hasCurrent && far.current.startsWith("page 20 "),
        `20 left out while on page 20 (past the 12 shown): its own button is shown and marked current (${JSON.stringify(far)})`);
      await S3.ctx.close();
    }

    // ---- a reload in the middle of a run: the marks come back from the server's record
    {
      const S4 = await openPage(browser, BASE, 390, 844);
      const { page, ev } = S4;
      const LOOKS4 = { verdict: "comic", skip: true, skipped: ["002"], n: 2, left_out: [{ page: "002", kind: "blank" }], pages: { 1: "comic", 2: "blank" } };
      await S4.ctx.route((u) => u.pathname === `/api/projects/${LAST_ID}`, async (route) => {
        if (route.request().method() !== "GET") return route.continue();
        const r = await route.fetch(), j = await r.json();
        j.looks = LOOKS4;
        return route.fulfill({ response: r, json: j });
      });
      await ev(async (jid) => { await mgOpen(jid, MG.job?.id === jid); MG.page = 1; mgRender(); mgLooksRender(); }, LAST_ID);
      const before = await ev(() => ({ mark: !document.querySelector("#mg-left").hidden, items: [...document.querySelectorAll("#mg-looks-left button")].length }));
      await page.reload();
      await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready, null, { timeout: 20000 });
      await page.evaluate(["__view = " + VIEW].map((x) => "window." + x).join("; "));
      await page.evaluate(async (jid) => { await mgOpen(jid, MG.job?.id === jid); }, LAST_ID);
      await page.waitForFunction(() => MG.job && MG.job.pages && MG.job.pages.length > 1, null, { timeout: 15000 });
      // after the reload, the record is what the server holds: the marks come back with it, no page state was remembered
      const after = await page.evaluate(() => { MG.page = 1; mgRender(); mgLooksRender(); const v = window.__view(); return { mark: v.mark, markText: v.markText, items: v.items.length, btn: v.btn }; });
      check(before.mark && after.mark && after.markText.length > 0 && after.items >= 1 && after.btn.length > 0,
        `a reload in the middle: the left-out page is marked again, with its button (${JSON.stringify({ before, after })})`);
      await S4.ctx.close();
    }
  } catch (e) {
    check(false, "the test ran through: " + (e && e.stack || e));
  } finally {
    await browser.close();
    proc.kill();
  }
  console.log(`${pass}/${pass + fails.length} passed`);
  if (fails.length) { fails.forEach((f) => console.log("  failed:", f)); process.exit(1); }
  process.exit(0);
})();

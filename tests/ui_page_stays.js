// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of four small things a hand or an eye stumbled over, against the local app (the real server with the stand-in
// worker, no model, no GPU) and the hosted page:
// 1. after 💾 Apply, Undo and Redo the translated page is never white: its picture stays until the new one is loaded, with the
//    letters shown over it by A− / A+ (web/projects.js mgPicsHeld / mgPicKeep), in Side by side the original too; each frame the
//    browser paints is looked at while the new picture is held back; a picture that never comes leaves no old one in its place;
// 2. Reader mode: pressing a side button again and again without moving the mouse turns a page at every press, also after a
//    pause (web/reader.js, web/style.css); the button goes when the mouse leaves it; a finger's taps turn a page each;
// 3. ✎ Edit mode: the chosen text box's thick frame stands outside the box: no pixel inside the box has its colour;
// 4. Proper nouns: ✎ on a name at the list's lower end brings the form's Save button into sight, + Proper noun too.
// Usage: node tests/ui_page_stays.js [chromium|firefox|webkit]   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python
// that runs the app; UI_STAYS_SHOTS=<folder> saves screenshots)
const fs = require("fs");
const path = require("path");
const KIND = process.argv[2] || "chromium";
const browserType = require(path.join(process.env.HOME, "node_modules", "playwright"))[KIND];
const F = require("./ui_find.js"), { localProject, sleep, log } = F;
const SHOTS = process.env.UI_STAYS_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
let pass = 0;
const fails = [], J = JSON.stringify;
function check(ok, what) { if (ok) { pass++; log("ok  ", what); } else { fails.push(what); log("FAIL", what); } }

/** Every painted frame: what the translated page shows. white = no <img> of it, or one without a picture (left: the same of the
 * original in Side by side), why = what stood there in the first such frame; bare = its old picture while the letters shown over it
 * are gone (only looked at where `held` says there were some). */
const watch = (page) => page.evaluate(() => {
  const W = window.__w = { on: true, n: 0, white: 0, left: 0, bare: 0, t0: performance.now(), held: false, srcs: [], first: null };
  const look = () => {
    if (!W.on) return;
    const at = (side) => [...document.querySelectorAll(`#mg-stage ${side} .mg-imgwrap img`)].find((x) => getComputedStyle(x).visibility !== "hidden");
    const o = document.querySelector("#mg-stage .mg-orig") && at(".mg-orig"); if (document.querySelector("#mg-stage .mg-orig") && !(o?.complete && o.naturalWidth > 1)) W.left++;
    const im = at(".mg-tr"), src = im?.getAttribute("src") || "";
    W.n++; if (!im || !im.complete || im.naturalWidth < 2) { W.white++;
      W.why ||= [Math.round(performance.now() - W.t0), document.querySelector("#mg-stage .mg-tr")?.innerText.slice(0, 40), ...[...document.querySelectorAll("#mg-stage .mg-tr .mg-imgwrap img")].map((x) => [x.className, x.parentElement.className, x.complete, x.naturalWidth, src.slice(0, 12)].join(" "))]; }
    else { if (W.srcs[W.srcs.length - 1] !== src) W.srcs.push(src); W.first ||= src; }
    if (W.held && src === W.first && !document.querySelector("#mg-stage .mv-show, #mg-stage .mv-last")) W.bare++;
    requestAnimationFrame(look);
  };
  requestAnimationFrame(look);
});
const seen = (page) => page.evaluate(() => { const w = window.__w; w.on = false; return { n: w.n, white: w.white, left: w.left, bare: w.bare, pics: w.srcs.length, ...(w.why ? { why: w.why } : {}) }; });
const quiet = (page) => page.waitForFunction(() => { const im = document.querySelector("#mg-stage .mg-tr img[data-dr]"); return MG.job?.state === "done" && [...document.querySelectorAll("#mg-stage .mg-imgwrap img")].every((x) => x.complete && x.naturalWidth > 1) && !MG.applyRun && !MG.applying && !HI.busy && im?.complete && im.naturalWidth > 1 && im.getAttribute("src") === mgUrl("out", mgCur()) && getComputedStyle(im).visibility !== "hidden"; }, null, { timeout: 40000 }).then(() => true, () => false);

/** One step whose new picture comes `hold` ms late, each painted frame looked at -> {n, white, bare, pics} */
async function step(page, go, held = false) {
  await watch(page); if (held) await page.evaluate(() => { window.__w.held = true; });
  const v = await page.evaluate(() => mgCur().v);
  await go(); await page.waitForFunction((x) => mgCur()?.v !== x, v, { timeout: 40000 });
  const ok = await quiet(page); await sleep(300);
  return { ok, ...(await seen(page)) };
}

(async () => {
  const browser = await browserType.launch();
  let L = null, H = null;
  try {
    L = await localProject(browser, "ui_page_stays");
    if (!L) { log("no Python for the app: skipped"); process.exit(0); }
    const { page, ev, errors, csp } = L;
    const shot = async (n) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${KIND}_${n}.png`) }); };

    // ---- 1. the page is never white
    let hold = 700, gone = false;
    await L.ctx.route(/\/file\/(out|src)\//, async (route) => { if (gone && /\/out\//.test(route.request().url())) return route.abort().catch(() => {}); await sleep(hold); await route.continue().catch(() => {}); });
    await ev(() => { MG.page = 0; mgRender(); if (!edOn()) edOpen({ quiet: true }); edView("tr", { noStore: true }); }); await quiet(page);
    const id = await ev(() => mgCur().units[0].id);
    await ev((i) => edPick(i), id); await sleep(250);
    for (let i = 0; i < 2; i++) { await page.click('#ed-bb [data-ed-size="-1"]'); await sleep(150); }
    await sleep(300);
    const prev = await ev(() => !!document.querySelector("#mg-stage .mv-show > .mv-new"));
    const wait = await ev((i) => { const b = document.querySelector(`#mg-stage .mg-tr .mg-box[data-u="${i}"]`), s = getComputedStyle(b), f = getComputedStyle(b, "::before"); return { cls: b.classList.contains("wait"), line: f.borderTopStyle, w: f.borderTopWidth, ring: s.boxShadow }; }, id);
    check(wait.cls && wait.line === "dashed" && wait.w === "3px" && wait.ring === "none", `a chosen text box with a change not applied yet: its one frame is dashed (${J(wait)})`);
    let r = await step(page, () => page.click("#mg-apply"), prev);
    check(r.ok && r.n > 20 && !r.white, `💾 Apply: ${r.n} painted frames, the page white in none (${J(r)})`);
    check(!r.bare && (KIND !== "chromium" || prev), `… and the letters shown over it stay until the new picture is there (shown: ${prev}, bare: ${r.bare})`);
    check(await ev(() => !document.querySelector("#mg-stage .mv-last, #mg-stage .pic-last") && document.querySelectorAll("#mg-stage .mg-tr .mg-imgwrap img").length === 1), "… then nothing of the old picture is left");
    r = await step(page, () => page.click("#hi-undo")); check(r.ok && !r.white, `Undo: white in none of ${r.n} (${J(r)})`);
    r = await step(page, () => page.click("#hi-redo")); check(r.ok && !r.white, `Redo: white in none of ${r.n} (${J(r)})`);
    // Side by side; another page in between: that one's picture is its own from the start
    await ev(() => edView("side", { noStore: true })); await quiet(page);
    r = await step(page, () => page.click("#hi-undo")); check(r.ok && !r.white && !r.left, `Side by side, Undo: neither side white in any of ${r.n} (${J(r)})`);
    const names = await ev(async () => { const a = mgCur().name; mgGo(1); await 0; const im = document.querySelector("#mg-stage .mg-tr img[data-dr]"); return { a, b: mgCur().name, dr: im.dataset.dr, src: im.getAttribute("src") === mgUrl("out", mgCur()), old: document.querySelectorAll("#mg-stage .mg-tr .mg-imgwrap img").length > 1 }; });
    check(names.a !== names.b && names.dr === names.b && names.src && !names.old, `another page never shows the picture of the one before (${J(names)})`);
    await ev(() => mgGo(-1)); await quiet(page);
    // the new picture does not come: the old one does not stand for it
    await ev(() => edView("tr", { noStore: true })); await quiet(page); gone = true;
    const v0 = await ev(() => mgCur().v); await page.click("#hi-redo"); await page.waitForFunction((x) => mgCur()?.v !== x, v0, { timeout: 40000 }); await sleep(900);
    check(await ev(() => { const im = document.querySelector("#mg-stage .mg-tr img[data-dr]"); return im.getAttribute("src") === mgUrl("out", mgCur()) && getComputedStyle(im).visibility !== "hidden" && document.querySelectorAll("#mg-stage .mg-tr .mg-imgwrap img").length === 1; }), "a picture that cannot be loaded: the page says so as before, no old picture stands for it");
    gone = false; hold = 0; await ev(() => mgRender()); await quiet(page);

    // ---- 3. the chosen box's thick frame
    await ev((i) => { edPick(null); }, id); await sleep(200);
    const inside = async (chosen) => {
      if (chosen) await ev((i) => edPick(i), id); else await ev(() => edPick(null)); await page.mouse.move(2, 2); await ev(() => document.activeElement?.blur()); await sleep(350);
      const b = await ev((i) => { const r = document.querySelector(`#mg-stage .mg-tr .mg-box[data-u="${i}"]`).getBoundingClientRect(); return { x: r.left, y: r.top, width: r.width, height: r.height }; }, id);
      const clip = { x: Math.ceil(b.x) + 1, y: Math.ceil(b.y) + 1, width: Math.floor(b.width) - 3, height: Math.floor(b.height) - 3 };
      const inn = (await page.screenshot({ clip })).toString("base64"), out = (await page.screenshot({ clip: { x: Math.max(0, b.x - 8), y: Math.max(0, b.y - 8), width: b.width + 16, height: b.height + 16 } })).toString("base64");
      return ev(async ([x, y]) => { const n = async (b64) => { const im = new Image(); im.src = "data:image/png;base64," + b64; await im.decode(); const c = document.createElement("canvas"); c.width = im.width; c.height = im.height; const g = c.getContext("2d"); g.drawImage(im, 0, 0);
        const d = g.getImageData(0, 0, c.width, c.height).data; let k = 0; for (let i = 0; i < d.length; i += 4) if (d[i] > 150 && d[i + 1] < 90 && d[i + 2] < 80) k++; return k; }; return [await n(x), await n(y)]; }, [inn, out]);
    };
    const sel = await inside(true); await shot("chosen_box");
    check(sel[0] === 0 && sel[1] > 200, `the chosen text box: its thick frame is there and stands outside the box (its colour inside: ${sel[0]} pixels, with the 8 px around: ${sel[1]})`);

    // ---- 2. Reader mode's side buttons
    await ev(() => { edPick(null); edClose(); }); await sleep(300); await ev(() => { mgrSetStrip(false); mgrOpen("tr"); mgrTo(0); }); await sleep(400);
    const at = await ev(() => { const r = document.querySelector("#mgr-next").getBoundingClientRect(), p = document.querySelector("#mgr-prev").getBoundingClientRect(), c = (q) => [q.left + q.width / 2, q.top + q.height / 2]; return MGR.rtl ? { on: c(p), back: c(r) } : { on: c(r), back: c(p) }; });
    const no = () => ev(() => [MGR.page, document.querySelector("#mg-reader").classList.contains("calm")]);
    await page.mouse.move(at.on[0] - 60, at.on[1]); await page.mouse.move(at.on[0], at.on[1], { steps: 4 });
    const hit = async () => { await page.mouse.down(); await page.mouse.up(); await sleep(120); return no(); };
    await sleep(3000); const rest = await no(), one = await hit(); await sleep(3000); const two = await hit(); await shot("reader_rest");
    check(rest[1] && rest[0] === 0 && one[0] === 1 && two[0] === 2, `Reader mode, the mouse resting on a side button, 3 s between the presses: each press turns a page (${J([rest, one, two])})`);
    await page.mouse.move(at.on[0], at.on[1] - 220, { steps: 3 }); await sleep(400);
    const off = await ev(() => { const r = document.querySelector("#mg-reader"), c = r.classList.contains("calm"), s = [...r.querySelectorAll(".mgr-nav")].map((b) => getComputedStyle(b)); return { c, out: s.every((x) => x.opacity === "0" && x.pointerEvents === "none") }; });
    check(!off.c || off.out, `… the button goes with the bars once the mouse leaves it (${J(off)})`);
    // presses close to each other, the bars shown: they stay up
    await ev(() => { mgrTo(0); mgrPoke(); }); await page.mouse.move(at.on[0], at.on[1], { steps: 4 }); await sleep(1500); await hit(); await sleep(1500); const q1 = await no(); await hit(); await sleep(1500); const q2 = await no();
    check(!q1[1] && !q2[1] && q2[0] === 2, `… presses 1.5 s apart keep the bars up and turn a page each (${J([q1, q2])})`);
    await page.mouse.move(700, 400); await ev(() => mgrClose()); await sleep(200);

    // ---- 4. Proper nouns
    await ev(async () => { const set = {}; for (let i = 1; i <= 18; i++) set["名前" + "一二三四五六七八九"[i % 9] + i] = "Made-up name " + i; await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/edits`, { what: "names", names: { set } }); await mgLoad(); await mgOpen(MG.job.id, true); }).catch((e) => log("names:", e.message.split("\n")[0]));
    await ev(() => { edOpen({ quiet: true }); }); await sleep(300); await page.keyboard.press("Control+f"); await sleep(400);
    await ev(() => { fdTab("names", true); }); await sleep(400);
    const inSight = () => ev(() => { const b = document.querySelector("#fd-names .nm-form:not([hidden]) .nm-save"); if (!b) return "no form"; const r = b.getBoundingClientRect(), x = r.left + r.width / 2; return [r.top + 2, r.bottom - 2].every((y) => { const e = document.elementFromPoint(x, y); return !!e && (e === b || b.contains(e)); }); });
    const low = await ev(() => { const L0 = [...document.querySelectorAll("#fd-names .nm-row .nm-edit")].filter((b) => { const r = b.getBoundingClientRect(); return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b || b.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); }); const b = L0[L0.length - 1]; b?.setAttribute("data-low", "1"); return { n: document.querySelectorAll("#fd-names .nm-row").length, seen: L0.length }; });
    if (low.seen) { await page.click("#fd-names [data-low]"); await sleep(300); }
    check(low.n >= 18 && low.seen > 0 && low.seen < low.n && await inSight() === true, `Proper nouns: ✎ on the lowest name in sight (${low.seen} of ${low.n}) brings its Save button into sight (${await inSight()})`); await shot("names_low");
    await page.keyboard.press("Escape"); await sleep(200); await ev(() => { document.querySelector("#nm-add-sw").scrollIntoView({ block: "end" }); }); await page.click("#nm-add-sw"); await sleep(300);
    check(await inSight() === true, `+ Proper noun at the list's end: its Save button is in sight (${await inSight()})`);
    const seenCsp = csp.filter((v) => !(KIND === "webkit" && /style-src-elem inline/.test(v)));   // (its screenshots add a style of their own, as in ui_why.js)
    check(!errors.length && !seenCsp.length, "no page error, no CSP violation" + (errors.length || seenCsp.length ? ": " + [...errors, ...seenCsp].slice(0, 3).join(" | ") : ""));

    // ---- 2 again, a finger
    if (KIND !== "firefox") {
      const cx = await browser.newContext({ viewport: { width: 390, height: 760 }, hasTouch: true, isMobile: true, locale: "en-US" }), p = await cx.newPage();
      await p.goto(L.BASE + "/"); await p.waitForFunction(() => typeof MG !== "undefined" && MG.ready, null, { timeout: 20000 });
      await p.evaluate(async (j) => { await mgOpen(j); mgrSetStrip(false); mgrOpen("tr"); mgrTo(0); }, L.jid); await sleep(500);
      const b = await p.evaluate(() => { const r = document.querySelector(MGR.rtl ? "#mgr-prev" : "#mgr-next").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
      const got = []; for (let i = 0; i < 2; i++) { await sleep(1600); await p.touchscreen.tap(...b); await sleep(150); got.push(await p.evaluate(() => MGR.page)); }
      check(J(got) === "[1,2]", `a finger on the side button, 1.6 s between the taps: a page at each (${J(got)})`); await cx.close();
    }

  } catch (e) {
    check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.stack);
  } finally {
    await browser.close().catch(() => {});
    L?.proc?.kill("SIGTERM"); H?.stand?.kill?.("SIGTERM");
    log(`RESULT (${KIND}): ${pass} passed, ${fails.length} failed`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
})();

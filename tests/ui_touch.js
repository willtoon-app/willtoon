// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the finger drags in ✎ Edit mode, with real touch events (Chromium, Input.dispatchTouchEvent: the browser
// itself decides between scrolling and dragging, as on a phone; page.mouse and synthetic pointer events do not show that),
// against the local app (tests/e2e/stand_in_server.py: no model, no GPU). A phone, a tablet upright and sideways:
//   + Text box: a drag in four directions makes the box that was drawn and scrolls nothing; a touch the browser takes away
//     (touchcancel) makes no box and opens no card; beside that the page still scrolls under a finger;
//   a chosen text: moved by a drag, resized by its corner handle;
//   Draw: a brush stroke and an eraser stroke are one step each, the Scroll tool scrolls the page at × 4;
//   the lines list, point by point (Chromium 320 / 390 / 768 px, WebKit 390, Firefox 320): the areas of a line's tick, its
//   number, "Correct the source" and its field are a finger's size and none lies over another or over the line's words;
//   failure notes on a phone: several at once keep to the lower part of the window, each stands long enough to be read, the
//   newest its whole time, and the middle of the page stays free for the finger; the same words again are the same note, its
//   time begun anew; thirty files too big at once are one short note;
//   no page error.
// Usage: node tests/ui_touch.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_TOUCH_SHOTS=<folder> saves screenshots; UI_TOUCH_ONLY=lines runs the lines list alone, =notes the failure notes; UI_TOUCH_TRY=css,cancel lays a trial
// fix over the page, to compare)
const fs = require("fs");
const path = require("path");
const { chromium, firefox, webkit } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, sleep, log } = require("./ui_find.js");
const SHOTS = process.env.UI_TOUCH_SHOTS || "", TRY = (process.env.UI_TOUCH_TRY || "").split(",").filter(Boolean);
const SIZES = [[390, 844], [768, 1024], [1024, 768]];
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
let pass = 0;
const fails = [], J = JSON.stringify;
function check(ok, what) { if (ok) { pass++; log("ok  ", what); } else { fails.push(what); log("FAIL", what); } }

// ---- the lines list under a finger: what each point of a row belongs to (runs in the page). Three rows: a short line, a long
// one, a chosen one with a number of three digits. -> the sizes of the areas and every point that belongs to a wrong one
const PRESS = () => {
  const kind = (e) => (e?.closest?.(".ln-mk") ? "tick" : e?.closest?.("button.ln-n") ? "number" : e?.closest?.(".mg-src-edit") ? "source" : e?.closest?.(".ln-tr textarea") ? "field" : "");
  const u = mgCur().units, was = u[1].id, out = { size: {}, wrong: [] };
  u[1].id = 128; mgRenderUnits();
  try {
    const rows = lnRows(), long = u.length > 2 ? 2 : 0;
    rows.forEach((r, i) => {
      if (i === long) r.querySelector(".mg-src-text").textContent = "とても長いせりふがここに入っていて二行か三行になります";
      r.classList.toggle("sel", i === 1);
      r.scrollIntoView({ block: "center" });
      const parts = { tick: r.querySelector(".ln-mk"), number: r.querySelector("button.ln-n"), source: r.querySelector(".mg-src-edit"), field: r.querySelector(".ln-tr textarea") };
      const say = (what, x, y, k) => { const m = `row ${i + 1}: ${what} is ${k || "nobody's"}`; if (!out.wrong.some((w) => w.startsWith(m))) out.wrong.push(`${m} at ${Math.round(x)},${Math.round(y)}`); };
      for (const [k, el] of Object.entries(parts)) {
        if (!el) { out.wrong.push(`row ${i + 1}: no ${k}`); continue; }
        const q = el.getBoundingClientRect(), z = out.size[k] ||= [1e9, 1e9]; z[0] = Math.min(z[0], Math.round(q.width * 10) / 10); z[1] = Math.min(z[1], Math.round(q.height * 10) / 10);
        // (a round corner may be nobody's, never another's; the middle lines are its own from edge to edge)
        for (let y = q.top + 1; y < q.bottom; y += 2) for (let x = q.left + 1; x < q.right; x += 2) { const h = kind(document.elementFromPoint(x, y)); if (h && h !== k) say(`a point of the ${k}`, x, y, "the " + h + "'s"); }
        for (let x = q.left + 1; x < q.right; x += 2) if (kind(document.elementFromPoint(x, q.top + q.height / 2)) !== k) say(`the ${k}'s middle line`, x, q.top + q.height / 2, kind(document.elementFromPoint(x, q.top + q.height / 2)));
        for (let y = q.top + 1; y < q.bottom; y += 2) if (kind(document.elementFromPoint(q.left + q.width / 2, y)) !== k) say(`the ${k}'s upright line`, q.left + q.width / 2, y, kind(document.elementFromPoint(q.left + q.width / 2, y)));
      }
      const g = document.createRange(); g.selectNodeContents(r.querySelector(".mg-src-text"));
      for (const q of g.getClientRects()) for (let y = q.top + 1; y < q.bottom; y += 2) for (let x = q.left + 1; x < q.right; x += 2) { const h = kind(document.elementFromPoint(x, y)); if (h) say("a point of the words", x, y, "the " + h + "'s"); }
    });
  } finally { u[1].id = was; mgRenderUnits(); }
  return out;
};
// ---- failure notes: what stands when, every 100 ms (runs in the page). plan = [[ms after the start, words, its time]]
const NOTES = (plan) => new Promise((done) => {
  const q = document.querySelector("#toast"), t0 = performance.now(), out = plan.map(() => ({ from: null, to: null })), end = Math.max(...plan.map((p) => p[0])) + 24000;
  let top = innerHeight, held = 0, most = 0; q.replaceChildren();
  plan.forEach(([at, words, ms]) => setTimeout(() => toast(words, true, ms), at));
  const tick = setInterval(() => {
    const now = performance.now() - t0, on = [...q.querySelectorAll("div")].filter((d) => d.getClientRects().length);
    for (const d of on) { const i = plan.findIndex((p) => p[1] === d.textContent), r = d.getBoundingClientRect(); if (i < 0) continue; out[i].from ??= now; out[i].to = now; top = Math.min(top, r.top); }
    most = Math.max(most, on.length); if (document.elementFromPoint(innerWidth / 2, innerHeight / 2)?.closest("#toast")) held++;
    if (now > end || (now > plan[plan.length - 1][0] + 500 && !q.querySelector("div"))) { clearInterval(tick); done({ out: out.map((o, i) => (o.from === null ? null : [Math.round(o.from - plan[i][0]), Math.round(o.to - o.from)])), top: Math.round(top), half: innerHeight / 2, held, most, over: now > end }); }
  }, 100);
});
async function notes([w, h]) {
  const browser = await chromium.launch(), L = await localProject(browser, "ui_touch", { viewport: { width: w, height: h }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
  if (!L) { await browser.close(); return; }
  const { page, ev, ctx, errors } = L, at = `${w}x${h}`;
  try {
    const long = (n) => `Page ${n} was not lettered (edit_failed). Your lines and frames are back in the list, not applied yet: check them and press Apply again.`;
    // one refusal after the other, as Applies that fail in a row (12 s each)
    const a = ev(NOTES, [[0, long(1), 12000], [4000, long(2), 12000], [8000, long(3), 12000]]);
    await sleep(8600); if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${at}_notes.png`), scale: "css" });
    const m = await a;
    check(m.held === 0 && m.top >= m.half, `${at} three failure notes within 12 s: the middle of the page stays free (highest edge ${m.top} of ${h}, the middle taken ${m.held} times)`);
    check(!m.over && m.out.every(Boolean) && m.out.every((o) => o[1] >= 3300) && m.out[2][1] >= 11500 && m.out.every((o) => o[0] < 600), `${at} … each stands at once and at least 3.5 s, the newest its 12 s (${J(m.out)})`);
    // five at the very same moment (files too big to take): in turns, none lost
    const five = await ev(NOTES, [1, 2, 3, 4, 5].map((n) => [0, long(n), 7000]));
    check(five.held === 0 && five.top >= five.half && !five.over && five.out.every((o) => o && o[1] >= 3300), `${at} five at the same moment: in turns, each at least 3.5 s, the middle free (${J(five.out)}, highest edge ${five.top})`);
    // short ones that fit stand together, as before
    const two = await ev(NOTES, [[0, "One", 1500], [0, "Two", 1500]]);
    check(two.most === 2 && two.out.every((o) => o && o[0] < 300 && o[1] < 1900), `${at} two short ones stand together, their own time (${J(two.out)})`);
    // the same words again and again (a key held down): one note, put into the region once, its full time from the last time on;
    // other words are not held back by it, and one that waits keeps its one turn
    const again = await ev(async (x) => {
      const q = document.querySelector("#toast-alert"), wait = (ms) => new Promise((r) => setTimeout(r, ms)), shown = () => [...q.children].filter((d) => d.getClientRects().length).map((d) => d.textContent), came = [];
      q.replaceChildren(); const seen = new MutationObserver((l) => { for (const m of l) { came.push(...[...m.addedNodes].map((n) => n.textContent)); if (m.type === "characterData") came.push("written again"); } });
      seen.observe(q, { childList: true, subtree: true, characterData: true });
      for (let i = 0; i < 30; i++) { toast(x[0], true, 1500); await wait(100); }
      const t0 = performance.now(), held = q.children.length; while (q.children.length && performance.now() - t0 < 20000) await wait(20);
      const gone = Math.round(performance.now() - t0), one = came.splice(0).length;
      for (const n of [1, 2, 3, 1, 2, 3, 1]) toast(x[n], true, 7000);
      const queue = [...q.children].map((d) => x.indexOf(d.textContent)), t1 = performance.now(), order = [];
      while (q.children.length && performance.now() - t1 < 40000) { toast(x[1], true, 7000); for (const w of shown()) if (!order.includes(x.indexOf(w))) order.push(x.indexOf(w)); if (order.length === 3) break; await wait(100); }
      const all = Math.round(performance.now() - t1); seen.disconnect(); q.replaceChildren(); return { held, one, gone, queue, order, all };
    }, ["There is nothing to undo on this page.", long(1), long(2), long(3)]);
    check(again.held === 1 && again.one === 1 && again.gone > 1100 && again.gone < 2600, `${at} the same words 30 times in 3 s: one note, read out once, gone its 1.5 s after the last (${J(again)})`);
    check(J(again.queue) === "[1,2,3]" && J(again.order) === "[1,2,3]" && again.all < 12000, `${at} … three failures told again while they stand or wait: each waits once, and one repeated on and on holds none back (${J(again)})`);
    // files too big for the server, chosen at once: up to three a note each, more are one note
    for (const n of [3, 4, 30]) {
      const r = await ev(async (k) => {
        const q = document.querySelector("#toast-alert"), l = APP.info.limits, was = l.max_upload_mb, t0 = performance.now(), seen = new Set(); let held = 0, most = 0;
        q.replaceChildren(); l.max_upload_mb = 0.001;
        try { mgAddFiles(Array.from({ length: k }, (_, i) => new File([new Uint8Array(400000)], `page_${String(i + 1).padStart(3, "0")}.png`, { type: "image/png" }))); } finally { l.max_upload_mb = was; }
        const lines = q.lastElementChild.innerText.split("\n");
        while (q.children.length && performance.now() - t0 < 25000) { for (const d of q.children) if (d.getClientRects().length) seen.add(d.textContent); if (document.elementFromPoint(innerWidth / 2, innerHeight / 2)?.closest("#toast")) held++; most = Math.max(most, q.getBoundingClientRect().height); await new Promise((r2) => setTimeout(r2, 50)); }
        const gone = Math.round(performance.now() - t0), left = q.children.length; q.replaceChildren();
        return { notes: seen.size, gone, left, held, high: Math.round(most), lines, files: MG.files.length };
      }, n);
      const big = (i) => `page_00${i}.png is too big: 0.4 MB (at most 0.001 MB). It was left out.`;
      if (n === 3) check(r.notes === 3 && !r.left && r.held === 0 && r.gone < 20000 && r.files === 0, `${at} three files too big: a note each (${J(r)})`);
      else check(r.notes === 1 && !r.left && r.held === 0 && r.gone < 9500 && r.files === 0 && J(r.lines) === J([big(1), big(2), `and ${n - 2} more`]), `${at} ${n} files too big at once: one note, the first two and how many more, gone after its 7 s, the middle free (${J(r)})`);
    }
    // one that waits is gone with the notes (signed out: web/cloud.js empties #toast)
    await ev((x) => { for (const n of x) toast(n, true, 7000); document.querySelector("#toast").innerHTML = ""; }, [long(1), long(2), long(3)]); await sleep(4200);
    check(await ev(() => !document.querySelector("#toast div")), `${at} the notes emptied: none of the waiting ones comes after`);
    check(errors.length === 0, `${at} no page error ${errors.slice(0, 3).join(" | ")}`);
  } catch (err) { check(false, `${at} the notes: the script stopped: ${String(err.message).slice(0, 300)}`); } finally { await ctx.close().catch(() => {}); L.proc.kill(); await browser.close(); }
}
async function pressMap(kind, engine, [w, h], opts) {
  const at = `${engine} ${w}x${h}`, want = w <= 520 ? 44 : 40;
  const browser = await kind.launch(), L = await localProject(browser, "ui_touch", { viewport: { width: w, height: h }, ...opts });
  if (!L) { await browser.close(); return; }
  const { page, ev, ctx, errors } = L;
  try {
    await ev(() => { MG.page = 1; mgRender(); edOpen(); }); await sleep(500);
    await ev(() => { if (edPhone()) edSheet(true); });
    await page.waitForFunction(() => { const t = [...document.querySelectorAll("#mg-units input[data-mk]")]; return t.length > 0 && t.every((i) => !i.disabled); }, null, { timeout: 15000 }); await sleep(600);
    await ev(() => { document.querySelector("#toast").style.display = "none"; });   // (a notice over the last line is no part of the list)
    const m = await ev(PRESS), z = m.size, big = (k, a, b) => z[k][0] >= a - 0.1 && z[k][1] >= b - 0.1;
    check(m.wrong.length === 0, `${at} the lines list: no area takes another's press or lies on the words` + (m.wrong.length ? ` — ${m.wrong.length}: ${m.wrong.slice(0, 6).join(" | ")}` : ""));
    check(big("tick", want, want) && big("number", 40, want) && big("source", 44, want) && big("field", want, 44), `${at} the lines list: every area is a finger's size (${want} px) ${J(z)}`);
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${engine}_${w}_lines.png`), scale: "css" });
    // and pressed: the field's upper edge under "Correct the source", that button's own edge, the tick's cell beside its square
    const tap = (x, y) => (opts.hasTouch ? page.touchscreen.tap(x, y) : page.mouse.click(x, y));
    const spot = (s) => ev((q) => { const r = lnRows()[0]; r.scrollIntoView({ block: "center" }); const a = r.querySelector(".mg-src-edit").getBoundingClientRect(), b = r.querySelector(q).getBoundingClientRect(); return { x: a.left + a.width / 2, a: [a.top, a.bottom], l: b.left, t: b.top }; }, s);
    const state = () => ev(() => { const r = lnRows()[0]; return { field: document.activeElement === r.querySelector(".ln-tr textarea"), src: !r.querySelector(".mg-src-input").hidden, tick: r.querySelector("input[data-mk]").checked }; });
    let q = await spot(".ln-tr textarea"); await tap(q.x, q.t + 2); await sleep(400); let st = await state();
    check(st.field && !st.src, `${at} a press on the field's upper edge goes into the field ${J(st)}`);
    q = await spot(".mg-src-edit"); await tap(q.x, q.a[1] - 2); await sleep(400); st = await state();
    check(st.src, `${at} a press on the lower edge of "Correct the source" opens the source ${J(st)}`);
    await ev(() => lnRows()[0].querySelector(".mg-src-edit").click());
    q = await spot(".ln-mk"); await tap(q.l + 4, q.t + 4); await sleep(900); st = await state();
    check(st.tick, `${at} a press in the corner of the tick's cell ticks the line ${J(st)}`);
    check(errors.length === 0, `${at} no page error ${errors.slice(0, 3).join(" | ")}`);
  } catch (err) { check(false, `${at} the script stopped: ${String(err.message).slice(0, 300)}`); } finally { await ctx.close().catch(() => {}); L.proc.kill(); await browser.close(); }
}

(async () => {
  const finger = { hasTouch: true, isMobile: true, deviceScaleFactor: 2 };
  if (process.env.UI_TOUCH_ONLY !== "lines") for (const size of [[390, 844], [844, 390]]) await notes(size);
  if (process.env.UI_TOUCH_ONLY === "notes") { log(`${pass} ok, ${fails.length} failed (the failure notes only)`); process.exit(fails.length ? 1 : 0); }
  for (const [kind, engine, size, opts] of [[chromium, "chromium", [320, 700], finger], [chromium, "chromium", [390, 844], finger], [chromium, "chromium", [768, 1024], finger],
    [webkit, "webkit", [390, 844], finger], [firefox, "firefox", [320, 700], {}]]) await pressMap(kind, engine, size, opts);
  if (process.env.UI_TOUCH_ONLY === "lines") { log(`${pass} ok, ${fails.length} failed (the lines list only)`); process.exit(fails.length ? 1 : 0); }
  const browser = await chromium.launch();
  try {
    for (const [w, h] of SIZES) {
      const at = `${w}x${h}`;
      const L = await localProject(browser, "ui_touch", { viewport: { width: w, height: h }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
      if (!L) { log("no Python for the app: skipped"); process.exit(0); }
      const { page, ev, ctx, errors } = L;
      try {
        const c = await ctx.newCDPSession(page);
        const touch = (type, pts) => c.send("Input.dispatchTouchEvent", { type, touchPoints: pts.map(([x, y]) => ({ x, y })) });
        const drag = async (a, z, end = "touchEnd", n = 14) => {
          await touch("touchStart", [a]); await sleep(60);
          for (let i = 1; i <= n; i++) { await touch("touchMove", [[a[0] + ((z[0] - a[0]) * i) / n, a[1] + ((z[1] - a[1]) * i) / n]]); await sleep(16); }
          await touch(end, []); await sleep(450);
        };
        const shot = async (nm) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${at}_${nm}.png`), scale: "css" }); };
        await ev(() => edOpen()); await sleep(700);
        await ev((t) => {
          if (t.includes("css")) { const s = new CSSStyleSheet(); s.replaceSync("#ed:has(#ms-hint:not([hidden])) #mg-stage .mg-imgwrap { touch-action: none; }"); document.adoptedStyleSheets = [...document.adoptedStyleSheets, s]; }
          if (t.includes("cancel")) document.addEventListener("pointercancel", (e) => { if (!MS.drag) return; e.stopPropagation(); MS.drag = null; MS.wrap = null; msRectClear(); }, true);
        }, TRY);
        const clean = async () => { await ev(() => { MS.adding = false; MS.drag = null; msRectClear(); msCardClose(); msControls(); rdCardClose(false); edPick(null); document.querySelector("#ed-page").scrollTop = 0; }); await sleep(250); };
        await clean();
        // the picture and the part of it that a finger reaches (clear of the hint, the round arrows and the window's edge)
        const geo = () => ev(() => {
          const i = document.querySelector("#mg-stage .mg-tr img").getBoundingClientRect(), a = document.querySelector("#ed-page").getBoundingClientRect(), p = mgCur();
          return { im: [i.left, i.top, i.width, i.height], see: [Math.max(i.left, a.left) + 60, Math.max(i.top, a.top) + 95, Math.min(i.right, a.right) - 60, Math.min(i.bottom, a.bottom, innerHeight) - 24], w: p.w, h: p.h, top: document.querySelector("#ed-page").scrollTop };
        });
        // ---- + Text box
        for (const [nm, f, t] of [["down right", [.1, .15], [.7, .8]], ["up left", [.8, .85], [.2, .2]], ["down", [.4, .1], [.55, .9]], ["sideways", [.1, .5], [.9, .62]]]) {
          await ev(() => document.querySelector("#ms-add").click()); await sleep(250);
          const g = await geo(), pt = ([x, y]) => [g.see[0] + (g.see[2] - g.see[0]) * x, g.see[1] + (g.see[3] - g.see[1]) * y], a = pt(f), z = pt(t);
          const px = ([x, y]) => [((x - g.im[0]) / g.im[2]) * g.w, ((y - g.im[1]) / g.im[3]) * g.h], [p, q] = [px(a), px(z)];
          const want = [Math.min(p[0], q[0]), Math.min(p[1], q[1]), Math.max(p[0], q[0]), Math.max(p[1], q[1])].map(Math.round);
          await drag(a, z);
          const got = await ev(() => ({ box: MS.box, card: !!document.querySelector("#ms-card"), top: document.querySelector("#ed-page").scrollTop }));
          await shot("add_" + nm.replace(" ", "_"));
          check(got.card && got.box && got.box.every((v, k) => Math.abs(v - want[k]) <= 6), `${at} + Text box, a finger ${nm}: the box drawn ${J(want)}, made ${J(got.box)}`);
          await clean();
        }
        await ev(() => document.querySelector("#ms-add").click()); await sleep(250);
        const g = await geo(), mid = [(g.see[0] + g.see[2]) / 2, (g.see[1] + g.see[3]) / 2];
        await drag([mid[0] - 40, mid[1]], [mid[0] + 40, mid[1] + 14], "touchCancel");
        const cn = await ev(() => ({ box: MS.box, card: !!document.querySelector("#ms-card"), rect: !!document.querySelector("#ms-rect") }));
        check(!cn.box && !cn.card && !cn.rect, `${at} + Text box, the touch taken away: no box, no card ${J(cn)}`);
        await clean();
        // ---- without + Text box a finger beside the boxes scrolls the page (where there is something to scroll)
        const room = await ev(() => document.querySelector("#ed-page").scrollHeight - document.querySelector("#ed-page").clientHeight);
        if (room > 60) {
          const free = await ev((s) => { for (let y = s[3] - 20; y > s[1]; y -= 12) for (let x = s[0]; x < s[2]; x += 12) { const e = document.elementFromPoint(x, y); if (e && e.tagName === "IMG" && e.closest(".mg-imgwrap")) return [x, y]; } return null; }, g.see);
          if (free) { await drag(free, [free[0], free[1] - 200]); const top = await ev(() => document.querySelector("#ed-page").scrollTop); check(top > 20, `${at} a finger on the page scrolls it when nothing is being added (${Math.round(top)} of ${room} px)`); await clean(); }
        }
        // ---- a line's number, its tick and its words stand on one height, though a finger has 40 px for each
        const ln = await ev(() => { if (edPhone()) edSheet(true); const r = lnRows().find((x) => !x.classList.contains("skip")), mid = (e) => { const q = e.getBoundingClientRect(); return q.top + q.height / 2; };
          const src = r.querySelector(".mg-u-src"), g = document.createRange(), w = document.createTreeWalker(src, NodeFilter.SHOW_TEXT); let n; while ((n = w.nextNode()) && !n.data.trim()); g.setStart(n, 0); g.setEnd(n, 1);
          const o = { n: mid(r.querySelector(".ln-n")), src: mid(g), tick: r.querySelector(".ln-mk input") ? mid(r.querySelector(".ln-mk input")) : null }; if (edPhone()) edSheet(false); return o; });
        check(Math.abs(ln.n - ln.src) <= 4 && (ln.tick == null || Math.abs(ln.n - ln.tick) <= 3), `${at} a line's number, tick and words on one height ${J(ln)}`); await sleep(400);
        // ---- a chosen text: move, resize
        const u = await ev(() => { const r = lnRows().find((x) => !x.classList.contains("skip")); return r ? Number(r.dataset.u) : null; });
        const box = () => ev((k) => { const e = document.querySelector(`#mg-stage .mg-tr .mg-box[data-u="${k}"]`), r = e.getBoundingClientRect(), i = document.querySelector("#mg-stage .mg-tr img").getBoundingClientRect(), hd = e.querySelector('.fr-h[data-h="se"]')?.getBoundingClientRect(); const cx = r.left + r.width / 2, cy = r.top + r.height / 2, on = document.elementFromPoint(cx, cy); return { r: [r.left - i.left, r.top - i.top, r.width, r.height], c: [cx, cy], se: hd ? [hd.left + hd.width / 2, hd.top + hd.height / 2] : null, free: e.contains(on), on: on ? on.id || String(on.className) : "" }; }, u);
        const pick = async () => { await clean(); await ev((k) => edPick(k, { scroll: true }), u); await sleep(600); };
        await pick(); let b0 = await box();
        await drag(b0.c, [b0.c[0] + 24, b0.c[1] + 26]); let b1 = await box(); await shot("move");
        check(Math.abs(b1.r[0] - b0.r[0] - 24) <= 3 && Math.abs(b1.r[1] - b0.r[1] - 26) <= 3, `${at} a chosen text moves with the finger by 24, 26: ${J([b1.r[0] - b0.r[0], b1.r[1] - b0.r[1]].map(Math.round))}${b0.free ? "" : " (its middle is under " + b0.on + ")"}`);
        await pick(); b0 = await box();
        check(!!b0.se, `${at} the chosen text has its corner handle`);
        // (its bar has room neither over nor under a tall box that was moved down: it must not lie on the handles)
        const lie = await ev((k) => { const e = document.querySelector(`#mg-stage .mg-tr .mg-box[data-u="${k}"]`), a = edRoom(), R = (x) => { const r = x.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom].map(Math.round); };
          const on = [...e.querySelectorAll(".fr-h")].filter((x) => x.getClientRects().length).map((x) => { const r = x.getBoundingClientRect(), cx = (r.left + r.right) / 2, cy = (r.top + r.bottom) / 2, o = document.elementFromPoint(cx, cy); return cy > a.top && cy < a.bottom && cx > a.left && cx < a.right && !e.contains(o) ? `${x.dataset.h} under ${o?.closest?.("[id]")?.id || o?.tagName}` : ""; }).filter(Boolean);
          const b = document.querySelector("#ed-bb"); return { on, box: R(e), bar: b.hidden ? null : R(b) }; }, u);
        check(!lie.on.length && !!lie.bar, `${at} nothing lies on the handles of the moved text, its bar is there ${J(lie)}`);
        // (a finger need not hit the dot itself: 14 px beside it is the handle's too)
        const by = await ev(() => matchMedia("(pointer: coarse)").matches) ? 14 : 0;
        if (b0.se) { await drag([b0.se[0] + by, b0.se[1] + by], [b0.se[0] + by + 22, b0.se[1] + by + 24]); b1 = await box(); await shot("resize"); check(Math.abs(b1.r[2] - b0.r[2] - 22) <= 3 && Math.abs(b1.r[3] - b0.r[3] - 24) <= 3, `${at} its corner handle resizes it by 22, 24: ${J([b1.r[2] - b0.r[2], b1.r[3] - b0.r[3]].map(Math.round))}`); }
        await clean();
        // ---- Draw
        await ev(() => document.querySelector("#dr-open").click());
        await page.waitForFunction(() => DR.open && DR.ed?.ready, null, { timeout: 30000 }); await sleep(500);
        const dg = () => ev(() => { const s = document.querySelector("#dr-stage").getBoundingClientRect(), a = document.querySelector("#dr-scroll").getBoundingClientRect(); const bot = Math.min(s.bottom, a.bottom, innerHeight); return { see: [Math.max(s.left, a.left), Math.max(s.top, a.top), Math.min(s.right, a.right), bot], undo: DR.ed.undo.length, sc: [document.querySelector("#dr-scroll").scrollLeft, document.querySelector("#dr-scroll").scrollTop], room: document.querySelector("#dr-scroll").scrollHeight - document.querySelector("#dr-scroll").clientHeight }; });
        for (const tool of ["brush", "eraser"]) {
          await ev((k) => drTool(k), tool); await sleep(150);
          const d = await dg(), p = (x, y) => [d.see[0] + (d.see[2] - d.see[0]) * x, d.see[1] + (d.see[3] - d.see[1]) * y];
          await drag(p(.25, .3), p(.7, .75)); await ev(() => DR.queue); await sleep(300); const e = await dg(); await shot("draw_" + tool);
          check(e.undo === d.undo + 1 && e.sc[1] === d.sc[1], `${at} Draw, a finger with the ${tool}: one step (${d.undo} -> ${e.undo}), nothing scrolled`);
        }
        await ev(() => { drTool("pan"); drZoom(4); }); await sleep(500);
        const d = await dg(), m = [(d.see[0] + d.see[2]) / 2, (d.see[1] + d.see[3]) / 2]; await ev(() => { document.querySelector("#dr-scroll").scrollTop = 100; }); await sleep(150);
        await drag([m[0], m[1] + 40], [m[0], m[1] - 40]); const e = await dg();
        check(d.room > 100 && e.sc[1] > 120, `${at} Draw, the Scroll tool at × 4: the page scrolls under the finger (100 -> ${Math.round(e.sc[1])})`);
        check(errors.length === 0, `${at} no page error ${errors.slice(0, 3).join(" | ")}`);
      } catch (err) { check(false, `${at} the script stopped: ${String(err.message).slice(0, 300)}`); } finally { await ctx.close().catch(() => {}); L.proc.kill(); }
    }
  } finally { await browser.close(); }
  log(`${pass} ok, ${fails.length} failed${TRY.length ? " (trial fix: " + TRY.join(" + ") + ")" : ""}`);
  fails.forEach((f) => log("  FAIL", f));
  process.exit(fails.length ? 1 : 0);
})();

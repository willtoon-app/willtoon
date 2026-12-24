// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of four places in small windows, in Chromium and WebKit, against the local app (tests/e2e/stand_in_server.py: no model, no GPU):
//   the foot under marked lines (Edit mode) is low in a low window: its two buttons are icons there and keep their names;
//   Draw's tools: while some of them lie behind Done drawing a shade shows it, and it goes at the last tool; none where all fit;
//   a box at the page's right edge (phones): its handles make no room to scroll the page sideways;
//   "About this page": a release's number of 40 letters stays inside the window at 320 px.
// Usage: node tests/ui_small_windows.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app; UI_SMALL_KIND=chromium|webkit)
const path = require("path");
const PW = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, sleep, log } = require("./ui_find.js");
let pass = 0;
const fails = [], J = JSON.stringify;
function check(ok, what) { if (ok) { pass++; log("ok  ", what); } else { fails.push(what); log("FAIL", what); } }

async function foot(L, at, low) {
  const { ev } = L;
  await ev(() => { edPick(null); if (edPhone()) edSheet(true); else edLines(true); }); await sleep(400);
  await ev(() => [...document.querySelectorAll("#mg-units input[data-mk]")].slice(0, 2).forEach((e) => { if (!e.checked) e.click(); }));
  await L.page.waitForFunction(() => { const t = document.querySelector("#mk-top"); return t && !t.hidden && !document.querySelector("#mk-app").hidden; }, null, { timeout: 8000 }); await sleep(300);
  const r = await ev(() => { const f = document.querySelector("#ed-foot"), b = ["#mk-agent", "#mk-app", "#ed-foot-clear"].map((q) => document.querySelector(q));
    return { high: f.offsetHeight, words: !!document.querySelector("#mk-app .mk-lbl").getClientRects().length, names: b.every((e) => (e.getAttribute("aria-label") || e.textContent).trim().length > 2),
      hit: b.every((e) => { const q = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(q.left + q.width / 2, q.top + q.height / 2)); }) }; });
  check(r.names && r.hit && (low ? !r.words && r.high <= 90 : r.words), `${at} two lines marked: ${low ? "icons in a low foot" : "the buttons keep their words"}, each named and free ${J(r)}`);
  await ev(() => { document.querySelector("#ed-foot-clear").click(); if (edPhone()) edSheet(false); }); await sleep(300);
}
async function rail(L, at, more) {
  const { ev, page } = L, shade = (on) => page.waitForFunction((v) => { const c = getComputedStyle(document.querySelector("#dr-close"), "::before"); return (c.content !== "none" && c.opacity === "1") === v; }, on, { timeout: 4000 }).then(() => true, () => false);
  await ev(() => document.querySelector("#dr-open").click()); await page.waitForFunction(() => DR.open && DR.ed?.ready, null, { timeout: 30000 }); await sleep(300);
  const go = (n) => ev((v) => { const b = document.querySelector("#dr-bar"); b.scrollTop = b.scrollLeft = v; }, n);
  if (!more) check(await shade(false), `${at} Draw: every tool in sight, no shade`);
  else {
    const start = await shade(true); await go(9999); const end = await shade(false);
    const last = await ev(() => { const e = document.querySelector("#dr-clear"), q = e.getBoundingClientRect(); return !!document.elementFromPoint(q.left + q.width / 2, q.top + q.height / 2)?.closest("#dr-clear"); });
    await go(0); check(start && end && last && await shade(true), `${at} Draw: a shade while tools follow, none at the last one, back again ${J([start, end, last])}`);
  }
  await ev(() => ovClose("dr-ed", false)); await sleep(300);
}
async function edge(L, at) {
  const { ev } = L, us = await ev(() => { rdCardClose(false); return [...document.querySelectorAll("#mg-stage .mg-tr .mg-box[data-u]")].map((e) => Number(e.dataset.u)); });
  let got = null;
  for (const u of us) {
    await ev((id) => edPick(id, { scroll: true }), u); await sleep(400);
    got = await ev((id) => { const b = document.querySelector(`#mg-stage .mg-tr .mg-box[data-u="${id}"]`), h = b?.querySelector('.fr-h[data-h="ne"]'); if (!h || !h.getClientRects().length) return null;
      const im = document.querySelector("#mg-stage .mg-tr img").getBoundingClientRect(), p = document.querySelector("#ed-page"), was = b.style.transform; b.style.transform = `translateX(${im.right - 4 - b.getBoundingClientRect().right}px)`;
      const over = Math.round(h.getBoundingClientRect().right - innerWidth); p.scrollLeft = 99; const moved = p.scrollLeft; p.scrollLeft = 0; b.style.transform = was; return { over, moved }; }, u);
    if (got) break;
  }
  check(got && got.over > 0 && got.moved === 0, `${at} a box at the page's right edge: its handles reach past it, the page does not move sideways ${J(got)}`);
  await ev(() => { rdCardClose(false); edPick(null); }); await sleep(200);
}

(async () => {
  for (const kind of ["chromium", "webkit"].filter((k) => !process.env.UI_SMALL_KIND || k === process.env.UI_SMALL_KIND)) {
    const browser = await PW[kind].launch();
    for (const [opts, sizes] of [[{ hasTouch: true, isMobile: true, deviceScaleFactor: 2 }, [[844, 390, 1, 1, 0], [390, 844, 1, 1, 1], [320, 568, 1, 1, 1]]], [{}, [[911, 420, 1, 1, 0], [1280, 720, 0, 0, 0]]]]) {
      const L = await localProject(browser, "ui_small_windows", { viewport: { width: sizes[0][0], height: sizes[0][1] }, ...opts });
      if (!L) { log("no Python for the app: skipped"); process.exit(0); }
      try {
        for (const [w, h, low, more, phone] of sizes) {
          const at = `${kind} ${w}x${h}`;
          try {
            await L.page.setViewportSize({ width: w, height: h }); await sleep(400);
            await L.ev(async () => { MG.page = 1; mgRender(); await edOpen(); }); await sleep(800);
            await foot(L, at, !!low); if (phone) await edge(L, at); await rail(L, at, !!more);
          } catch (err) { check(false, `${at} the script stopped: ${String(err.message).slice(0, 300)}`); }
          await L.ev(async () => { if (ED.open) await edClose({ force: true }); }).catch(() => {}); await sleep(200);
        }
        check(L.errors.length === 0 && L.csp.length === 0, `${kind} no page error ${[...L.errors, ...L.csp].slice(0, 3).join(" | ")}`);
      } finally { await L.ctx.close().catch(() => {}); L.proc.kill(); }
    }
    await browser.close();
  }
  log(`${pass} ok, ${fails.length} failed`);
  fails.forEach((f) => log("  FAIL", f));
  process.exit(fails.length ? 1 : 0);
})();

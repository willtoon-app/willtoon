// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of phones whose address bar comes and goes, in Chromium, WebKit and Firefox, against the local app
// (tests/e2e/stand_in_server.py: no model, no GPU). On a phone 1vh is always 1 % of the height WITHOUT the bar, so with the
// bar shown 100vh is up to 110 px more than what can be seen. No desktop browser does that by itself: the test hangs every
// vh of the style sheets on the large height and makes the window lower.
//   (a) the bar is shown: a whole page of the Reader mode fits in the window, a menu, window, card or sheet ends inside it;
//   (b) the bar comes and goes while something is open: it stays open, with its text and focus, and no page is turned;
//   fields have 16 px letters (with less an iPhone zooms the page), and nothing makes a page wider than the phone.
// Usage: node tests/ui_phone_bars.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app; UI_PHONE_KIND=chromium|webkit|firefox)
const path = require("path");
const PW = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, REPO, sleep, log } = require("./ui_find.js");
let pass = 0;
const fails = [], J = JSON.stringify;
function check(ok, what) { if (ok) { pass++; log("ok  ", what); } else { fails.push(what); log("FAIL", what); } }

/** in the page: every Nvh of the style sheets = N % of `large` px (dvh stays as it is); again for sheets that came later */
function vhLarge(large) {
  document.documentElement.style.setProperty("--test-vh", large / 100 + "px");
  window.__vhDone ||= new WeakSet(); let n = 0;
  const walk = (rules) => { for (const r of rules) { if (r.cssRules?.length) walk(r.cssRules); if (!r.style || !/\dvh/.test(r.style.cssText)) continue;
    for (const p of [...r.style]) { const v = r.style.getPropertyValue(p);
      if (/(^|[^a-z\d.])-?\d*\.?\d+vh\b/.test(v)) { r.style.setProperty(p, v.replace(/(-?\d*\.?\d+)vh\b/g, "calc($1 * var(--test-vh))"), r.style.getPropertyPriority(p)); n++; } } } };
  for (const s of document.styleSheets) { if (window.__vhDone.has(s)) continue; try { walk(s.cssRules); window.__vhDone.add(s); } catch (e) { /* not in yet */ } }
  return n;
}
const type = (q, v) => { const t = document.querySelector(q); t.focus({ preventScroll: true }); t.value = v; t.dispatchEvent(new Event("input", { bubbles: true })); };
const holds = ([q, v]) => { const t = document.querySelector(q); return !!t && t.value === v && document.activeElement === t; };
// name: [open, the thing that must end inside the window, [field, its text] or null, still open?, close]
const THINGS = {
  "a page of the Reader mode": [() => { mgrOpen("tr"); MGR.fit = "page"; mgrRender(); }, "#mgr-stage .mgr-img", null, () => MGR.open, () => mgrClose()],
  "the ··· menu": [() => { scrollTo(0, 0); document.querySelector("#top-more").click(); }, ".top-menu.open, .top-menu.open .top-more-items", null, () => !!document.querySelector(".top-menu.open"), () => document.querySelector("#top-more").click()],
  "the page's menu": [() => { const e = document.querySelector("#rd-more"); e.scrollIntoView({ block: "center" }); e.click(); }, "#rd-menu", null, () => !document.querySelector("#rd-menu").hidden, () => document.querySelector("#rd-more").click()],
  "New project": [() => { ncShow(true); document.querySelector("#mg-title").scrollIntoView({ block: "center" }); }, "", ["#mg-title", "ZZ typed"], () => !document.querySelector("#nc-screen").hidden, () => { document.querySelector("#mg-title").value = ""; ncShow(false); }],
  "Settings": [() => settingsOpen(), "", null, () => !document.querySelector("#settings").hidden, () => ovClose("settings", false)],
  "a line's card": [async () => { await edOpen(); edPick(Number(lnRows().find((x) => !x.classList.contains("skip")).dataset.u), { scroll: true }); }, "#rd-card", ["#rd-card textarea[data-tr]", "ZZ card"], () => edOn(), () => { rdCardClose(false); edPick(null); }],
  "Lines": [() => { if (edPhone()) edSheet(true); else edLines(true); }, "#ed-lines", ["#mg-units textarea[data-tr]", "ZZ sheet"], () => edOn(), () => { if (edPhone()) edSheet(false); }],
  "Find": [() => fdOpen(), "#fd", ["#fd-q", "a"], () => FD.open, () => fdClose(false)],
  "the history": [() => document.querySelector("#hi-list-btn").click(), ".hi-pop:not([hidden])", null, () => !!document.querySelector(".hi-pop:not([hidden])"), () => histPopClose(false)],
};
const now = (q) => { const e = q ? [...document.querySelectorAll(q)].find((x) => x.getClientRects().length) : null, r = e?.getBoundingClientRect(), d = document.documentElement;
  const small = [...document.querySelectorAll("input:not([type=checkbox], [type=radio], [type=range], [type=color], [type=file]), select, textarea")].filter((x) => x.getClientRects().length && parseFloat(getComputedStyle(x).fontSize) < 16).map((x) => x.id || x.name || x.className || x.tagName);
  return { gone: !!q && !e, top: r ? Math.round(r.top) : 0, end: r ? Math.round(r.bottom - innerHeight) : 0, side: d.scrollWidth - d.clientWidth, small: [...new Set(small)].slice(0, 6), page: MG.page, at: MGR.open ? MGR.i : null }; };


// ⏳ Now's list: a long project name beside every state word, in every language: no word is broken in two, nothing is cut
async function nowList({ page, ev }, kind) {
  const was = await ev(() => uiLang());
  for (const [w, h] of [[320, 458], [390, 734], [1280, 800]]) {
    await page.setViewportSize({ width: w, height: h }); const bad = []; let rows = 0;
    for (const l of await ev(() => [...document.querySelector("#ui-lang").options].map((o) => o.value).filter((c) => i18nHas(c)))) {
      await ev(async (c) => { await setUiLang(c); }, l); await page.waitForFunction((c) => document.documentElement.lang === c && !I18N_WAS, l, { timeout: 15000 }); await sleep(120);
      const r = await ev(() => {
        ncPopShow(true);
        ncPillRender(null, [], ["done", "failed", "stopped", "queued", "waiting", "translating", "awaiting"].map((state, i) => ({ id: "x" + i, title: "A project with quite a long name, volume twelve, the second half", state, pages: [], n_pages: 3 })));
        const bad = [], all = [...NC.pop.querySelectorAll(".now-pop-list li .hint")];
        for (const e of all) {
          const n = e.firstChild, s = n?.data || "", cjk = /[\u3040-\u30ff\u4e00-\u9fff]/.test(s);
          for (const m of s.matchAll(/\S+/g)) {
            if (cjk && m[0].length > 4) continue;   // (written without spaces: a longer one may go on in the next row)
            const g = document.createRange(); g.setStart(n, m.index); g.setEnd(n, m.index + m[0].length);
            if (new Set([...g.getClientRects()].map((x) => Math.round(x.top))).size > 1 && !/[-/·]/.test(m[0])) bad.push(m[0]);
          }
          const R = e.getBoundingClientRect(), P = NC.pop.getBoundingClientRect(); if (e.scrollWidth > e.clientWidth + 1 || R.right > P.right || R.left < P.left) bad.push("cut: " + s);
        }
        ncPopShow(false); return { n: all.length, bad };
      });
      rows += r.n; bad.push(...r.bad.map((x) => `${l}: ${x}`));
    }
    check(rows >= 100 && !bad.length, `${kind} ${w}x${h} Now's list, a long project name in every language: each state word whole (${rows} rows) ${J(bad.slice(0, 8))}`);
  }
  await ev(async (c) => { await setUiLang(c); }, was); await sleep(200);
}

// Original / Read / Side by side, in every language, beside the page and in the Edit mode: what is set to stay in one line does
// (text-wrap: pretty would switch white-space: nowrap off; text-wrap-style leaves it alone), and no button cuts its word
async function viewButtons({ page, ev }, kind) {
  const was = await ev(() => uiLang());
  for (const edit of [false, true]) {
    if (edit) { await page.setViewportSize({ width: 1280, height: 800 }); await ev(() => edOpen()); await sleep(500); }
    for (const [w, h] of [[900, 700], [960, 700], [844, 330]]) {
      await page.setViewportSize({ width: w, height: h }); const bad = []; let n = 0;
      for (const l of await ev(() => [...document.querySelector("#ui-lang").options].map((o) => o.value).filter((c) => i18nHas(c)))) {
        await ev(async (c) => { await setUiLang(c); }, l); await page.waitForFunction((c) => document.documentElement.lang === c && !I18N_WAS, l, { timeout: 15000 }); await sleep(120);
        const r = await ev(() => { const bad = []; let n = 0;
          for (const b of document.querySelectorAll("#mg-view button")) { if (!b.getClientRects().length || getComputedStyle(b).fontSize === "0px") continue; n++;
            const g = document.createRange(); g.selectNodeContents(b); const B = b.getBoundingClientRect(), R = g.getBoundingClientRect();
            const lines = new Set([...g.getClientRects()].filter((x) => x.width > 1).map((x) => Math.round(x.top / 6))).size;
            if (lines > 1 || getComputedStyle(b).whiteSpace !== "nowrap" || R.top < B.top - 1 || R.bottom > B.bottom + 1) bad.push(`${b.textContent.trim()} (${lines})`); }
          return { n, bad }; });
        n += r.n; bad.push(...r.bad.map((x) => `${l}: ${x}`));
      }
      check(n >= 15 && !bad.length, `${kind} ${w}x${h} ${edit ? "Edit mode" : "the page's bar"}: Read, Side by side in one line in every language (${n} buttons) ${J(bad.slice(0, 8))}`);
    }
  }
  await ev(async () => { if (ED.open) await edClose({ force: true }); }).catch(() => {});
  await ev(async (c) => { await setUiLang(c); }, was); await sleep(200);
}

async function browserRun(kind) {
  const browser = await PW[kind].launch();
  const L = await localProject(browser, "ui_phone_bars", { viewport: { width: 390, height: 734 }, hasTouch: true, deviceScaleFactor: 2, ...(kind === "firefox" ? {} : { isMobile: true }) });
  if (!L) { log("no Python for the app: skipped"); process.exit(0); }
  const { page, ev } = L, coarse = await ev(() => matchMedia("(pointer: coarse)").matches);
  try {
    for (const [w, large, bar] of [[390, 844, 110], [844, 390, 60], [320, 568, 110]]) {
      const size = async (h) => { await page.setViewportSize({ width: w, height: h }); await sleep(160); };
      await size(large - bar); check(await ev(vhLarge, large) >= 0, `${kind} ${w}x${large} the bar is shown`);
      for (const [name, [open, thing, field, still, close]] of Object.entries(THINGS)) {
        const at = `${kind} ${w}x${large} ${name}:`;
        if (name === "the ··· menu" && !await ev(() => !!document.querySelector("#top-more")?.getClientRects().length)) continue;
        if (name === "a line's card") { await ev(() => edOpen()); await sleep(500); if (!await ev(() => edPhone())) continue; }   // (a wide window: the line is edited in the list beside the page)
        try {
          await ev(open); await sleep(500); if (field) { await page.waitForSelector(field[0], { timeout: 5000 }); await ev(([f, q, v]) => new Function("q", "v", `(${f})(q, v)`)(q, v), [type.toString(), ...field]); await sleep(150); }
          await ev(vhLarge, large); await sleep(100); const a = await ev(now, thing); let ok = true, turned = false;
          check(!a.gone && a.end <= 1, `${at} ends inside the window with the bar shown ${J([a.top, a.end])}`);
          check(a.side <= 0, `${at} nothing is wider than the phone ${a.side}`);
          if (coarse) check(!a.small.length, `${at} the fields have 16 px letters ${J(a.small)}`);
          for (const h of [large - bar + 60, large, large - 60, large - bar]) {
            await size(h); if (!await ev(still) || field && !await ev(holds, field)) ok = false;
            const b = await ev(now, thing); if (b.page !== a.page || b.at !== a.at) turned = true;
          }
          const z = await ev(now, thing);
          check(ok && !turned, `${at} open as before while the bar comes and goes${field ? ", with its text and focus" : ""}, no page turned`);
          check(Math.abs(z.top - a.top) <= 2 && Math.abs(z.end - a.end) <= 2, `${at} stands where it stood ${J([a.top, z.top, a.end, z.end])}`);
        } catch (err) { check(false, `${at} the script stopped: ${String(err.message).split("\n")[0].slice(0, 200)}`); }
        await ev(close).catch(() => {}); await sleep(150);
      }
      await ev(async () => { if (ED.open) await edClose({ force: true }); }).catch(() => {}); await sleep(200);
    }
    await nowList(L, kind);
    await viewButtons(L, kind);
    check(L.errors.length === 0 && L.csp.length === 0, `${kind} no page error ${[...L.errors, ...L.csp].slice(0, 3).join(" | ")}`);
  } finally { await L.ctx.close().catch(() => {}); L.proc.kill(); await browser.close(); }
}

(async () => {
  for (const kind of ["chromium", "webkit", "firefox"]) if (!process.env.UI_PHONE_KIND || kind === process.env.UI_PHONE_KIND) await browserRun(kind);
  log(`${pass} ok, ${fails.length} failed`);
  fails.forEach((f) => log("  FAIL", f));
  process.exit(fails.length ? 1 : 0);
})();

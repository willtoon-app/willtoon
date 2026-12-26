// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of 🎨 Draw's place inside ✎ Edit mode (web/draw.js, draw.css; web/reader.js) against the local app: the real
// server (tests/e2e/stand_in_server.py: no model, no GPU) with a made-up project of three pages, in Chromium, Firefox and
// WebKit.
// Checked, in each browser: with Draw on and off the page keeps its size and place, the stage lies on it (one view, Side
// by side, a phone); a stroke is one step, and row 1's Undo takes it back; a page turn keeps Draw on, with the new page's
// drawing; with strokes not saved it asks first, and "Apply now" saves them, sends no edit and goes on; Original ends Draw,
// a click in the lines too; the browser's Back ends Draw and stays in Edit mode; a stroke still at work, a stroke in the hand
// and strokes not saved are never lost by a page turn, by the page coming back lettered or by its new picture not loading
// (nothing is saved or lettered unasked); every tool's name fits the rail in every
// language, "Done drawing" is always in sight, and the rail is as wide as without Draw; no page error, no CSP violation.
// Usage: node tests/ui_draw_place.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_DRAW_PLACE_BROWSERS=chromium,firefox,webkit chooses; UI_DRAW_PLACE_SHOTS=<folder> saves screenshots)
const fs = require("fs");
const path = require("path");
const pw = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, sleep, log } = require("./ui_find.js");
const SHOTS = process.env.UI_DRAW_PLACE_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const NAMES = (process.env.UI_DRAW_PLACE_BROWSERS || "chromium,firefox,webkit").split(",");
const LANGS = ["en", "ja", "ko", "de", "es", "fr", "id", "it", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"];
let pass = 0;
const fails = [], J = JSON.stringify;

async function run(name) {
  const check = (ok, what) => { if (ok) { pass++; log("ok  ", name + ":", what); } else { fails.push(name + ": " + what); log("FAIL", name + ":", what); } };
  let browser = null, L = null;
  try { browser = await pw[name].launch(); } catch (e) { log("SKIP", name + ":", String(e.message).split("\n")[0].slice(0, 160)); return; }
  try {
    L = await localProject(browser, "ui_draw_place_" + name);
    if (!L) { log("SKIP no Python for the app"); return; }
    const { page, ev, errors, csp } = L;
    const until = (f, a, ms = 20000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
    const size = async (w, h) => { await page.setViewportSize({ width: w, height: h }); await sleep(350); };
    const shot = async (what) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${name}_${what}.png`) }); };
    const PIC = "#mg-stage .mg-tr img[data-dr]";
    const rect = (q) => ev((s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map((v) => Math.round(v * 100) / 100); }, q);
    const same = (a, b, d = 0.5) => a.every((v, i) => Math.abs(v - b[i]) <= d);
    const ready = () => until(() => DR.open && DR.ed?.ready && DR.ed.idx === MG.page && document.querySelector("#dr-stage .dr-page")?.complete);
    const open = async () => { await page.click("#dr-open"); const ok = await ready(); await ev(() => DR.queue); await sleep(80); return ok; };
    const stroke = async () => {
      await ev(() => { drTool("brush"); drPop(false); });
      const r = await rect("#dr-stage"), x = r[0] + r[2] * 0.3, y = Math.max(r[1], 60) + 120;
      await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + 60, y + 12, { steps: 5 }); await page.mouse.up();
      await ev(() => DR.queue); await sleep(80);
    };

    // ---- the page's place
    for (const [w, h, views] of [[1440, 900, ["tr", "side"]], [1920, 1080, ["tr", "side"]], [390, 844, ["tr"]]]) {
      await size(w, h);
      if (!(await ev(() => ED.open))) { await ev(() => edOpen()); await until(() => ED.open); await sleep(300); }
      for (const v of views) {
        await ev((x) => edView(x), v); await sleep(250);
        const a = await rect(PIC), rail = await rect("#ed-tools");
        const ok = await open();
        const b = await rect(PIC), st = await rect("#dr-stage"), rail2 = await rect("#dr-bar");
        await shot(`draw_${w}_${v}`);
        await stroke();
        const one = await ev(() => DR.ed.undo.length);
        await page.click("#hi-undo"); await ev(() => DR.queue); await sleep(80);
        const none = await ev(() => DR.ed.undo.length === 0 && !drDirty() && !MG.dirty.has(MG.page));
        await page.click("#dr-close"); await sleep(150);
        const c = await rect(PIC);
        check(ok && same(a, b) && same(b, st) && same(a, c) && one === 1 && none && Math.abs(rail[2] - rail2[2]) <= 1,
          `${w} x ${h}, ${v}: the page stays (${J(a)} / ${J(b)} / ${J(c)}), the stage lies on it (${J(st)}); a stroke is one step (${one}), Undo of row 1 takes it back (${none}); the rail's width ${rail[2]} / ${rail2[2]}`);
      }
    }

    // ---- turning the page, Original, the lines, Back
    await size(1440, 900); await ev(() => { edView("tr"); }); await sleep(200);
    await ev(() => { MG.page = 0; mgRender(); }); await sleep(200);
    const next = await ev(() => (MG.rtl ? "#mg-prev" : "#mg-next"));
    await open(); await page.click(next);
    let on = await ready();
    check(on && await ev(() => MG.page === 1 && DR.open && ED.open) && same(await rect(PIC), await rect("#dr-stage")), "a page turn keeps Draw on: the stage lies on the new page");
    await stroke(); await page.click(next); await sleep(250);
    check(await ev(() => OV.open === "ed-ask" && DR.open && MG.page === 1), "a stroke not saved: a page turn asks first, Draw stays on under the question");
    const posts = []; page.on("request", (r) => { if (r.method() === "POST" && /\/edits?$/.test(r.url())) posts.push(r.url()); });
    await page.click("#ed-ask-apply");
    on = await until(() => MG.page === 2) && await ready();
    const kept = await ev(async () => { const p = MG.job.pages[1]; return (await drawStore.load(MG.job.id, p.name)).rev; });
    check(on && kept === 1 && posts.length === 0, `"Apply now" with only a drawing changed saves it (rev ${kept}), letters nothing (${posts.length} edits sent) and goes on, Draw still on`);
    await ev(() => edView("src")); await sleep(200);
    check(await ev(() => !DR.open && ED.open && MG.view === "src" && OV.open !== "dr-ed" && document.querySelector("#ed-tools").getClientRects().length > 0), "Original ends Draw: Edit mode's own tools are back");
    await open();
    check(await ev(() => MG.view === "tr"), "Draw from Original goes to Translated");
    if (await ev(() => !!document.querySelector("#mg-units textarea[data-tr]")?.getClientRects().length)) {
      await page.click("#mg-units textarea[data-tr]"); await sleep(150);
      check(await ev(() => !DR.open && ED.open && document.activeElement.matches("#mg-units textarea[data-tr]")), "a click on a line ends Draw, and the line has the cursor");
    } else check(false, "no line in sight beside the page at 1440 x 900");
    await open(); await page.goBack(); await sleep(300);
    check(await ev(() => !DR.open && ED.open), "the browser's Back ends Draw and stays in Edit mode");

    // ---- never lost: a stroke still at work, a stroke in the hand, strokes not saved
    await ev(() => { MG.page = 0; mgRender(); }); await sleep(200); await open();
    await ev(() => { drTool("brush"); drPop(false); });
    const sends = []; page.on("request", (r) => { if (r.method() !== "GET" && /\/api\/projects\//.test(r.url())) sends.push(r.method() + " " + r.url().replace(/^.*\/projects\/[^/]+/, "")); });
    const hand = async (fy) => { const r = await rect("#dr-stage"), x = r[0] + r[2] * 0.3, y = Math.max(r[1], 60) + fy; await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + 40, y + 6, { steps: 4 }); return [x, y]; };
    const letGo = async ([x, y]) => { await page.mouse.move(x + 80, y + 12, { steps: 4 }); await page.mouse.up(); };
    const lettered = (n) => ev(async (k) => {   // (the page is lettered again, by another tab or an agent)
      const id = MG.job.id, p = mgCur(), v = p.v;
      await postJSON(`/api/projects/${encodeURIComponent(id)}/edit`, { page: p.name, units: [{ id: p.units[0].id, tr: "Lettered again " + k }] });
      await mgOpen(id, MG.job?.id === id); return mgCur().v !== v;
    }, n);
    const now = () => ev(() => ({ page: MG.page, ask: OV.open === "ed-ask", steps: DR.ed ? DR.ed.undo.length : -1, dirty: drDirty(), flag: MG.dirty.has(MG.page), same: DR.ed?.v === mgCur().v }));
    // (the engine is held, so the stroke is surely still at work when the page is turned)
    await ev(() => { drQ(() => new Promise((go) => { window.tGo = go; })); });
    await letGo(await hand(160)); await page.click(next); await sleep(250);
    const busy = await now(); await ev(() => window.tGo()); await ev(() => DR.queue); await sleep(150);
    if (busy.ask) await page.click("#ed-ask-x"); await sleep(200);
    let k = await now();
    check(busy.page === 0 && busy.ask && k.steps === 1 && k.dirty && k.flag && !sends.length, `a page turn while a stroke is still at work asks first, and the stroke is there (${J(busy)} / ${J(k)}, sent ${J(sends)})`);
    await page.click("#hi-undo"); await ev(() => DR.queue); await sleep(100);
    k = await now(); check(k.steps === 0 && !k.dirty && !k.flag, `taken back, nothing is left to apply ${J(k)}`);
    const h = await hand(200), n1 = await lettered(1); await sleep(400); await letGo(h); await ev(() => DR.queue); await ready(); await sleep(150);
    k = await now(); check(n1 && k.steps === 1 && k.dirty && k.flag && k.same, `the page comes back lettered while the first stroke is in the hand: the stroke stays, over the new page ${J(k)}`);
    await page.route(/\/file\/out\//, (r) => r.abort()); sends.length = 0;
    const n2 = await lettered(2); await sleep(900);
    k = await now(); check(n2 && k.steps === 1 && k.dirty && k.flag && !(await ev(() => DR.open)) && sends.every((x) => /\/edit$/.test(x)) && sends.length === 1, `its new picture does not load: Draw ends, the stroke stays, not saved ${J(k)} ${J(sends)}`);
    await page.unroute(/\/file\/out\//); const again = await open();
    k = await now(); check(again && k.steps === 1 && k.same, `Draw opens with it again once the picture loads ${J(k)}`);
    await ev(() => drQ(() => drUndo())); await sleep(100); await page.click("#dr-close"); await sleep(150);
    check(await ev(() => !DR.open && !drDirty() && !MG.dirty.size), "taken back too: nothing is left to apply");

    // ---- the names on the rail (all languages in Chromium, the longest ones elsewhere)
    const bad = [];
    for (const lang of name === "chromium" ? LANGS : ["en", "de", "ru", "vi"]) {
      await ev((x) => setUiLang(x), lang);
      if (!(await until((x) => uiLang() === x && !i18nPackNeeded(x), lang, 15000))) { bad.push(lang + ": did not load"); continue; }
      for (const [w, h] of [[1440, 900], [1280, 640], [390, 844], [320, 640]]) {
        await size(w, h);
        const was = await ev(() => document.querySelector("#ed-tools").getBoundingClientRect().width);
        await ev(() => drOpen()); await ready(); await sleep(60);
        const r = await ev(() => {
          const R = (e) => e.getBoundingClientRect(), out = [], bar = R(document.querySelector("#dr-bar"));
          for (const b of document.querySelectorAll("#dr-bar button")) {
            if (!b.getClientRects().length) continue;
            const s = b.querySelector("span"), box = R(b);
            if (s && getComputedStyle(s).display !== "none" && getComputedStyle(s).position !== "absolute") {   // (a phone: icons, their names for screen readers only)
              // (each word on one line: broken only at a space or at a joint marked in it; Japanese: the whole name)
              for (const m of s.textContent.matchAll(/[^\s\u00ad]+/g)) {
                const at = [...m[0]].map((_, i) => { const w = document.createRange(); w.setStart(s.firstChild, m.index + i); w.setEnd(s.firstChild, m.index + i + 1);
                  return [...w.getClientRects()].filter((x) => x.width > 0.5).map((x) => Math.round(x.top)).pop(); }).filter((x) => x != null);   // (the last box: the one before it can be the hyphen's)
                if (new Set(at).size > 1) out.push(`${b.id || b.dataset.tool}: "${m[0]}" is broken`);
              }
              const px = parseFloat(getComputedStyle(b).fontSize); if (px < 9.9) out.push(`${b.id || b.dataset.tool}: letters of ${px} px`);
              const g = document.createRange(); g.selectNodeContents(s); const t = g.getBoundingClientRect();
              if (t.width && (t.left < box.left - 0.6 || t.right > box.right + 0.6 || t.bottom > box.bottom + 0.6)) out.push(`${b.id || b.dataset.tool}: "${s.textContent}" ${Math.round(t.width)} in ${Math.round(box.width)}`);
            }
            if (!(b.getAttribute("aria-label") || b.textContent).trim()) out.push((b.id || b.dataset.tool) + ": no name");
          }
          const d = document.querySelector("#dr-close"), q = R(d), hit = document.elementFromPoint(q.left + q.width / 2, q.top + q.height / 2);
          if (!hit || hit.closest("button") !== d || q.right > innerWidth + 0.6 || q.bottom > innerHeight + 0.6) out.push(`Done drawing out of sight ${JSON.stringify([q.left, q.top, q.right, q.bottom].map(Math.round))}`);
          return { out, w: bar.width, wide: document.documentElement.scrollWidth - innerWidth };
        });
        if (r.out.length) bad.push(`${lang} ${w}x${h}: ${r.out.join(", ")}`);
        if (Math.abs(r.w - was) > 1) bad.push(`${lang} ${w}x${h}: the rail ${was} -> ${r.w}`);
        if (r.wide > 0) bad.push(`${lang} ${w}x${h}: the window scrolls sideways by ${r.wide}`);
        if (["de", "ru"].includes(lang) && (w === 1440 || w === 390)) await shot(`rail_${lang}_${w}`);
        await ev(() => ovClose("dr-ed")); await sleep(40);
      }
    }
    check(!bad.length, "every tool's name fits, Done drawing is in sight, the rail keeps its width" + (bad.length ? ": " + bad.slice(0, 12).join(" | ") : ""));
    check(errors.length === 0, `no page error ${errors.slice(0, 3).join(" | ")}`);
    check(csp.length === 0, `no CSP violation ${csp.slice(0, 3).join(" | ")}`);
  } catch (e) { check(false, "the script stopped: " + String(e.message).slice(0, 400)); }
  finally { L?.proc?.kill(); await browser.close().catch(() => {}); }
}

(async () => {
  for (const n of NAMES) await run(n);
  log(`${pass} passed, ${fails.length} failed`);
  fails.forEach((f) => log("  FAIL", f));
  process.exit(fails.length ? 1 : 0);
})();

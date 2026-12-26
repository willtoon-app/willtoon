// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of ✎ Edit mode (web/reader.js edOpen / edLayout / edClose, reader.css's Edit mode block) against the local
// app: the real server (tests/e2e/stand_in_server.py: the stand-in worker and translator model, no model, no GPU) with
// made-up projects: three small pages with lines, two big pages (2100 × 3000), a strip (800 × 8000) and a spread
// (4200 × 3000).
// Checked:
//   the way in and out: the ✎ Edit mode button, Alt+E, Esc, Close, the browser's Back (one history entry); a row's
//     number (↑n) goes to its box (chosen, focused, in sight); changes not
//     applied ask once (Apply now · Keep for later · Throw away; Esc = stay), "Keep for later" leaves a quiet line with
//     "Back to Edit mode"; a page turn with changes not applied asks Apply now · Throw away; while 💾 Apply is on its
//     way (a slow answer) Alt+E, Esc, Close and Back ask nothing and wait, a page turn goes at once: one request; what is
//     changed on the page meanwhile stays, not applied (a line, a drawing, another page's line);
//   Back with Draw or the question open closes that and nothing else, and the next Back is Edit mode's again; a line typed
//     and not applied stays over + Text box, Go to line, the reading direction and the project opened again; the added
//     box's note goes with its page, and its Undo takes back that box only; Show for a spot on another page after the
//     question; nothing of Find is left in the page after the session's end;
//   the line numbers and the chosen box's handles stand outside the letters; a phone's page arrows leave the chosen box;
//   the page as big as in Reader mode: one view and Side by side at six desk sizes (>= 95 % of Reader mode's page, the
//     lines column as wide as the room left), 860 px at 1440 × 900 and 1032 px at 1920 × 1080; Side by side leaves the lines
//     as they were, open or folded, and so does the way back (a window too narrow for both: folded there, back after it);
//     the lines opened and folded by hand (the Lines button, L; a click on a box does not open them, Enter
//     does); the view Edit mode opens in (Translated, Side by side when it was the last and fits, never Original; the
//     project's own view back on Close); Original as a reference (same place and size, nothing moves there, Draw from it
//     switches to Translated); nothing resizes the page (Find, Draw, a chosen box, ticked lines, 🕘, an added
//     box); row 1 (36 / 40 / 48 px, one line in EN / DE / RU / JA at four widths; Close in sight on a phone of 320, 360 and
//     390 px whatever Apply says, in every language; held sideways with the keyboard up the line card keeps its field) and
//     the rail (56 to 68 px: no tool's name broken inside a word, in any language); a strip; Fit to width;
//     nearly square windows (one column, the page as big as in Reader mode); a touch screen: nothing to press in the
//     window's frame under 40 px, no "(Esc)" on Reader mode's Close, a phone's line card ends with "Next to check" and the
//     line's place and its › goes on into the page's spots, a spot's "Fix it" opens the box's card, the bar over a
//     chosen box inside a phone of 320 px;
//     the layout switch (an upright window or under 760 px wide: one column; a short window: Fit to width, no Side by
//     side); a spread; a resize 1920 → 1440 → 1920; the keys 1 2 3 W L;
//   no page error, no CSP violation.
// Usage: node tests/ui_editmode.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_EDITMODE_SHOTS=<folder> saves screenshots: 1440 × 900 and 390 × 844, light and dark)
const fs = require("fs");
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, REPO, sleep, log } = require("./ui_find.js");
const SHOTS = process.env.UI_EDITMODE_SHOTS || "";
const SIZES = [[1280, 720], [1366, 768], [1440, 900], [1536, 864], [1920, 1080], [2560, 1440]];
// the lines column the size rule gives (one view / Side by side: 320 = the narrowest, the pages give way a little)
const COL = { "1280x720": [460, 320], "1366x768": [491, 320], "1440x900": [518, 320], "1536x864": [520, 329], "1920x1080": [520, 422], "2560x1440": [520, 520] };
let pass = 0;
const fails = [], J = JSON.stringify;
function check(ok, what) { if (ok) { pass++; log("ok  ", what); } else { fails.push(what); log("FAIL", what); } }
const near = (a, b, d = 2) => Math.abs(a - b) <= d;

(async () => {
  const browser = await chromium.launch();
  let L = null;
  try {
    L = await localProject(browser, "ui_editmode");
    if (!L) { log("no Python for the app: skipped"); process.exit(0); }
    const { page, ev, errors, csp } = L;
    const settle = (ms = 350) => sleep(ms);
    const size = async (w, h) => { await page.setViewportSize({ width: w, height: h }); await settle(); };
    const small = await ev(() => MG.job.id);
    const { makePage } = await import(path.join(REPO, "tests", "e2e", "png.mjs"));
    // a made-up project from page sizes [[w, h], ...] -> its id (opened)
    const upload = async (title, sizes) => {
      const pics = sizes.map(([w, h], i) => makePage(w, h, [236, 232, 220], i + 1).toString("base64"));
      const id = await ev(async ([t, list]) => {
        const fd = new FormData();
        fd.append("urls", ""); fd.append("title", t); fd.append("options", JSON.stringify({ ...mgFormOptions(), src: "ja", dst: "en" }));
        list.forEach((b64, i) => { const n = `00${i + 1}.png`; fd.append("pages", new File([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], n, { type: "image/png" }), n); });
        const r = await apiUpload("/api/projects", fd);
        await mgLoad(); await mgOpen(r.id);
        return r.id;
      }, [title, pics]);
      await page.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages.length > 0 && MG.job.pages.every((p) => p.done), null, { timeout: 180000 });
      return id;
    };
    const open = async (id) => { await ev(async (j) => { if (window.edOn?.()) await edClose({ force: true }); await mgOpen(j); }, id); await settle(500); };
    const big = await upload("ZZ edit big", [[2100, 3000], [2100, 3000]]);
    const strip = await upload("ZZ edit strip", [[800, 8000]]);
    const spread = await upload("ZZ edit spread", [[4200, 3000]]);
    const imgs = () => ev(() => [...document.querySelectorAll("#mg-stage img")].filter((i) => i.getClientRects().length)
      .map((i) => { const r = i.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height, orig: !!i.closest(".mg-orig") }; }));
    const state = () => ev(() => {
      const e = document.querySelector("#ed"), pa = document.querySelector("#ed-page"), top = document.querySelector("#ed-top");
      return { open: edOn(), view: MG.view, fit: rdFitNow(), folded: e.classList.contains("ed-folded"), col: Math.round(document.querySelector("#ed-lines").getBoundingClientRect().width * (e.classList.contains("ed-folded") ? 0 : 1)),
        phone: document.documentElement.classList.contains("ed-phone"), row: top.getBoundingClientRect().height, rail: document.querySelector("#ed-tools").getBoundingClientRect().width,
        scrollX: pa.scrollWidth - pa.clientWidth, scrollY: pa.scrollHeight - pa.clientHeight, winScroll: getComputedStyle(document.documentElement).overflowY === "hidden" && getComputedStyle(document.body).overflowY === "hidden" ? 0 : document.scrollingElement.scrollHeight - innerHeight };
    });
    // Reader mode's page height in that view (the pages loaded and laid out)
    const reader = async (view) => {
      await ev((v) => { MG.view = v; mgRender(); mgrOpen(); mgrSetView(v); }, view);
      await page.waitForFunction((n) => [...document.querySelectorAll("#mgr-stage img")]
        .filter((i) => i.getClientRects().length && i.complete && i.naturalWidth && i.getBoundingClientRect().height > 0).length >= n, view === "side" ? 2 : 1, { timeout: 20000 });
      await settle(400);
      const h = await ev(() => Math.max(...[...document.querySelectorAll("#mgr-stage img")].filter((i) => i.getClientRects().length).map((i) => i.getBoundingClientRect().height)));
      await ev(() => mgrClose()); await settle(300);
      return h;
    };
    const edit = async (view, o = {}) => { await ev(([v, oo]) => { edOpen(oo); if (v) edView(v, { noStore: true }); }, [view, o]); await settle(500); };
    const close = async () => { await ev(() => edClose({ force: true })); await settle(); };

    // ---- 1 + 2: the page's size in one view and Side by side at six sizes, against Reader mode's
    await open(big);
    const table = [];
    for (const [w, h] of SIZES) {
      await size(w, h);
      for (const view of ["tr", "side"]) {
        const rd = await reader(view);
        await edit(view);
        const k = `${w}x${h}`, want = COL[k][view === "side" ? 1 : 0], open = await state();
        check(!open.folded && near(open.col, want, 2), `${k} ${view}: the lines open beside the page, ${open.col} px (want ${want})`);
        if (want === 320) { const eh = (await imgs())[0].h; check(eh >= rd * 0.8, `${k} ${view}: the pages beside them ${eh.toFixed(1)} px, at least 80 % of Reader mode's ${rd.toFixed(1)}`); await ev(() => edLines(false)); await settle(); }
        const im = await imgs(), st = await state(), eh = Math.max(...im.map((x) => x.h));
        table.push([k, view, Math.round(eh * 10) / 10, Math.round(rd * 10) / 10, Math.round(eh / rd * 1000) / 10, st.col]);
        check(eh >= rd * 0.95 - 0.5, `${k} ${view}: the page ${eh.toFixed(1)} px >= 95 % of Reader mode's ${rd.toFixed(1)}`);
        check(st.scrollX <= 0 && st.scrollY <= 0 && st.winScroll <= 0, `${k} ${view}: no scrollbar in the page area or the window ${J([st.scrollX, st.scrollY, st.winScroll])}`);
        if (view === "side") check(im.length === 2 && near(im[0].h, im[1].h, 0.5) && near(im[0].y, im[1].y, 0.5), `${k} side: two pages of one size ${J(im.map((x) => Math.round(x.h)))}`);
        if (k === "1440x900") check(near(eh, view === "side" ? 838 : 860, 2), `1440x900 ${view}: ${eh.toFixed(1)} px (want ${view === "side" ? 838 : 860} ± 2)`);
        if (k === "1920x1080" && view === "tr") check(near(eh, 1032, 2), `1920x1080 tr: ${eh.toFixed(1)} px (want 1032 ± 2)`);
        await close();
      }
    }
    log("sizes (window, view, Edit px, Reader px, %, lines):", J(table));
    if (SHOTS) fs.writeFileSync(path.join(SHOTS, "sizes.json"), J(table, null, 1));

    // ---- 3: the lines by hand at 1440 × 900 in Side by side (a click on a box does not open them, Enter does)
    await size(1440, 900);
    await edit("side");
    let st = await state();
    await page.click("#ed-lines-btn"); await settle(); st = await state();
    check(st.folded, "1440 side: the Lines button folds the lines");
    await page.click("#mg-stage .mg-tr .mg-box[data-u=\"1\"]"); await settle();
    check((await state()).folded, "a click on a box chooses it, the lines stay folded");
    await ev(() => document.querySelector("#mg-stage .mg-tr .mg-box[data-u=\"1\"]").focus()); await page.keyboard.press("Enter"); await settle();
    st = await state(); let im = await imgs();
    check(!st.folded && near(st.col, 320, 1) && near(im[0].h, 740, 2), `Enter on a box opens the lines: ${st.col} px, the pages ${Math.round(im[0].h)} (want 320, 740 ± 2)`);
    await page.click("#ed-lines-btn"); await settle();
    st = await state(); im = await imgs();
    check(st.folded && near(im[0].h, 838, 2), `the Lines button folds them again: ${Math.round(im[0].h)} (want 838 ± 2)`);
    await ev(() => document.querySelector("#ed-label").focus()); await page.keyboard.press("l"); await settle();
    check(!(await state()).folded, "L opens them");
    await page.click("#ed-lfold"); await settle();
    check((await state()).folded, "the column head's fold button folds them");
    // the views leave the lines as they were: folded stays folded, open stays open, by the buttons and by the keys
    const v = async (x) => { await page.click(`#mg-view button[data-v="${x}"]`); await settle(); const s = await state(); return s.folded ? 0 : s.col; };
    const shut = [await v("tr"), await v("side"), await v("src"), await v("side")];
    await page.keyboard.press("w"); await settle(); const sw = (await state()).folded; await page.keyboard.press("w"); await settle();
    check(shut.every((x) => x === 0) && sw && (await state()).folded, `folded: folded in every view, and with another page size ${J(shut)}`);
    await page.click("#ed-lines-btn"); await settle();
    const wide = [await v("tr"), await v("side"), await v("side"), await v("tr")]; im = await imgs();
    check(near(wide[0], 518, 1) && near(wide[1], 320, 1) && near(wide[2], 320, 1) && near(wide[3], 518, 1) && near(im[0].h, 860, 2), `open: open in Side by side and after it ${J(wide)}`);
    await page.keyboard.press("1"); await settle(); const k1 = await state(); await page.keyboard.press("w"); await settle(); const kw = await state(); await page.keyboard.press("w"); await page.keyboard.press("3"); await settle();
    check(!k1.folded && !kw.folded && !(await state()).folded, "the same by the keys 1 and 3, and with the page size changed there (W)");
    // a window too narrow for both: the lines give way there, and come back after it; opened there by hand they are open
    await size(1024, 768); const n1 = [await v("tr"), await v("side"), await v("tr")]; await v("side");
    await page.click("#ed-lines-btn"); await settle(); const n2 = (await state()).col, n3 = await v("side"), n4 = await v("tr"), n5 = await v("side");
    check(n1[0] >= 320 && n1[1] === 0 && n1[2] === n1[0] && n2 === 320 && n3 === 320 && n4 === n1[0] && n5 === 0, `1024 x 768, too narrow for both: folded beside two pages, back after them; by hand they open there ${J([n1, n2, n3, n4, n5])}`);
    await size(1440, 900);
    await close();
    await edit(null); check(!(await state()).folded, "closed and opened again: the lines are open"); await close();

    // ---- 4: the view Edit mode opens in, and the project's own view back on Close
    await ev(() => { localStorage.removeItem("transapp_edit_view_v1"); ED.view = null; MG.view = "src"; mgRender(); });
    await edit(null);
    check((await state()).view === "tr", "opens in Translated (never Original)");
    await close();
    check((await ev(() => MG.view)) === "src", "Close gives back the project's own view (Original)");
    await ev(() => { localStorage.setItem("transapp_edit_view_v1", JSON.stringify({ view: "side", fit: "page" })); ED.view = null; });
    await edit(null);
    check((await state()).view === "tr", "1440 x 900: the last view Side by side does not fit with the lines: Translated");
    await close();
    await size(1920, 1080);
    await edit(null);
    check((await state()).view === "side", "1920 x 1080: the last view Side by side fits with the lines: Side by side");
    await close();
    await ev(() => { localStorage.removeItem("transapp_edit_view_v1"); ED.view = null; MG.view = "tr"; mgRender(); });

    // ---- 5: Original is a reference at the same size and place
    await size(1440, 900);
    await edit("tr");
    const trRect = (await imgs())[0];
    await page.keyboard.press("2"); await settle();
    const srcRect = (await imgs())[0];
    check((await state()).view === "src" && srcRect.orig && ["x", "y", "w", "h"].every((k) => near(srcRect[k], trRect[k], 0.5)), `the key 2: Original at the same place and size ${J([trRect, srcRect].map((r) => [r.x, r.y, r.w, r.h].map(Math.round)))}`);
    await page.click("#mg-stage .mg-orig .mg-box[data-u=\"1\"]"); await settle();
    const ref = await ev(() => ({ pick: RD.pick, bar: !document.querySelector("#ed-bb").hidden, handles: [...document.querySelectorAll("#mg-stage .fr-handle, #mg-stage .fr-h")].filter((h) => h.getClientRects().length).length }));
    check(ref.pick === 1 && !ref.bar && !ref.handles, `a click on Original chooses the line, no box bar, no handles ${J(ref)}`);
    const b = await ev(() => { const r = document.querySelector("#mg-stage .mg-orig .mg-box[data-u=\"1\"]").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
    await page.mouse.move(b[0], b[1]); await page.mouse.down(); await page.mouse.move(b[0] + 60, b[1] + 40, { steps: 6 }); await page.mouse.up(); await settle();
    check((await ev(() => MG.dirty.size)) === 0, "a drag on Original moves nothing");
    await page.click("#dr-open"); await settle(600);
    check((await ev(() => [MG.view, OV.open])).join() === "tr,dr-ed", "Draw from Original goes to Translated first");
    await ev(() => ovClose("dr-ed")); await settle();
    await close();

    // ---- 6: nothing resizes the page (1440 × 900 and 1920 × 1080)
    for (const [w, h] of [[1440, 900], [1920, 1080]]) {
      await size(w, h);
      await edit("tr");
      const r0 = (await imgs())[0];
      const same = async (what) => { await settle(); const r = (await imgs())[0]; check(["x", "y", "w", "h"].every((k) => near(r[k], r0[k], 0.5)), `${w}x${h} ${what}: the page did not move ${J([r.x, r.y, r.w, r.h].map(Math.round))}`); };
      await ev(() => fdOpen()); await same("Find open"); await ev(() => fdClose(false));
      await ev(() => edPick(1)); await settle(); check(await ev(() => !document.querySelector("#ed-bb").hidden), "the box bar shows over the chosen box"); await same("a chosen box"); await ev(() => edPick(null));
      const ticks = await ev(() => [...document.querySelectorAll("#mg-units input[data-mk]")].slice(0, 3).map((x) => { x.click(); return 1; }).length);
      if (ticks) { await same(`${ticks} lines ticked`); await ev(() => edMarksClear()); }
      await page.click("#hi-list-btn"); await same("🕘 open"); await page.keyboard.press("Escape"); await settle();
      await page.click("#dr-open"); await same("Draw open"); await ev(() => ovClose("dr-ed"));
      await ev(() => { ED.added = { job: MG.job.id, page: mgCur().name, id: 1, t: Date.now() }; edAddedPaint(); edNote(rdW("added", { n: 1 }), () => {}); });
      await same("an added box (row, box, note)");
      check(await ev(() => !!document.querySelector("#mg-units .mg-unit.ed-added .ed-added-w")), "the added line's row is marked");
      await ev(() => { ED.added = null; edAddedPaint(); });
      await close();
    }

    // ---- 7: row 1 and the rail
    for (const [h, want] of [[768, 36], [900, 40], [1080, 48]]) {
      await size(1440, h); await edit("tr");
      const s = await state();
      check(s.row === want && s.rail >= 56 && s.rail <= 60, `1440 x ${h}: row 1 ${s.row} px (want ${want}), the rail ${s.rail} px`);
      await close();
    }
    for (const lang of ["en", "de", "ru", "ja"]) {
      await ev((x) => setUiLang(x), lang);
      await page.waitForFunction((x) => uiLang() === x && !I18N_WAS && document.documentElement.lang === x, lang); await settle(500);
      for (const [w, h] of [[1440, 900], [1280, 800], [1024, 768], [800, 600]]) {
        await size(w, h); await edit("tr");
        const r = await ev(() => {
          const top = document.querySelector("#ed-top"), kids = [...top.children].filter((c) => c.getClientRects().length && getComputedStyle(c).position !== "absolute");
          const ys = kids.map((c) => { const q = c.getBoundingClientRect(); return q.top + q.height / 2; });
          const words = (el) => { const q = el.querySelector("span"); return !!q && q.getBoundingClientRect().width > 4; };
          return { over: top.scrollWidth - top.clientWidth, spread: Math.max(...ys) - Math.min(...ys), close: words(document.querySelector("#ed-close")), apply: document.querySelector("#mg-apply").textContent.trim().length > 0, fold: top.className };
        });
        check(r.over <= 0 && r.spread <= 2 && r.close && r.apply, `${lang} ${w}x${h}: row 1 on one line, Apply and Close with words ${J(r)}`);
        await close();
      }
    }
    // the rail's words, whole on one line each, in every language
    await size(1440, 900); await edit("tr"); const torn = [];
    for (const lang of ["en", "de", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"]) {
      await ev((x) => setUiLang(x), lang);
      await page.waitForFunction((x) => uiLang() === x && !I18N_WAS && document.documentElement.lang === x, lang); await settle(350);
      torn.push(...await ev((x) => ["#ms-add", "#dr-open", "#fd-open", ".ed-lines-btn"].flatMap((s) => {
        const b = document.querySelector(".ed-tools " + s), w = document.createTreeWalker(b, NodeFilter.SHOW_TEXT), out = []; let n, words = 0;
        while ((n = w.nextNode())) for (const m of n.data.matchAll(/\S+/g)) {
          const g = document.createRange(); g.setStart(n, m.index); g.setEnd(n, m.index + m[0].length);
          const q = [...g.getClientRects()].filter((r) => r.width > 0.5); if (q.length) words++;
          if (new Set(q.map((r) => Math.round(r.top))).size > 1) out.push([x, m[0]]);
        }
        return words ? out : [[x, s, "no word"]];
      }), lang));
    }
    check(!torn.length && (await state()).rail === 56, `the rail: every word whole on one line in 15 languages ${J(torn)}`);
    await close();
    await ev(() => setUiLang("en")); await settle(500);

    // ---- 8: a strip (one view: 820 px wide; only the page area scrolls)
    await open(strip);
    await size(1920, 1080); await edit("tr");
    im = await imgs(); st = await state();
    check(await ev(() => rdStrip()) && near(im[0].w, 820, 1) && st.scrollY > 0 && st.winScroll <= 0, `a strip: ${Math.round(im[0].w)} px wide (want 820), the page area scrolls ${J([st.scrollY, st.winScroll])}`);
    await close();

    // ---- 9: Fit to width at 1440 × 900 (one view 850 px wide, Side by side 678 each)
    await open(big);
    await size(1440, 900); await edit("tr");
    await page.keyboard.press("w"); await settle();
    im = await imgs(); st = await state();
    check(st.fit === "width" && near(im[0].w, 850, 2) && st.scrollY > 0 && st.scrollX <= 0, `W: Fit to width, one view ${Math.round(im[0].w)} px (want 850)`);
    await page.keyboard.press("1"); await settle();
    im = await imgs(); st = await state();
    check(st.view === "side" && near(st.col, 320, 1) && im.length === 2 && near(im[0].w, 518, 2), `1: Side by side at Fit to width, the lines still open, ${Math.round(im[0].w)} px each (want 518)`);
    await page.keyboard.press("l"); await settle(); im = await imgs();
    check((await state()).folded && near(im[0].w, 678, 2), `L: the lines folded, ${Math.round(im[0].w)} px each (want 678)`);
    await page.keyboard.press("l"); await settle();
    await page.keyboard.press("w"); await page.keyboard.press("3"); await settle();
    check((await state()).fit === "page" && (await state()).view === "tr", "W and 3: Fit to screen, Translated");
    await close();
    await ev(() => { localStorage.removeItem("transapp_edit_view_v1"); ED.view = null; ED.fit = null; });

    // ---- 10: the layout switch
    for (const [w, h, phone, fit, side] of [[768, 1024, true, "width", false], [390, 844, true, "width", false], [360, 740, true, "width", false], [1024, 768, false, "page", true], [844, 390, false, "width", false], [800, 600, false, "page", true], [740, 600, true, "width", false]]) {
      await size(w, h); await edit("tr");
      const s = await state(), sideOn = await ev(() => !!document.querySelector("#mg-view button[data-v=\"side\"]").getClientRects().length);
      check(s.phone === phone && s.fit === fit && sideOn === side && (phone || (s.rail >= 56 && s.rail <= 60)) && (w !== 844 || near(s.col, 360, 1)),
        `${w}x${h}: ${phone ? "one column" : "desk"}, ${fit}, Side by side ${side ? "offered" : "not offered"} ${J(s)}`);
      if (phone) {
        im = await imgs();
        check(im.length === 1 && near(im[0].w, await ev(() => document.querySelector("#ed-page").clientWidth), 1), `${w}x${h}: one page as wide as the page area`);
        await ev(() => edPick(1)); await settle();
        await page.waitForFunction(() => !document.querySelector("#ed-bb").hidden, null, { timeout: 3000 }).catch(() => {});   // (once the box is in sight)
        const bar = await ev(() => {
          const b = document.querySelector("#ed-bb"), s = document.querySelector("#ed-tr").getBoundingClientRect(), c = document.querySelector("#rd-card");
          if (b.hidden) return "no bar";
          const x = b.getBoundingClientRect(), k = c && !c.hidden ? c.getBoundingClientRect() : { top: innerHeight };
          return x.top >= s.bottom && x.bottom <= k.top && x.left >= 0 && x.right <= innerWidth ? "clear" : JSON.stringify([x.top, x.bottom, s.bottom, k.top, x.left, x.right].map(Math.round));
        });
        check(bar === "clear", `${w}x${h}: the box bar between the Original | Translated switch and the card, whole in the window (${bar})`);
        const se = await ev(() => {
          const d = document.querySelector('#mg-stage .fr-box.sel .fr-h[data-h="se"]')?.getBoundingClientRect(), x = document.querySelector("#ed-bb").getBoundingClientRect(), k = document.querySelector("#rd-card").getBoundingClientRect();
          if (!d?.width) return "no handle";
          return d.bottom > k.top || d.right <= x.left || d.left >= x.right || d.bottom <= x.top || d.top >= x.bottom ? "free" : JSON.stringify([d.top, d.bottom, x.top, x.bottom].map(Math.round));
        });
        check(se === "free", `${w}x${h}: the bar is clear of the corner that resizes (${se})`);
        await ev(() => fdOpen()); await settle(400);
        const room = await ev(() => parseFloat(getComputedStyle(document.querySelector("#fd-drop")).maxHeight) / innerHeight);
        check(room >= 0.55, `${w}x${h}: the Find list may take ${Math.round(room * 100)} % of the window, the card open`);
        await ev(() => fdClose(false)); await settle();
        const top = await ev(() => document.querySelector("#ed-page").scrollTop = 200);
        await page.click("#mg-view button[data-v=\"src\"]"); await settle();
        check((await ev(() => [MG.view, document.querySelector("#ed-page").scrollTop])).join() === `src,${top}`, `${w}x${h}: the flip to Original keeps the scroll`);
      }
      await close();
    }

    // ---- 11: a spread (4200 × 3000)
    await open(spread);
    await size(1440, 900); await edit("tr");
    im = await imgs(); st = await state();
    check(near(st.col, 320, 1) && near(im[0].w, 1048, 1) && st.scrollY <= 0, `a spread: the lines at 320, the page ${Math.round(im[0].w)} px wide (want 1048), no scroll`);
    await ev(() => edView("side", { noStore: true })); await settle();
    im = await imgs(); st = await state();
    check(near(st.col, 320, 1) && near(im[0].w, 518, 1), `a spread in Side by side: the lines still open, ${Math.round(im[0].w)} px each (want 518)`);
    await close();

    // ---- 12: a resize 1920 → 1440 → 1920
    await open(big);
    const seen = [];
    for (const [w, h, want] of [[1920, 1080, 1032], [1440, 900, 860], [1920, 1080, 1032]]) {
      if (!seen.length) { await size(w, h); await edit("tr"); } else await size(w, h);
      let got;   // (the new size once the layout has caught up, up to 3 s)
      for (let k = 0; k < 15; k++) { await settle(200); got = [Math.round((await imgs())[0].h), (await state()).col]; if (near(got[0], want, 2)) break; }
      seen.push(got);
    }
    check(near(seen[0][0], 1032, 2) && near(seen[1][0], 860, 2) && near(seen[2][0], 1032, 2) && seen[0][1] === 520 && near(seen[1][1], 518, 1) && seen[2][1] === 520, `a resize 1920 → 1440 → 1920: ${J(seen)}`);
    await close();

    // ---- the way in and out, on the small project (lines with words)
    await open(small);
    await size(1280, 860); await ev(() => mgGo(-MG.page)); await settle();
    await page.click("#rd-edit"); await settle(500);
    check(await ev(() => edOn() && !document.querySelector("#ed").hidden && document.documentElement.classList.contains("ed-on") && !!history.state?.edMode), "the ✎ Edit mode button opens it (one history entry)");
    check((await ev(() => document.querySelector("#ed-label-w").textContent)) === "Edit mode", "its name: Edit mode");
    await page.keyboard.press("Escape"); await settle();
    check(await ev(() => !edOn() && document.activeElement?.id === "rd-edit" && !history.state?.edMode), "Esc closes it, the focus back on the button, the entry gone");
    await page.keyboard.press("Alt+e"); await settle(500);
    check(await ev(() => edOn()), "Alt+E opens it");
    await page.keyboard.press("Alt+e"); await settle(500);
    check(await ev(() => !edOn()), "Alt+E closes it");
    await page.click("#rd-edit"); await settle(500);
    await page.goBack(); await settle(600);
    check(await ev(() => !edOn() && !!document.querySelector("#manga") && !document.querySelector("#manga").hidden), "Back closes it, the project stays");
    // a row's number (↑n) goes to its box on the page: the line chosen, the box focused and in sight
    await page.click("#rd-edit"); await settle(500);
    const rid = await ev(() => [...document.querySelectorAll("#ed-lines #mg-units .mg-unit")].map((r) => r.dataset.u)[1] || null);
    await page.click(`#ed-lines #mg-units .mg-unit[data-u="${rid}"] [data-back]`); await settle(400);
    const back = await ev((id) => { const a = document.activeElement, r = a?.getBoundingClientRect(), ep = document.querySelector("#ed-page").getBoundingClientRect();
      return { pick: String(RD.pick) === String(id), box: !!a?.matches?.(`#mg-stage .mg-box[data-u="${id}"]`), seen: !!r && r.top >= ep.top - 1 && r.bottom <= ep.bottom + 1, open: edOn() }; }, rid);
    check(!!rid && back.pick && back.box && back.seen && back.open, `a row's number (↑) goes to its box: the line chosen, its box focused and in sight ${J(back)}`);
    await ev(() => edClose({ force: true })); await settle();
    // the chosen line belongs to its page: the next page's line of the same number is another one, nobody chose it
    await size(1440, 900); await page.click("#rd-edit"); await settle(500);
    await ev((id) => edPick(+id), rid); await settle();
    const chosen = () => ev((id) => ({ page: MG.page, fr: FR.sel || "", pick: RD.pick, bar: !document.querySelector("#ed-bb").hidden, box: document.querySelectorAll("#mg-stage .fr-box.sel").length,
      row: document.querySelectorAll("#mg-units .mg-unit.sel, #mg-units .mg-unit.fr-sel").length, there: mgCur().units.some((u) => String(u.id) === String(id)) }), rid);
    const c0 = await chosen();
    await ev(() => mgOpen(MG.job.id, true)); await settle(500); const c1 = await chosen();
    check(c0.fr === `u:${rid}` && c0.bar && c1.fr === c0.fr && c1.pick === c0.pick && c1.bar && c1.box === c0.box && c1.row === c0.row, `the chosen line stays chosen when its page is drawn again ${J([c0, c1])}`);
    await page.click(await ev(() => (MG.rtl ? "#mg-prev" : "#mg-next"))); await settle(500); const c2 = await chosen();
    check(c2.page === 1 && c2.there && !c2.fr && c2.pick === null && !c2.bar && !c2.box && !c2.row, `... and not on the next page, whose line of the same number nobody chose ${J(c2)}`);
    // "Watch it in Now" is said where Now is in sight: a line translated again from Edit mode is announced without it
    await page.route((u) => /\/api\/projects\/[^/]+\/edit$/.test(u.pathname), (r) => r.fulfill({ status: 200, contentType: "application/json", body: "{\"queued\":1}" }), { times: 1 });
    await ev(() => document.querySelector("#mg-units [data-line-redo]").click()); await page.click("#mg-apply");
    const said = await page.waitForFunction(() => /re-translated/.test(document.querySelector("#toast")?.textContent || "") && document.querySelector("#toast").textContent, null, { timeout: 9000 }).then((x) => x.jsonValue(), () => "");
    check(/then the page is lettered\.\s*$/.test(said) && !/Now/.test(said), `a line to translate again, from Edit mode: the message does not send to Now ${J(said)}`);
    // the lines' head: "Unsaved changes on 1 page" is said whole or left to Apply's number, on one row, in every language
    const heads = [];
    await ev(() => { MG.dirty.clear(); MG.dirty.add(MG.page); });
    for (const lang of ["en", "de", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"]) {
      await ev((x) => setUiLang(x), lang);
      await page.waitForFunction((x) => uiLang() === x && !I18N_WAS && document.documentElement.lang === x, lang); await settle(350);
      for (const w of [1280, 1440, 1920]) {
        await size(w, 900);
        for (const k of [0, 3]) heads.push(await ev(([l, ww, kk]) => {
          const b = document.querySelector("#ln-next"); b.textContent = lnT("next", { n: kk }); b.disabled = !kk; b.hidden = false;
          MG.dirty.add(MG.page); document.querySelector("#ln-pages").textContent = ""; lnCount();
          const h = document.querySelector("#ed-lines .ln-dhead"), pg = document.querySelector("#ln-pages"), q = pg.getBoundingClientRect(), foot = document.querySelector("#ln-title").getBoundingClientRect().bottom;
          return [l, ww, kk, q.width <= 1 ? "left to Apply" : pg.scrollWidth <= pg.clientWidth ? "whole" : "CUT", [...h.children].some((x) => { const r = x.getBoundingClientRect(); return r.height > 1 && r.top >= foot; }) ? "TWO ROWS" : ""];
        }, [lang, w, k]));
      }
    }
    await ev(() => { MG.dirty.clear(); setUiLang("en"); }); await settle(500);
    check(!heads.some((x) => x[3] === "CUT" || x[4]) && heads.filter((x) => x[0] === "en").every((x) => x[3] === "whole"), `the lines' head: "Unsaved changes on 1 page" whole or not at all, one row, 15 languages at 3 widths (not whole: ${J(heads.filter((x) => x[3] !== "whole" || x[4]))})`);
    await size(1440, 900); await ev(() => edClose({ force: true })); await settle();
    await ev(() => { MG.page = 0; mgRender(); }); await settle();
    // changes not applied: the question
    const typeIn = async () => { await ev(() => { const ta = document.querySelector("#mg-units textarea[data-tr]"); ta.focus(); ta.value += " ZZ"; ta.dispatchEvent(new Event("input", { bubbles: true })); }); await settle(); };
    await page.click("#rd-edit"); await settle(500);
    await typeIn();
    check(await ev(() => MG.dirty.has(MG.page) && document.querySelector("#mg-apply").dataset.c === "1"), "a change: Apply counts it");
    await page.click("#ed-close"); await settle(500);
    let ask = await ev(() => ({ open: OV.open, h: document.querySelector("#ed-ask-h").textContent, p: document.querySelector("#ed-ask-p").textContent, keep: !document.querySelector("#ed-ask-keep").hidden }));
    check(ask.open === "ed-ask" && /1 change on page 1 is not applied/.test(ask.h) && ask.keep, `Close asks once ${J(ask)}`);
    check(/Kept changes are lost when you open another project, or reload or close this tab\.$/.test(ask.p), "the question says how long Keep for later lasts");
    await page.keyboard.press("Escape"); await settle();
    check(await ev(() => edOn() && OV.open !== "ed-ask" && MG.dirty.has(MG.page)), "Esc on the question: stay in Edit mode, the change kept");
    await page.click("#ed-close"); await settle(400); await page.click("#ed-ask-keep"); await settle(500);
    check(await ev(() => !edOn() && !document.querySelector("#ed-kept").hidden && /Back to Edit mode/.test(document.querySelector("#ed-kept-go").textContent) && MG.dirty.has(MG.page)), "Keep for later: closed, a quiet line with Back to Edit mode");
    await page.click("#ed-kept-go"); await settle(500);
    check(await ev(() => edOn()), "Back to Edit mode opens it again");
    await page.click(await ev(() => (MG.rtl ? "#mg-prev" : "#mg-next"))); await settle(500);   // (right to left: the left button goes on)
    ask = await ev(() => ({ open: OV.open || "", page: MG.page, dirty: [...MG.dirty], off: document.querySelector("#mg-apply").disabled }));
    check(!ask.open && ask.page === 1 && J(ask.dirty) === "[0]" && !ask.off, `a page turn asks nothing: the change is kept for the one Apply ${J(ask)}`);
    await typeIn();
    await page.click("#ed-close"); await settle(400);
    ask = await ev(() => ({ open: OV.open, h: document.querySelector("#ed-ask-h").textContent, want: lnTn("pages", 2) }));
    await page.click("#ed-ask-throw"); await settle(500);
    check(ask.open === "ed-ask" && ask.h === ask.want && await ev(() => !edOn() && !MG.dirty.size && !MG_BACK.size && document.querySelector("#ed-kept").hidden), `Close asks about both pages at once, Throw away: closed, nothing left ${J(ask)}`);
    // 💾 Apply with a slow answer: one edit is sent once; the ways out ask nothing and wait for it
    let hold = null, nPost = 0;
    const editUrl = (u) => /\/api\/projects\/[^/]+\/edit$/.test(u.pathname);
    const slow = () => { const h = {}; h.here = new Promise((r) => { h.got = r; }); h.free = new Promise((r) => { h.go = r; }); return h; };
    await page.route(editUrl, async (route) => {
      nPost++;
      const h = hold, r = await route.fetch();
      if (h) { h.got(); await h.free; }
      await route.fulfill({ response: r }).catch(() => {});
    });
    const line = (i) => ev((k) => { const x = [...document.querySelectorAll("#mg-units textarea[data-tr]")][k]; return x ? x.dataset.tr : null; }, i);
    const on1 = async () => { await ev(() => { if (MG.page) { MG.page = 0; mgRender(); } if (!edOn()) edOpen(); }); await settle(400); };
    const type = async (id, s) => { await page.fill(`#mg-units textarea[data-tr="${id}"]`, s); await settle(150); };
    const calm = () => page.waitForFunction(() => !MG.applyRun && !mgJobActive(MG.job), null, { timeout: 30000 }).then(() => true, () => false);
    const ways = [["Alt+E", () => page.keyboard.press("Alt+e")],
      ["Esc", async () => { await ev(() => { document.activeElement?.blur?.(); edPick(null); }); await page.keyboard.press("Escape"); }],
      ["Close", () => page.click("#ed-close")], ["Back", () => page.goBack()]];
    for (const [what, go] of ways) {
      await on1();
      const id = await line(0);
      await type(id, `made-up ${what}`);
      nPost = 0; hold = slow();
      const h = hold;
      await page.click("#mg-apply"); await h.here; await settle(150);
      await go(); await settle(200); await go(); await settle(200);
      const mid = await ev(() => { mgApply(); const n = document.querySelector("#ed-note");
        return { ask: OV.open === "ed-ask", said: !n.hidden && n.textContent.includes(rdW("waitApply")), open: edOn(), page: MG.page }; });
      hold = null; h.go();
      const gone = await page.waitForFunction(() => !edOn(), null, { timeout: 15000 }).then(() => true, () => false);
      const quiet = await calm(); await settle(400);
      const end = await ev(([i, n]) => ({ dirty: MG.dirty.size, note: !document.querySelector("#ed-note").hidden, ask: OV.open === "ed-ask", page: MG.page,
        saved: MG.job.pages[0].units.find((u) => String(u.id) === i)?.tr === n }), [id, `made-up ${what}`]);
      check(!mid.ask && mid.said && mid.open && mid.page === 0 && gone && quiet && nPost === 1 && !end.dirty && !end.note && !end.ask && end.saved && end.page === 0,
        `${what}, twice, during a slow Apply: no question, it waits, then Edit mode closes; one request ${J({ mid, gone, nPost, end })}`);
    }
    {
      // a page turn goes at once (your own PC), and it is the last wish: a Close that waits is dropped
      await on1();
      const id = await line(0); await type(id, "made-up turn");
      nPost = 0; hold = slow(); const h = hold, note = () => ev(() => !document.querySelector("#ed-note").hidden);
      await page.click("#mg-apply"); await h.here; await page.click("#ed-close"); await settle(200);
      const waits = await note(); await page.click(await ev(() => (MG.rtl ? "#mg-prev" : "#mg-next"))); await settle(200);
      const mid = await ev(() => ({ page: MG.page, ask: OV.open === "ed-ask", busy: !!MG.applyRun })); mid.note = await note();
      hold = null; h.go(); const quiet = await calm(); await settle(500);
      const end = await ev((i) => ({ open: edOn(), page: MG.page, dirty: MG.dirty.size, saved: MG.job.pages[0].units.find((u) => String(u.id) === i)?.tr === "made-up turn" }), id);
      check(waits && mid.page === 1 && !mid.ask && mid.busy && !mid.note && quiet && nPost === 1 && J(end) === J({ open: true, page: 1, dirty: 0, saved: true }), `Close, then a page turn during a slow Apply: the page turns at once, Edit mode stays open; one request ${J({ waits, mid, nPost, end })}`);
    }
    {
      // changed while the answer is on its way: it stays, not applied; a page only drawn again meanwhile brings nothing back
      await on1();
      const id = await line(0), id2 = await line(1);
      const val = (i) => ev((k) => document.querySelector(`#mg-units textarea[data-tr="${k}"]`)?.value, i);
      await type(id, "made-up one"); hold = slow(); let h = hold; nPost = 0;
      await page.click("#mg-apply"); await h.here;
      if (id2) await type(id2, "made-up two");
      const off = await ev(() => document.querySelector("#mg-apply").disabled);
      hold = null; h.go(); await calm(); await settle(500);
      const st = await ev(() => ({ dirty: MG.dirty.has(MG.page), on: !document.querySelector("#mg-apply").disabled, c: document.querySelector("#mg-apply").dataset.c }));
      check(!!id2 && off && nPost === 1 && (await val(id)) === "made-up one" && (await val(id2)) === "made-up two" && st.dirty && st.on && st.c === "1",
        `another line changed during a slow Apply: the first is applied, the second stays as 1 change not applied ${J({ id2, off, nPost, st })}`);
      await page.click("#ed-close"); await settle(400);
      check(await ev(() => OV.open === "ed-ask"), "... and Close asks about it");
      await page.click("#ed-ask-throw"); await settle(500);
      await on1();
      await type(id, "made-up three"); hold = slow(); h = hold;
      await page.click("#mg-apply"); await h.here;
      await ev(() => mgOpen(MG.job.id, true)); await settle(300);
      hold = null; h.go(); await calm(); await settle(500);
      check((await val(id)) === "made-up three" && await ev(() => !MG.dirty.size), "the page drawn again during a slow Apply: the edit is applied, nothing old comes back as a change");
      // the answer is a failure: the way out is not taken, the change is kept
      await type(id, "made-up four");
      await page.route(editUrl, async (route) => { await sleep(700); await route.fulfill({ status: 500, contentType: "application/json", body: "{\"error\":\"made-up\"}" }); }, { times: 1 });
      await page.click("#mg-apply"); await settle(150); await page.click("#ed-close"); await calm(); await settle(400);
      check(await ev(() => edOn() && OV.open !== "ed-ask" && MG.dirty.has(MG.page) && !document.querySelector("#mg-apply").disabled && document.querySelector("#ed-note").hidden) && (await val(id)) === "made-up four",
        "a failed Apply: Edit mode stays open with the change, Apply can be pressed again");
      await ev(() => { edThrow(); return edClose({ force: true }); }); await settle();
    }
    {
      // undo during a slow Apply: nothing is asked (its lines are no unsaved edits), it waits and then takes that Apply back;
      // pressed twice it is one step; an Apply that failed takes nothing back
      const asked = [], onAsk = (d) => { asked.push(d.message()); d.dismiss().catch(() => {}); };
      const val = (i) => ev((k) => document.querySelector(`#mg-units textarea[data-tr="${k}"]`)?.value, i);
      const keyUndo = async () => { await ev(() => document.activeElement?.blur?.()); await page.keyboard.press("Control+z"); await settle(150); };
      await on1();
      const id = await line(0);
      await type(id, "made-up before"); await page.click("#mg-apply"); await calm(); await settle(400);
      const n0 = await ev(() => mgCur().hist?.undo);
      const others = page.listeners("dialog"); page.removeAllListeners("dialog"); page.on("dialog", onAsk);
      await type(id, "made-up taken back"); hold = slow(); let h = hold; nPost = 0;
      await page.click("#mg-apply"); await h.here;
      await keyUndo(); await keyUndo();
      const mid = await ev(() => { const n = document.querySelector("#ed-note"); return { said: !n.hidden && n.textContent.includes(rdW("waitApply")), busy: HI.busy }; });
      hold = null; h.go(); await calm();
      await page.waitForFunction((i) => document.querySelector(`#mg-units textarea[data-tr="${i}"]`)?.value === "made-up before" && !HI.busy, id, { timeout: 20000 }).catch(() => {});
      await settle(300);
      const end = await ev((i) => ({ saved: MG.job.pages[0].units.find((u) => String(u.id) === i)?.tr, dirty: MG.dirty.size, note: !document.querySelector("#ed-note").hidden, open: edOn(), redo: !!HI.st?.can_redo }), id);
      check(!asked.length && mid.said && !mid.busy && nPost === 1 && (await val(id)) === "made-up before" && end.saved === "made-up before" && !end.dirty && !end.note && end.open && end.redo,
        `Ctrl+Z twice during a slow Apply: no question, it waits, then the Apply is taken back once ${J({ n0, asked, mid, nPost, end })}`);
      await type(id, "made-up not saved");
      await page.route(editUrl, async (route) => { await sleep(700); await route.fulfill({ status: 500, contentType: "application/json", body: "{\"error\":\"made-up\"}" }); }, { times: 1 });
      await page.click("#mg-apply"); await settle(150); await keyUndo(); await calm(); await settle(500);
      check(!asked.length && (await val(id)) === "made-up not saved" && await ev(() => MG.dirty.has(MG.page) && !HI.busy), "... and after an Apply that failed nothing is taken back, the change stays");
      page.removeAllListeners("dialog"); others.forEach((f) => page.on("dialog", f));
      await ev(() => edThrow()); await settle(200);
    }
    const val = (i) => ev((k) => document.querySelector(`#mg-units textarea[data-tr="${k}"]`)?.value, i);
    // Draw opened and a stroke made on the page
    const stroke = async () => {
      await page.click("#dr-open");
      await page.waitForFunction(() => DR.open && DR.ed?.ready && document.querySelector("#dr-stage .dr-page")?.complete, null, { timeout: 20000 });
      await ev(() => drTool("brush")); await settle(200);
      const r = await ev(() => { const q = document.querySelector("#dr-stage").getBoundingClientRect(); return { x: q.left + q.width / 2, y: q.top + q.height / 2 }; });
      await page.mouse.move(r.x - 40, r.y); await page.mouse.down(); await page.mouse.move(r.x + 40, r.y + 10, { steps: 5 }); await page.mouse.up();
      await ev(() => DR.queue); await settle(200);
      return ev(() => drDirty());
    };
    {
      // another page is open when the answer comes: the page that was sent loses its flag, the open one keeps its line
      await on1();
      const id = await line(0);
      await type(id, "made-up sent"); hold = slow(); let h = hold; nPost = 0;
      await page.click("#mg-apply"); await h.here;
      await ev(() => { MG.page = 1; mgRender(); }); await settle(300);
      const id2 = await line(0);
      await type(id2, "made-up on page 2");
      await page.click("#ed-close"); await settle(200);
      const asked = await ev(() => OV.open === "ed-ask");
      await ev(() => { ED.after = null; edNoteHide(); });   // (that way out taken back)
      hold = null; h.go(); await calm(); await settle(500);
      const st = await ev((i) => ({ page: MG.page, one: MG.dirty.has(0), two: MG.dirty.has(1), on: !document.querySelector("#mg-apply").disabled, saved: MG.job.pages[0].units.find((u) => String(u.id) === i)?.tr }), id);
      check(!asked && nPost === 1 && st.page === 1 && !st.one && st.two && st.on && st.saved === "made-up sent" && (await val(id2)) === "made-up on page 2",
        `another page open when the answer comes: the sent page is applied, the open page's line stays, not applied; no question meanwhile ${J({ asked, nPost, st })}`);
      await ev(() => edThrow());
      // a drawing begun while the answer is on its way
      await on1();
      await type(id, "made-up under a drawing"); hold = slow(); h = hold;
      await page.click("#mg-apply"); await h.here;
      const made = await stroke();
      hold = null; h.go(); await calm(); await settle(500);
      const dr = await ev(() => ({ open: DR.open, dirty: drDirty(), flag: MG.dirty.has(0) }));
      check(made && dr.open && dr.dirty && dr.flag && (await val(id)) === "made-up under a drawing", `a stroke drawn during a slow Apply stays, not saved, Draw still open ${J({ made, dr })}`);
      await ev(() => { ovClose("dr-ed"); edThrow(); }); await settle();
    }
    await page.unroute(editUrl);
    {
      // Back closes what is open over the window, as Esc does, and is Edit mode's again the next time
      await on1();
      const made = await stroke(), entry = () => ev(() => !!history.state?.edMode && ED.entry);
      await page.goBack(); await settle(500);
      const a = await ev(() => ({ open: edOn(), draw: DR.open, ask: OV.open || "", dirty: drDirty() }));
      check(made && a.open && !a.draw && !a.ask && a.dirty && await entry(), `Back while drawing: only Draw closes, the stroke stays, no question ${J({ made, a })}`);
      await page.goBack(); await settle(500);
      const q1 = await ev(() => OV.open === "ed-ask" && edOn());
      await page.goBack(); await settle(500);
      const b = await ev(() => ({ open: edOn(), ask: OV.open || "", dirty: MG.dirty.has(MG.page) })), e1 = await entry();
      await page.goBack(); await settle(500);
      const q2 = await ev(() => OV.open === "ed-ask" && edOn());
      check(q1 && b.open && !b.ask && b.dirty && e1 && q2, `Back at the question: stay; the next Back asks again ${J({ q1, b, e1, q2 })}`);
      await page.click("#ed-ask-throw"); await settle(500);
      check(await ev(() => !edOn() && !MG.dirty.size && !drDirty() && !document.querySelector("#manga").hidden), "... Throw away: closed, nothing left, the project stays");
    }
    // a text box added as the card's Add does it
    const addBox = (box) => ev(async (b) => { const p = mgCur(), had = new Set(p.units.map((u) => u.id));
      await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/pages/${encodeURIComponent(p.name)}/addbox`, { box: b, src: "ドン", tr: "made-up boom" });
      await mgOpen(MG.job.id, true); window.edAdded?.(had); return mgCur().units.map((u) => u.id).filter((i) => !had.has(i))[0] ?? null; }, box);
    const note = () => ev(() => !document.querySelector("#ed-note").hidden);
    {
      // a run has the project: 💾 Apply is greyed and says why beside it, what was typed stays, and it lights up by itself when
      // the run ends
      await on1();
      const id = await line(0), detail = (u) => /\/api\/projects\/[^/]+$/.test(u.pathname);
      let made = null;   // (what every read of the project says of its state meanwhile)
      await page.route(detail, async (route) => {
        if (route.request().method() !== "GET") { await route.fallback(); return; }
        const r = await route.fetch(), d = await r.json().catch(() => null);
        if (d && made) Object.assign(d, made);
        await (d ? route.fulfill({ response: r, json: d }) : route.fulfill({ response: r })).catch(() => {});
      });
      const state = async (x) => { made = x; await ev(() => mgRefresh()); await settle(250); };
      const look = () => ev(() => { const a = document.querySelector("#mg-apply"), w = document.querySelector("#ed-why"), r = w.getBoundingClientRect(), c = document.querySelector("#ed-close").getBoundingClientRect(), g = a.getBoundingClientRect(), s = a.querySelector("span"), top = document.querySelector("#ed-top");
        return { on: !a.disabled, word: s.textContent.trim(), why: w.hidden ? null : document.querySelector("#ed-why-s").textContent, full: document.querySelector("#ed-why-f").textContent, by: a.getAttribute("aria-describedby"),
          ok: (w.hidden || (r.width > 20 && r.left >= 0 && r.right <= innerWidth + 0.5 && (getComputedStyle(w).position === "absolute" ? r.top >= top.getBoundingClientRect().bottom : r.right <= g.left)))
            && c.right <= innerWidth && g.right <= c.left + 0.5 && s.scrollWidth <= s.clientWidth + 1 }; });
      const full = await ev(() => t("looks.anywayWait")), seen = [];
      await state({ state: "translating", progress: { step: 1, of: 3 }, work: { pct: 35, readable: false } }); seen.push(["a run, nothing changed", await look()]);
      await type(id, "made-up waits"); seen.push(["a run, one change", await look()]);
      nPost = 0; const took = await ev(() => mgApply()); await settle(150);
      await state({ state: "queued", progress: null }); seen.push(["only in the queue", await look()]);
      await state({ state: "reading", progress: { step: 2, of: 3 }, work: { pct: 35, readable: false } }); seen.push(["the run goes on", await look()]);
      await page.click("#ed-close"); await settle(400);
      const q = () => ev(() => ({ open: OV.open === "ed-ask", off: document.querySelector("#ed-ask-apply").disabled, p: document.querySelector("#ed-ask-p").textContent, at: document.activeElement?.id }));
      const q1 = await q();
      await state(null); const q2 = await q();
      await page.keyboard.press("Escape"); await settle(250); seen.push(["the run has ended", await look()]);
      const S = Object.fromEntries(seen);
      check(!S["a run, nothing changed"].on && S["a run, nothing changed"].why === null
        && !S["a run, one change"].on && S["a run, one change"].word === "Apply" && S["a run, one change"].why === "Translating · 35%" && S["a run, one change"].full === full && S["a run, one change"].by === "ed-why"
        && took === false && nPost === 0 && S["only in the queue"].on && S["only in the queue"].why === null && !S["the run goes on"].on && S["the run goes on"].why.startsWith("Reading")
        && S["the run has ended"].on && S["the run has ended"].why === null && !S["the run has ended"].by && seen.every((x) => x[1].ok) && (await ev((i) => document.querySelector(`#mg-units textarea[data-tr="${i}"]`)?.value, id)) === "made-up waits",
        `a run has the project: Apply cannot be pressed and says why beside it, the change stays, afterwards it can be pressed ${J({ seen, took, nPost })}`);
      check(q1.open && q1.off && q1.p.includes(full) && q1.at === "ed-ask-x" && q2.open && !q2.off && !q2.p.includes(full), `... the question on closing too: Apply now is greyed with the reason until the run has ended ${J({ q1, q2 })}`);
      // a run begun elsewhere whose end no event tells (the line was cut just then): the project is asked for, Apply lights up
      await state({ state: "translating", progress: { step: 2, of: 3 }, work: { pct: 35, readable: false } });
      const cut = await ev(() => document.querySelector("#mg-apply").disabled);
      made = null;
      check(cut && await page.waitForFunction(() => !document.querySelector("#mg-apply").disabled && !mgJobActive(MG.job), null, { timeout: 9000 }).then(() => true, () => false)
        && (await val(id)) === "made-up waits", "... and it lights up when nothing told the page that the run has ended");
      check(await ev(async () => (await edAfterApply(() => "went on")) === false && document.querySelector("#ed-note").hidden), "... a way out waits for no Apply when none was sent");
      await ev(() => edThrow()); await settle(200);
      // only the drawing was changed: a run does not keep it from being saved; no edit is sent
      await state({ state: "translating", progress: { step: 1, of: 3 }, work: { pct: 35, readable: false } });
      const drew = await stroke(); await ev(() => ovClose("dr-ed")); await settle(200); nPost = 0;
      const d1 = { ...(await look()), dirty: await ev(() => MG.dirty.has(MG.page)) };
      if (d1.on) { await page.click("#mg-apply"); await page.waitForFunction(() => !MG.applyRun && !drDirty(), null, { timeout: 15000 }).catch(() => {}); await settle(300); }
      const d2 = await ev(() => ({ strokes: drDirty(), dirty: MG.dirty.has(MG.page), rev: mgCur().draw?.rev ?? null }));
      check(drew && d1.dirty && d1.on && d1.why === null && !d2.strokes && !d2.dirty && nPost === 0, `a run has the project: a drawing alone is saved by Apply, no edit is sent ${J({ drew, d1, d2, nPost })}`);
      await type(id, "made-up with a stroke"); const drew2 = await stroke(); await ev(() => ovClose("dr-ed")); await settle(200);
      const d3 = await look();
      check(drew2 && !d3.on && d3.why === "Translating · 35%", `... with a line changed too it waits for the run ${J({ drew2, d3 })}`);
      await state(null); await ev(() => edThrow()); await settle(300);
      // an Apply on its way that waits for the graphics card (another project is at work): its words leave Close its place
      const wait = [];
      for (const lang of await ev(() => LANG_ORDER.slice())) {
        await ev((x) => setUiLang(x), lang); await page.waitForFunction((x) => uiLang() === x && !I18N_WAS, lang, { timeout: 8000 }).catch(() => {});
        for (const [w, hh] of [[320, 568], [390, 844], [800, 600], [1440, 900]]) {
          await size(w, hh); let n, late = 0;
          for (;; late++) {   // (the row follows the window with the browser's next frame: a busy PC draws it late)
          await ev(() => { MG.applying = true; const was = MG.jobs; MG.jobs = [...was, { id: "zz-other", state: "translating", progress: null }]; mgApplyWord(); MG.jobs = was; edRowFold(); });
          n = await ev(() => { const a = document.querySelector("#mg-apply"), s = a.querySelector("span"), g = a.getBoundingClientRect(), c = document.querySelector("#ed-close").getBoundingClientRect(); return { word: s.textContent === t("state.waiting"), whole: s.scrollWidth <= s.clientWidth + 1, close: c.right <= innerWidth && c.width >= 40 && g.right <= c.left + 0.5 }; });
          await ev(() => { MG.applying = false; btnText(document.querySelector("#mg-apply"), t("edit.apply")); window.boxApplyLabel?.(); });
          if ((n.word && n.close) || late >= 50) break;
          await sleep(100);
          }
          if (late) log("note", `${lang} ${w}: the row followed the window ${late * 100} ms late`);
          if (!n.word || !n.close || !n.whole) wait.push([lang, w, n]);
        }
      }
      await ev(() => setUiLang("en")); await size(1280, 860);
      check(!wait.some((x) => !x[2].word || !x[2].close), `an Apply that waits for the graphics card says so, Close in its place, 15 languages at 4 widths (cut words at ${J(wait.map((x) => x[0] + " " + x[1]))}, not right: ${J(wait.filter((x) => !x[2].word || !x[2].close))})`);
      // every language at four widths: the reason whole and in sight, Apply's word whole, Close in its place
      await type(id, "made-up again"); await state({ state: "translating", progress: { step: 1, of: 3 }, work: { pct: 35, readable: false } });
      for (const lang of await ev(() => LANG_ORDER.slice())) {
        await ev((x) => setUiLang(x), lang);
        const had = await page.waitForFunction((x) => uiLang() === x && !I18N_WAS, lang, { timeout: 8000 }).then(() => true, () => false), bad = [];
        for (const [w, hh] of [[320, 568], [390, 844], [800, 600], [1024, 768], [1440, 900]]) {
          await size(w, hh); await settle(200); const n = await look();
          if (!(had && n.ok && n.why && !n.on)) bad.push([w, n]);
        }
        check(!bad.length, `${lang}, 320 to 1440 px: why Apply cannot be pressed is whole and in sight, Apply's word whole, Close in its place ${J(bad)}`);
      }
      await ev(() => setUiLang("en")); await size(1280, 860); await settle(300);
      await state(null); await page.unroute(detail);
      await ev(() => { if (!edOn()) edOpen({ quiet: true }); edThrow(); }); await settle();
    }
    {
      // typed and not applied: kept over every way the page is drawn again
      await on1();
      const id = await line(0), id2 = await line(1);
      // (the second line made up as lettered by an agent, at every read of the project)
      const detail = (u) => /\/api\/projects\/[^/]+$/.test(u.pathname);
      await page.route(detail, async (route) => {
        if (route.request().method() !== "GET") { await route.fallback(); return; }
        const r = await route.fetch(), d = await r.json().catch(() => null), u = d?.pages?.[0]?.units?.find((x) => String(x.id) === id2);
        if (u) { u.lettering = "agent"; u.look = { by: "agent" }; }
        await (d ? route.fulfill({ response: r, json: d }) : route.fulfill({ response: r })).catch(() => {});
      });
      await ev(() => mgOpen(MG.job.id, true)); await settle(300);
      await type(id, "made-up kept");
      await ev(([i, j]) => { const s = document.querySelector(`#mg-units input[data-scale="${i}"]`); s.value = "80"; s.dispatchEvent(new Event("input", { bubbles: true }));
        document.querySelector(`#mg-units [data-app-look="${j}"]`)?.click(); }, [id, id2]);
      const now = (what) => ev(([i, j, w]) => { const q = (s) => document.querySelector("#mg-units " + s);
        return { w, tr: q(`textarea[data-tr="${i}"]`)?.value, size: q(`input[data-scale="${i}"]`)?.value, look: !!q(`[data-app-look="${j}"]`)?.classList.contains("on"), flag: MG.dirty.has(MG.page), on: !document.querySelector("#mg-apply").disabled }; }, [id, id2, what]);
      const ok = (s) => s.tr === "made-up kept" && s.size === "80" && s.look && s.flag && s.on, seen = [await now("typed")];
      await ev(() => document.querySelector("#mg-dir").click()); await settle(300); seen.push(await now("the reading direction"));
      await ev(() => document.querySelector("#mg-dir").click()); await settle(300);
      await ev(([p, i]) => mkGo(p, i), [await ev(() => mgCur().name), id2]); await settle(300); seen.push(await now("Go to line"));
      check(seen.every(ok), `a line typed, its size and "Use this app's lettering" stay over the reading direction and Go to line ${J(seen)}`);
      const more = [], nBox = await addBox([300, 940, 420, 1000]);
      await settle(300); more.push(await now("+ Text box"));
      await ev(() => mgOpen(MG.job.id, true)); await settle(300); more.push(await now("read again"));
      await ev(() => document.querySelector(`#mg-jobs li[data-id="${MG.job.id}"]`).click()); await settle(500); more.push(await now("its own row in the list"));
      check(nBox != null && more.every(ok), `... and over + Text box, the project read again and its own row in the list ${J({ nBox, more })}`);
      await page.unroute(detail);
      await ev(() => { if (!edOn()) edOpen(); edThrow(); }); await settle();
      check((await val(id)) !== "made-up kept" && await ev(() => !MG.dirty.size), "... Throw away brings the project's own text back");

      // the note of an added box: gone with its page; its Undo takes back that box, and only while it is the newest step
      const lines2 = () => ev(() => J2(MG.job.pages[1].units.map((u) => [u.id, u.tr])));
      await ev(() => { window.J2 = JSON.stringify; });
      const two = await lines2(), b2 = await addBox([500, 940, 620, 1000]), n1 = await note();
      await ev(() => mgGo(1)); await settle(400);
      const n2 = await note();
      await ev(() => mgGo(-1)); await settle(400);
      check(b2 != null && n1 && !n2 && !(await note()) && (await lines2()) === two, `an added box's note goes when the page is turned ${J({ b2, n1, n2 })}`);
      const b3 = await addBox([100, 940, 220, 1000]), has = (i) => ev((k) => MG.job.pages[0].units.some((u) => u.id === k), i);
      await page.waitForFunction(() => !mgJobActive(MG.job) && !document.querySelector("#hi-undo").disabled, null, { timeout: 15000 }).catch(() => {});
      const seen3 = await ev(() => !document.querySelector("#ed-note").hidden && !document.querySelector("#ed-note-undo").hidden);
      await page.click("#ed-note-undo"); await page.waitForFunction((k) => !HI.busy && !MG.job.pages[0].units.some((u) => u.id === k), b3, { timeout: 15000 }).catch(() => {});
      check(b3 != null && seen3 && !(await has(b3)) && await has(b2), `its Undo takes that box back, the one before stays ${J({ b3, seen3 })}`);
      const b4 = await addBox([100, 940, 220, 1000]);
      await ev(([i]) => postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/edit`, { page: mgCur().name, units: [{ id: Number(i), tr: "made-up later step" }] }), [id]);
      const gone4 = await page.waitForFunction(() => document.querySelector("#ed-note").hidden, null, { timeout: 4000 }).then(() => true, () => false);
      await ev(() => edAddedUndo(MG.job.id, mgCur().name)); await settle(700);   // (Undo pressed before the page heard of the step)
      const list = await ev(() => !document.querySelector("#hi-pop").hidden);
      await ev(() => mgOpen(MG.job.id, true)); await settle(400);
      check(b4 != null && gone4 && list && await has(b4) && (await val(id)) === "made-up later step", `a newer step on the page: the note goes; its Undo, pressed before that, takes nothing back, the page's list of steps opens ${J({ b4, gone4, list })}`);
      if (await ev(() => HI.pop)) { await page.keyboard.press("Escape"); await settle(); }

      // Show for a spot on another page while this one has a change: that spot at once, the change is kept
      await ev(() => { const p = MG.job.pages[2]; MS.noRoute.delete(p.name); MS.left.set(p.name, { rev: Number(p.left_rev ?? p.v ?? 0), left: [{ box: [60, 700, 200, 780], text: "ガタッ" }] }); });
      await type(id, "made-up before the spot");
      await ev(() => msShow(0)); await settle(400);
      const asks = await ev(() => OV.open === "ed-ask"); await settle(700);
      const sp = await ev(() => ({ page: MG.page, dirty: [...MG.dirty], cur: MS.cur?.page === MG.job.pages[2].name, card: !!document.querySelector("#ms-card, #ms-spot") || !!document.querySelector("#ms-of"), box: !!document.querySelector("#ms-flags .ms-flag.ms-cur") }));
      check(!asks && sp.page === 2 && sp.cur && sp.box && J(sp.dirty) === "[0]", `Show for a spot on another page: the page turns and the spot is shown, no question, the change is kept ${J({ asks, sp })}`);
      await ev(() => { edThrow(); MS.left.clear(); MS.cur = null; msSync(); return edClose({ force: true }); }); await settle();
      await ev(() => mgGo(-MG.page)); await settle();
    }
    // the words in Japanese and Korean
    for (const [lang, word] of [["ja", "編集モード"], ["ko", "편집 모드"]]) {
      await ev((x) => setUiLang(x), lang); await settle(400);
      check((await ev(() => document.querySelector("#rd-edit-label").textContent)) === word, `${lang}: ${word}`);
    }
    await ev(() => setUiLang("en")); await settle(400);

    // the numbers stand outside the letters: four close boxes (made-up places), none under another's number
    for (const [w, h] of [[1440, 900], [390, 844]]) {
      await open(small); await size(w, h); await edit(null); await ev(() => { rdCardClose(false); edPick(null); }); await settle(400);
      const n = await ev(() => {
        const wrap = document.querySelector("#mg-stage .mg-tr .mg-imgwrap"), had = wrap.querySelector(".mg-box"), made = [];
        const old = [...wrap.querySelectorAll(":scope > .mg-box")]; old.forEach((b) => b.remove());
        const W = wrap.clientWidth, P = [[0, 0, 60, 30], [W * 0.4, 100, 50, 24], [W * 0.4 + 54, 100, 50, 24], [W * 0.4, 128, 104, 24]];
        P.forEach(([x, y, bw, bh], i) => { const b = had.cloneNode(true); b.className = "mg-box"; b.dataset.u = String(9001 + i); b.querySelectorAll(":scope > :not(span)").forEach((k) => k.remove());
          b.querySelector("span").textContent = String(i + 1); Object.assign(b.style, { left: x + "px", top: y + "px", width: bw + "px", height: bh + "px" }); wrap.appendChild(b); made.push(b); });
        frNums();
        const R = (e) => e.getBoundingClientRect(), hit = (a, b) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
        const s = made.map((b) => R(b.querySelector("span"))), b = made.map(R), pg = R(wrap);
        const res = { onBoxes: Math.round(Math.max(...s.flatMap((x) => b.map((y) => hit(x, y))))), onNumbers: Math.round(Math.max(...s.flatMap((x, i) => s.map((y, j) => (i === j ? 0 : hit(x, y)))))),
          inPage: s.every((x) => x.left >= pg.left - 1 && x.top >= pg.top - 1 && x.right <= pg.right + 1) };
        made.forEach((x) => x.remove()); old.forEach((x) => wrap.appendChild(x)); frNums();
        return res;
      });
      check(n.onBoxes <= 16 && n.onNumbers === 0 && n.inPage, `${w} px: four close text boxes: no number lies on letters or on another number, all on the page ${J(n)}`);
      await close();
    }
    // a phone: no page arrow over the chosen box or its bar; the handles outside the box
    await open(small); await size(390, 844); await edit(null);
    for (const id of await ev(() => mgCur().units.filter((u) => !u.keep).map((u) => u.id))) {
      await ev((i) => edPick(i), id); await settle(700);
      const n = await ev((i) => {
        const box = document.querySelector(`#mg-stage .mg-tr .mg-box[data-u="${i}"]`), r = box.getBoundingClientRect(), bar = document.querySelector("#ed-bb");
        const over = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
        const ar = ["#mg-prev", "#mg-next"].map((s) => document.querySelector(s)).filter((e) => e && getComputedStyle(e).visibility !== "hidden" && e.getClientRects().length).map((e) => e.getBoundingClientRect());
        const hd = [...box.querySelectorAll(".fr-h")].filter((e) => e.getClientRects().length).map((e) => e.getBoundingClientRect());
        return { box: ar.some((x) => over(x, r)), bar: !bar.hidden && ar.some((x) => over(x, bar.getBoundingClientRect())), handles: hd.length, inside: hd.filter((x) => over(x, { left: r.left + 3, right: r.right - 3, top: r.top + 3, bottom: r.bottom - 3 })).length };
      }, id);
      check(!n.box && !n.bar && n.handles >= 4 && !n.inside, `390 px, line ${id} chosen: no page arrow over its box or its bar, its handles outside its letters ${J(n)}`);
    }
    await close();
    // a phone's row 1 with a change waiting (Apply has its count), then "Lettering…": Close whole at the right edge, in sight
    await open(small); await size(320, 568); await edit(null);
    const row1 = () => ev(() => {
      const R = (s) => document.querySelector(s).getBoundingClientRect(), c = R("#ed-close"), a = R("#mg-apply");
      const top = document.elementFromPoint((c.left + c.right) / 2, (c.top + c.bottom) / 2)?.closest?.("button")?.id;
      return { ok: c.left >= 0 && c.right <= innerWidth && c.right >= innerWidth - 8 && c.width >= 44 && c.height >= 44 && top === "ed-close" && a.right <= c.left && a.width >= 40, close: Math.round(c.right), apply: Math.round(a.width) };
    });
    await ev(() => { const ta = document.querySelector("#mg-units textarea[data-tr]"); ta.value += " ZZ"; ta.dispatchEvent(new Event("input", { bubbles: true })); });
    for (const lang of await ev(() => LANG_ORDER.slice())) {
      await ev((x) => setUiLang(x), lang);
      const had = await page.waitForFunction((x) => uiLang() === x && !I18N_WAS, lang, { timeout: 8000 }).then(() => true, () => false);
      const bad = [];
      for (const w of [320, 360, 375, 390, 412, 430]) {
        await size(w, w === 320 ? 568 : 740); await settle(200);
        const n = await ev(() => document.querySelector("#mg-apply").dataset.c), a = await row1();
        const word = await ev(() => { const el = document.querySelector("#mg-apply > span"); return el.scrollWidth <= el.clientWidth + 1; });
        await ev(() => btnText(document.querySelector("#mg-apply"), t("edit.lettering"))); await settle(120);
        const b = await row1();
        await ev(() => btnText(document.querySelector("#mg-apply"), t("edit.apply")));
        if (!(had && n === "1" && a.ok && word && b.ok)) bad.push([w, { n, a, word, b }]);
      }
      check(!bad.length, `${lang}, phones of 320 to 430 px, a change waiting: Close whole at the right edge, Apply's word whole; Close the same while it is lettered ${J(bad)}`);
    }
    await ev(() => setUiLang("en")); await settle(400);
    // small phones held sideways with the keyboard up (45 % of the height): the chosen line's card keeps room for its field
    for (const [w, h] of [[568, 320], [640, 360], [667, 375], [390, 844]]) {
      await size(w, h); await settle(300);
      await ev(() => { edPick(null); const r = lnRows().find((x) => !x.classList.contains("skip")); edPick(Number(r.dataset.u), { scroll: true }); }); await settle(500);
      const s = await ev(async (v) => {
        const T = Object.assign(new EventTarget(), { height: v, width: innerWidth, offsetTop: innerHeight - v, offsetLeft: 0, scale: 1 });
        Object.defineProperty(window, "visualViewport", { value: T, configurable: true });
        const f = document.querySelector("#rd-card textarea[data-tr]"); f.focus({ preventScroll: true }); edVv(); edBar();
        for (let i = 0; i < 80 && ED.bb; i++) await new Promise((r) => setTimeout(r, 100));   // (drawn with the browser's next frame)
        await new Promise((r) => setTimeout(r, 250)); f.scrollIntoView({ block: "nearest" }); await new Promise((r) => setTimeout(r, 150));
        const R = (e) => e.getBoundingClientRect(), c = R(document.querySelector("#rd-card")), t = R(f), x = R(document.querySelector("#ed-close")), top = R(document.querySelector("#ed .ed-top"));
        const over = ["#mg-prev", "#mg-next", "#ed-bb"].filter((q) => { const e = document.querySelector(q), r = e && R(e); return r && r.width && !e.hidden && getComputedStyle(e).visibility !== "hidden" && r.top < top.bottom - 1; });
        return { kb: document.querySelector("#ed").classList.contains("ed-kb"), from: innerHeight - v, row: Math.round(top.top), card: Math.round(c.height), under: Math.round(c.top - top.bottom), low: Math.round(innerHeight - c.bottom),
          field: Math.round(Math.min(t.bottom, c.bottom) - Math.max(t.top, c.top)), close: document.elementFromPoint((x.left + x.right) / 2, (x.top + x.bottom) / 2)?.closest?.("button")?.id, over };
      }, Math.round(h * 0.55));
      check(s.kb && near(s.row, s.from, 1) && s.card >= 109 && s.under >= 0 && s.low === 0 && s.field >= 60 && s.close === "ed-close" && !s.over.length,
        `${w}x${h}, the keyboard up: the line's card has room for its field, row 1 and Close stay clear ${J(s)}`);
      await ev(() => { delete window.visualViewport; document.activeElement?.blur?.(); edVv(); edBar(); });
    }
    await ev(() => edThrow()); await close();
    // the Lines button says whether the lines are open, on a phone and on a desk; the head of the lines keeps one row
    {
      const lit = () => ev(() => document.querySelector("#ed-lines-btn").getAttribute("aria-expanded")), said = {};
      await open(small); await size(390, 844); await edit(null); said.closed = await lit();
      await page.click("#ed-lines-btn"); await settle(400); said.sheet = await lit();
      await ev(() => edSheet(false)); await settle(300); said.shut = await lit(); await close();
      await size(1440, 900); await edit("tr"); await ev(() => mgRender()); await settle(300); said.desk = await lit(); await close();
      check(J(said) === J({ closed: "false", sheet: "true", shut: "false", desk: "true" }), `the Lines button: on only while the lines are open ${J(said)}`);
      const rows = [];
      for (const lang of await ev(() => LANG_ORDER.slice())) {
        await ev((x) => setUiLang(x), lang); await page.waitForFunction((x) => uiLang() === x && !I18N_WAS, lang, { timeout: 8000 }).catch(() => {});
        for (const [w, h] of [[844, 390], [1024, 768], [1280, 800], [1440, 900]]) {
          await size(w, h); await edit("tr"); await ev(() => { if (document.querySelector("#ed").classList.contains("ed-folded")) document.querySelector("#ed-lines-btn").click(); }); await settle(200);
          for (const n of [0, 12]) {   // (lines to check: none, twelve)
            const r = await ev((k) => {
              const b = document.querySelector("#ln-next"), was = [b.textContent, b.disabled]; b.textContent = lnT("next", { n: k }); b.disabled = !k; window.edHeadFold?.();
              const d = document.querySelector("#ed-lines .ln-dhead"), kids = [...d.children].filter((x) => x.getBoundingClientRect().height > 1), q = (x) => x.getBoundingClientRect();
              const mid = kids.map((x) => q(x).top + q(x).height / 2), out = { h: Math.round(d.offsetHeight), one: Math.max(...mid) - Math.min(...mid) <= 3, in: kids.every((x) => q(x).right <= q(d).right + 0.5), next: !k || b.getClientRects().length > 0,
                whole: kids.filter((x) => x.id !== "ln-pages").every((x) => x.scrollWidth <= x.clientWidth + 1 || !x.clientWidth) };
              // a change is typed: the head keeps its height, the list does not move
              MG.dirty.add(MG.page); out.typed = Math.round(d.offsetHeight); MG.dirty.delete(MG.page);
              [b.textContent, b.disabled] = was; window.edHeadFold?.(); return out;
            }, n);
            if (!(r.one && r.in && r.next && r.whole && r.typed === r.h)) rows.push([lang, w, n, r]);
          }
          await close();
        }
      }
      check(!rows.length, `the head of the lines: one row, "next to check" there when a line needs it, the same height with a change (15 languages, 4 windows) ${rows.length} ${J(rows.slice(0, 6))}`);
      await ev(() => setUiLang("en")); await settle(300);
    }
    // the lines column scrolls under its head, and a box chosen on the page brings its line into sight
    await open(small); await size(1280, 420); await edit(null); await ev(() => { if (document.querySelector("#ed").classList.contains("ed-folded")) document.querySelector("#ed-lines-btn").click(); }); await settle(400);
    const col = () => ev(() => { const c = document.querySelector("#ed-lines"), h = c.querySelector(".ln-dhead").getBoundingClientRect(), r = c.getBoundingClientRect();
      return { room: c.scrollHeight - c.clientHeight, at: Math.round(c.scrollTop), head: Math.round(h.top - r.top) }; });
    await ev(() => { const c = document.querySelector("#ed-lines"); c.scrollTop = c.scrollHeight; }); await settle(300);
    const low = await col();
    check(low.room > 60 && low.at > 60 && Math.abs(low.head) <= 1, `the list scrolled to its end: its head stays on top ${J(low)}`);
    for (const last of [false, true]) {
      await ev((z) => { edPick(null); const c = document.querySelector("#ed-lines"); c.scrollTop = z ? 0 : c.scrollHeight; }, last); await settle(300);
      const row = await ev((z) => { const b = [...document.querySelectorAll("#mg-stage .mg-tr .mg-box.mv")]; const e = b[z ? b.length - 1 : 0]; e.click(); return e.dataset.u; }, last);
      // (a smooth movement: it begins with the browser's next frame, which a busy computer may give seconds later)
      await page.waitForFunction((id) => { const c = document.querySelector("#ed-lines"), x = c.querySelector(`.mg-unit[data-u="${id}"]`).getBoundingClientRect();
        return x.top >= c.querySelector(".ln-dhead").getBoundingClientRect().bottom - 1 && c.getBoundingClientRect().bottom - x.top >= 40; }, row, { timeout: 8000, polling: 100 }).catch(() => { /* the check says it */ });
      await settle(400);
      const r = await ev((id) => { const c = document.querySelector("#ed-lines"), a = c.getBoundingClientRect(), h = c.querySelector(".ln-dhead").getBoundingClientRect(), x = c.querySelector(`.mg-unit[data-u="${id}"]`).getBoundingClientRect();
        return { top: Math.round(x.top - h.bottom), under: Math.round(a.bottom - x.top), side: c.scrollLeft }; }, row);
      check(r.top >= -1 && r.under >= 40 && r.side === 0, `the ${last ? "last" : "first"} box chosen on the page: its line comes into sight under the head ${J(r)}`);
    }
    await close();
    // the chosen text box at the page's top: its number is whole under the top rows, clear of the corner handle
    for (const [w, h, what] of [[1440, 900, big], [390, 844, small]]) {
      await open(what); await size(w, h); await edit(null); await ev(() => edPick(1)); await settle(500);
      // (the numbers are placed with the browser's next frame, which a busy computer may give seconds later)
      const look = () => ev(() => {
        const box = document.querySelector('#mg-stage .mg-tr .mg-box.mv.sel[data-u="1"]'), s = box?.querySelector(":scope > span"); if (!s) return null;
        const r = s.getBoundingClientRect(), k = box.querySelector('.fr-h[data-h="nw"]').getBoundingClientRect();
        const seen = (y) => document.elementFromPoint((r.left + r.right) / 2, y)?.closest?.(".mg-box") === box;
        return { top: seen(r.top + 2), bottom: seen(r.bottom - 2), clear: k.right <= r.left || k.bottom <= r.top, y: Math.round(r.top), h: Math.round(r.height), waits: !!frNumsRaf };
      });
      let n = await look(), late = 0; const first = n;
      while (!(n && n.top && n.bottom && n.clear) && late < 80) { late++; await sleep(100); n = await look(); }
      if (late) log("note", `${w} px: the number came to its place ${late * 100} ms late, at first ${J(first)}`);
      check(n && n.top && n.bottom && n.clear && n.h >= 20, `${w} px: a chosen text box at the page's top: its number is whole, clear of the corner handle (${J(n)})`);
      await close();
    }

    if (SHOTS) {
      fs.mkdirSync(SHOTS, { recursive: true });
      for (const dark of [false, true]) {
        await page.emulateMedia({ colorScheme: dark ? "dark" : "light" });
        for (const [w, h, what] of [[1440, 900, big], [390, 844, small]]) {
          await open(what); await size(w, h); await edit(null);
          if (w > 760) await ev(() => edPick(1));
          await settle(500);
          await page.screenshot({ path: path.join(SHOTS, `editmode-${w}-${dark ? "dark" : "light"}.png`) });
          await close();
        }
      }
      await page.emulateMedia({ colorScheme: "light" });
      log("screenshots in", SHOTS);
    }
    // the session's end (projects.js mgWipe): nothing of Find stays in the page, hidden or not
    await open(small); await size(1280, 860); await edit(null);
    await ev(() => { const w = mgCur().units[0].tr.split(/\s+/)[0]; fdOpen(); const q = document.querySelector("#fd-q"); q.value = w; q.dispatchEvent(new Event("input", { bubbles: true })); });
    await page.waitForFunction(() => FD.res?.hits?.length > 0 && document.querySelector("#fd-results .fd-hit"), null, { timeout: 10000 }).catch(() => {});
    const fdSt = () => ev(() => ({ hits: FD.res?.hits?.length || 0, q: FD.q, nodes: document.querySelectorAll("#fd *").length }));
    const f0 = await fdSt();
    await ev(() => mgWipe()); await settle();
    const f1 = await fdSt();
    check(f0.hits > 0 && f0.q && f0.nodes > 0 && !f1.hits && !f1.q && !f1.nodes && await ev(() => !edOn() && !MG.job && !document.querySelector("#ed-spots")), `the session's end: nothing of Find is left in the page ${J({ f0, f1 })}`);
    await ev(async (id) => { await mgLoad(); if (!MG.job) await mgOpen(id); }, small); await settle(500);
    await ev(() => edOpen()); await settle(400);
    await ev(() => fdOpen()); await settle(300);
    check(await ev(() => FD.open && !!document.querySelector("#fd-q") && document.querySelector("#fd-q").value === ""), "... and Find opens again, empty");
    await close();
    // ---- nearly square windows: one column, so that the page is as big as in Reader mode
    await open(big);
    for (const [w, h] of [[760, 759], [800, 800], [760, 700], [1000, 1000]]) {
      await size(w, h);
      const rd = await reader("tr"); await edit("tr");
      const eh = Math.max(...(await imgs()).map((x) => x.h)), q = await state();
      check(q.phone && eh >= rd * 0.95 - 0.5 && q.scrollX <= 0, `${w} x ${h}: one column, the page ${Math.round(eh)} px high (Reader mode ${Math.round(rd)})`);
      await close();
    }
    // ---- the tools' names on the rail, whole in every language
    await open(small); await size(1440, 900); await edit("tr");
    const broken = [];
    for (const lang of await ev(() => LANG_ORDER.slice())) {
      await ev((x) => setUiLang(x), lang);
      await page.waitForFunction((x) => uiLang() === x && !I18N_WAS, lang, { timeout: 8000 }).catch(() => {}); await settle(250);
      broken.push(...await ev((l) => [...document.querySelectorAll("#ed-tools :is(#ms-add, #dr-open, #fd-open, .ed-lines-btn)")].flatMap((b) => {
        const out = [], box = b.getBoundingClientRect(), w = document.createTreeWalker(b, NodeFilter.SHOW_TEXT);
        for (let n = w.nextNode(); n; n = w.nextNode()) {
          for (const m of n.data.matchAll(/[^\s\u00ad\u200b/-]+/g)) {
            if (/[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/.test(m[0])) continue;   // (these break anywhere)
            const g = document.createRange(); g.setStart(n, m.index); g.setEnd(n, m.index + m[0].length);
            const r = [...g.getClientRects()].filter((x) => x.width > 0.5), t = g.getBoundingClientRect();
            if (!r.length) continue;
            if (new Set(r.map((x) => Math.round(x.top))).size > 1 || t.left < box.left - 0.5 || t.right > box.right + 0.5) out.push(`${l}: ${m[0]}`);
          }
        }
        return out;
      }), lang));
      const rail = (await state()).rail; if (rail < 56 || rail > 68) broken.push(`${lang}: the rail ${rail} px`);
    }
    check(!broken.length, `the tools' names in every language: no word broken, the rail 56 to 68 px ${J(broken)}`);
    await ev(() => setUiLang("en")); await settle(300); await close();
    // "+ Text box" with a line's card open: the card goes, the page is free, what was typed stays; the box drawn (shares of
    // the free page area, at the page's top and at its end) comes into sight beside or over its own card
    const newBox = async (p, name, boxes) => {
      const seen = [];
      for (const [i, at] of boxes.entries()) {
        const a = await p.evaluate(async () => {
          const u = mgCur().units.find((x) => !x.keep), z = (ms) => new Promise((ok) => setTimeout(ok, ms)); edPick(u.id, { open: true }); await z(700);
          const ta = document.querySelector("#rd-card-body textarea[data-tr]"), was = !document.querySelector("#rd-card").hidden; ta.value = "TYPED BEFORE"; ta.dispatchEvent(new Event("input", { bubbles: true })); return { id: u.id, was };
        });
        await p.click("#ms-add"); await settle(500);
        const b = await p.evaluate(async ([i, last]) => {
          const pa = document.querySelector("#ed-page"); if (last) { pa.scrollTop = pa.scrollHeight; await new Promise((ok) => setTimeout(ok, 300)); }
          const q = pa.getBoundingClientRect(), hit = (x, y) => !!document.elementFromPoint(q.left + q.width * x, q.top + q.height * y)?.closest("#mg-stage");
          return { card: !document.querySelector("#rd-card").hidden, line: RD.line, pick: RD.pick, bar: !document.querySelector("#ed-bb").hidden, adding: MS.adding, typed: document.querySelector(`#mg-units textarea[data-tr="${i}"]`).value,
            free: [[.75, .3], [.75, .6], [.3, .5]].every(([x, y]) => hit(x, y)), area: [q.left, q.top, q.width, q.height] };
        }, [a.id, i > 0]);
        const [L0, T0, W0, H0] = b.area, [x0, y0, x1, y1] = at;
        // (Playwright's Firefox has no pointer events for a mouse in a touch window: they are sent there as a finger's)
        if (p.context().browser().browserType().name() === "firefox") await p.evaluate(([ax, ay, bx, by]) => {
          const el = document.elementFromPoint(ax, ay), send = (t, x, y) => el.dispatchEvent(new PointerEvent(t, { bubbles: true, cancelable: true, composed: true, pointerId: 7, pointerType: "touch",
            isPrimary: true, button: t === "pointermove" ? -1 : 0, buttons: t === "pointerup" ? 0 : 1, clientX: x, clientY: y }));
          send("pointerdown", ax, ay); for (let k = 1; k <= 4; k++) send("pointermove", ax + (bx - ax) * k / 4, ay + (by - ay) * k / 4); send("pointerup", bx, by);
        }, [L0 + W0 * x0, T0 + H0 * y0, L0 + W0 * x1, T0 + H0 * y1]);
        else { await p.mouse.move(L0 + W0 * x0, T0 + H0 * y0); await p.mouse.down(); await p.mouse.move(L0 + W0 * (x0 + x1) / 2, T0 + H0 * (y0 + y1) / 2, { steps: 3 }); await p.mouse.move(L0 + W0 * x1, T0 + H0 * y1, { steps: 3 }); await p.mouse.up(); }
        const see = () => p.evaluate(() => { const c = document.querySelector("#ms-card")?.getBoundingClientRect(), r = document.querySelector("#ms-rect")?.getBoundingClientRect(), m = edRoom(); if (!c || !r) return null;
          return { box: [r.left, r.top, r.right, r.bottom].map(Math.round), room: [m.left, m.top, m.right, m.bottom].map(Math.round), in: r.left >= m.left && r.top >= m.top && r.right <= m.right && r.bottom <= m.bottom && (r.right <= c.left + 1 || r.bottom <= c.top + 1) }; });
        await settle(700); let s = await see(); for (let k = 0; k < 40 && !s?.in; k++) { await settle(100); s = await see(); }   // (the page's movement)
        await p.click("#ms-cancel"); await settle(400);
        const pad = await p.evaluate(() => [document.querySelector("#ed").style.getPropertyValue("--ed-card-h"), Math.round(document.querySelector("#ed-page").scrollLeft)]);
        seen.push({ a, b, s, pad });
        await p.evaluate((i) => { const u = mgCur().units.find((x) => x.id === i), ta = document.querySelector(`#mg-units textarea[data-tr="${i}"]`); ta.value = u.tr; ta.dispatchEvent(new Event("input", { bubbles: true })); }, a.id);
      }
      check(seen.every(({ a, b }) => a.was && !b.card && b.line == null && b.pick == null && !b.bar && b.adding && b.free && b.typed === "TYPED BEFORE"), `${name}: "+ Text box" with a line's card open: the card goes, the whole page is free, the typed words stay ${J(seen.map((x) => x.b))}`);
      check(seen.every(({ s }) => s?.in), `${name}: a box just drawn is whole in sight beside its card ${J(seen.map((x) => x.s))}`);
      check(seen.every(({ pad }) => J(pad) === '["0px",0]'), `${name}: the card cancelled, the page is back in its place ${J(seen.map((x) => x.pad))}`);
    };
    // ---- a phone held sideways: the chosen line's card stands beside the page; its box, handles and bar are in sight
    for (const [w, h] of [[568, 320], [667, 375], [740, 360], [640, 280]]) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, locale: "en-US", hasTouch: true, isMobile: true });
      const p = await ctx.newPage(); p.on("pageerror", (e) => errors.push("sideways: " + e.message));
      await p.goto(L.BASE + "/");
      await p.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof edOpen === "function", null, { timeout: 20000 });
      await p.evaluate(async (id) => { await mgOpen(id); MG.page = 0; mgRender(); edOpen(); }, small); await settle(600);
      const r = await p.evaluate(async () => {
        const g = mgCur(), u = g.units.find((x) => !x.keep), was = u.area, z = (ms) => new Promise((ok) => setTimeout(ok, ms)), bad = [], pw = Math.round(document.querySelector("#mg-stage .mg-tr img").getBoundingClientRect().width);
        delete u.box;
        // (a small box in each corner of the page, one in the middle)
        // (… and one 66 px high in the middle)
        for (const [x, y, px] of [[.02, .02], [.9, .03], [.45, .5], [.9, .95], [.03, .95], [.45, .4, 66]]) {
          u.area = [Math.round(g.w * x), Math.round(g.h * y), Math.round(g.w * (x + .08)), Math.round(g.h * y + (px ? (px * g.w) / pw : g.h * .03))];
          rdCardClose(false); edPick(null); mgRender(); await z(300); edPick(u.id, { open: true }); await z(900);
          const spot = () => ["#ed-bb", `#mg-stage .mg-tr .mg-box[data-u="${u.id}"]`].map((s) => { const e = document.querySelector(s).getBoundingClientRect(); return [e.left, e.top].map(Math.round); }).join();
          for (let i = 0, same = 0, at = ""; i < 60 && same < 5; i++) { const x = spot(); same = x === at ? same + 1 : 0; at = x; await z(100); }   // (the page glides there)
          const q = (s) => document.querySelector(s)?.getBoundingClientRect(), b = q(`#mg-stage .mg-tr .mg-box[data-u="${u.id}"]`), c = q("#rd-card"), sw = q("#ed-tr"), bar = document.querySelector("#ed-bb"), t = bar.getBoundingClientRect();
          const cut = (m, n) => m.left < n.right - 1 && n.left < m.right - 1 && m.top < n.bottom - 1 && n.top < m.bottom - 1;
          const o = { box: [b.left, b.top, b.right, b.bottom].map(Math.round), card: [c.left, c.top].map(Math.round), bar: bar.hidden ? "hidden" : [t.left, t.top, t.right, t.bottom].map(Math.round) };
          o.seen = b.left >= -0.5 && b.top >= 109 && b.right <= innerWidth + 0.5 && b.bottom <= innerHeight + 0.5 && !cut(b, c) && !cut(b, sw);
          o.free = !bar.hidden && !cut(t, c) && !cut(t, b) && !cut(t, sw) && t.left >= 0 && t.top >= 109 && t.bottom <= innerHeight + 0.5;
          o.head = ["#rd-card-prev", "#rd-card-next", "#rd-card-close"].every((s) => { const e = document.querySelector(s); if (!e) return true; const k = e.getBoundingClientRect(); return !k.width || document.elementFromPoint(k.left + k.width / 2, k.top + k.height / 2)?.closest("button") === e; });
          o.wide = Math.round(document.querySelector("#mg-stage .mg-tr img").getBoundingClientRect().width) === pw;
          if (!(o.seen && o.free && o.head && o.wide)) bad.push(o);
        }
        const pa = document.querySelector("#ed-page"), c = document.querySelector("#rd-card").getBoundingClientRect(), share = Math.round((100 * (c.left > 60 ? c.left * (innerHeight - 110) : innerWidth * (c.top - 110))) / (innerWidth * (innerHeight - 110)));
        rdCardClose(false); edPick(null); await z(500);
        const back = [Math.round(pa.scrollLeft), pa.scrollWidth - pa.clientWidth]; u.area = was; mgRender(); return { bad, share, back };
      });
      check(!r.bad.length, `sideways ${w} x ${h}: a box in every corner and in the middle: whole in sight with its bar, the card's buttons free, the page as wide as before ${J(r.bad)}`);
      check(r.share >= 40 && J(r.back) === "[0,0]", `sideways ${w} x ${h}: ${r.share} % of the page area stay free beside the card; closed, the page is back in its place ${J(r.back)}`);
      // the view switch at the end of the tool row: over nothing, whole, 40 px high, in every language
      const sw = [], langs = await p.evaluate(() => LANG_ORDER.slice());
      for (const lang of langs) {
        await p.evaluate((l) => setUiLang(l), lang); await p.waitForFunction(() => !I18N_WAS, null, { timeout: 8000 }).catch(() => {}); await settle(200);
        sw.push(...await p.evaluate((l) => {
          const R = (e) => e.getBoundingClientRect(), s = R(document.querySelector("#ed-tr")), bs = [...document.querySelectorAll("#ed-tools :is(#ms-add, #dr-open, #fd-open, .ed-lines-btn)")].filter((b) => b.getClientRects().length), o = [];
          if (!(s.width > 60 && s.right <= innerWidth && s.top >= 52 && s.bottom <= 110.5)) o.push([l, "the switch", [s.left, s.top, s.right, s.bottom].map(Math.round)]);
          for (const b of bs) { const q = R(b); if (q.right > s.left + 0.5 || q.width < 60 || b.scrollWidth > b.clientWidth + 1) o.push([l, b.id || b.className, [q.left, q.right, s.left].map(Math.round), [b.scrollWidth, b.clientWidth]]); }
          for (const b of document.querySelectorAll("#mg-view button:not([data-v=side])")) { const q = R(b); if (q.height < 39.5 || q.width < 39.5) o.push([l, b.dataset.v, [q.width, q.height].map(Math.round)]); }
          return o;
        }, lang));
      }
      await p.evaluate(() => setUiLang("en")); await settle(300);
      check(!sw.length, `sideways ${w} x ${h}: Original | Translated at the end of the tool row, clear of the tools in ${langs.length} languages ${J(sw.slice(0, 4))}`);
      await newBox(p, `sideways ${w} x ${h}`, [[.62, .3, .78, .5], [.1, .3, .3, .5]]);
      await ctx.close();
    }
    // ---- a touch screen
    for (const [w, h] of [[390, 844], [320, 568], [820, 1180], [1024, 768]]) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, locale: "en-US", hasTouch: true, isMobile: true });
      const p = await ctx.newPage(); p.on("pageerror", (e) => errors.push("touch: " + e.message));
      await p.goto(L.BASE + "/");
      await p.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof edOpen === "function", null, { timeout: 20000 });
      await p.evaluate(async (id) => { await mgOpen(id); MG.page = 0; mgRender(); mgrOpen(); }, small);
      await settle(500);
      const shut = await p.evaluate(() => { const b = document.querySelector("#mgr-close"), r = b.getBoundingClientRect(); return { s: b.textContent.trim(), h: Math.round(r.height), seen: r.width > 0 }; });
      await p.evaluate(() => { mgrClose(); edOpen(); }); await settle(500);
      const one = await p.evaluate(() => { const id = mgCur().units.find((u) => !u.keep).id; edPick(id, { open: true }); return id; }); await settle(700);
      const r = await p.evaluate(() => {
        const out = [], R = (e) => e.getBoundingClientRect(), min = innerWidth < 360 ? 36 : 40;
        for (const b of document.querySelectorAll("#ed-top button, #ed-tools button, #ed-tr button, #rd-card button, #ed-bb button")) {
          const q = R(b); if (!q.width || getComputedStyle(b).visibility === "hidden") continue;
          const need = b.closest("#ed-bb") ? min : 40;
          if (q.width < need - 0.5 || q.height < 39.5) out.push(`${b.id || b.className}: ${Math.round(q.width)} x ${Math.round(q.height)}`);
        }
        const bar = document.querySelector("#ed-bb"), x = R(bar), f = document.querySelector("#rd-card-foot");
        return { out, bar: bar.hidden ? "hidden" : [x.left, x.right].map(Math.round), in: bar.hidden || (x.left >= -0.5 && x.right <= innerWidth + 0.5 && bar.scrollWidth <= bar.clientWidth + 1),
          foot: f && f.getClientRects().length ? f.querySelector("#rd-card-of").textContent : null, phone: document.documentElement.classList.contains("ed-phone"), n: mgCur().units.length };
      });
      check(shut.seen && !/esc/i.test(shut.s) && shut.h >= 40, `touch ${w} x ${h}: Reader mode's Close says "${shut.s}", ${shut.h} px high`);
      check(!r.out.length, `touch ${w} x ${h}: nothing to press under 40 px ${J(r.out)}`);
      check(r.in, `touch ${w} x ${h}: the bar over the chosen box is inside the window ${J(r.bar)}`);
      if (w === 390) await newBox(p, `touch ${w} x ${h}`, [[.5, .7, .8, .78], [.2, .6, .5, .7]]);
      if (r.phone) {
        const at = await p.evaluate((i) => mgCur().units.findIndex((u) => u.id === i) + 1, one);
        check(r.foot === `${at} / ${r.n}`, `touch ${w} x ${h}: the card ends with the line's place "${r.foot}" (want ${at} / ${r.n})`);
        // › past the last line: the page's spots
        await p.evaluate(() => { const g = mgCur(); MS.noRoute.delete(g.name); MS.left.set(g.name, { rev: Number(g.left_rev ?? g.v ?? 0), left: [{ box: [60, 700, 200, 780], text: "ガタッ" }] }); msSync(); edPick(g.units[g.units.length - 1].id, { open: true }); }); await settle(500);
        const last = await p.evaluate(() => { const b = document.querySelector("#rd-card-next"), on = !b.disabled; b.click(); return on; }); await settle(700);
        check(last && await p.evaluate(() => !!MS.cur && !!document.querySelector("#ms-flags .ms-flag.ms-cur")), `touch ${w} x ${h}: › after the last line goes to the page's spot`);
        await p.evaluate(() => { MS.cur = null; msSync(); });
        // the card closed before: a box at the page's foot comes up above the card that opens for it
        const foot = await p.evaluate(async (i) => {
          const g = mgCur(), u = g.units.find((x) => x.id === i), was = u.area, z = (ms) => new Promise((ok) => setTimeout(ok, ms));
          u.area = [Math.round(g.w * .3), Math.round(g.h * .92), Math.round(g.w * .5), Math.round(g.h * .97)]; delete u.box;
          rdCardClose(false); edPick(null); mgRender(); document.querySelector("#ed-page").scrollTop = 0; await z(400);
          const before = document.querySelector("#ed").style.getPropertyValue("--ed-card-h");
          edPick(i, { open: true }); await z(1200);
          const see = () => { const r = document.querySelector(`#mg-stage .mg-tr .mg-box[data-u="${i}"]`).getBoundingClientRect(), c = document.querySelector("#rd-card").getBoundingClientRect(), m = edRoom();
            return { before, top: Math.round(r.top - m.top), above: Math.round(c.top - r.bottom), card: Math.round(c.height) }; };
          // (a browser that stood still meanwhile draws the movement later; a page that does not move at all stays where it is)
          let r = see(), late = 0; while (!(r.top >= 0 && r.above >= 0) && late < 80) { late++; await z(100); r = see(); }
          u.area = was; return { ...r, late };
        }, one);
        if (foot.late) log("note", `touch ${w} x ${h}: the page came to the box ${foot.late * 100} ms late`);
        check(foot.before === "0px" && foot.card > 60 && foot.top >= 0 && foot.above >= 0, `touch ${w} x ${h}: the card closed before, a box at the page's foot comes up above the card ${J(foot)}`);
      }
      // a movement the browser dropped on its way (it drew nothing for a moment): the box comes into sight all the same; a page
      // scrolled by hand meanwhile stays where the hand left it
      if (r.phone) {
        const drop = await p.evaluate(async (i) => {
          const g = mgCur(), u = g.units.find((x) => x.id === i), was = u.area, z = (ms) => new Promise((ok) => setTimeout(ok, ms)), pa = document.querySelector("#ed-page"), out = {};
          u.area = [Math.round(g.w * .3), Math.round(g.h * .92), Math.round(g.w * .5), Math.round(g.h * .97)]; delete u.box;
          for (const hand of [false, true]) {
            rdCardClose(false); edPick(null); mgRender(); pa.scrollTop = 0; await z(700);
            pa.scrollBy = () => { pa.scrollTop = 30; };   // (dropped after 30 px)
            edPick(i, { open: true }); await z(200);
            if (hand) { pa.dispatchEvent(new WheelEvent("wheel", { bubbles: true, deltaY: 10 })); pa.scrollTop = 40; }
            await z(1500); delete pa.scrollBy;
            const b = document.querySelector(`#mg-stage .mg-tr .mg-box[data-u="${i}"]`).getBoundingClientRect(), c = document.querySelector("#rd-card").getBoundingClientRect(), m = edRoom();
            out[hand ? "hand" : "alone"] = { at: Math.round(pa.scrollTop), top: Math.round(b.top - m.top), above: Math.round(c.top - b.bottom) };
          }
          u.area = was; mgRender(); return out;
        }, one);
        check(drop.alone.top >= 0 && drop.alone.above >= 0, `touch ${w} x ${h}: the movement to a box was dropped on its way: the box comes above the card all the same ${J(drop.alone)}`);
        check(drop.hand.at === 40, `touch ${w} x ${h}: scrolled by hand meanwhile: the page stays there ${J(drop.hand)}`);
      }
      // one press moves two boxes (a desk: the lines column and the page area): each gets to its place by itself
      const two = await p.evaluate(async () => {
        if (typeof edMove !== "function") return "none";
        const mk = () => { const d = document.createElement("div"), i = document.createElement("div"); Object.assign(d.style, { position: "fixed", left: "0", top: "0", width: "50px", height: "50px", overflow: "auto", visibility: "hidden" });
          i.style.height = "900px"; d.append(i); document.querySelector("#ed").append(d); d.scrollBy = () => { d.scrollTop = 20; }; return d; };
        const a = mk(), b = mk(); edMove(a, 500); edMove(b, 400); await new Promise((ok) => setTimeout(ok, 1500));
        const at = [a.scrollTop, b.scrollTop].map(Math.round); a.remove(); b.remove(); return at;
      });
      check(J(two) === "[500,400]", `touch ${w} x ${h}: two boxes moved by one press, both movements dropped: both get to their places ${J(two)}`);
      // the handles of the chosen box: outside its frame, none on another; a small box has its four corners only
      const hands = [];
      for (const [bw, bh, want] of [[24, 14, "ne nw se sw"], [58, 38, "ne nw se sw"], [150, 30, "n ne nw s se sw"], [30, 90, "e ne nw se sw w"], [150, 90, "e n ne nw s se sw w"]]) {
        const got = await p.evaluate(async ([a, b, i]) => {
          const g = mgCur(), u = g.units.find((x) => x.id === i), im = document.querySelector("#mg-stage .mg-tr img").getBoundingClientRect(), k = g.w / im.width;
          u.area = [Math.round(g.w * .3), Math.round(g.h * .45), Math.round(g.w * .3 + a * k), Math.round(g.h * .45 + b * k)]; delete u.box;
          edPick(null); mgRender(); await new Promise((z) => setTimeout(z, 300)); edPick(i, { open: true }); await new Promise((z) => setTimeout(z, 700));
          let late = 0; while ((frNumsRaf || ED.bb) && late < 80) { late++; await new Promise((z) => setTimeout(z, 100)); }   // (what the browser's next frame draws)
          for (;; late++) {   // (the page's movement to the box takes longer on a busy PC)
          const el = document.querySelector(`#mg-stage .mg-tr .mg-box[data-u="${i}"]`), r = el.getBoundingClientRect(), bad = [];
          const hs = [...el.querySelectorAll(".fr-h")].filter((e) => e.getClientRects().length).map((e) => [e.dataset.h, e.getBoundingClientRect(), e]);
          const near = (q, s, d) => q.left < s.right + d && s.left < q.right + d && q.top < s.bottom + d && s.top < q.bottom + d;
          // (320 x 568: between the switch and the card there is no room for a tall box, its handles and the bar: there the bar may lie over handles)
          const room = edRoom(), bh = document.querySelector("#ed-bb").offsetHeight, low = innerWidth < 360 && r.height < 2 * bh && room.bottom - room.top < r.height + bh + 52;
          hs.forEach(([n, q, e], j) => {
            if (near(q, r, -0.6)) bad.push(n + " lies on the box");
            hs.slice(j + 1).forEach(([m, s]) => { if (near(q, s, 8)) bad.push(n + " touches " + m); });
            const x = (q.left + q.right) / 2, y = (q.top + q.bottom) / 2;
            for (const [dx, dy] of [[0, 0], [-11, 0], [11, 0], [0, -11], [0, 11]]) {
              const hit = document.elementFromPoint(x + dx, y + dy);
              if (hit !== e && !(low && hit?.closest("#ed-bb"))) bad.push(`${n} is not hit at ${dx}, ${dy}: ${hit ? hit.id || hit.className || hit.tagName : "nothing"}`);
            }
          });
          if (!bad.length || late >= 80) return { size: [Math.round(r.width), Math.round(r.height)], names: hs.map((z) => z[0]).sort().join(" "), bad, late };
          await new Promise((z) => setTimeout(z, 100));
          }
        }, [bw, bh, one]);
        if (got.late) log("note", `touch ${w} x ${h}, box ${bw} x ${bh}: the box was in its place ${got.late * 100} ms late`);
        if (got.names !== want || got.bad.length) hands.push([[bw, bh], got]);
        if (SHOTS) await p.screenshot({ path: path.join(SHOTS, `handles_${w}_${bw}x${bh}.png`) });
      }
      check(!hands.length, `touch ${w} x ${h}: a small box has its four corner handles only, every handle outside the frame, clear of the others, 22 px and more for the finger ${J(hands)}`);
      // "Fix it" in the spot's row
      const fix = await p.evaluate(async () => { const g = mgCur(); MS.noRoute.delete(g.name); MS.left.set(g.name, { rev: Number(g.left_rev ?? g.v ?? 0), left: [{ box: [60, 700, 200, 780], text: "ガタッ" }] }); msSync(); edSync();
        await new Promise((z) => setTimeout(z, 300)); const b = document.querySelector("#ed-spots .ed-spot-fix"); if (!b) return "no row"; b.click(); await new Promise((z) => setTimeout(z, 500));
        return document.querySelector("#ms-card") && !document.querySelector("#ms-card.ms-spot") ? "" : "the box's card did not open"; });
      check(!fix, `touch ${w} x ${h}: a spot row's "Fix it" opens the box's card at once ${fix}`);
      if (SHOTS) await p.screenshot({ path: path.join(SHOTS, `touch_${w}.png`) });
      // Draw's tools and their options
      await p.evaluate(() => { document.querySelector("#ms-cancel")?.click(); document.querySelector("#dr-open").click(); });
      await p.waitForFunction(() => DR.open && DR.ed?.ready, null, { timeout: 30000 }).catch(() => {}); await settle(400);
      const tiny = await p.evaluate(async () => {
        const out = []; if (!DR.open) return ["Draw did not open"];
        const see = (at) => { for (const b of document.querySelectorAll("#dr-bar button, #dr-pop button, #dr-pop select")) { const q = b.getBoundingClientRect(); if (q.width && (q.width < 39.5 || q.height < 39.5)) out.push(`${at} ${b.id || b.dataset.zoom || b.dataset.tool || b.className}: ${Math.round(q.width)} x ${Math.round(q.height)}`); } };
        for (const k of ["brush", "eraser", "fill", "frames"]) { drPop(false); document.querySelector(`#dr-tools [data-tool="${k}"]`).click(); await new Promise((z) => setTimeout(z, 80)); see(k); }
        return out;
      });
      check(!tiny.length, `touch ${w} x ${h}: Draw, nothing to press under 40 px ${J(tiny)}`);
      await ctx.close();
    }
    check(errors.length === 0, "no page error " + J(errors.slice(0, 5)));
    check(csp.length === 0, "no CSP violation " + J(csp.slice(0, 5)));
  } catch (e) {
    fails.push("exception: " + (e.stack || e.message).split("\n").slice(0, 3).join(" | "));
    log("FAIL: exception", e.stack || e.message);
  } finally {
    await browser.close().catch(() => {});
    if (L?.proc) L.proc.kill();
  }
  for (const f of fails) log("  failed:", f);
  log(`${pass} / ${pass + fails.length} passed`);
  process.exit(fails.length ? 1 : 0);
})();

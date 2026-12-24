// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the page number in ✎ Edit mode (web/reader.js edJump): a press on "1 / 11" makes the first number a field,
// Enter goes to that page. The local app (tests/ui_find.js localProject: the real server with the stand-in worker, no model, no
// GPU) under the site's Content-Security-Policy, with a made-up project of eleven pages.
// Checked: outside Edit mode the number is plain text; in it a button with a name in fifteen languages, by a click, Enter and
// Space, reached with Tab; Enter turns the page once, the way the arrows do (mgGo); Esc, a press elsewhere, an empty field and
// the page's own number do nothing; too big = the last page, too small = the first, letters are not taken, a Japanese
// keyboard's wide digits are; typed lines are kept and an unsaved drawing is asked about as at an arrow; Esc in the field with
// Draw open leaves Draw open; a new read of the project keeps what is typed; a page turned another way closes the field; the
// numbers are the counter's own with a page hidden; nothing beside the number moves; a phone (390 and 320 px wide): 40 px
// high, 16 px letters, the number keyboard, its Done goes to the page.
// Usage: node tests/ui_pagejump.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app)
"use strict";
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, REPO, sleep, log } = require("./ui_find.js");

const N = 11;
let pass = 0; const fails = [];
const J = (x) => JSON.stringify(x);
const check = (ok, msg, more) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg, more === undefined ? "" : J(more).slice(0, 600)); } };

(async () => {
  const browser = await chromium.launch();
  let L = null;
  try {
    L = await localProject(browser, "ui_pagejump");
    if (!L) { log("SKIP: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); process.exit(0); }
    const { page, ev, dialogs, errors, csp, BASE } = L;
    const until = (f, a, ms = 8000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
    const { makePage } = await import(path.join(REPO, "tests", "e2e", "png.mjs"));
    const pics = Array.from({ length: N }, (_, i) => makePage(400, 560, [236, 232, 220], (i % 3) + 1).toString("base64"));
    const id = await ev(async (list) => {
      const fd = new FormData();
      fd.append("urls", ""); fd.append("title", "ZZ page number"); fd.append("options", JSON.stringify({ ...mgFormOptions(), src: "ja", dst: "en" }));
      list.forEach((b64, i) => { const n = `${String(i + 1).padStart(3, "0")}.png`; fd.append("pages", new File([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], n, { type: "image/png" }), n); });
      const r = await apiUpload("/api/projects", fd);
      await mgLoad(); await mgOpen(r.id);
      return r.id;
    }, pics);
    if (!(await until((n) => MG.job && MG.job.state === "done" && MG.job.pages.length === n && MG.job.pages.every((p) => p.done), N, 180000))) throw new Error("the project was not lettered");

    const no = "#mg-pageno", field = "#ed-jump";
    const see = () => ev(() => { const f = document.querySelector("#ed-jump"), b = document.querySelector("#mg-pageno");
      return { page: MG.page + 1, text: b.textContent, field: f ? f.value : null, focus: document.activeElement?.id || "", ed: edOn(), open: OV.open || "", shown: !!b.getClientRects().length }; });
    const press = async (want) => { await page.click(no); return until((v) => document.activeElement?.id === "ed-jump" && document.activeElement.value === v, String(want), 3000); };
    const type = async (v) => { await page.keyboard.type(v); await page.keyboard.press("Enter"); await sleep(250); return see(); };

    // ---- outside Edit mode: plain text
    const p0 = await ev(() => { const b = document.querySelector("#mg-pageno"); b.click(); return { text: b.textContent, role: b.getAttribute("role"), tab: b.tabIndex, title: b.title, f: !!document.querySelector("#ed-jump") }; });
    check(p0.text === "1 / 11" && !p0.role && p0.tab === -1 && !p0.title && !p0.f, "the project screen: the number is plain text, a click does nothing", p0);

    // ---- Edit mode: a click, a number, Enter; one turn, the arrows' own
    await page.click("#rd-edit"); await until(() => edOn()); await sleep(300);
    await ev(() => { window.__went = []; const go = mgGo; mgGo = (d, after) => { window.__went.push(d); return go(d, after); }; });
    const went = () => ev(() => window.__went.splice(0));
    const row = () => ev(() => ["#mg-prev", "#mg-next", "#ed-tr", "#mg-apply", "#ed-close"].map((s) => Math.round(document.querySelector(s).getBoundingClientRect().left)));
    const b1 = await ev(() => { const b = document.querySelector("#mg-pageno"); return { role: b.getAttribute("role"), tab: b.tabIndex, title: b.title }; }), r0 = await row();
    const o1 = await press(1), r1 = await row();
    const f1 = await ev(() => { const f = document.querySelector("#ed-jump"); return f && { mode: f.inputMode, sel: [f.selectionStart, f.selectionEnd], name: f.getAttribute("aria-label"), rest: f.nextSibling.textContent, n: document.querySelectorAll("#ed-jump").length }; });
    check(b1.role === "button" && b1.tab === 0 && b1.title === "Go to page" && o1 && f1.mode === "numeric" && J(f1.sel) === "[0,1]" && f1.name === "Go to page" && f1.rest === " / 11", "Edit mode: a click on \"1 / 11\": the first number is a field, chosen whole, beside \" / 11\"", { b1, o1, f1 });
    check(J(r0) === J(r1), "nothing beside the number moves", { r0, r1 });
    let s = await type("7"), w = await went();
    check(s.page === 7 && s.text === "7 / 11" && s.field === null && s.focus === "mg-pageno" && s.shown && !s.open && J(w) === "[6]" && !dialogs.length, "7, Enter: page 7, by one turn of the arrows' own function; the number has the focus again", { s, w });
    check(J(await row()) === J(r0), "the row stands as before", await row());

    // ---- the ends, letters, nothing
    const at = async (v) => { await press((await see()).page); return type(v); };
    const big = await at("99"), same = (await went(), await at("400")), w1 = await went(), small = await at("0"), w2 = await went();
    check(big.page === 11 && same.page === 11 && !w1.length && small.page === 1 && J(w2) === "[-10]", "99: the last page (again: no turn at all); 0: the first", { big, same, w1, small, w2 });
    await press(1); await page.keyboard.type("a4x,-"); const typed = (await see()).field; await page.keyboard.press("Enter"); await sleep(200);
    check(typed === "4" && (await see()).page === 4, "letters and signs are not taken: a4x,- is 4", { typed });
    await went(); await press(4); await page.keyboard.press("Backspace"); await page.keyboard.press("Enter"); await sleep(150); const none = await see();
    check(none.page === 4 && none.field === null && !(await went()).length, "an empty field and Enter: nothing happens", none);
    const wide = await ev(async () => { document.querySelector("#mg-pageno").click(); const f = document.querySelector("#ed-jump");
      f.dispatchEvent(new CompositionEvent("compositionstart", { bubbles: true })); f.value = "１０"; f.dispatchEvent(new InputEvent("input", { bubbles: true, isComposing: true })); const mid = f.value;
      f.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true, isComposing: true })); const still = !!document.querySelector("#ed-jump");
      f.dispatchEvent(new CompositionEvent("compositionend", { bubbles: true })); return { mid, still, end: f.value }; });
    await page.keyboard.press("Enter"); await sleep(250);
    check(wide.mid === "１０" && wide.still && wide.end === "10" && (await see()).page === 10, "a Japanese keyboard's wide digits count once they are chosen; the Enter that chooses them goes nowhere", wide);

    // ---- back, nothing happens: Esc (Edit mode stays), a press elsewhere, Tab
    await went(); await press(10); await page.keyboard.type("3"); await page.keyboard.press("Escape"); await sleep(150); const esc = await see();
    check(esc.page === 10 && esc.field === null && esc.ed && esc.focus === "mg-pageno", "Esc: back, Edit mode stays open", esc);
    await press(10); await page.keyboard.type("3"); const pa = await page.locator("#ed-page").boundingBox(); await page.mouse.click(pa.x + 6, pa.y + pa.height - 6); await sleep(150); const away = await see();
    await press(10); await page.keyboard.type("3"); await page.keyboard.press("Tab"); await sleep(150); const tab = await see();
    check(away.page === 10 && away.field === null && tab.page === 10 && tab.field === null && !(await went()).length, "a press elsewhere, or Tab: back, no page is turned", { away, tab });
    await press(10); await page.keyboard.type("3"); const prev = await ev(() => (MG.rtl ? "#mg-next" : "#mg-prev")); await page.click(prev); await sleep(250); const arrow = await see();
    check(arrow.page === 9 && arrow.field === null && J(await went()) === "[-1]", "a press on an arrow while the field is open: the arrow's turn, not the field's", arrow);

    // ---- by the keyboard alone
    await page.focus("#mg-prev"); let hops = 0; while (hops < 6 && (await see()).focus !== "mg-pageno") { await page.keyboard.press("Tab"); hops++; }
    const kb = (await see()).focus; await page.keyboard.press("Enter"); const kf = (await see()).field, ks = await type("2");
    await page.keyboard.press("Space"); const sp = (await see()).field; await page.keyboard.press("Escape");
    check(kb === "mg-pageno" && kf === "9" && ks.page === 2 && sp === "2", "by the keyboard: Tab reaches the number, Enter or Space opens the field, Enter goes", { kb, kf, ks, sp });

    // ---- the project is read again while something is typed; the page is turned another way
    await press(2); await page.keyboard.type("5"); await ev(async () => { await mgOpen(MG.job.id, true); mgRender(); }); await sleep(200); const again = await see();
    await ev(() => mgGo(1)); await sleep(250); const other = await see();
    check(again.field === "5" && again.focus === "ed-jump" && again.page === 2 && other.field === null && other.page === 3 && other.shown, "a new read of the project keeps the typed number; a page turned another way closes the field", { again, other });

    // ---- what is not applied: a typed line is kept, a drawing is asked about, as at an arrow
    const F = '#mg-units textarea[data-tr]';
    await at("1"); await page.waitForSelector(F); await page.fill(F, "typed, then the number"); const t4 = await at("6"), dirty = await ev(() => [...MG.dirty]);
    await at("1"); await sleep(200); const backV = await page.inputValue(F).catch(() => null);
    check(t4.page === 6 && !t4.open && J(dirty) === "[0]" && backV === "typed, then the number" && !dialogs.length, "a line not applied is kept over the turn, without a question", { t4, dirty, backV });
    await ev(() => edThrow());
    const stroke = async () => {
      await page.click("#dr-open"); await until(() => DR.open && DR.ed?.ready && document.querySelector("#dr-stage .dr-page")?.complete);
      await ev(() => drTool("brush")); await sleep(200);
      const r = await ev(() => { const q = document.querySelector("#dr-stage").getBoundingClientRect(); return { x: q.left + q.width / 2, y: q.top + q.height / 2 }; });
      await page.mouse.move(r.x - 30, r.y); await page.mouse.down(); await page.mouse.move(r.x + 30, r.y + 10, { steps: 5 }); await page.mouse.up();
      await ev(() => DR.queue); await sleep(200); return ev(() => drDirty());
    };
    const made = await stroke();
    await press(1); await page.keyboard.type("8"); await page.keyboard.press("Escape"); await sleep(150); const drOpen = await see(), drawn = await ev(() => drDirty());
    check(made && drOpen.open === "dr-ed" && drawn && drOpen.field === null && drOpen.page === 1, "Esc in the field with Draw open: Draw and its strokes stay", { made, drOpen, drawn });
    await press(1); await page.keyboard.type("8"); await page.keyboard.press("Enter"); await until(() => OV.open === "ed-ask", null, 4000); const ask = await see();
    await page.click("#ed-ask-x"); await sleep(200); const stay = await see();
    await ev(() => { document.querySelector("#mg-pageno").click(); }); await page.keyboard.type("8"); await page.keyboard.press("Enter"); await until(() => OV.open === "ed-ask", null, 4000);
    await page.click("#ed-ask-throw"); await until(() => MG.page === 7); const gone = await see();
    check(ask.open === "ed-ask" && ask.page === 1 && stay.page === 1 && gone.page === 8 && !(await ev(() => drDirty())), "a drawing not saved: the arrows' question; stay = the same page, its answer goes to page 8", { ask, stay, gone });
    await ev(() => { if (DR.open) ovClose("dr-ed"); });

    // ---- a hidden page: the counter's own numbers
    await ev(async () => { await mgPageAct(MG.job.pages[1].name, "hide"); }); await until((n) => MG.job.pages.length === n, N - 1); await sleep(300);
    const h0 = await see(); await press(h0.page); const rest = await ev(() => document.querySelector("#ed-jump").nextSibling.textContent); const h = await type("2"), name = await ev(() => mgCur().name);
    check(/ \/ 10$/.test(h0.text) && rest === " / 10" && h.page === 2 && h.text === "2 / 10" && name === "003", "page 2 hidden: \" / 10\", and 2 is the page the counter calls 2", { h0, rest, h, name });

    // ---- its name in every language
    const names = {};
    for (const l of ["en", "de", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"]) {
      await ev((x) => setUiLang(x), l); await until((x) => uiLang() === x && document.querySelector("#mg-pageno").title === READER_I18N[x]?.goPage, l);
      names[l] = await ev(() => { const b = document.querySelector("#mg-pageno"), t = b.title; b.click(); const f = document.querySelector("#ed-jump")?.getAttribute("aria-label"); edJumpEnd(); return t === f ? t : [t, f]; });
    }
    await ev(() => setUiLang("en")); await sleep(300);
    const all = Object.values(names);
    check(all.every((x) => typeof x === "string" && x.length > 1 && x !== "goPage") && new Set(all).size === 15, "the number and its field have the same name, in fifteen languages", names);

    // ---- closed: plain text again
    await page.click(no); await ev(() => edClose()); await until(() => !edOn()); await sleep(200);
    const end = await ev(() => { const b = document.querySelector("#mg-pageno"); return { role: b.getAttribute("role"), title: b.title, shown: !!b.getClientRects().length, f: !!document.querySelector("#ed-jump"), home: !!b.closest("#mg-viewer .mg-bar") }; });
    check(!end.role && !end.title && end.shown && !end.f && end.home, "Edit mode closed with the field open: the number is plain text on the project screen again", end);

    // ---- a phone
    const ph = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: "en-US", hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
    const pp = await ph.newPage(); pp.on("pageerror", (e) => errors.push("phone: " + e.message)); pp.on("dialog", (d) => d.accept());
    const pe = (f, a) => pp.evaluate(f, a), pu = (f, a) => pp.waitForFunction(f, a, { timeout: 8000 }).then(() => true, () => false);
    await pp.goto(BASE + "/"); await pu(() => typeof MG !== "undefined" && MG.ready);
    await pe(async (j) => { await mgLoad(); await mgOpen(j); edOpen(); }, id); await pu(() => edOn() && document.documentElement.classList.contains("ed-phone")); await sleep(500);
    for (const width of [390, 320]) {
      await pp.setViewportSize({ width, height: 844 }); await sleep(400);
      const start = await pe(() => MG.page + 1), hit = await pe(() => document.querySelector("#mg-pageno").getBoundingClientRect().height);
      await pp.tap(no); const on = await pu(() => document.activeElement?.id === "ed-jump");
      const m = await pe(() => { const f = document.querySelector("#ed-jump"), r = f.getBoundingClientRect(), c = getComputedStyle(f), x = (s) => document.querySelector(s).getBoundingClientRect(), box = f.parentElement.getBoundingClientRect(), top = document.querySelector("#ed-top");
        return { h: r.height, w: r.width, px: parseFloat(c.fontSize), mode: f.inputMode, left: box.left, over: top.scrollWidth - top.clientWidth, close: x("#ed-close").right <= innerWidth, free: box.right <= x("#ed-grp").left + 1 }; });
      check(on && hit >= 40 && m.h >= 40 && m.w >= 40 && m.px >= 16 && m.mode === "numeric" && m.left >= 0 && m.over <= 0 && m.close && m.free, `a phone of ${width} px: the number and its field 40 px high, 16 px letters, the number keyboard, the row whole`, { on, hit, m });
      await pp.keyboard.type("9"); await pp.touchscreen.tap(width / 2, 500); await sleep(250); const off = await pe(() => ({ page: MG.page + 1, f: !!document.querySelector("#ed-jump") }));
      await pp.tap(no); await pu(() => document.activeElement?.id === "ed-jump"); await pp.keyboard.type(String(width === 390 ? 9 : 4)); await pe(() => document.activeElement.blur()); await sleep(300);   // (the keyboard's Done)
      const done = await pe(() => ({ page: MG.page + 1, f: !!document.querySelector("#ed-jump") }));
      check(off.page === start && !off.f && done.page === (width === 390 ? 9 : 4) && !done.f, `a phone of ${width} px: a tap elsewhere goes back; the keyboard's Done goes to the page`, { start, off, done });
    }
    await ph.close();

    check(!errors.length && !csp.length, "no page error, no policy report", { errors, csp });
  } catch (e) { fails.push("stopped: " + e.message); log("FAIL: stopped:", (e.stack || e.message).slice(0, 900)); } finally {
    await browser.close().catch(() => {}); if (L?.proc) L.proc.kill();
    log(`RESULT: ${pass} passed, ${fails.length} failed`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
})();

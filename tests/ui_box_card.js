// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of ✎ Edit mode's "+ Text box": the card of a drawn box is in sight wherever the box was drawn. The local app
// (tests/ui_find.js localProject: the real server with the stand-in worker, no model, no GPU, made-up pages); every box is
// drawn with the mouse or a finger, as a person does.
// Checked, on a desk with the lines column folded (Side by side, and by hand) and open far up its list, in a low window, on a
// tablet and a phone, upright and sideways: right after the drag the card is in sight with "Reading …", its fields and
// nothing over it; the box is in sight on the page and the card does not cover it; Esc, Cancel and Add give the column back
// as it was (folded or open, its place in the list, the page's size). The card stays in sight when the column is folded by
// hand, the view is changed, the window is turned or made low, 🔍 Find is open, and when Edit mode is closed over typed words
// and opened again; the typed words and the keyboard's place stay. The page turned: the card goes with its page and is back
// with it, an answer that comes meanwhile is not lost. A run has the project: Add is grey with the reason, the words stay,
// and a box that was not read is read when the run has ended.
// Usage: node tests/ui_box_card.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_BOX_CARD_SHOTS=<folder> saves screenshots)
"use strict";
const fs = require("fs");
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, sleep, log } = require("./ui_find.js");

let pass = 0; const fails = [], docs = [];   // docs: the page starts of the window in use
const J = (x) => JSON.stringify(x);
const check = (ok, msg, more) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg, more === undefined ? "" : J(more).slice(0, 600)); } return ok; };
const SHOTS = process.env.UI_BOX_CARD_SHOTS || "", ONLY = process.env.UI_BOX_CARD_ONLY || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });

(async () => {
  const browser = await chromium.launch();
  let L = null;
  try {
    L = await localProject(browser, "ui_box_card");
    if (!L) { log("SKIP: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); process.exit(0); }
    const { BASE, jid } = L, errors = [];
    // a long list: the first page gets lines of its own beside the project's
    const more = await L.ev(async (j) => {
      const p = MG.job.pages[0]; let n = 0;
      for (let k = 0; k < 14; k++) {
        const x = 20 + (k % 7) * Math.floor((p.w - 60) / 7), y = Math.floor(p.h * (0.62 + 0.08 * Math.floor(k / 7)));
        const r = await fetch(`/api/projects/${encodeURIComponent(j)}/pages/${encodeURIComponent(p.name)}/addbox`, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ box: [x, y, x + 40, y + 30], src: "x", tr: `more ${k + 1}` }) });
        if (r.ok) n++;
      }
      return n;
    }, jid);
    check(more === 14, "the page has a long list of lines", more);

    /** Edit mode in a window of its own. o: w, h, touch, view, fit, lines ("fold" | "open": by hand). */
    const open = async (o) => {
      const ctx = await browser.newContext({ viewport: { width: o.w, height: o.h }, hasTouch: !!o.touch, isMobile: !!o.touch, reducedMotion: "reduce", locale: "en-US", colorScheme: o.dark ? "dark" : "light" });
      await ctx.addInitScript(([v, f, l]) => { try { localStorage.setItem("transapp_edit_view_v1", JSON.stringify({ view: v, fit: f })); localStorage.setItem("transapp_ui_lang", l); } catch (e) { /* */ } }, [o.view || "tr", o.fit || "page", o.lang || "en"]);
      const page = await ctx.newPage(), ev = (f, a) => page.evaluate(f, a);
      page.on("pageerror", (e) => errors.push(e.message));
      docs.length = 0; page.on("request", (r) => { if (r.isNavigationRequest()) docs.push(new Date().toISOString().slice(11, 23)); });
      page.says = []; page.on("dialog", (d) => { page.says.push(d.message()); d.accept(); });
      // the reading takes its time, as a real one does
      page.slow = 900; page.asked = [];
      await page.route(/\/addbox$/, async (r) => {
        const q = JSON.parse(r.request().postData() || "{}"); page.asked.push(q.look ? "look" : q.dry ? "dry" : "add");
        await sleep(page.slow); await r.continue().catch(() => {});
      });
      await page.goto(BASE + "/"); await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof edOpen === "function", null, { timeout: 30000 });
      await ev(async (j) => { await mgOpen(j); edOpen(); }, jid);
      if (o.view && o.view !== "tr") await ev((v) => { if (MG.view !== v) edView(v); }, o.view);
      if (o.lines) await ev((l) => { if (document.querySelector("#ed").classList.contains("ed-folded") !== (l === "fold")) edLines(); }, o.lines);
      await page.waitForFunction(() => [...document.querySelectorAll("#mg-stage img")].every((i) => i.complete && i.naturalWidth), null, { timeout: 15000 });
      if (o.touch) await ev(() => { if (typeof RD !== "undefined" && RD.line != null) rdCardClose(false); });
      await sleep(300);
      return { ctx, page, ev };
    };
    /** Draw a box: `at` = its place in shares of the picture [x0, y0, x1, y1]; fig = the picture ("tr" | "orig"). */
    const draw = async (S, at, fig = "tr", touch = false) => {
      await S.page.click("#ms-add");
      const q = await S.ev((f) => (document.querySelector(f === "orig" ? "#mg-stage .mg-orig img" : "#mg-stage .mg-tr img") ? f : "any"), fig);
      const sel = q === "orig" ? "#mg-stage .mg-orig img" : q === "tr" ? "#mg-stage .mg-tr img" : "#mg-stage img";
      // (the page was drawn again just now, as the poll does while a run has the project: its picture is there first)
      await S.page.waitForFunction((s) => { const i = document.querySelector(s); return i?.complete && i.naturalWidth && i.getBoundingClientRect().height > 40; }, sel, { timeout: 15000 }).catch(() => {});
      // (the place comes into the page area first, as a person would scroll it there)
      const p = await S.ev(([s, b]) => {
        const i = document.querySelector(s), pa = document.querySelector("#ed-page"), a = pa.getBoundingClientRect(); let r = i.getBoundingClientRect();
        const mid = r.top + r.height * (b[1] + b[3]) / 2; if (mid < a.top + 90 || mid > a.bottom - 60) pa.scrollTop += mid - (a.top + a.height * 0.6);
        r = i.getBoundingClientRect();
        return { x0: r.left + r.width * b[0], y0: r.top + r.height * b[1], x1: r.left + r.width * b[2], y1: r.top + r.height * b[3] };
      }, [sel, at]);
      if (touch) {
        const c = await S.page.context().newCDPSession(S.page).catch(() => null), pt = (x, y) => [{ x, y, id: 1 }];
        if (c) {
          await c.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: pt(p.x0, p.y0) });
          for (let k = 1; k <= 4; k++) await c.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: pt(p.x0 + (p.x1 - p.x0) * k / 4, p.y0 + (p.y1 - p.y0) * k / 4) });
          await c.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
          await sleep(250); return;
        }
        // (no touch input of the browser's own, and Playwright's Firefox has no pointer events for a mouse in a touch window)
        await S.ev(({ x0, y0, x1, y1 }) => {
          const el = document.elementFromPoint(x0, y0), send = (t, x, y) => el.dispatchEvent(new PointerEvent(t, { bubbles: true, cancelable: true, composed: true, pointerId: 7, pointerType: "touch",
            isPrimary: true, button: t === "pointermove" ? -1 : 0, buttons: t === "pointerup" ? 0 : 1, clientX: x, clientY: y }));
          send("pointerdown", x0, y0);
          for (let k = 1; k <= 4; k++) send("pointermove", x0 + (x1 - x0) * k / 4, y0 + (y1 - y0) * k / 4);
          send("pointerup", x1, y1);
        }, p);
        await sleep(250); return;
      }
      await S.page.mouse.move(p.x0, p.y0); await S.page.mouse.down();
      await S.page.mouse.move((p.x0 + p.x1) / 2, (p.y0 + p.y1) / 2, { steps: 3 }); await S.page.mouse.move(p.x1, p.y1, { steps: 3 }); await S.page.mouse.up();
      await sleep(250);
    };
    /** What a person sees of the card and the box. */
    const look = (S) => S.ev(() => {
      const q = (s) => document.querySelector(s), c = q("#ms-card"), pa = q("#ed-page").getBoundingClientRect(), col = q("#ed-lines");
      // (in sight = a point near each end of it is on the screen, inside its scrolling box, and nothing lies over it)
      const free = (e) => { if (!e?.getClientRects().length) return false; const r = e.getBoundingClientRect(); if (r.width < 2 || r.height < 2) return false;
        return [[r.left + 4, r.top + 3], [r.left + Math.min(r.width / 2, 60), r.bottom - 3]].every(([x, y]) => { const t = document.elementFromPoint(x, y); return !!t && (t === e || e.contains(t)); }); };
      const b = q("#ms-rect")?.getBoundingClientRect(), k = c?.getClientRects().length ? c.getBoundingClientRect() : null, sw = document.documentElement.classList.contains("ed-phone") ? q("#ed-tr").getBoundingClientRect().bottom : pa.top;
      const over = b && k ? Math.max(0, Math.min(b.right, k.right) - Math.max(b.left, k.left)) * Math.max(0, Math.min(b.bottom, k.bottom) - Math.max(b.top, k.top)) : 0;
      const src = q("#mg-stage .mg-tr img") || q("#mg-stage img");
      return { card: !!c, shown: !!k, head: free(q("#ms-card-head")), note: q("#ms-note")?.textContent || "", noteSeen: free(q("#ms-note")), src: free(q("#ms-src")), go: free(q("#ms-add-go")),
        focus: document.activeElement?.id || "", folded: q("#ed").classList.contains("ed-folded"), top: Math.round(col.scrollTop), pw: Math.round(src.getBoundingClientRect().width),
        box: !!b && b.top >= pa.top - 2 && b.bottom <= pa.bottom + 2 && b.left >= pa.left - 2 && b.right <= pa.right + 2, over: Math.round(over), under: sw && b ? Math.round(sw - b.top) : 0,
        // (nothing of the card runs into what stands under it)
        laps: !k ? 0 : [...c.children].filter((e) => e.getClientRects().length).map((e) => { const r = document.createRange(); r.selectNodeContents(e); return [e.getBoundingClientRect().top, Math.max(e.getBoundingClientRect().bottom, r.getBoundingClientRect().bottom)]; })
          .sort((x, y) => x[0] - y[0]).filter((x, i, l) => i && l[i - 1][1] > x[0] + 1).length,
        words: [q("#ms-src")?.value, q("#ms-tr")?.value], in: c?.parentElement?.id || c?.parentElement?.className || "", ph: document.documentElement.classList.contains("ed-phone") };
    });
    const READ = await L.ev(() => ms("card.reading"));
    const good = (s) => s.shown && s.head && s.src && s.note === READ && s.noteSeen && !s.laps;
    const boxOk = (s) => s.box && s.over === 0;
    const shot = async (S, n) => { if (SHOTS) await S.page.screenshot({ path: path.join(SHOTS, n + ".png") }); };
    const back = (a, b) => !b.card && a.folded === b.folded && a.pw === b.pw && Math.abs(a.top - b.top) <= 1;

    // ---- the windows a person has. [name, options, the box's place, the picture it is drawn on]
    const CASES = [
      ["desk, Side by side (Lines folded by itself), drawn on the original", { w: 1440, h: 900, view: "side" }, [0.1, 0.12, 0.35, 0.2], "orig"],
      ["desk, Side by side, drawn low on the translation", { w: 1440, h: 900, view: "side" }, [0.55, 0.86, 0.9, 0.95], "tr"],
      ["desk, Side by side at Fit to width", { w: 1440, h: 900, view: "side", fit: "width" }, [0.3, 0.8, 0.6, 0.88], "tr"],
      ["desk, one view, Lines folded by hand", { w: 1440, h: 900, lines: "fold" }, [0.6, 0.05, 0.95, 0.14], "tr"],
      ["desk, one view at Fit to width, Lines folded by hand", { w: 1366, h: 768, fit: "width", lines: "fold" }, [0.1, 0.7, 0.4, 0.78], "tr"],
      ["desk, the original alone, Lines folded by hand", { w: 1440, h: 900, view: "src", lines: "fold" }, [0.1, 0.4, 0.4, 0.5], "orig"],
      ["desk, Lines open", { w: 1440, h: 900 }, [0.1, 0.1, 0.4, 0.2], "tr"],
      ["a low desk window, Lines open", { w: 1366, h: 600 }, [0.1, 0.8, 0.4, 0.9], "tr"],
      ["tablet sideways, Side by side", { w: 1180, h: 820, touch: true, view: "side" }, [0.1, 0.3, 0.4, 0.4], "tr"],
      ["tablet sideways, small", { w: 1024, h: 768, touch: true, lines: "fold" }, [0.1, 0.3, 0.4, 0.4], "tr"],
      ["tablet upright", { w: 820, h: 1180, touch: true }, [0.1, 0.88, 0.5, 0.96], "tr"],
      ["phone upright", { w: 390, h: 844, touch: true }, [0.2, 0.86, 0.7, 0.96], "tr"],
      ["phone upright, small", { w: 320, h: 568, touch: true }, [0.2, 0.86, 0.7, 0.96], "tr"],
      ["phone sideways", { w: 844, h: 390, touch: true }, [0.55, 0.8, 0.9, 0.86], "tr"],
      ["phone sideways, under the browser's bars", { w: 750, h: 342, touch: true }, [0.55, 0.8, 0.9, 0.86], "tr"],
      ["phone sideways, Lines folded", { w: 844, h: 342, touch: true, lines: "fold" }, [0.3, 0.5, 0.6, 0.56], "tr"],
    ].filter((c) => !ONLY || new RegExp(ONLY).test(c[0]));
    let k = 0;
    for (const [name, o, at, fig] of CASES) {
      const S = await open(o), n = String(++k).padStart(2, "0");
      // (the list far from its end)
      const a = await look(S);
      await draw(S, at, fig, o.touch); const s = await look(S); await shot(S, n + "_card");
      check(good(s), `${name}: right after the drag the card is in sight, with "${READ}"`, s);
      check(boxOk(s), `${name}: the box is in sight on the page, the card beside it`, s);
      await S.page.keyboard.press("Escape"); await sleep(250); const e = await look(S);
      check(back(a, e), `${name}: Esc: the lines are back as they were`, { a, e });
      if (k <= 2 || o.touch) {   // Cancel's button, and Add
        await draw(S, at, fig, o.touch); await S.page.click("#ms-cancel", { timeout: 3000 }).catch(() => {}); await sleep(250); const c = await look(S);
        check(back(a, c), `${name}: Cancel: the lines are back as they were`, { a, c });
      }
      await S.ctx.close();
    }

    if (!ONLY) {
      // ---- Add: the lines go back when the box is on the page, and the page says so
      {
        const S = await open({ w: 1440, h: 900, view: "side" }), a = await look(S), n = await S.ev(() => mgCur().units.length);
        await draw(S, [0.1, 0.03, 0.4, 0.09], "orig"); await S.page.waitForFunction(() => !document.querySelector("#ms-card.ms-busy"), null, { timeout: 15000 });
        await S.page.fill("#ms-src", "x"); await S.page.fill("#ms-tr", "a new line");
        await S.page.click("#ms-add-go"); const w = await look(S);
        check(w.shown && w.noteSeen && w.note === await S.ev(() => ms("card.busy")), "Add: the card stays with its note until the answer", w);
        await S.page.waitForFunction((m) => mgCur().units.length === m + 1 && !document.querySelector("#ms-card"), n, { timeout: 30000 }).catch(() => {}); await sleep(500);
        const e = await look(S), said = await S.ev(() => { const x = document.querySelector("#ed-note"), g = document.querySelector("#mg-stage .mg-box.ed-added"); return { note: !x.hidden && x.textContent, green: !!g?.getClientRects().length }; });
        await shot(S, "30_added");
        check(back({ ...a, top: e.top }, e) && said.note && said.green, "Add answered: Lines folded again as before, the new box is marked on the page and the note says its line", { a, e, said });
        // an Add that fails: the card stays, with what went wrong
        await S.page.unroute(/\/addbox$/); await S.page.route(/\/addbox$/, (r) => { const q = JSON.parse(r.request().postData() || "{}"); return q.look || q.dry ? r.continue() : r.fulfill({ status: 500, json: { error: "made-up failure" } }); });
        await draw(S, [0.1, 0.03, 0.4, 0.09], "orig"); await S.page.fill("#ms-tr", "another"); await S.page.click("#ms-add-go"); await sleep(500);
        const f = await look(S); check(f.shown && f.noteSeen && /made-up failure/.test(f.note), "an Add that fails says so in the card, in sight", f);
        await S.ctx.close();
      }
      // ---- Lines open far up its list: the card comes into sight, and the list goes back to its place
      {
        const S = await open({ w: 1440, h: 700 });
        await S.ev(() => { document.querySelector("#ed-lines").scrollTop = 130; }); await sleep(100);
        const a = await look(S); await draw(S, [0.1, 0.1, 0.4, 0.2]); const s = await look(S);
        check(a.top === 130 && good(s) && s.top > 300, "the list open far up: the card is in sight", { a, s });
        await S.page.keyboard.press("Escape"); await sleep(200); const e = await look(S);
        check(back(a, e), "... and Esc brings the list back to its place", { a, e });
        // (scrolled by hand meanwhile: it stays where the hand left it)
        await draw(S, [0.1, 0.1, 0.4, 0.2]); await S.page.mouse.move(1300, 400);
        // (one turn of the wheel is at most one page of the list in some browsers)
        for (let k = 0; k < 20 && await S.ev(() => document.querySelector("#ed-lines").scrollTop > 0); k++) { await S.page.mouse.wheel(0, -5000); await sleep(150); }
        await S.page.keyboard.press("Escape"); await sleep(200); check((await look(S)).top === 0, "... unless it was scrolled by hand meanwhile", await look(S));
        await S.ctx.close();
      }
      // ---- the column folded by hand over the open card, opened again; the view changed; 🔍 Find open; the window turned
      {
        const S = await open({ w: 1440, h: 900, view: "side" }), a = await look(S); S.page.slow = 100;
        await draw(S, [0.1, 0.3, 0.4, 0.4], "orig"); await sleep(600);
        const at = () => S.ev(() => { const c = document.querySelector("#ms-src"); return document.activeElement === c ? [c.selectionStart, c.selectionEnd] : null; });
        const typed = async () => { await S.page.fill("#ms-src", "typed words"); await S.ev(() => document.querySelector("#ms-src").setSelectionRange(2, 5)); };
        const seen = async (msg, want = {}) => { const s = await look(S); await shot(S, "40_" + msg.replace(/\W+/g, "_").slice(0, 40));
          check(s.shown && s.head && s.src && s.words[0] === "typed words" && Object.entries(want).every(([x, v]) => s[x] === v), msg, s); return s; };
        await typed(); await S.page.click("#ed-lines-btn"); await sleep(250);
        await seen("Lines folded by hand over the open card: the card stands over the page", { folded: true });
        await S.page.click("#ed-lines-btn"); await sleep(250); await seen("Lines opened again: the card is in it, in sight", { folded: false });
        for (const v of ["tr", "src", "side"]) { await S.page.click(`#mg-view button[data-v="${v}"]`); await sleep(350); await seen(`the view changed (${v}): the card is in sight`); }
        // (its bar; what drops down from it while it is typed in may lie over the card for that time)
        await S.page.click("#fd-open"); await sleep(400);
        const fd = await S.ev(() => { const r = (q) => document.querySelector(q)?.getBoundingClientRect(), b = r("#fd .fd-bar") || r("#fd"), c = r("#ms-card"); return { bar: Math.round(b.bottom), card: Math.round(c.top), h: Math.round(c.height), low: Math.round(c.bottom) }; });
        check(fd.h > 100 && fd.card >= fd.bar && fd.low <= 900, "🔍 Find open: the card stands under its bar", fd); await S.ev(() => fdClose()); await sleep(200);
        await typed(); await S.page.setViewportSize({ width: 900, height: 1200 }); await sleep(500);
        const p = await seen("the window turned upright: the card is in sight", { ph: true }); check(J(await at()) === "[2,5]", "... the keyboard's place in it stays", { at: await at(), p });
        await S.page.setViewportSize({ width: 1440, height: 900 }); await sleep(500); await seen("... and turned back", { ph: false }); check(J(await at()) === "[2,5]", "... the keyboard's place too", await at());
        await S.page.setViewportSize({ width: 1366, height: 520 }); await sleep(500); const lw = await seen("the window made low: the card is in sight"); check(boxOk(lw), "... and the box", lw); await S.page.setViewportSize({ width: 1440, height: 900 }); await sleep(500);
        // Edit mode closed over typed words: the card waits, and is in sight when it opens again
        await S.ev(() => edClose()); await sleep(300);
        check(await S.ev(() => !edOn() && !document.querySelector("#ms-card").getClientRects().length), "Edit mode closed over typed words: no card on the project screen", await S.ev(() => document.querySelector("#ms-card").parentElement.id));
        await S.ev(() => edOpen()); await sleep(500); await seen("Edit mode opened again: the card with the typed words is in sight");
        await S.ev(() => msCardCancel()); await sleep(200); const e = await look(S);
        check(!e.card && e.folded === (await S.ev(() => MG.view === "side")), "the card cancelled: the lines as the view has them", { a, e });
        await S.ctx.close();
      }
    }
    /** The answers of the box's reading are made up (words of their own), an Add goes to the app; `S.adds` = the boxes added. */
    const made = async (S, slow = 100) => {
      S.adds = []; S.hold = 0; S.fail = 0; S.page.slow = slow; S.page.asked = [];
      await S.page.unroute(/\/addbox$/);
      await S.page.route(/\/addbox$/, async (r) => {
        const q = JSON.parse(r.request().postData() || "{}"), json = (status, x) => r.fulfill({ status, json: x }).catch(() => {}); S.page.asked.push(q.look ? "look" : q.dry ? "dry" : "add");
        if (S.busy) { await sleep(60); return json(409, { error: S.busy, code: "busy" }); }
        if (q.look || q.dry) { await sleep(S.page.slow); return json(200, q.look ? { letters: true } : { src: "read", tr: "read too" }); }
        S.adds.push([decodeURIComponent(r.request().url().split("/pages/")[1].split("/")[0]), q.box, q.tr]);
        const x = S.fail ? null : await r.fetch(); await sleep(S.hold); return S.fail ? json(500, { error: "made-up failure" }) : r.fulfill({ response: x }).catch(() => {});
      });
    };
    const words = (S) => S.ev(() => ({ page: MG.page, card: !!document.querySelector("#ms-card"), src: document.querySelector("#ms-src")?.value, tr: document.querySelector("#ms-tr")?.value, rect: !!document.querySelector("#ms-rect"),
      note: document.querySelector("#ms-note")?.textContent, why: document.querySelector("#ms-why:not([hidden])")?.textContent || "", off: document.querySelector("#ms-add-go")?.disabled, busy: !!document.querySelector("#ms-card.ms-busy"), toast: document.querySelector("#toast")?.textContent || "" }));
    const idle = (S) => S.page.waitForFunction(() => !document.querySelector("#ms-card.ms-busy"), null, { timeout: 10000 }).catch(() => {});   // (the box is read)
    const turn = async (S, d) => { if (!await S.ev((x) => { const b = document.querySelector(x > 0 ? "#mg-next" : "#mg-prev"); return !!b?.getClientRects().length && !b.classList.contains("under"); }, d)) await S.ev((x) => mgGo(x), d);
      else await S.page.click(await S.ev((x) => { const at = MG.rtl ? -x : x; return at > 0 ? "#mg-next" : "#mg-prev"; }, d)); await sleep(500); };

    // (a field that cannot be filled, a button that cannot be pressed: why, with the card's state)
    const why = async (S, q, e) => log("NOT DONE", q, String(e.message).split("\n").slice(0, 14).join(" / ").slice(0, 900), J(await S.ev((k) => {
      const x = document.querySelector(k), up = []; for (let n = x; n && n !== document.body; n = n.parentElement) { const c = getComputedStyle(n), r = n.getBoundingClientRect(); up.push([n.id || n.className, c.display, c.visibility, Math.round(r.width), Math.round(r.height)]); }
      return { up, ed: document.querySelector("#ed")?.className, state: MG.job?.state, page: MG.page }; }, q).catch((x) => String(x.message).slice(0, 200))));
    // (2 s of the page's own running time: a browser that is held, by a busy disk or processor, uses none of it up. Later than that is a red of its own)
    const own = (S, ms) => S.ev((all) => new Promise((go) => { let left = all, was = performance.now(); const tick = () => { const n = performance.now(); left -= Math.min(n - was, 50); was = n; if (left > 0) setTimeout(tick, 25); else go(); }; tick(); }), ms);
    const soon = async (S, q, act) => {
      const bad = await Promise.race([act({ timeout: 30000 }).then(() => null, (e) => e), own(S, 2000).then(() => new Error("not within 2 s of the page's own time"), (e) => e)]);
      if (bad) { await why(S, q, bad); check(false, `${q} can be used at once`); }
    };
    const put = (S, q, v) => soon(S, q, (o) => S.page.fill(q, v, o)), press = (S, q) => soon(S, q, (o) => S.page.click(q, o));
    // ---- the column gets another size, or the list above the card does, with the keyboard anywhere: the card stays in sight
    if (!ONLY || /keep/.test(ONLY)) {
      const shown = (s) => s.shown && s.head && s.src && s.go;
      const S = await open({ w: 1440, h: 900 }), col = (f) => S.ev(f); S.page.slow = 100;
      await draw(S, [0.1, 0.1, 0.4, 0.2]); await sleep(500); await S.page.fill("#ms-tr", "typed words"); const s0 = await look(S);
      for (const v of ["side", "tr", "src", "side"]) {
        await S.page.click(`#mg-view button[data-v="${v}"]`); await sleep(350);
        const f = await S.ev((x) => { const b = document.querySelector(`#mg-view button[data-v="${x}"]`); b.focus(); return document.activeElement === b; }, v), s = await look(S); await shot(S, "45_keep_" + v);
        check(f && shown(s0) && shown(s) && s.words[1] === "typed words", `the view changed by its button (${v}), the keyboard there: the card is in sight`, { f, s });
      }
      await S.page.setViewportSize({ width: 1440, height: 700 }); await sleep(400); const lo = await look(S);
      check(shown(lo), "the window made lower with the keyboard on the view's button: the card is in sight", lo);
      await S.page.setViewportSize({ width: 1440, height: 900 }); await sleep(400);
      await S.ev(() => edClose()); await sleep(200); await S.ev(() => edOpen()); await sleep(400); const re = await look(S);
      check(shown(re), "… Edit mode closed and opened again after it: the card is in sight", re);
      // lines come into the list above it
      await S.page.click('#mg-view button[data-v="tr"]'); await sleep(350);
      const grow = (n) => S.ev((k) => { const ul = document.querySelector("#mg-units"), x = document.createElement("div"); x.className = "zz-grown"; x.style.height = k + "px"; ul.prepend(x); }, n);
      await grow(420); await sleep(200); const g1 = await look(S);
      check(shown(g1), "the list above the card grew: the card is in sight", g1);
      await S.ev(() => { document.querySelector("#ms-tr").focus(); }); await grow(300); await sleep(200); const g2 = await look(S);
      check(shown(g2) && g2.focus === "ms-tr", "… also while it is typed in", g2);
      // scrolled away by hand: it stays away
      await col(() => { document.querySelector("#ed-lines").scrollTop = 0; }); await sleep(250); await grow(200); await sleep(250); const g3 = await look(S);
      check(!g3.go && g3.top < 260, "… not when the list was scrolled away from it by hand", g3);
      await col(() => { const c = document.querySelector("#ed-lines"); c.scrollTop = c.scrollHeight; }); await sleep(250); await grow(200); await sleep(250); const g4 = await look(S);
      check(shown(g4), "… and again when it was scrolled back to", g4);
      await S.ctx.close();
    }
    // ---- the card is open and somebody goes to a line higher in the list: its controls open and the list grows, the line stays in sight
    if (!ONLY || /keep/.test(ONLY)) {
      for (const [w, h] of [[1280, 720], [1366, 640], [1440, 900]]) for (const how of ["its field", "its number", "its box on the page"]) {
        const S = await open({ w, h }); await made(S); await draw(S, [0.1, 0.1, 0.4, 0.2]); await sleep(500); await S.page.fill("#ms-tr", "typed words"); const c0 = await look(S);
        // where a line's field is, and the part of the column in which it is in sight; without an id: the uppermost line wholly in it
        const line = (id) => S.ev((x) => {
          const col = document.querySelector("#ed-lines"), b = col.getBoundingClientRect(), top = b.top + (col.querySelector(".ln-dhead")?.offsetHeight || 0), end = b.bottom - (document.querySelector("#ed-foot")?.offsetHeight || 0);
          const all = [...document.querySelectorAll("#mg-units .mg-unit")].map((u) => ({ u, t: u.querySelector("textarea[data-tr]") })).filter((q) => q.t?.getClientRects().length);
          const q = x ? all.find((e) => e.u.dataset.u === x) : all.find((e) => e.u.getBoundingClientRect().top >= top); if (!q) return null; const r = q.t.getBoundingClientRect(), n = q.u.getBoundingClientRect();
          return { id: q.u.dataset.u, at: [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)], num: [Math.round(n.left + 12), Math.round(n.top + 12)], y: [Math.round(r.top), Math.round(r.bottom)], from: Math.round(top), to: Math.round(end), sees: r.top >= top - 1 && r.bottom <= end + 1, mine: document.activeElement === q.t, on: document.activeElement?.className || document.activeElement?.tagName, sel: q.u.classList.contains("sel") };
        }, id || "");
        const a0 = await line(); if (how === "its field") await S.page.mouse.click(...a0.at); else if (how === "its number") await S.page.mouse.click(...a0.num);
        else await S.page.click(`#mg-stage .mg-box[data-u="${a0.id}"]`, { timeout: 3000 }).catch(() => {});
        await sleep(900); const a1 = await line(a0.id); await shot(S, `47_line_${w}_${how.replace(/ /g, "_")}`);
        check(c0.shown && a0.sees && a1.sees && a1.sel, `${w}x${h}, the card open, a line above it chosen by ${how}: the line stays in sight`, { a0, a1 });
        if (how !== "its field") { await S.ctx.close(); continue; }
        await S.page.keyboard.type(" more"); await sleep(400); const a2 = await line(a0.id);
        await S.page.keyboard.press("Enter"); await S.page.keyboard.type("and a second row"); await sleep(400); const a3 = await line(a0.id);
        check(a2.sees && a2.mine && a3.sees && a3.mine, `${w}x${h}: … also while it is typed in`, { a2, a3 });
        const v = await S.ev(() => { const x = document.querySelector("#ed-lines"); x.scrollTop = x.scrollHeight; return document.querySelector("#ms-tr").value; }); await sleep(300); const c1 = await look(S);
        check(c1.shown && c1.go && v === "typed words", `${w}x${h}: … and the card is where it was, under the list, with its words`, { v, c1 });
        await S.ctx.close();
      }
    }
    // ---- Add: the new line comes into the list above the card while the answer is still to come
    if (!ONLY || /keep/.test(ONLY)) {
      const S = await open({ w: 1440, h: 900 }); await made(S); S.hold = 8000;
      await draw(S, [0.1, 0.1, 0.4, 0.2]); await sleep(400); await S.page.fill("#ms-tr", "a line while it waits"); const n = await S.ev(() => mgCur().units.length);
      await S.page.click("#ms-add-go"); await sleep(1200); await S.ev(() => mgOpen(MG.job.id, true)); await sleep(400);
      const w = await look(S), m = await S.ev(() => mgCur().units.length); await shot(S, "46_adding");
      check(m === n + 1 && w.shown && w.head && w.noteSeen && w.note === await S.ev(() => ms("card.busy")), "Add: its line is in the list already, the answer not yet: the card with its note is still in sight", { n, m, w });
      await S.page.waitForFunction(() => !document.querySelector("#ms-card"), null, { timeout: 30000 }).catch(() => {}); await S.ctx.close();
    }
    // ---- Add is on its way and somebody types in a line meanwhile: the answer takes neither the line nor the list from them
    if (!ONLY || /keep/.test(ONLY)) {
      for (const [name, o] of [["Lines open", { w: 1440, h: 900 }], ["Lines folded by hand before the card", { w: 1440, h: 900, lines: "fold" }], ["Side by side, Lines folded by itself", { w: 1440, h: 900, view: "side" }]]) {
        const S = await open(o); await made(S); S.hold = 2500; await draw(S, [0.1, 0.1, 0.4, 0.2]); await sleep(400); await S.page.fill("#ms-tr", "a line while another is typed: " + name);   // (the same words in the same box would add nothing)
        const n = await S.ev(() => mgCur().units.length); await S.page.click("#ms-add-go"); await sleep(300);
        // (the uppermost line wholly in sight in the list)
        const id = await S.ev(() => { const col = document.querySelector("#ed-lines").getBoundingClientRect(), top = col.top + (document.querySelector("#ed-lines .ln-dhead")?.offsetHeight || 0);
          return [...document.querySelectorAll("#mg-units .mg-unit")].find((u) => u.getBoundingClientRect().top >= top)?.dataset.u; });
        const at = () => S.ev((x) => { const t = document.querySelector(`#mg-units textarea[data-tr="${x}"]`), c = document.querySelector("#ed-lines"), r = t.getBoundingClientRect(), b = c.getBoundingClientRect();
          return { mine: document.activeElement === t, sees: t.getClientRects().length > 0 && r.top >= b.top + (c.querySelector(".ln-dhead")?.offsetHeight || 0) - 1 && r.bottom <= b.bottom - (document.querySelector("#ed-foot")?.offsetHeight || 0) + 1,
            y: Math.round(r.top), top: Math.round(c.scrollTop), folded: document.querySelector("#ed").classList.contains("ed-folded"), sel: t.closest(".mg-unit").classList.contains("sel"), v: t.value.slice(-5), n: mgCur().units.length }; }, id);
        await S.page.click(`#mg-units textarea[data-tr="${id}"]`); await S.page.keyboard.press("End"); await S.page.keyboard.type(" more"); await sleep(200); const a = await at();
        await S.page.waitForFunction(() => !document.querySelector("#ms-card"), null, { timeout: 30000 }).catch(() => {}); await sleep(700); const b = await at(); await shot(S, "48_typed_" + name.split(/[ ,]/)[0]);
        await S.page.keyboard.type("!"); const c = await at();
        check(a.mine && a.sees && b.mine && b.sees && b.sel && !b.folded && b.n === n + 1 && c.v === "more!", `${name}: Add is answered while a line is typed in: the line keeps the keyboard and its place in sight`, { n, a, b, c });
        await S.ctx.close();
      }
    }
    // ---- the same on a phone: the box's card closed by hand, a line's card open and typed in, in the middle of its words
    if (!ONLY || /keep/.test(ONLY)) {
      const S = await open({ w: 390, h: 844, touch: true }); await made(S); S.hold = 2000; await draw(S, [0.1, 0.1, 0.4, 0.2], "tr", true); await sleep(400); await S.page.fill("#ms-tr", "a line while a phone's card is typed in");
      const n = await S.ev(() => mgCur().units.length), q = "#rd-card-body textarea[data-tr]"; await S.page.click("#ms-add-go"); await sleep(150); await S.page.click("#ms-cancel");
      const id = await S.ev(() => { edPick(mgCur().units[0].id, { open: true }); return mgCur().units[0].id; }); await S.page.click(q);
      const was = await S.ev(([s, c]) => { const t = document.querySelector(s); t.setSelectionRange(c, c); window.zzT = t; return t.value; }, [q, 3]), more = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKL";
      await S.page.keyboard.type(more, { delay: 60 }); await sleep(500);
      const e = await S.ev(([s, x]) => { const t = document.querySelector(s); return { v: t?.value, row: document.querySelector(`#mg-units textarea[data-tr="${x}"]`).value, mine: document.activeElement === t, same: t === window.zzT, line: RD.line, n: mgCur().units.length }; }, [q, id]);
      check(e.n === n + 1 && e.v === was.slice(0, 3) + more + was.slice(3) && e.row === e.v && e.mine && e.same && e.line === id, "a phone: Add is answered while a line's card is typed in: the card and the keyboard stay, every letter is in its place", { n, was, e });
      await S.ctx.close();
    }
    // ---- the page's own place: at its end, fit to width, the column folded by hand
    if (!ONLY || /keep/.test(ONLY)) {
      const S = await open({ w: 1366, h: 768, fit: "width", lines: "fold" }), pa = (f, x) => S.ev(f, x); await made(S);
      const place = () => pa(() => { const p = document.querySelector("#ed-page"); return [Math.round(p.scrollTop), Math.round(p.scrollHeight - p.clientHeight)]; });
      for (const [name, part] of [["its end", 1], ["near its end", 0.8], ["its middle", 0.5], ["its top", 0]]) {
        await pa((k) => { const p = document.querySelector("#ed-page"); p.scrollTop = (p.scrollHeight - p.clientHeight) * k; }, part); await sleep(200); const a = await place();
        // (a box in the part of the page that is on the screen)
        const at = await pa(() => { const p = document.querySelector("#ed-page").getBoundingClientRect(), i = document.querySelector("#mg-stage .mg-tr img").getBoundingClientRect(), y = (p.top + p.height * 0.5 - i.top) / i.height; return [0.3, y - 0.03, 0.5, y + 0.03]; });
        await draw(S, at); const c = await look(S); await S.page.keyboard.press("Escape"); await sleep(700); const b = await place();
        check(a[1] > 100 && c.shown && Math.abs(a[0] - b[0]) <= 1, `the page at ${name}, a box drawn, Esc: the page stands where it stood`, { a, b, at });
      }
      await pa(() => { const p = document.querySelector("#ed-page"); p.scrollTop = p.scrollHeight; }); await sleep(200);
      const end = await place(); await draw(S, [0.3, 0.8, 0.5, 0.86]); await pa(() => { document.querySelector("#ed-page").scrollTop = 40; }); await sleep(300); await S.page.keyboard.press("Escape"); await sleep(700); const b = await place();
      check(b[0] < end[0] - 100, "… scrolled by hand meanwhile: it does not jump back", { end, b });
      await S.ctx.close();
    }
    // ---- a line is chosen, its bar over the page: + Text box takes the bar away at once, a box can begin under it
    if (!ONLY || /keep/.test(ONLY)) {
      for (const [name, o] of [["desk", { w: 1440, h: 900 }], ["phone", { w: 390, h: 844, touch: true }]]) {
        const S = await open(o), bar = () => S.ev(() => { const b = document.querySelector("#ed-bb"), r = b?.getClientRects().length && b.getBoundingClientRect(); return r ? [r.left, r.top, r.width, r.height] : null; });
        await S.ev(() => { const u = mgCur().units[0].id; rdPick(u); }); await sleep(500); let on = await bar(); for (let k = 0; k < 40 && !on; k++) { await sleep(200); on = await bar(); }
        const off = await S.ev(() => { document.querySelector("#ms-add").click(); const b = document.querySelector("#ed-bb"); return !b.getClientRects().length; });
        check(on && off, `${name}: the chosen line's bar goes as soon as a box is to be drawn`, { on, off });
        const again = await S.ev(() => { document.querySelector("#ms-add").click(); return !!document.querySelector("#ed-bb").getClientRects().length; });
        check(again, `${name}: … and is back when no box is drawn after all`, again);
        await S.ctx.close();
      }
    }
    // ---- a page or a project deleted meanwhile keeps no card (the browser would ask before closing, for words nobody can see)
    if (!ONLY || /keep/.test(ONLY)) {
      const S = await open({ w: 1440, h: 900 }); await made(S);
      await draw(S, [0.1, 0.1, 0.4, 0.2]); await sleep(400); await S.page.fill("#ms-tr", "typed, then away"); await turn(S, 1);
      const kept = await S.ev(() => msState.away.length);
      const left = await S.ev(() => { const was = MG.job.pages, cur = mgCur(); MG.job.pages = was.filter((p) => p.name !== was[0].name); MG.page = MG.job.pages.indexOf(cur); mgRender(); const n = msState.away.length; MG.job.pages = was; MG.page = was.indexOf(cur); mgRender(); return n; });
      check(kept === 1 && left === 0, "a page deleted while its card is away: the card is gone with it", { kept, left });
      const p2 = await S.ev(() => { const x = { card: Object.assign(document.createElement("div"), { innerHTML: "<textarea>words</textarea>" }), box: [1, 1, 20, 20], flag: null, cur: null }; x.card.dataset.typed = "1";
        msState.away.push({ ...x, at: { job: "20990101-000000_gone", page: "001" } }, { ...x, at: { job: MG.job.id, page: MG.job.pages[0].name } }); mgRender();
        const ask = new Event("beforeunload", { cancelable: true }); const n = msState.away.map((a) => a.at.job === MG.job.id); msState.away = msState.away.filter((a) => a.at.job !== MG.job.id); dispatchEvent(ask); msState.away = []; return { n, asks: ask.defaultPrevented }; });
      check(J(p2.n) === "[true]" && !p2.asks, "… a deleted project's too; the card of a page that is there stays", p2);
      await S.ctx.close();
    }
    // ---- a page hidden while its card holds typed words: they are back when the page is shown again
    if (!ONLY || /keep/.test(ONLY)) {
      const S = await open({ w: 1440, h: 900 }); await made(S); const name = await S.ev(() => mgCur().name);
      await draw(S, [0.1, 0.1, 0.4, 0.2]); await sleep(400); await S.page.fill("#ms-tr", "typed, then hidden"); await turn(S, 1);
      await S.ev((x) => mgPageAct(x, "hide"), name); await sleep(600);
      const hid = await S.ev((x) => ({ gone: !MG.job.pages.some((p) => p.name === x), card: !!document.querySelector("#ms-card"), away: msState.away.length }), name);
      await S.ev((x) => mgPageAct(x, "show"), name); await sleep(600);
      await S.ev((x) => { const i = MG.job.pages.findIndex((p) => p.name === x); if (i !== MG.page) mgGo(i - MG.page); }, name); await sleep(600); const s = await look(S);
      check(hid.gone && !hid.card && hid.away === 1 && s.card && s.words[1] === "typed, then hidden", "a page hidden while its card holds typed words: shown again, the card is back with them", { hid, s });
      await S.ctx.close();
    }
    // ---- the page turned over the open card: the card goes with its page and comes back with it, with its words
    if (!ONLY || /turn/.test(ONLY)) {
      for (const [name, o, at, fig] of [["desk, Side by side", { w: 1440, h: 900, view: "side" }, [0.1, 0.3, 0.4, 0.4], "orig"], ["desk, Fit to width", { w: 1366, h: 768, fit: "width" }, [0.1, 0.6, 0.4, 0.66], "tr"],
        ["phone upright", { w: 390, h: 844, touch: true }, [0.2, 0.5, 0.7, 0.6], "tr"], ["phone sideways", { w: 844, h: 390, touch: true }, [0.3, 0.5, 0.6, 0.56], "tr"]]) {
        const S = await open(o); await made(S); const a = await look(S), pg = await S.ev(() => MG.job.pages.map((x) => x.name));
        await draw(S, at, fig, o.touch); await sleep(500); await idle(S); const w0 = await words(S); await put(S, "#ms-tr", "typed on the first page");
        await turn(S, 1); const w1 = await words(S), l1 = await look(S); await shot(S, `70_${o.w}_away`);
        check(w0.src === "read" && w1.page === 1 && !w1.card && !w1.rect && l1.folded === a.folded && l1.pw === a.pw, `${name}, the page turned: the card and its box go with their page, Lines is as it was`, { w0, w1, a, l1 });
        await draw(S, at, fig, o.touch); await sleep(500); await idle(S); await put(S, "#ms-tr", "typed on the second");
        await turn(S, -1); const w2 = await words(S), s2 = await look(S); await shot(S, `70_${o.w}_back`);
        check(w2.page === 0 && w2.src === "read" && w2.tr === "typed on the first page" && s2.shown && s2.head && s2.src && boxOk(s2), `${name}, turned back: the card is there again with its words, in sight, its box too`, { w2, s2 });
        const n = await S.ev(() => mgCur().units.length); await press(S, "#ms-add-go"); await S.page.waitForFunction((m) => mgCur().units.length === m + 1 && !document.querySelector("#ms-card"), n, { timeout: 30000 }).catch(() => {}); await sleep(300);
        const w3 = await words(S), gone = await S.ev(() => mgCur().units.length); await turn(S, 1); const w4 = await words(S), s4 = await look(S);
        check(S.adds.length === 1 && S.adds[0][0] === pg[0] && S.adds[0][2] === "typed on the first page" && gone === n + 1 && !w3.card && w4.tr === "typed on the second" && s4.shown && s4.head, `${name}: Add adds it to its own page; the other page's card is there when that one is shown`, { adds: S.adds, w3, w4, s4 });
        await S.ev(() => msCardCancel()); await sleep(200); await turn(S, -1); check(!(await words(S)).card, `${name}: a card cancelled does not come back`, await words(S));
        await S.ctx.close();
      }
      {
        // turned while the box is read, while Add is on its way, and an Add that fails meanwhile
        const S = await open({ w: 1440, h: 900, view: "side" }); await made(S, 700);
        await draw(S, [0.1, 0.3, 0.4, 0.4], "orig"); await turn(S, 1); await sleep(1800); await turn(S, -1); await idle(S); const w0 = await words(S);
        check(w0.src === "read" && w0.tr === "read too" && !w0.busy && w0.note === "", "turned while the box is read: what was read stands in the card when the page is back", w0);
        S.hold = 1500; await put(S, "#ms-tr", "added while away"); await press(S, "#ms-add-go"); await turn(S, 1); const w1 = await words(S);
        await S.page.waitForFunction(() => document.querySelector("#toast").textContent, null, { timeout: 15000 }).catch(() => {}); const w2 = await words(S); await turn(S, -1); const w3 = await words(S), id = await S.ev(() => mgCur().units.find((u) => u.tr === "added while away")?.id);
        check(!w1.card && id != null && w2.toast.includes(await S.ev((k) => rdW("added", { n: k }), id)) && !w2.toast.includes(await S.ev(() => ms("card.addedLeft"))) && !w3.card, "turned while Add is on its way: it is said that the line was added, and no card comes back", { w1, w2, w3, id });
        S.fail = 1; await S.ev(() => { document.querySelector("#toast").innerHTML = ""; }); await draw(S, [0.1, 0.3, 0.4, 0.4], "orig"); await sleep(1700); await put(S, "#ms-tr", "refused while away"); await press(S, "#ms-add-go"); await turn(S, 1);
        await S.page.waitForFunction(() => document.querySelector("#toast").textContent, null, { timeout: 15000 }).catch(() => {}); const w4 = await words(S); await turn(S, -1); const w5 = await words(S);
        check(/made-up failure/.test(w4.toast) && w5.tr === "refused while away" && /made-up failure/.test(w5.note) && w5.off === false, "an Add that fails while its page is away: said at once, and the card is back with its words and the reason", { w4, w5 });
        // Edit mode closed on another page: the typed words wait there as well; a card with nothing typed is gone
        await turn(S, 1); await draw(S, [0.1, 0.3, 0.4, 0.4], "orig"); await sleep(1700); await turn(S, 1); await S.ev(() => edClose()); await sleep(300); await S.ev(() => edOpen()); await sleep(300);
        const w6 = await words(S); await turn(S, -1); const w7 = await words(S); await turn(S, -1); const w8 = await words(S);
        check(!w6.card && !w7.card && w8.tr === "refused while away", "Edit mode closed on another page and opened again: the card with typed words is on its page, the one without is gone", { w6, w7, w8 });
        // the window closed or loaded again: asked first while typed words wait, the card in sight or away; not for a card with nothing typed
        const asks = () => S.ev(() => { const e = new Event("beforeunload", { cancelable: true }); window.dispatchEvent(e); return e.defaultPrevented; });
        const u0 = await asks(); await turn(S, 1); const u1 = await asks(), w10 = await words(S); await turn(S, -1);
        const kept = await S.ev(() => { const c = document.querySelector("#ms-card"), was = c.dataset.typed; delete c.dataset.typed; const e = new Event("beforeunload", { cancelable: true }); window.dispatchEvent(e); c.dataset.typed = was; return e.defaultPrevented; });
        check(u0 && u1 && !w10.card && !kept, "the window closed with typed words in a card: asked first, the card in sight or away; nothing typed: not asked", { u0, u1, w10, kept });
        // + Text box taken on another page: the card that comes back ends it
        await turn(S, 1); await S.page.click("#ms-add"); await turn(S, -1); const w9 = await words(S), adding = await S.ev(() => MS.adding); check(w9.tr === "refused while away" && !adding, "+ Text box taken, then back to the page with the card: the card, and no box is being drawn", { w9, adding });
        await S.ctx.close();
      }
    }
    // ---- a run has the project: Add is grey with the reason that stands beside Apply, nothing is asked, the words stay
    if (!ONLY || /run/.test(ONLY)) {
      for (const [name, o, at, fig] of [["desk, Side by side", { w: 1440, h: 900, view: "side" }, [0.1, 0.3, 0.4, 0.4], "orig"], ["a low desk window", { w: 1366, h: 560 }, [0.1, 0.1, 0.4, 0.2], "tr"], ["phone upright, small", { w: 320, h: 568, touch: true }, [0.2, 0.5, 0.7, 0.6], "tr"]]) {
        const S = await open(o); await made(S); let as = null;
        await S.page.route((u) => u.pathname === `/api/projects/${encodeURIComponent(jid)}`, async (r) => { const x = await r.fetch(), d = await x.json().catch(() => null); if (d && as) Object.assign(d, as); await (d ? r.fulfill({ response: x, json: d }) : r.fulfill({ response: x })).catch(() => {}); });
        const state = async (x) => { as = x; await S.ev(() => mgRefresh()); await sleep(250); };
        const calm = async (ms) => { await sleep(ms); await S.page.waitForFunction(() => !document.querySelector("#ms-card.ms-busy"), null, { timeout: 10000 }).catch(() => {}); };   // (the box is read)
        const full = await S.ev(() => t("looks.anywayWait")), bad = await S.ev(() => ms("card.readFailed")), seen = () => S.ev(() => { const e = document.querySelector("#ms-why"), r = e?.getBoundingClientRect(); if (!r?.height) return false; const x = document.elementFromPoint(r.left + 6, r.top + r.height / 2); return x === e; });
        await state({ state: "translating", progress: { step: 1, of: 3 }, work: { pct: 33, readable: false } }); await draw(S, at, fig, o.touch); await sleep(500);
        const w0 = await words(S), v0 = await seen(), k0 = await look(S), l0 = await S.ev(() => mgStatusLine(MG.job, true)); await shot(S, `80_${o.w}_run`);
        check(w0.off && w0.why.includes(full) && w0.why.includes(l0) && /33\s?%/.test(w0.why) && !/\d\/\d/.test(w0.why) && w0.note === "" && v0 && k0.head && k0.src && !k0.laps && !S.page.asked.length, `${name}, a run has the project: the card says so in sight, Add is grey, nothing is asked for in vain`, { w0, v0, k0, l0, asked: S.page.asked });
        await put(S, "#ms-src", "typed"); await put(S, "#ms-tr", "typed too"); await S.ev(() => msCardAdd()); await state({ state: "translating", progress: { step: 2, of: 3 }, work: { pct: 66, readable: false } }); const w1 = await words(S);
        check(!S.adds.length && w1.off && /66\s?%/.test(w1.why) && w1.src === "typed" && w1.tr === "typed too", `${name}: the reason follows the run, no Add goes out, the typed words stay`, { w1, adds: S.adds });
        await state(null); await calm(500); const w2 = await words(S); await shot(S, `80_${o.w}_ended`);
        check(!w2.off && !w2.why && w2.src === "typed" && w2.tr === "typed too" && w2.note === "", `${name}, the run has ended: Add can be pressed, the typed words are there`, w2);
        const n = await S.ev(() => mgCur().units.length); await press(S, "#ms-add-go"); await S.page.waitForFunction((m) => mgCur().units.length === m + 1 && !document.querySelector("#ms-card"), n, { timeout: 30000 }).catch(() => {}); check(S.adds.length === 1 && S.adds[0][2] === "typed too", `${name}: ... and adds the box`, S.adds);
        // nothing typed: read when the run has ended
        await state({ state: "reading", progress: { step: 1, of: 3 } }); S.page.asked = []; await draw(S, at, fig, o.touch); await sleep(300); const q0 = S.page.asked.length; await state(null); await sleep(700); await S.page.waitForFunction(() => !document.querySelector("#ms-card.ms-busy") && !!document.querySelector("#ms-src")?.value, null, { timeout: 10000 }).catch(() => {}); const w3 = await words(S);
        check(q0 === 0 && w3.src === "read" && w3.tr === "read too" && !w3.off && !w3.why, `${name}, nothing typed: the box is read when the run has ended`, { q0, w3 });
        // the run begins over the open card; it ends while the card's page is away
        await state({ state: "translating", progress: { step: 1, of: 3 } }); const w4 = await words(S); await turn(S, 1); await state(null); await turn(S, -1); const w5 = await words(S);
        check(w4.off && w4.why && w4.src === "read" && !w5.off && !w5.why && w5.src === "read", `${name}: a run that begins over the open card and ends while its page is away`, { w4, w5 });
        // only in the queue: your own PC still takes the box
        await state({ state: "queued", progress: null }); const w6 = await words(S); check(!w6.off && !w6.why, `${name}: a project that only waits in the queue takes the box`, w6);
        await state(null); await S.ev(() => msCardCancel());
        // the server knows of the run before the page does
        S.busy = "made-up: busy now"; await draw(S, at, fig, o.touch); await calm(500); const w7 = await words(S), q7 = S.page.asked.length; S.busy = ""; await state({ state: "translating", progress: { step: 3, of: 3 } }); const w8 = await words(S); await state(null); await calm(600); const w9 = await words(S);
        check(w7.note === "made-up: busy now" && w7.note !== bad && w8.off && w8.why && w8.note === "" && w9.src === "read" && !w9.off, `${name}, the reading refused because of a run: the reason is said, never "Add still works", and the box is read afterwards`, { w7, q7, w8, w9 });
        await S.ctx.close();
      }
    }
    // ---- all 15 languages: the narrowest phone, beside two pages, a phone held sideways; light and dark
    if (!ONLY || /lang/.test(ONLY)) {
      for (const [name, o, at, fig] of [["phone 320 px", { w: 320, h: 568, touch: true, dark: true }, [0.2, 0.86, 0.7, 0.96], "tr"], ["desk, Side by side", { w: 1280, h: 800, view: "side", dark: true }, [0.1, 0.12, 0.35, 0.2], "orig"],
        ["phone sideways", { w: 667, h: 340, touch: true }, [0.3, 0.5, 0.6, 0.56], "tr"]]) {
        const S = await open(o), bad = [], langs = new Set(); S.page.slow = 1500;
        for (const l of await S.ev(() => [...document.querySelectorAll("#ui-lang option")].map((x) => x.value))) {
          // (its words may still have to be loaded; one frame after they are there the tools' rail has their width, and the page its own)
          langs.add(l); await S.ev(async (x) => { setUiLang(x); if (i18nPackNeeded(x)) await i18nLoadPack(x); for (let i = 0; i < 2; i++) await new Promise((r) => requestAnimationFrame(r)); }, l); await sleep(250);
          const a = await look(S); await draw(S, at, fig, o.touch); const c = await look(S), say = await S.ev(() => ms("card.reading"));
          const wide = await S.ev(() => { const k = document.querySelector("#ms-card"), r = k.getBoundingClientRect(); return [...k.querySelectorAll("*")].filter((e) => { const x = e.getBoundingClientRect(); return x.width && (x.right > r.right + 1 || x.left < r.left - 1); }).map((e) => e.id || e.className); });
          if (["en", "de", "ja"].includes(l)) await shot(S, `50_${o.w}_${l}`);
          // (a run begins: its state and what to wait for, whole)
          const run = await S.ev(() => { const was = [MG.job.state, MG.job.progress]; Object.assign(MG.job, { state: "translating", progress: { step: 9, of: 11 } }); lnApplySet(); const w = document.querySelector("#ms-why"); return { was, why: w ? w.hidden ? "" : w.textContent : null, full: t("looks.anywayWait") }; }), r = await look(S);
          if (["en", "de", "ja"].includes(l)) await shot(S, `51_${o.w}_${l}`);
          await S.ev(([st, pr]) => { Object.assign(MG.job, { state: st, progress: pr }); lnApplySet(); }, run.was);
          await S.page.keyboard.press("Escape"); await sleep(200); const e = await look(S);
          if (!(c.shown && c.head && c.src && c.note === say && c.noteSeen && boxOk(c) && !wide.length && !c.laps && back(a, e) && run.why?.includes(run.full) && r.head && !r.laps)) bad.push([l, c, wide, a, e, run, r]);
        }
        check(langs.size === 15 && !bad.length, `${name}, 15 languages: the card in sight with what it is doing (a run's reason too), the box beside it, nothing cut or over another line, Esc gives the lines back`, bad.slice(0, 2));
        await S.ctx.close();
      }
    }
    // ---- a phone's keyboard up (45 % of the height) while the box is read and typed in (the low desk layout of a phone held
    //      sideways keeps its size, the browser moves its view to the field: the note and the field fit into what is left)
    if (!ONLY || /keyboard/.test(ONLY)) {
      for (const [w, h] of [[390, 844], [320, 568], [844, 390]]) {
        const S = await open({ w, h, touch: true }); S.page.slow = 2500;
        await draw(S, [0.2, 0.5, 0.6, 0.56], "tr", true);
        const from = await S.ev(async (v) => {
          const T = Object.assign(new EventTarget(), { height: v, width: innerWidth, offsetTop: innerHeight - v, offsetLeft: 0, scale: 1 });
          Object.defineProperty(window, "visualViewport", { value: T, configurable: true });
          document.querySelector("#ms-src").focus({ preventScroll: true }); edVv(); edBar(); window.dispatchEvent(new Event("resize"));
          await new Promise((r) => setTimeout(r, 500)); return innerHeight - v;
        }, Math.round(h * 0.55));
        const s = await look(S), y = await S.ev(() => ["#ms-card-head", "#ms-note", "#ms-src"].map((q) => Math.round(document.querySelector(q).getBoundingClientRect().top)).concat(Math.round(document.querySelector("#ms-src").getBoundingClientRect().bottom))); await shot(S, `60_keyboard_${w}`);
        check(s.head && s.noteSeen && s.note === READ && s.src && (s.ph ? y.every((t) => t >= from) : y[3] - y[1] <= h - from), `${w} x ${h}, the keyboard up: the card's head, "${READ}" and the field are in sight`, { s, y, from });
        await S.ctx.close();
      }
    }
    check(!errors.length, "no page error", errors);
  } catch (e) { fails.push("stopped: " + e.message); log("FAIL: stopped:", (e.stack || e.message).slice(0, 900));
    // (Playwright says "because of a navigation" of any trouble of the browser's own, as a promise it threw away)
    log(`the page of this window was asked for ${docs.length} time(s): ${docs.join(", ")}${docs.length > 1 ? "" : " (not loaded again: the browser's own trouble)"}`); } finally {
    await browser.close().catch(() => {}); if (L?.proc) L.proc.kill();
    log(`RESULT: ${pass} passed, ${fails.length} failed`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
})();

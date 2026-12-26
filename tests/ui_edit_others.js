// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of ✎ Edit mode when something else happens to the page meanwhile: the screen, the saved page and what was typed
// must never tell different things. The local app (tests/ui_find.js localProject: the real server with the stand-in worker, no
// model, no GPU, three made-up pages), under the site's Content-Security-Policy.
// Checked: 💾 Apply sends only what was changed here, so an agent's or another tab's change of another line, or of another
// field of the same line, stays; that change shows in the list while something here is unsaved, with what was typed over it;
// a line typed while an undo is on its way stays, unsaved; a page turned meanwhile keeps its own typing; a Korean syllable begun before an
// Apply's answer is finished as one syllable, in its field; Esc and Enter of a candidate list are the keyboard's (a line's
// field, the + Text box card); a change taken back by hand leaves nothing to apply and nothing to ask at Close; Esc asks before
// it drops text typed into the + Text box card, and the answer of an Add leaves the next box's card alone; long, empty, two-row, emoji and right-to-left texts are saved and shown the same;
// two tabs; a double click on Apply sends one edit; a read of the project that is answered late changes nothing.
// Usage: node tests/ui_edit_others.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app)
"use strict";
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, sleep, log } = require("./ui_find.js");

let pass = 0; const fails = [];
const J = (x) => JSON.stringify(x);
const check = (ok, msg, more) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg, more === undefined ? "" : J(more).slice(0, 500)); } };

(async () => {
  const browser = await chromium.launch();
  let L = null;
  try {
    L = await localProject(browser, "ui_edit_others");
    if (!L) { log("SKIP: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); process.exit(0); }
    const { ctx, page, ev, BASE, jid, dialogs } = L;
    const cdp = browser.browserType().name() === "chromium" ? await ctx.newCDPSession(page) : null;   // (composed text: Chromium only)
    const F = (id, a = "tr") => `#mg-units textarea[data-${a}="${id}"]`;
    const val = (id) => ev((s) => document.querySelector(s)?.value, F(id));
    const unit = (id, k = 0) => ev(async ([j, i, n]) => (await api("/api/projects/" + j)).pages[n].units.find((u) => u.id === i), [jid, id, k]);
    const calm = async () => { await page.waitForFunction(() => !MG.applyRun && !HI.busy && MG.job.state === "done", null, { timeout: 30000 }); await sleep(400); };
    const apply = async () => { await page.click("#mg-apply"); await calm(); };
    // another writer: an agent (or another tab) through the server's own route
    const other = (units, who = "agent") => ev(async ([j, u, w]) => (await fetch("/api/projects/" + j + "/edit", { method: "POST", headers: { "Content-Type": "application/json", "X-Willtoon-Who": w },
      body: JSON.stringify({ page: MG.job.pages[0].name, units: u }) })).status, [jid, units, who]);
    const open = async () => { await ev(async (j) => { MG.dirty.clear(); MG.page = 0; await mgOpen(j, MG.job?.id === j); if (!edOn()) edOpen(); }, jid); await sleep(400); };
    const [a, b] = await ev(() => MG.job.pages[0].units.map((u) => u.id));

    // ---- another writer's change of another line, then of another field of the same line
    await open();
    await page.fill(F(a), "typed here");
    const st = await other([{ id: b, tr: "by the agent" }]);
    await page.waitForFunction(([s, v]) => document.querySelector(s)?.value === v, [F(b), "by the agent"], { timeout: 8000 }).catch(() => {});
    const seen = { b: await val(b), a: await val(a), dirty: await ev(() => MG.dirty.size) };
    check(st === 200 && seen.b === "by the agent" && seen.a === "typed here" && seen.dirty === 1, "another writer's line shows in the list while a line here is unsaved, and the typed one stays", seen);
    const sent = page.waitForRequest((r) => r.method() === "POST" && /\/edit$/.test(r.url()));
    await page.click("#mg-apply"); const body = JSON.parse((await sent).postData()); await calm();
    check(body.units.every((u) => J(Object.keys(u)) === (u.id === a ? '["id","tr"]' : '["id"]')), "Apply sends the changed field of the changed line, of the other lines their number only", body);
    check((await unit(a)).tr === "typed here" && (await unit(b)).tr === "by the agent", "both changes are saved");
    // (not shown yet, because the list has not been read again: Apply must not take it back all the same)
    await ev(() => { window.__fetch = window.mgRefresh; mgRefresh = async () => {}; });
    await page.fill(F(a), "typed here 2"); await other([{ id: b, tr: "by the agent 2" }, { id: a, scale: 1.4 }]);
    await apply();
    await ev(() => { mgRefresh = window.__fetch; });
    const u1 = await unit(a), u2 = await unit(b);
    check(u1.tr === "typed here 2" && u1.scale === 1.4 && u2.tr === "by the agent 2", "a change not seen here yet (another line, this line's letter size) is not taken back by Apply", { a: u1.tr, scale: u1.scale, b: u2.tr });
    await other([{ id: a, scale: 0 }], "user");

    // ---- typing while an undo is on its way; the page turned meanwhile
    await open(); await page.fill(F(a), "to undo"); await apply();
    const slow = (re, ms) => ctx.route(re, async (r) => { const x = await r.fetch(); await sleep(ms); await r.fulfill({ response: x }); });
    const UNDO = /\/history\/[^/]+\/undo$/, EDIT = /\/api\/projects\/[^/]+\/edit$/;
    await slow(UNDO, 1000);
    await page.click("#hi-undo"); await sleep(250); await page.fill(F(b), "typed during the undo"); await calm();
    const un = { a: await val(a), b: await val(b), dirty: await ev(() => MG.dirty.size), off: await ev(() => document.querySelector("#mg-apply").disabled) };
    check(un.a === "typed here 2" && un.b === "typed during the undo" && un.dirty === 1 && !un.off, "a line typed while an undo is on its way stays, unsaved, over the page the undo brings back", un);
    await open(); await page.fill(F(a), "to undo 2"); await apply();
    await page.click("#hi-undo"); await sleep(200); await ev(() => mgGo(1)); await sleep(200);
    const n2 = await ev(() => MG.job.pages[1].units[0].id);
    await page.fill(F(n2), "typed on page 2"); await calm();
    const tn = { page: await ev(() => MG.page), v: await val(n2), dirty: await ev(() => [...MG.dirty]), a: (await unit(a)).tr };
    check(tn.page === 1 && tn.v === "typed on page 2" && J(tn.dirty) === "[1]" && tn.a === "typed here 2", "a page turned while an undo is on its way: the page stays, its typing too, the undo is made", tn);
    await ctx.unroute(UNDO);

    // ---- composing (Korean, Japanese)
    const key = (s, k) => ev(([q, n]) => { const el = document.querySelector(q), e = new KeyboardEvent("keydown", { key: n, bubbles: true, cancelable: true, isComposing: true, keyCode: 229 }); el.dispatchEvent(e); return { there: document.activeElement === el, taken: e.defaultPrevented }; }, [s, k]);
    if (cdp) {
    await open(); await slow(EDIT, 1500);
    await page.fill(F(a), "slow"); await page.click("#mg-apply"); await sleep(200);
    await page.fill(F(b), ""); await page.click(F(b));
    const ime = (text) => cdp.send("Input.imeSetComposition", { text, selectionStart: text.length, selectionEnd: text.length });
    await ev((s) => { window.__ta = document.querySelector(s); window.__ends = 0; document.addEventListener("compositionend", () => { window.__ends++; }, true); }, F(b));
    await ime("\u3131"); await ime("\uac00");
    await page.waitForFunction(() => !MG.applyRun, null, { timeout: 30000 }); await sleep(500);
    const mid = await ev((s) => ({ same: document.querySelector(s) === window.__ta, ends: window.__ends }), F(b));
    await ime("\uac01"); await cdp.send("Input.insertText", { text: "\uac01" }); await sleep(400);
    const ko = { v: await val(b), a: await val(a), dirty: await ev(() => MG.dirty.size), focus: await ev((s) => document.activeElement === document.querySelector(s), F(b)), saved: (await unit(a)).tr };
    check(mid.same && mid.ends === 0 && ko.v === "\uac01" && ko.focus && ko.dirty === 1 && ko.a === "slow" && ko.saved === "slow",
      "a syllable begun before an Apply's answer is finished as one syllable in its field; the list follows after it", { ...mid, ...ko });
    await ctx.unroute(EDIT);
    await open(); await page.click(F(b)); await ime("\u304b");
    const k1 = await key(F(b), "Escape"); await cdp.send("Input.insertText", { text: "\u304b" });
    check(k1.there && !k1.taken, "Esc of a candidate list stays the keyboard's in a line's field", k1);
    }
    await open();
    await ev(() => { MS.box = [100, 700, 300, 800]; msWireEsc(); msCardOpen("add"); }); await sleep(500);
    await page.fill("#ms-src", "x"); await page.fill("#ms-tr", "typed by hand"); await page.focus("#ms-tr");
    await key("#ms-tr", "Escape");
    check(await ev(() => document.querySelector("#ms-tr")?.value === "typed by hand"), "… and in the + Text box card, which stays open");
    const nd = dialogs.length; await page.keyboard.press("Escape"); await sleep(200);
    check(dialogs.length === nd + 1 && await ev(() => !document.querySelector("#ms-card")), "Esc asks before it drops text typed into the card (yes: closed)", dialogs.slice(nd));
    await ev(() => { MS.box = [100, 700, 300, 800]; msCardOpen("add"); }); await sleep(500); await page.focus("#ms-tr"); await page.keyboard.press("Escape"); await sleep(200);
    check(dialogs.length === nd + 1 && await ev(() => !document.querySelector("#ms-card")), "… and nothing for a card with nothing typed", dialogs.slice(nd));

    // ---- + Text box while an Add is on its way
    await open();
    const ADD = /\/addbox$/, card = (box, src, tr) => ev(([b, x, y]) => { MS.box = b; msCardOpen("add"); for (const [q, v] of [["#ms-src", x], ["#ms-tr", y]]) { const el = document.querySelector(q); el.value = v; el.dispatchEvent(new Event("input", { bubbles: true })); } }, [box, src, tr]);
    let bad = false; await ctx.route(ADD, async (r) => { const q = JSON.parse(r.request().postData() || "{}"); if (q.dry || q.look) return r.fallback(); if (bad) { await sleep(700); return r.fulfill({ status: 500, json: { error: "made-up failure" } }); } const x = await r.fetch(); await sleep(1200); return r.fulfill({ response: x }); });
    const n0 = await ev(() => mgCur().units.length);
    await card([100, 700, 300, 800], "x", "first box"); await page.click("#ms-add-go"); await sleep(200);
    await card([400, 700, 600, 800], "y", "second box, being typed");
    await page.waitForFunction((n) => mgCur().units.length === n + 1, n0, { timeout: 30000 }).catch(() => {}); await sleep(300);
    const two2 = await ev(() => ({ n: mgCur().units.length, tr: document.querySelector("#ms-tr")?.value, box: MS.box }));
    check(two2.n === n0 + 1 && two2.tr === "second box, being typed" && J(two2.box) === "[400,700,600,800]", "the answer of an Add leaves the next box's card open, with its words", two2);
    const d0 = dialogs.length; await page.click("#ms-add"); await sleep(150);
    check(dialogs.length === d0 + 1, "+ Text box pressed over a card with typed words asks first", dialogs.slice(d0)); await ev(() => { if (MS.adding) msEndAdd(); });
    bad = true; await card([400, 700, 600, 800], "z", "goes wrong"); await page.click("#ms-add-go"); await sleep(150); await ev(() => { document.querySelector("#toast").innerHTML = ""; msCardCancel(); }); await sleep(1000);
    check(/made-up failure/.test(await ev(() => document.querySelector("#toast").textContent)), "an Add that fails after its card was closed says so");
    await ctx.unroute(ADD);

    // ---- a change taken back by hand is none
    await open();
    const was = await val(a); await page.click(F(a)); await page.keyboard.press("End"); await page.keyboard.type("xy");
    const on = await ev(() => ({ dirty: MG.dirty.size, off: document.querySelector("#mg-apply").disabled }));
    await page.keyboard.press("Backspace"); await page.keyboard.press("Backspace");
    const off = await ev(() => ({ dirty: MG.dirty.size, off: document.querySelector("#mg-apply").disabled, n: document.querySelector("#mg-apply").dataset.n || "" }));
    check(on.dirty === 1 && !on.off && off.dirty === 0 && off.off && !off.n && await val(a) === was, "typed and deleted again: nothing to apply", { on, off });
    await page.click(F(b)); await page.click(`#mg-units input[data-keep="${b}"]`); const k0 = await ev(() => MG.dirty.size); await page.click(`#mg-units input[data-keep="${b}"]`);
    check(k0 === 1 && await ev(() => MG.dirty.size) === 0, "ticked and unticked again: nothing to apply");
    await page.click("#ed-close"); await sleep(300);
    check(await ev(() => !edOn() && !OV.open), "… and Close asks nothing");

    // ---- a read of the project that is answered late (asked before the page changed, or before another project was opened)
    await open();
    let late = 0; const DETAIL = (u) => u.pathname === "/api/projects/" + jid, OTHER = (u) => u.pathname === "/api/projects/zz-other";
    await ctx.route(DETAIL, async (r) => { if (r.request().method() !== "GET" || !late) return r.fallback(); late--; const x = await r.fetch(); await sleep(1500); return r.fulfill({ response: x }); });
    const lateRead = async (between) => { late = 1; await ev(() => { window.__late = mgRefresh(); }); await sleep(300); await between(); await ev(() => window.__late); await sleep(300); };
    await lateRead(async () => { await other([{ id: b, tr: "newer than the late answer" }], "user"); await ev(() => mgOpen(MG.job.id, true)); });
    check(await val(b) === "newer than the late answer", "a read answered late does not bring the page as it was back into the list", await val(b));
    const detail = await ev((j) => api("/api/projects/" + j), jid);
    await ctx.route(OTHER, (r) => r.fulfill({ json: { ...detail, id: "zz-other", title: "ZZ other project" } }));
    await lateRead(() => ev(() => mgOpen("zz-other")));
    const at = await ev(() => MG.job?.id); await ctx.unroute(OTHER); await ctx.unroute(DETAIL);
    check(at === "zz-other", "… nor the project that was open before over the one opened since", at);
    await ev(() => { if (edOn()) edClose({ force: true }); }); await open();

    // ---- 🔍 Find beside Edit mode: a box that is moved and not applied is outlined where it stands; a replace pressed while an
    // Apply is on its way is taken after it, from the lines as they are saved then: a change not applied yet
    await open();
    const lit = await ev((i) => { const p = mgCur(), box = [0.5, 0.6, 0.8, 0.8].map((v, k) => Math.round(v * (k % 2 ? p.h : p.w)));
      frPutBack({ units: [{ id: i, box }] }); fdFlash(i); const e = document.querySelector("#mg-stage .mg-tr .fd-flash");
      const r = { left: parseFloat(e?.style.left), top: parseFloat(e?.style.top), want: [box[0] / p.w * 100, box[1] / p.h * 100] }; fdUnflash(); return r; }, a);
    check(Math.abs(lit.left - lit.want[0]) < 0.1 && Math.abs(lit.top - lit.want[1]) < 0.1, "Find outlines a moved text box where it stands now", lit);
    await open();
    const last = await ev(() => { const k = MG.job.pages.length - 1, u = MG.job.pages[k].units[0]; return { k, id: u.id, tr: u.tr, word: u.tr.split(/\W+/)[0] }; });
    await page.click("#fd-open"); await page.fill("#fd-q", last.word); await page.waitForFunction(() => !FD.timer && FD.res?.total > 0, null, { timeout: 8000 }).catch(() => {});
    if (!(await page.isVisible("#fd-rep"))) await page.click(".fd-repsw");
    await page.fill("#fd-rep", "Naoko"); await page.waitForFunction(() => !FD.timer && FD.plan && FD.rep === "Naoko" && !document.querySelector("#fd-rep-all").disabled, null, { timeout: 8000 }).catch(() => {});
    const order = [], isEdit = (u) => /\/edit$/.test(u);
    const heard = (r) => { if (r.method() === "POST" && !isEdit(r.url())) order.push("replace asked"); }; page.on("request", heard);
    await ctx.route(EDIT, async (r) => { const x = await r.fetch(); await sleep(1500); order.push("applied"); await r.fulfill({ response: x }); });
    await page.fill(F(a), "typed before the replace"); await page.click("#mg-apply"); await sleep(200);
    await page.click("#fd-rep-all"); const early = await ev(() => MG_BACK.size);
    await page.waitForFunction(([k, id]) => /^Naoko/.test(kpLines().pages[k].units.find((u) => u.id === id).tr) && !FD.busy, [last.k, last.id], { timeout: 15000 }).catch(() => {});
    page.off("request", heard); await ctx.unroute(EDIT); await sleep(300);
    const rep = { order, early, a: (await unit(a)).tr, last: await ev(([k, id]) => kpLines().pages[k].units.find((u) => u.id === id).tr, [last.k, last.id]), saved: (await unit(last.id, last.k)).tr };
    check(J(order) === J(["applied"]) && early === 0 && rep.a === "typed before the replace" && rep.last === last.tr.replace(last.word, "Naoko") && rep.saved === last.tr, "Replace pressed during an Apply waits for it, then replaces: a change not applied yet, nothing sent", rep);
    await page.click("#mg-apply"); await page.waitForFunction(() => !MG.applyRun && !MG.dirty.size && MG.job.state === "done", null, { timeout: 30000 }).catch(() => {});
    check((await unit(last.id, last.k)).tr === rep.last, "… and is saved with the next Apply", (await unit(last.id, last.k)).tr);
    await ev(() => fdClose());

    // ---- texts of every kind
    await open();
    await page.fill(F(a), "x".repeat(2001)); await page.click("#mg-apply"); await page.waitForFunction(() => !MG.applyRun); await sleep(300);
    const lg = { v: (await val(a)).length, dirty: await ev(() => MG.dirty.size), saved: (await unit(a)).tr.length, toast: await ev(() => document.querySelector("#toast").textContent) };
    check(lg.v === 2001 && lg.dirty === 1 && lg.saved < 2001 && /2000/.test(lg.toast), "2001 characters: refused, said so, the text stays in its field", lg);
    for (const [n, t, want = t] of [["empty", ""], ["emoji", "Wow \u{1F600}\u{1F44D}\u{1F3FD} ok"], ["right to left", "\u0645\u0631\u062d\u0628\u0627 \u064a\u0627"], ["two rows", "one\ntwo"], ["spaces", "  a  b  ", "a b"], ["markup", "<b>&amp;</b> \"q\" `${1}`"]]) {
      await page.fill(F(a), t); await apply();
      const s = (await unit(a)).tr, v = await val(a);
      check(s === want && v === want && await ev(() => MG.dirty.size) === 0, `${n}: saved and shown ${want === t ? "as typed" : "the same, tidied"}`, { s, v });
    }

    // ---- two tabs, a double click
    const p2 = await ctx.newPage(); await p2.goto(BASE + "/"); await p2.waitForFunction(() => typeof MG !== "undefined" && MG.ready, null, { timeout: 20000 });
    await p2.evaluate(async (j) => { await mgOpen(j); edOpen(); }, jid); await sleep(500);
    await p2.fill(F(b), "from the other tab"); await page.fill(F(a), "from this tab");
    await p2.click("#mg-apply"); await sleep(1500); await apply(); await sleep(1500);
    const two = { a: (await unit(a)).tr, b: (await unit(b)).tr, here: await val(b), there: await p2.evaluate((s) => document.querySelector(s)?.value, F(a)) };
    check(two.a === "from this tab" && two.b === "from the other tab" && two.here === two.b && two.there === two.a, "two tabs, two lines: both are saved, both tabs show both", two);
    await p2.close();
    let posts = 0; page.on("request", (r) => { if (r.method() === "POST" && EDIT.test(r.url())) posts++; });
    await page.fill(F(a), "double"); await page.dblclick("#mg-apply"); await calm();
    check(posts === 1, "a double click on Apply sends one edit", { posts });
    // ---- another line is changed elsewhere while a text box is being dragged: the drag goes on, then both show
    await open(); await ev((i) => edPick(i), a); await sleep(400);
    const fb = await page.locator(`#mg-stage .mg-tr .fr-box[data-k="u:${a}"]`).boundingBox(), mx = fb.x + fb.width / 2, my = fb.y + fb.height / 2;
    await page.mouse.move(mx, my); await page.mouse.down(); await page.mouse.move(mx + 30, my + 20, { steps: 4 });
    await ev(async ([j, i]) => { await postJSON(`/api/projects/${encodeURIComponent(j)}/edit`, { page: mgCur().name, units: [{ id: i, tr: "changed during the drag" }] }); await mgRefresh(); }, [jid, b]);
    await page.mouse.move(mx + 50, my + 30, { steps: 4 }); await page.mouse.up(); await sleep(1700);
    const dg = { to: await ev((i) => window.frApplyFields()?.units?.[i] || null, String(a)), b: await val(b), was: (await unit(a)).box || null };
    check(dg.to && dg.b === "changed during the drag", "another line changed elsewhere during a drag: the box lands where it is let go, the list shows the other line", dg);
    await apply(); check(JSON.stringify((await unit(a)).box) === JSON.stringify(dg.to) && (await unit(b)).tr === "changed during the drag", "... and both are saved", await unit(a));
    // ---- an edit that failed while a box was dragged comes back into its line afterwards, beside what is typed there now
    await open(); await page.fill(F(a), "typed meanwhile");
    await ev(async ([j, i]) => { MG_BACK.set(j + "|" + mgCur().name, { job: j, page: mgCur().name, body: { units: [{ id: i, tr: "sent, and failed" }] } }); await mgRefresh(); }, [jid, b]); await sleep(300);
    const bk = { a: await val(a), b: await val(b), left: await ev(() => MG_BACK.size) };
    check(bk.a === "typed meanwhile" && bk.b === "sent, and failed" && !bk.left, "a failed edit comes back into its line while another line has typed text", bk);
    // ---- the words typed here come from elsewhere too: nothing is left to apply, and an Apply all the same sends nothing
    await open(); await page.fill(F(a), "the same words");
    const on0 = await ev(() => MG.dirty.size && !document.querySelector("#mg-apply").disabled);
    await ev(async ([j, i]) => { await postJSON(`/api/projects/${encodeURIComponent(j)}/edit`, { page: mgCur().name, units: [{ id: i, tr: "the same words" }] }); await mgRefresh(); }, [jid, a]); await sleep(300);
    const eq = await ev(async () => { const off = document.querySelector("#mg-apply").disabled, n = MG.dirty.size, f = window.fetch; let posts = 0; window.fetch = (u, o) => { if (o?.method === "POST") posts++; return f(u, o); };
      try { return { off, n, done: await mgApply(), posts }; } finally { window.fetch = f; } });
    check(on0 && eq.off && !eq.n && eq.done && !eq.posts && await val(a) === "the same words", "the words typed here come from elsewhere too: nothing is left to apply, nothing is sent", eq);
    // ---- the + Text box card: its buttons and its note in sight in a low window; a phone: the chosen box's bar is not on it
    const size = page.viewportSize(); await page.setViewportSize({ width: 1366, height: 640 }); await open(); await ev((i) => edPick(i), a); await sleep(500);
    const see = () => ev(() => { const c = document.querySelector("#ms-card"), col = c.closest("#ed-lines"), q = (s) => document.querySelector(s).getBoundingClientRect(), k = c.getBoundingClientRect(), g = q("#ms-add-go"), n = q("#ms-note"), m = col?.getBoundingClientRect(); return { col: !!col, whole: k.top >= 0 && k.bottom <= innerHeight + 1, go: document.elementFromPoint(g.left + g.width / 2, g.bottom - 3)?.id, note: n.bottom <= (m?.bottom ?? innerHeight) }; });
    await ev(() => { MS.box = [100, 700, 300, 800]; msCardOpen("add"); }); const s0 = await see(); await sleep(1500);
    await ev(() => { document.querySelector("#ms-note").textContent = "A note of two lines or so, which comes when the letters were read and the card has been open for a while already."; }); await sleep(200);
    const s1 = await see(); await ev(() => msCardCancel());
    check(s0.col && s0.whole && s0.go === "ms-add-go" && s1.whole && s1.go === "ms-add-go" && s1.note, "the + Text box card in a window 640 px high: Add and the note are in sight", { s0, s1 });
    await page.setViewportSize({ width: 390, height: 844 }); await sleep(500); await ev((i) => edPick(i), a); await sleep(400);
    const bar = () => ev(() => { const b = document.querySelector("#ed-bb"); return { ph: document.documentElement.classList.contains("ed-phone"), on: !!b && !b.hidden }; });
    const b0 = await bar(); await ev(() => { MS.box = [100, 700, 300, 800]; msCardOpen("add"); }); await sleep(300); const b1 = await bar(); await ev(() => msCardCancel()); await sleep(200); const b2 = await bar();
    check(b0.ph && b0.on && !b1.on && b2.on, "a phone: the chosen box's bar steps aside for the + Text box card and comes back", { b0, b1, b2 });
    await page.setViewportSize(size); await sleep(300); await open();
    await page.fill(F(a), "the field keeps the focus"); await ev(() => document.querySelector("#mg-apply").click()); await calm();
    const foc = await ev((s) => ({ dirty: MG.dirty.size, off: document.querySelector("#mg-apply").disabled, on: document.activeElement === document.querySelector(s), v: document.querySelector(s).value }), F(a));
    check(!foc.dirty && foc.off && foc.on && foc.v === "the field keeps the focus", "Apply while a line's field has the focus: nothing is left to apply, the focus stays there", foc);

    check(!L.errors.length && !L.csp.length, "no page error, no policy report", { errors: L.errors, csp: L.csp });
  } catch (e) { fails.push("stopped: " + e.message); log("FAIL: stopped:", (e.stack || e.message).slice(0, 900)); } finally {
    await browser.close().catch(() => {}); if (L?.proc) L.proc.kill();
    log(`RESULT: ${pass} passed, ${fails.length} failed`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
})();

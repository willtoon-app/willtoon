// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of one 💾 Apply for the changes of several pages (web/collect.js). The local app (tests/ui_find.js
// localProject: the real server with the stand-in worker, no model, no GPU, made-up pages), under the site's Content-Security-Policy.
// Checked: a page is turned without a question and everything changed on it (text, source, size, font, direction, Keep, a
// moved text box, Translate again) is there again on the way back, by the buttons, over a reload of the project, over
// Reader mode; the button says how many pages go; one request holds every page's changed lines, each with the text it was
// changed from, and every line is saved; many pages join the line and are lettered all the same; a line changed elsewhere
// meanwhile is not written over, its page is named and the change stays; an unsaved drawing is asked about alone, the lines
// are kept; a page hidden and shown again in another tab keeps its changes, hiding it here asks and drops them, a deleted page takes them along; a page that this app may not
// translate goes alone; an emptied source line is said on its page; a failure keeps everything; while an Apply is on its way
// pages turn at once: what was sent is shown as sent, what is typed on another page stays under the hand when the answer
// comes, one that failed (the project read or not, another one open) brings the changes back, their page named, also when
// the pages move meanwhile; so for an
// Apply of several pages; Undo leaves the other pages' changes; Close asks once for all of them, Keep for later brings
// one back; the font of a line lettered by numbers of its own is kept, applied and done with like any other change; a
// deleted project and the end of the session leave nothing; changes kept of a page that is hidden by now are asked about as well before
// another project, a sign-out or a reload ends them, "Throw away" leaves them, and what is typed after the yes to hiding a page stays
// with it; the size of such a line stops where its letters do, in the field as
// on the server, so that it never comes back as not applied; no page error, no CSP violation. The pages move
// (one is hidden, shown or deleted elsewhere): text, moved boxes and strokes stay with their page, and Apply and Undo too;
// the open page itself goes: nothing of it reaches the page in its place, it is said, and it is back with its page.
// Reader mode open meanwhile: the page being read stays, at its place on the screen, under its new number, page by page and as a
// strip; when it goes itself the next one stands there from its top.
// Usage: node tests/ui_collect.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app)
"use strict";
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, REPO, sleep, log } = require("./ui_find.js");

let pass = 0; const fails = [];
const J = (x) => JSON.stringify(x);
const check = (ok, msg, more) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg, more === undefined ? "" : J(more).slice(0, 700)); } };

(async () => {
  const browser = await chromium.launch();
  let L = null;
  try {
    L = await localProject(browser, "ui_collect");
    if (!L) { log("SKIP: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); process.exit(0); }
    const { page, ev, jid, dialogs, posts, errors, csp } = L;
    const W = new vm.Script(fs.readFileSync(path.join(REPO, "web", "lines_i18n.js"), "utf8") + "\n;LINES_I18N").runInNewContext({}).en;
    const put = (s, v) => Object.entries(v).reduce((x, [a, b]) => x.split(`{${a}}`).join(String(b)), s);
    const until = (f, a, ms = 20000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
    const F = (id, a = "tr") => `#mg-units [data-${a}="${id}"]`;
    const val = (id, a = "tr") => ev((s) => { const x = document.querySelector(s); return !x ? null : x.type === "checkbox" ? x.checked : x.value; }, F(id, a));
    const unit = (k, id) => ev(async ([n, i]) => (await api("/api/projects/" + MG.job.id)).pages[n].units.find((u) => u.id === i), [k, id]);
    const kept = () => ev(() => ({ dirty: [...MG.dirty].sort((a, b) => a - b), back: MG_BACK.size, off: document.querySelector("#mg-apply").disabled, count: document.querySelector("#mg-apply").dataset.c || "" }));
    const label = () => ev(() => document.querySelector("#mg-apply").textContent.trim());
    const next = await ev(() => (MG.rtl ? "#mg-prev" : "#mg-next")), prev = next === "#mg-prev" ? "#mg-next" : "#mg-prev";
    const at = (i) => until((k) => MG.page === k && MG.drawn?.page === MG.job.pages[k].name && !!document.querySelector("#mg-units .mg-unit"), i, 8000);
    const go = async (i) => { for (let n = 0; n < 40; n++) { const p = await ev(() => MG.page); if (p === i) break; await page.click(p < i ? next : prev); await at(p < i ? p + 1 : p - 1); }
      if (await ev(() => MG.page) !== i) throw new Error(`page ${i + 1} did not open (box ${await ev(() => OV.open)})`); };
    const calm = async (ms = 60000) => { const ok = await until(() => !MG.applyRun && !HI.busy && MG.job.state === "done", null, ms); await sleep(400); return ok; };
    const apply = async () => { await page.click("#mg-apply"); return calm(); };
    const open = async (id = jid) => { await ev(async (j) => { if (edOn()) { edThrow(); await edClose({ force: true }); } MG.page = 0; mgpSave(mgpUser(), (m) => { delete m[j]; }); await mgOpen(j, MG.job?.id === j); if (!edOn()) edOpen(); }, id); await until(() => edOn()); await at(0); await sleep(300); };
    const toasts = () => ev(() => document.querySelector("#toast").textContent), quiet = () => ev(() => { document.querySelector("#toast").innerHTML = ""; });
    const sent = []; page.on("request", (r) => { if (r.method() === "POST" && /\/api\/projects\/[^/]+\/edits?$/.test(r.url())) { let b = null; try { b = JSON.parse(r.postData()); } catch (e) { b = null; } sent.push({ many: /edits$/.test(r.url()), body: b }); } });
    // another writer (an agent, another tab) through the server's own route
    const other = (k, units) => ev(async ([j, n, u]) => { await postJSON(`/api/projects/${encodeURIComponent(j)}/edit`, { page: MG.job.pages[n].name, units: u }); }, [jid, k, units]);
    await open();
    const ids = await ev(() => MG.job.pages.map((p) => p.units.map((u) => u.id))), [a, b] = ids[0], [c] = ids[1], [d] = ids[2];
    const tr0 = await ev(() => MG.job.pages.map((p) => p.units.map((u) => u.tr)));

    // ---- everything a line can be changed in, the page turned with its button, and back
    await page.fill(F(a), "typed on page 1");
    await page.click(`[data-src-edit="${b}"]`).catch(() => {}); await page.fill(F(b, "src"), "ハナコは どこ ですか");
    await ev(([s, v]) => { const x = document.querySelector(s); x.value = v; x.dispatchEvent(new Event("input", { bubbles: true })); x.dispatchEvent(new Event("change", { bubbles: true })); }, [F(a, "scale"), "140"]);
    const pickOf = async (sel) => ev((s) => { const x = document.querySelector(s); if (!x) return null; const o = [...x.options].find((y) => y.value && y.value !== x.value && !y.disabled); if (!o) return null; x.value = o.value; x.dispatchEvent(new Event("change", { bubbles: true })); return o.value; }, sel);
    const font = await pickOf(F(a, "font")), dir = await pickOf(F(a, "dir"));
    // a text box moved by hand
    await ev((i) => edPick(i), a); await sleep(500);
    const fb = await page.locator(`#mg-stage .mg-tr .fr-box[data-k="u:${a}"]`).boundingBox(), mx = fb.x + fb.width / 2, my = fb.y + fb.height / 2;
    await page.mouse.move(mx, my); await page.mouse.down(); await page.mouse.move(mx + 24, my + 18, { steps: 5 }); await page.mouse.up(); await sleep(300);
    const form = () => ev(() => J2(lnEditUnits(mgCur()))).catch(() => null);
    await ev(() => { window.J2 = (x) => JSON.stringify(x); });
    const was = await form(), n0 = dialogs.length;
    check(!!was && /"tr":"typed on page 1"/.test(was) && /"scale":1\.4/.test(was) && (!font || was.includes(`"font":${J(font)}`)) && /"box":/.test(was) && /"src":"ハナコは どこ ですか"/.test(was) && /"retranslate":true/.test(was),
      "the changes of page 1: text, source line (translated again), size, font, direction, a moved text box", { was, font, dir });
    await page.click(next); const turned = await at(1);
    const t1 = await ev(() => ({ ask: OV.open || "", page: MG.page, dirty: [...MG.dirty] })), k1 = await kept();
    check(turned && !t1.ask && t1.page === 1 && J(t1.dirty) === "[0]" && dialogs.length === n0 && !k1.off && Number(k1.count) >= 2, "the page turns without a question; the button counts the changes kept", { t1, k1 });
    await page.click(prev); await at(0); await sleep(300);
    check(await form() === was, "back again: every one of them is there, as it was", { was, now: await form() });
    // over a new read of the project, and over Reader mode
    await page.click(next); await at(1); await ev(async () => { await mgRefresh(); await mgOpen(MG.job.id, true); }); await go(0); await sleep(300);
    check(await form() === was, "... after the project was read again too", { now: await form() });
    await ev(() => { const x = MG.page; mgrOpen(x); }); await until(() => MGR.open, null, 5000); await ev(() => mgrClose()); await sleep(400);
    await ev(() => { if (!edOn()) edOpen(); }); await sleep(400);
    check(await form() === was && dialogs.length === n0, "... and after a look in Reader mode, no question", { now: await form(), asked: dialogs.slice(n0) });
    // typed back: nothing is left of it
    await ev(() => edThrow()); await sleep(200);
    check(J(await kept()) === J({ dirty: [], back: 0, off: true, count: "" }), "thrown away: nothing is left to apply", await kept());

    // ---- one Apply for three pages: the button says so, one request with `was`, every line saved, the others untouched
    await page.fill(F(a), "one"); await page.click(next); await at(1); await page.fill(F(c), "two"); await page.click(next); await at(2); await page.fill(F(d), "three"); await go(0);
    const says = await label(); sent.length = 0; const nd = dialogs.length;
    const done3 = await apply(), tr1 = await ev(() => MG.job.pages.map((p) => p.units.map((u) => u.tr)));
    check(says === "Apply · 3 pages", `the button says how many pages go ("${says}")`);
    check(done3 && sent.length === 1 && sent[0].many && sent[0].body.what === "edit" && J(sent[0].body.pages.map((p) => p.units.map((u) => [u.id, u.tr, u.was]))) === J([[[a, "one", tr0[0][0]]], [[c, "two", tr0[1][0]]], [[d, "three", tr0[2][0]]]]),
      "one request with the changed lines of the three pages alone, each with the text it was changed from", sent);
    check(J(tr1) === J(tr0.map((l, i) => [["one", "two", "three"][i], ...l.slice(1)])) && dialogs.length === nd && J(await kept()) === J({ dirty: [], back: 0, off: true, count: "" }), "every line is saved, no other line changed, nothing is left to apply", { tr1, k: await kept() });

    // ---- a line changed elsewhere meanwhile: this tab knows it / does not know it yet
    await page.fill(F(a), "mine 1"); await go(1); await page.fill(F(c), "mine 2"); await go(0);
    await other(1, [{ id: c, tr: "theirs 2" }]); await ev(() => mgRefresh()); await quiet();
    const s1 = await label(); sent.length = 0; await apply();
    check(s1 === "Apply" && sent.length === 1 && !sent[0].many && (await unit(0, a)).tr === "mine 1" && (await unit(1, c)).tr === "theirs 2" && J((await kept()).dirty) === "[1]" && (await toasts()).includes(put(W.moved, { pages: "2" })),
      "a kept line somebody else changed: not sent, their line stands, the page is named, my change stays", { s1, sent, k: await kept(), toast: await toasts() });
    await go(1); const seen2 = await val(c); await apply();
    check(seen2 === "mine 2" && (await unit(1, c)).tr === "mine 2" && !(await kept()).dirty.length, "... looked at and applied again, mine is saved", { seen2, k: await kept() });
    await go(0); await page.fill(F(a), "late 1"); await go(1); await page.fill(F(c), "late 2");
    await ev(() => { window.__r = mgRefresh; mgRefresh = async () => {}; }); await other(0, [{ id: a, tr: "theirs 1" }]); await quiet();
    await page.click("#mg-apply"); await until(() => !MG.applyRun); await ev(() => { mgRefresh = window.__r; }); await calm();
    const k2 = await kept();
    check((await unit(0, a)).tr === "theirs 1" && (await unit(1, c)).tr === "late 2" && J(k2.dirty) === "[0]" && (await toasts()).includes(put(W.moved, { pages: "1" })), "... not known here yet: the server leaves the line, my change comes back, its page is named", { k2, toast: await toasts() });
    await go(0); check(await val(a) === "late 1", "... and stands in its field", { v: await val(a) });
    await ev(() => edThrow());

    // ---- an unsaved drawing: asked about alone, the lines are kept either way
    const stroke = async () => {
      await page.click("#dr-open"); await until(() => DR.open && DR.ed?.ready && document.querySelector("#dr-stage .dr-page")?.complete);
      await ev(() => drTool("brush")); await sleep(200); await quiet();   // (many messages at once reach up to the middle of the drawing)
      const r = await ev(() => { const q = document.querySelector("#dr-stage").getBoundingClientRect(); return { x: q.left + q.width / 2, y: q.top + q.height / 2 }; });
      await page.mouse.move(r.x - 40, r.y); await page.mouse.down(); await page.mouse.move(r.x + 40, r.y + 10, { steps: 5 }); await page.mouse.up();
      await ev(() => DR.queue); await sleep(200); return ev(() => drDirty());
    };
    for (const what of ["apply", "throw"]) {
      await open(); await page.fill(F(a), "beside a drawing " + what);
      const made = await stroke(); await ev(() => { mgGo(1); }); await until(() => OV.open === "ed-ask", null, 5000);
      const q = await ev(() => ({ open: OV.open, keep: !document.querySelector("#ed-ask-keep").hidden, h: document.querySelector("#ed-ask-h").textContent }));
      sent.length = 0; await page.click("#ed-ask-" + what); const on = await at(1), n = sent.length;
      await ev(() => { if (DR.open) ovClose("dr-ed"); }); await go(0);
      const back = await val(a), dr = await ev(async () => ({ dirty: drDirty(), rev: (await drawStore.load(MG.job.id, mgCur().name))?.rev || 0 }));
      check(made && q.open === "ed-ask" && !q.keep && on && !n && back === "beside a drawing " + what && !dr.dirty && (what === "throw" || dr.rev > 0), `an unsaved drawing: the turn asks about it, ${what === "apply" ? "saves" : "drops"} it, sends no edit, and the typed line is kept`, { made, q, on, n, back, dr });
      await ev(() => edThrow());
    }

    // ---- a run has the project, a line is changed on page 1, only the drawing on page 2: Apply would send page 1 into the run, so
    // it waits; the question at the turn only saves the drawing, so it does not
    {
      await open(); await page.fill(F(a), "kept during a run"); await go(1);
      const made = await stroke(); await ev(() => ovClose("dr-ed")); await sleep(200);
      let run = true; const detail = (u) => /\/api\/projects\/[^/]+$/.test(u.pathname);
      await page.route(detail, async (route) => {
        if (route.request().method() !== "GET") { await route.fallback(); return; }
        const r = await route.fetch(), d = await r.json().catch(() => null);
        if (d && run) Object.assign(d, { state: "translating", progress: { step: 1, of: 3 } });
        await (d ? route.fulfill({ response: r, json: d }) : route.fulfill({ response: r })).catch(() => {});
      });
      const see = () => ev(() => ({ off: document.querySelector("#mg-apply").disabled, why: !document.querySelector("#ed-why").hidden, dirty: [...MG.dirty].sort((x, y) => x - y), strokes: drDirty() }));
      await ev(() => mgRefresh()); await sleep(300);
      const r1 = await see(); sent.length = 0; const took = await ev(() => mgApply()); await sleep(200);
      check(made && r1.off && r1.why && r1.strokes && J(r1.dirty) === "[0,1]" && took === false && !sent.length, "a run has the project: lines kept of another page wait for it, also beside a drawing", { made, r1, took, n: sent.length });
      await ev(() => { mgGo(-1); }); const asked = await until(() => OV.open === "ed-ask", null, 5000), q = await ev(() => document.querySelector("#ed-ask-apply").disabled);
      await page.click(q ? "#ed-ask-throw" : "#ed-ask-apply"); const on = await at(0), rev = await ev(async () => (await drawStore.load(MG.job.id, MG.job.pages[1].name))?.rev || 0);
      check(asked && !q && on && rev > 0 && !sent.length && await val(a) === "kept during a run", "... the turn's question saves the drawing meanwhile, no edit is sent, the line stays", { asked, q, on, rev, n: sent.length });
      run = false; await ev(() => mgRefresh()); await sleep(300);
      const r3 = await see(); await page.unroute(detail);
      check(!r3.off && !r3.why && J(r3.dirty) === "[0]", "... and when the run has ended Apply can be pressed", r3);
      await ev(() => edThrow());
    }

    // ---- a page with changes, hidden and shown again in another tab: they stay; hidden here: asked, and they go; a page this app may
    // not translate goes alone
    await open(); await go(1); const c0 = await val(c); await page.fill(F(c), "on a hidden page"); await go(0); await page.fill(F(a), "beside it");
    const p2 = await ev(() => MG.job.pages[1].name), act = (w) => ev(([n, x]) => mgPageAct(n, x), [p2, w]);
    const n4 = dialogs.length, state = async () => ({ n: await ev(() => MG.job.pages.length), k: await kept(), v: await val(a) });
    const away = (w) => ev(async ([n, x]) => { await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/pages/${encodeURIComponent(n)}/${x}`, {}); await mgRefresh(); }, [p2, w]);
    await away("hide"); await sleep(300); const hid1 = await state();
    await away("show"); await sleep(300); const hid2 = await state(); await go(1); hid2.shown = await val(c); await go(0);
    check(hid1.n === 2 && J(hid1.k.dirty) === "[0]" && hid1.v === "beside it" && hid2.n === 3 && J(hid2.k.dirty) === "[0,1]" && hid2.shown === "on a hidden page" && dialogs.length === n4,
      "a page hidden and shown again in another tab has its changes still, no question", { hid1, hid2 });
    await act("hide"); const h = await state(), asked4 = dialogs.length - n4;
    await act("show"); await at(1);
    const v4 = { shown: await val(c), k: await kept() }; await go(0); v4.first = await val(a);
    check(h.n === 2 && J(h.k.dirty) === "[0]" && h.v === "beside it" && asked4 === 1 && dialogs.length === n4 + 1 && v4.shown === c0 && c0 !== "on a hidden page" && v4.first === "beside it" && J(v4.k.dirty) === "[0]",
      "a page with changes hidden here: asked once, its changes go, the open page's stay", { asked4, h, v4 });
    // (the project is read again, an event's or the poll's reading, before the answer to the press is here; more is typed meanwhile)
    const slow = [];
    for (const w of ["hide", "show"]) {
      await page.route((u) => u.pathname.endsWith("/" + w), async (r) => { const x = await r.fetch(); await ev(() => mgRefresh()); if (w === "show") await page.fill(F(a), "typed meanwhile"); await r.fulfill({ response: x }); }, { times: 1 });
      await act(w); if (w === "show") { await at(1); await go(0); }
      slow.push([await val(a), (await kept()).dirty]);
    }
    check(J(slow) === J([["beside it", [0]], ["typed meanwhile", [0]]]), "... also when the project is read again before the answer is here, and with what is typed until then", slow);
    await ev(() => edThrow());
    const alone = await ev(([i1, i2]) => { const real = WhoCore.refusedForPage; WhoCore.refusedForPage = (j, p, w, f) => p === MG.job.pages[1].name && f.units.some((u) => u.retranslate);
      const e = (p, u) => ({ job: MG.job.id, page: p.name, body: { page: p.name, units: [u] }, on: { [u.id]: kpWas(p.units.find((x) => x.id === u.id)) }, kept: true });
      try { const [p, q, r] = MG.job.pages; MG_BACK.set(kpKey(MG.job.id, q.name), e(q, { id: i1, src: "新しい", retranslate: true })); MG_BACK.set(kpKey(MG.job.id, r.name), e(r, { id: i2, tr: "zz" })); kpFlags();
        const x = kpPlan(); return { send: x.send.map((y) => y.i), alone: x.alone.map((y) => y.i), part: kpPart(x) }; } finally { WhoCore.refusedForPage = real; } }, [c, d]);
    check(J(alone) === J({ send: [2], alone: [1], part: { now: "3", rest: "2" } }), "a page this app may not translate waits for an Apply of its own", alone);
    await ev(() => edThrow());

    // ---- the only page with changes is hidden in another tab: what would end them (another project, the sign-out, a reload) asks as ever
    {
    const asks = (yes) => ev(async (y) => { const real = window.confirm, said = []; window.confirm = (m) => { said.push(m); return y; };
      try { const id = MG.job.id, e = new Event("beforeunload", { cancelable: true }); dispatchEvent(e); await mgOpen("another"); const out = mgLeaveOk();
        return { reload: e.defaultPrevented, said, out, same: MG.job.id === id, back: MG_BACK.size }; } finally { window.confirm = real; } }, yes);
    const one = put(W["pages.one"], { n: 1 }) + "\n\n" + await ev(() => t("confirm.leave")), two = put(W.pages, { n: 2 }) + "\n\n" + await ev(() => t("confirm.leave"));
    await open(); await go(1); await page.fill(F(c), "on a page hidden elsewhere"); await go(0); await away("hide"); await sleep(300);
    const q1 = { ...await asks(false), dirty: (await kept()).dirty };
    check(J(q1) === J({ reload: true, said: [one, one], out: false, same: true, back: 1, dirty: [] }), "the only page with changes is hidden elsewhere: another project, leaving and a reload ask, a no keeps them", q1);
    const va = await val(a); await page.fill(F(a), "beside the hidden one"); const q2 = (await asks(false)).said; await ev(() => edThrow()); const q3 = [await val(a), await ev(() => MG_BACK.size)];
    check(J(q2) === J([two, two]) && va !== "beside the hidden one" && J(q3) === J([va, 1]), "... with another page's changes both are counted; Throw away takes those of the page that is there", { q2, q3 });
    await away("show"); await sleep(300); await go(1);
    check(await val(c) === "on a page hidden elsewhere", "... and shown again it has its changes", await val(c));
    await go(0); await away("hide"); await sleep(300); const q4 = await ev(() => { const real = window.confirm; let n = 0; window.confirm = () => { n++; return true; };
      try { const ok = mgLeaveOk(), e = new Event("beforeunload", { cancelable: true }); dispatchEvent(e); return { n, ok, reload: e.defaultPrevented, back: MG_BACK.size }; } finally { window.confirm = real; } });
    check(J(q4) === J({ n: 1, ok: true, reload: false, back: 0 }), "... a yes to leaving: asked once, the browser does not ask again", q4);
    await away("show"); await sleep(300); await go(1); check(await val(c) === c0 && J((await kept()).dirty) === "[]", "... and nothing of them is left", await val(c));

    // ---- a page with changes is hidden here, and more is typed on it between the yes and the answer (the project read again before it,
    // or not): what the question was about goes, the line typed since stays with the page, and that is said
    const cc = ids[1][1], cc0 = await val(cc), late = [];
    for (const read of [false, true]) {
      await open(); await go(1); await page.fill(F(c), "said yes to"); await quiet(); const n9 = dialogs.length;
      await page.route((u) => u.pathname.endsWith("/hide"), async (r) => { await page.fill(F(cc), "typed after the yes"); const x = await r.fetch(); if (read) await ev(() => mgRefresh()); await r.fulfill({ response: x }); }, { times: 1 });
      await act("hide"); await sleep(300); const said = (await toasts()).includes(put(W.hid, { pages: "2" })), out = (await asks(false)).said, k = await kept();
      await act("show"); await at(1); late.push([dialogs.length - n9, said, out, k.dirty, [await val(c), await val(cc)], (await kept()).dirty]); await ev(() => edThrow());
    }
    const want = [1, true, [one, one], [], [c0, "typed after the yes"], [1]];
    check(J(late) === J([want, want]) && cc0 !== "typed after the yes", "typed on a page after the yes to hiding it: that line stays with the page, it is said, the rest goes", late);
    await open(); await go(1); await page.fill(F(c), "said yes to"); await quiet(); await act("hide"); await sleep(300);
    const none = [await ev(() => MG_BACK.size), (await toasts()).includes(put(W.hid, { pages: "2" }))]; await act("show"); await at(1); await ev(() => edThrow());
    check(J(none) === J([0, false]), "... nothing typed since: nothing is kept, nothing said of it", none);
    }

    // ---- the pages move (one is hidden or shown in another tab) under a typed line, a moved text box, a stroke, an Undo: all stay
    // with their page
    const [n1, n2, n3] = await ev(() => MG.job.pages.map((p) => p.name));
    const elsewhere = (n, x) => ev(async ([p, w]) => { await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/pages/${encodeURIComponent(p)}/${w}`, w === "delete" ? { confirm: true } : {}); await mgRefresh();
      await new Promise((r) => setTimeout(r, 400)); }, [n, x]);
    const lines = (n) => ev(async (p) => JSON.stringify((await api("/api/projects/" + MG.job.id)).pages.find((x) => x.name === p).units.map((u) => [u.tr, u.box || null])), n);
    const moveBox = async (i) => { await ev((x) => edPick(x), i); await sleep(500); const q = await page.locator(`#mg-stage .mg-tr .fr-box[data-k="u:${i}"]`).boundingBox(), x = q.x + q.width / 2, y = q.y + q.height / 2;
      await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + 20, y + 16, { steps: 5 }); await page.mouse.up(); await sleep(300); };
    const seen = () => ev(() => ({ open: MG.job.pages[MG.page].name, drawn: MG.drawn.page, no: document.querySelector("#mg-pageno").textContent, dirty: [...MG.dirty].sort() }));
    await open(); await go(1); await page.fill(F(c), "typed on the second page"); await moveBox(c);
    const f2 = await form(), l2 = await lines(n2), l3 = await lines(n3), n7 = dialogs.length;
    await elsewhere(n1, "hide"); const m1 = await seen(), f2b = await form();
    check(/"box":/.test(f2) && J(m1) === J({ open: n2, drawn: n2, no: "1 / 2", dirty: [0] }) && f2b === f2, "page 1 is hidden elsewhere while a line and a text box of page 2 are changed: page 2 stays the open one, with both", { m1, f2, f2b });
    sent.length = 0; await apply(); const a2 = JSON.parse(await lines(n2));
    check(sent.length === 1 && sent[0].body.page === n2 && a2[0][0] === "typed on the second page" && !!a2[0][1] && await lines(n3) === l3, "... Apply sends them as page 2's, the page after it keeps its lines", { sent, a2 });
    await page.click("#hi-undo"); await sleep(300); await calm();
    check(await lines(n2) === l2 && await lines(n3) === l3, "... and Undo takes back page 2's change");
    const rev2 = () => ev(async (n) => (await drawStore.load(MG.job.id, n))?.rev || 0, n2), rev3 = () => ev(async (n) => (await drawStore.load(MG.job.id, n))?.rev || 0, n3), r0 = [await rev2(), await rev3()];
    const made2 = await stroke(); await elsewhere(n1, "show"); const m2 = await seen(), on2 = await ev(() => drDirty() && DR.ed.page); await apply(); const r2 = [await rev2(), await rev3()];
    check(made2 && J(m2) === J({ open: n2, drawn: n2, no: "2 / 3", dirty: [1] }) && on2 === n2 && r2[0] > r0[0] && r2[1] === r0[1], "page 1 is shown again under a stroke on page 2: the stroke stays there and is saved there", { made2, m2, on2, r0, r2 });
    await ev(() => { if (DR.open) ovClose("dr-ed"); });

    // (typed on the last page: when page 1 goes, its number is past the end of the list; then page 1 is back)
    await open(); await go(2); const l20 = await lines(n2), last = "typed on the last page"; await page.fill(F(d), last); await elsewhere(n1, "hide"); const e1 = [await seen(), await val(d)];
    await elsewhere(n1, "show"); const e2 = [await seen(), await val(d)]; sent.length = 0; if (!(await kept()).off) await apply(); const l3b = JSON.parse(await lines(n3))[0][0];
    check(J(e1) === J([{ open: n3, drawn: n3, no: "2 / 2", dirty: [1] }, last]) && J(e2) === J([{ open: n3, drawn: n3, no: "3 / 3", dirty: [2] }, last]) && J(sent.map((x) => x.body.page)) === J([n3]) && l3b === last && await lines(n2) === l20,
      "typed on the last page, page 1 is hidden elsewhere and shown again: the text stays on that page and is saved there", { e1, e2, sent: sent.map((x) => x.body.page), l3b });

    // ---- the open page itself is hidden elsewhere
    await open(); await go(1); await page.fill(F(c), "typed on a page that goes"); await moveBox(c); const f3 = await form(), v3 = await ev((i) => MG.job.pages[2].units.find((u) => u.id === i).tr, d); await quiet();
    await elsewhere(n2, "hide"); const m3 = await seen(), k3 = await kept(), s3 = await toasts(), v3b = await val(d);
    check(J(m3) === J({ open: n3, drawn: n3, no: "2 / 2", dirty: [] }) && k3.off && v3b === v3 && s3.includes(put(W.hid, { pages: "2" })), "the open page is hidden elsewhere with changes: the page in its place has none of them, it is said", { m3, k3, v3b, s3 });
    const l2b = await lines(n2); await page.fill(F(d), "typed on the third page"); sent.length = 0; await apply();
    check(sent.length === 1 && !sent[0].many && sent[0].body.page === n3 && J(sent[0].body.units.filter((u) => Object.keys(u).length > 1)) === J([{ id: d, tr: "typed on the third page" }]) && await lines(n2) === l2b, "... an Apply there sends that page's change alone", sent);
    await elsewhere(n2, "show"); const m4 = await kept(); await go(1);
    check(J(m4.dirty) === "[1]" && await form() === f3 && dialogs.length === n7, "... and when the page is shown again its changes are back, no question", { m4, f3, now: await form() });
    await ev(() => edThrow());
    await stroke(); await ev(() => ovClose("dr-ed")); await quiet(); await elsewhere(n2, "hide"); const s4 = await toasts(), m5 = await seen(), dr4 = await ev(() => drDirty());
    check(J(m5) === J({ open: n3, drawn: n3, no: "2 / 2", dirty: [] }) && !dr4 && s4.includes(put(W.hidDraw, { page: "2" })) && !s4.includes(put(W.hid, { pages: "2" })), "... with only a stroke on it: that the drawing is lost is said", { m5, dr4, s4 });
    await elsewhere(n2, "show"); await go(1);
    await ev(() => { MS.box = [10, 10, 90, 90]; MS.flag = null; msCardOpen("add"); }); await sleep(600); await page.fill("#ms-tr", "typed in the card"); await quiet();
    await elsewhere(n2, "hide"); const c5 = await ev(() => !!document.querySelector("#ms-card:not(.ms-spot)")), s5 = await toasts(); await elsewhere(n2, "show"); await go(1);
    const c6 = await ev(() => ({ tr: document.querySelector("#ms-tr")?.value, box: MS.box }));
    check(!c5 && s5.includes(put(W.hid, { pages: "2" })) && J(c6) === J({ tr: "typed in the card", box: [10, 10, 90, 90] }), "... with a new text box not added yet: it goes and comes back with its page", { c5, s5, c6 });
    await ev(() => msCardCancel());

    // ---- the pages move while Reader mode is open: the page being read stays where it is (its own picture, not drawn again), with its new number
    {
    await open(); await ev(async () => { edThrow(); await edClose({ force: true }); MGR.view = "tr"; MGR.fit = "width"; mgrOpen(); if (MGR.strip) mgrSetStrip(false); mgrTo(1); });
    const read = () => ev(() => { const st = document.querySelector("#mgr-stage"), top = st.getBoundingClientRect().top, name = MG.job.pages[MGR.page]?.name;
      const im = MGR.strip ? st.querySelector(`[data-i="${MGR.page}"] img[data-dr]`) : st.querySelector("img[data-dr]");
      return { name, on: im?.dataset.dr, no: document.querySelector("#mgr-pageno").textContent, bar: document.querySelector("#mgr-slider").value, y: im ? Math.round(im.getBoundingClientRect().top - top) : null, same: im?.zzMine === true, open: MGR.open }; });
    const mark = async (y) => { await until(() => [...document.querySelectorAll("#mgr-stage img")].every((i) => i.complete && i.naturalWidth)); await ev((n) => { const st = document.querySelector("#mgr-stage"); st.scrollTop += n; const im = st.querySelector("img[data-dr]"); if (im) im.zzMine = true; }, y); await sleep(200); };
    // (as an agent's change in this tab does it: the project is opened again, not only asked for)
    const again = (n, x) => ev(async ([p, w]) => { await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/pages/${encodeURIComponent(p)}/${w}`, {}); await mgOpen(MG.job.id, true); await new Promise((r) => setTimeout(r, 400)); }, [n, x]);
    await mark(90); const g0 = await read(); await elsewhere(n1, "hide"); const g1 = await read(); await elsewhere(n1, "show"); const g2 = await read(); await again(n1, "hide"); const g3 = await read(); await again(n1, "show"); const g4 = await read();
    const kept2 = (g, no) => g.name === n2 && g.on === n2 && g.no === no && g.bar === no[0] && g.same && g.y === g0.y;
    check(g0.name === n2 && g0.y < -40 && kept2(g0, "2 / 3") && kept2(g1, "1 / 2") && kept2(g2, "2 / 3") && kept2(g3, "1 / 2") && kept2(g4, "2 / 3"), "Reader mode is open on page 2 while page 1 is hidden and shown again elsewhere: page 2 stays, where it was", { g0, g1, g2, g3, g4 });
    await elsewhere(n2, "hide"); const g5 = await read(); await elsewhere(n2, "show"); const g6 = await read();
    check([g5, g6].every((g) => g.name === n3 && g.on === n3 && g.y >= 0) && g5.no === "2 / 2" && g6.no === "3 / 3", "... the page being read is hidden itself: the next one from its top, which stays when the other is back", { g5, g6 });
    await ev(() => { mgrSetStrip(true); mgrTo(1); }); await mark(60); const s0 = await read(); await elsewhere(n1, "hide"); const s1 = await read(); await elsewhere(n1, "show"); const s2 = await read(); await again(n1, "hide"); const s7 = await read(); await again(n1, "show"); const s8 = await read();
    const strip2 = (g, no) => g.name === n2 && g.on === n2 && g.no === no && Math.abs(g.y - s0.y) <= 1;
    check(s0.y < -20 && strip2(s0, "2 / 3") && strip2(s1, "1 / 2") && strip2(s2, "2 / 3") && strip2(s7, "1 / 2") && strip2(s8, "2 / 3"), "... the pages as a strip: page 2 stays at its place in the window", { s0, s1, s2, s7, s8 });
    await elsewhere(n2, "hide"); const s9 = await read(); await elsewhere(n2, "show"); const s10 = await read(); await ev(() => mgrClose()); const s11 = await ev(() => MG.job.pages[MG.page].name);
    check(s9.name === n3 && s9.on === n3 && s9.y >= 0 && s9.no === "2 / 2" && s10.name === n3 && Math.abs(s10.y - s9.y) <= 1 && s11 === n3, "... page 2 itself is hidden: page 3 from its top; closed, page 3 is the open one", { s9, s10, s11 });
    await ev(() => mgrSetStrip(false)); await ev(() => mgrClose());
    }

    // ---- an emptied source line is said on its page; a failure keeps everything
    await open(); await go(1); await page.click(`[data-src-edit="${c}"]`).catch(() => {}); await page.fill(F(c, "src"), ""); await go(0); await page.fill(F(a), "beside an empty source");
    sent.length = 0; await quiet(); await page.click("#mg-apply"); await until(() => !MG.applyRun); await sleep(300);
    check(!sent.length && await ev(() => MG.page) === 1 && !!(await toasts()) && J((await kept()).dirty) === "[0,1]", "a source line left empty on another page: nothing is sent, that page opens, it is said", { sent, k: await kept(), toast: await toasts() });
    await ev(() => edThrow()); await go(0);
    await page.fill(F(a), "keep 1"); await go(1); await page.fill(F(c), "keep 2");
    const MANY = (u) => /\/api\/projects\/[^/]+\/edits$/.test(u.pathname);
    await page.route(MANY, (r) => r.fulfill({ status: 500, contentType: "application/json", body: "{\"error\":\"made-up\"}" }), { times: 1 });
    await page.click("#mg-apply"); await until(() => !MG.applyRun); await sleep(300);
    const k5 = await kept(), v5 = [await val(c)]; await go(0); v5.push(await val(a));
    check(J(k5.dirty) === "[0,1]" && !k5.off && J(v5) === J(["keep 2", "keep 1"]), "a failed Apply: both pages keep their changes, it can be pressed again", { k5, v5 });

    // ---- a page turn while an Apply is on its way (held: the request, stopped here, then done by the server, or answered with `no`)
    const ONE = (u) => /\/api\/projects\/[^/]+\/edit$/.test(u.pathname), NO = { status: 500, contentType: "application/json", body: "{\"error\":\"made-up\"}" };
    const hold = async (url, no = null) => { const h = {}; h.got = new Promise((r) => { h.here = r; }); h.free = new Promise((r) => { h.go = r; });
      await page.route(url, async (r) => { h.here(); await h.free; await r.fulfill(no || { response: await r.fetch() }); }, { times: 1 }); return h; };
    const see = () => ev(() => ({ page: MG.page, ask: OV.open || "", note: !document.querySelector("#ed-note").hidden, busy: !!MG.applyRun, off: document.querySelector("#mg-apply").disabled, dirty: [...MG.dirty].sort((x, y) => x - y) }));
    const chip = (id) => ev((i) => document.querySelector(`#mg-units .mg-unit[data-u="${i}"] .ln-chip`)?.textContent || "", id);
    // the field somebody types in, marked: is it the same one afterwards, with the keyboard and the caret where they were?
    const hand = async (id, s) => { await page.click(F(id)); await page.fill(F(id), s); await ev((q) => { const x = document.querySelector(q); x.zzMine = true; x.setSelectionRange(3, 3); }, F(id)); };
    const inHand = (id) => ev((q) => { const x = document.querySelector(q); return [x.zzMine === true, document.activeElement === x, x.selectionStart, x.value]; }, F(id));
    const over = async () => { await until(() => !MG.applyRun, null, 60000); await calm(); await sleep(1300); };   // (mgShowNew tries again after a second)
    const free = (m) => m.busy && !m.ask && !m.note && m.off, c2 = ids[1][1], c20 = (await unit(1, c2)).tr;
    let held = await hold(MANY); await quiet(); await page.click("#mg-apply"); await held.got; await page.click(next); await at(1);
    const turn1 = await see(), v1 = [await val(c), await chip(c)];
    await page.fill(F(c2), "typed, and back"); const turn2 = (await see()).dirty; await page.fill(F(c2), c20); const turn3 = (await see()).dirty;
    await go(2); await hand(d, "typed meanwhile"); held.go(); await over();
    const end1 = await see(), k6 = await kept(), l6 = await label();
    check(free(turn1) && turn1.page === 1 && J(turn1.dirty) === "[]" && J(v1) === J(["keep 2", W.stSent]), "a turn during an Apply of several pages: at once, no question, the page shows its sent text as being lettered", { turn1, v1 });
    check(J([turn2, turn3]) === "[[1],[]]", "... a line typed there is a change, typed back it is none", { turn2, turn3 });
    check((await unit(0, a)).tr === "keep 1" && (await unit(1, c)).tr === "keep 2" && end1.page === 2 && J(await inHand(d)) === J([true, true, 3, "typed meanwhile"]) && J(k6.dirty) === "[2]" && !k6.off && l6 === "Apply",
      "... both pages are saved, the line typed meanwhile was not touched and is the one change left", { end1, k6, l6, hand: await inHand(d) });
    await ev(() => edThrow()); await go(0);
    // the answer fails: the page left is named, its changes are back, also beside one made on it since
    const w0 = (await unit(0, a)).tr, back = (n) => ev((i) => t("edit.back", { page: mgPageName(MG.job.pages[i].name), code: "made-up" }), n);
    await page.fill(F(a), "will fail"); held = await hold(ONE, NO); await quiet(); await page.click("#mg-apply"); await held.got; await page.click(next); await at(1);
    const turn4 = await see(); await go(0); const v4a = [await val(a), await chip(a)]; await page.fill(F(b), "typed on the sent page"); await go(1); await hand(c, "own words"); const turn5 = await see();
    held.go(); await over();
    const end2 = await see(), h2a = await inHand(c), told = await toasts(); await go(0); const v5a = [await val(a), await val(b)];
    check(free(turn4) && turn4.page === 1 && J(turn4.dirty) === "[]" && J(v4a) === J(["will fail", W.stSent]) && free(turn5) && J(turn5.dirty) === "[0,1]", "an Apply of one page: the same; back on it, its sent text is there, another line can be changed", { turn4, v4a, turn5 });
    check(end2.page === 1 && !end2.off && J(end2.dirty) === "[0,1]" && J(h2a) === J([true, true, 3, "own words"]) && told.includes(await back(0)) && (await unit(0, a)).tr === w0 && J(v5a) === J(["will fail", "typed on the sent page"]),
      "it was not applied: said with its page, its changes are back beside the later one, the page typed on was not touched", { end2, h2a, told, v5a });
    sent.length = 0; await apply();
    check(sent.length === 1 && J([(await unit(0, a)).tr, (await unit(0, b)).tr, (await unit(1, c)).tr]) === J(["will fail", "typed on the sent page", "own words"]) && !(await kept()).dirty.length, "... Apply again saves all of them", { sent, k: await kept() });
    // ... and the project cannot be read either
    const DETAIL = (u) => /\/api\/projects\/[^/]+$/.test(u.pathname);
    await page.fill(F(a), "fails unread"); held = await hold(ONE, NO); await quiet(); await page.click("#mg-apply"); await held.got; await page.click(next); await at(1); await page.route(DETAIL, (r) => r.abort());
    held.go(); await until(() => !MG.applyRun); await sleep(300); const k7a = await kept(), t7 = (await toasts()).includes(await back(0)); await page.unroute(DETAIL); await go(0);
    check(J(k7a.dirty) === "[0]" && !k7a.off && t7 && await val(a) === "fails unread", "... also when the project cannot be read then", { k7a, t7, v: await val(a) });
    // the pages move meanwhile (page 1 is hidden elsewhere: after the turn, then before it): the sent page is found by its name
    const shifts = [];
    for (const no of [null, NO]) {
      await open(); await go(1); const mine = no ? "refused, moved" : "sent, moved"; await page.fill(F(c), mine); held = await hold(ONE, no); await quiet(); await page.click("#mg-apply"); await held.got;
      if (no) await elsewhere(n1, "hide");
      await page.click(next); await at(no ? 1 : 2); await hand(d, "typed on the third"); if (!no) await elsewhere(n1, "hide");
      const s1 = await seen(); held.go(); await over();
      const s2 = await seen(), s3 = await inHand(d), s4 = JSON.parse(await lines(n2))[0][0] === mine; await elsewhere(n1, "show"); const s5 = (await seen()).dirty; await go(1);
      shifts.push([s1, s2, s3, s4, s5, await val(c)]); await ev(() => edThrow());
    }
    const third = (dirty) => ({ open: n3, drawn: n3, no: "2 / 2", dirty }), typed = [true, true, 3, "typed on the third"];
    check(J(shifts) === J([[third([1]), third([1]), typed, true, [2], "sent, moved"], [third([1]), third([0, 1]), typed, false, [1, 2], "refused, moved"]]),
      "page 1 is hidden elsewhere while page 2's Apply is on its way and page 3 is typed on: saved, or its change back, each with its own page", shifts);
    // (two pages go, page 1 is hidden elsewhere before the turn: the one that is not open is no change any more either, from the turn on)
    await open(); await go(1); await page.fill(F(c), "both 2"); await go(2); await page.fill(F(d), "both 3"); held = await hold(MANY); await quiet(); await page.click("#mg-apply"); await held.got;
    await elsewhere(n1, "hide"); await page.click(prev); await at(0); const two = (await see()).dirty; held.go(); await over(); two.push("then", ...(await kept()).dirty);
    const two2 = [JSON.parse(await lines(n2))[0][0], JSON.parse(await lines(n3))[0][0]]; await elsewhere(n1, "show");
    check(J([two, two2]) === J([["then"], ["both 2", "both 3"]]), "... two pages sent, page 1 hidden elsewhere, then the turn: neither is a change any more, both are saved", { two, two2 });
    await go(0);
    // somebody else changes a sent line before it is taken: theirs stands, mine comes back, its page is named
    await page.fill(F(a), "left 1"); await go(1); await page.fill(F(c), "left 2"); held = await hold(MANY); await quiet(); await page.click("#mg-apply"); await held.got; await go(2);
    await other(0, [{ id: a, tr: "theirs 3" }]); held.go(); await over();
    const k8a = await kept(), t8 = await toasts(); await go(0);
    check((await unit(0, a)).tr === "theirs 3" && (await unit(1, c)).tr === "left 2" && J(k8a.dirty) === "[0]" && t8.includes(put(W.moved, { pages: "1" })) && await val(a) === "left 1", "a sent line somebody else changed: theirs stands, mine comes back, its page is named", { k8a, t8, v: await val(a) });
    await ev(() => edThrow());
    // ... also when the project was read again before the answer: from another page the next Apply does not write over it
    await page.fill(F(a), "left 3"); await go(1); await page.fill(F(c), "left 4"); held = await hold(MANY); await page.click("#mg-apply"); await held.got; await go(2);
    await other(0, [{ id: a, tr: "theirs 4" }]); const read8 = await until((s) => [...MG_SENT.values()].some((x) => x.was?.units.some((u) => u.tr === s)), "theirs 4"); held.go(); await over();
    await quiet(); sent.length = 0; await apply(); const sent8 = sent.length, k8b = await kept(), t8b = await toasts(), u8 = (await unit(0, a)).tr; await go(0); const v8 = await val(a); if (!(await kept()).off) await apply();
    check(read8 && !sent8 && u8 === "theirs 4" && J(k8b.dirty) === "[0]" && t8b.includes(put(W.moved, { pages: "1" })) && v8 === "left 3" && (await unit(0, a)).tr === "left 3",
      "... their line was read before the answer: an Apply from another page leaves it and names its page; looked at, it is saved", { read8, sent8, u8, k8b, t8b, v8 });
    // a corrected source line is on its way, a translation is typed for it, the Apply fails: the typed text goes, nothing is translated over it
    const s9 = (await unit(0, b)).src; await page.click(`[data-src-edit="${b}"]`).catch(() => {}); await page.fill(F(b, "src"), s9 + "!"); held = await hold(ONE, NO); await page.click("#mg-apply"); await held.got;
    await go(1); await go(0); await page.fill(F(b), "typed for it"); await go(1); held.go(); await over(); held = await hold(ONE, NO); sent.length = 0; await page.click("#mg-apply"); await held.got; held.go(); await over();
    check(sent.length === 1 && J(sent[0].body.units) === J([{ id: b, src: s9 + "!", tr: "typed for it" }]), "a source line sent, a translation typed for it, not applied: both come back, the typed text is not translated over", sent);
    await ev(() => edThrow());

    // ---- Undo on one page leaves the changes kept of another
    await go(1); await page.fill(F(c), "stays over the undo"); await go(0);
    await page.click("#hi-undo"); await calm(); await go(1);
    check(await val(c) === "stays over the undo" && J((await kept()).dirty) === "[1]", "an Undo on page 1 leaves the change kept of page 2", { v: await val(c), k: await kept() });

    // ---- Close: one question for all; Keep for later: said on every page, back to a page with changes
    await go(0); await page.fill(F(a), "for later"); await go(2);
    await page.click("#ed-close"); await until(() => OV.open === "ed-ask", null, 5000);
    const h2 = await ev(() => document.querySelector("#ed-ask-h").textContent);
    await page.click("#ed-ask-keep"); await until(() => !edOn()); await sleep(300);
    const line = await ev(() => { const e = document.querySelector("#ed-kept"); return e.hidden ? "" : e.textContent; });
    await page.click("#ed-kept-go"); await until(() => edOn()); await sleep(400);
    const bk = await ev(() => ({ page: MG.page, dirty: [...MG.dirty].sort() }));
    check(h2 === put(W.pages, { n: 2 }) && line.includes(put(W.pages, { n: 2 })) && [0, 1].includes(bk.page) && J(bk.dirty) === "[0,1]", "Close asks once for both pages; kept for later, it is said, and the way back leads to a page with changes", { h2, line, bk });
    await ev(() => edThrow());

    // ---- lines lettered by numbers of their own (planned, or by an agent), both in the font fontA: for one the project's font is
    // chosen (the project stores no font for it, before and after), for the other the font it was given before its lettering
    await open();
    const [proj, fontA, fontB] = await ev(() => { const x = MG.job.options?.font || targetOf(mgDst()).default_font; return [x, ...Object.keys(targetOf(mgDst()).fonts).filter((k) => k !== x)]; });
    const own = (k, id) => ev(async ([n, i, font]) => { const g = MG.job.pages[n], u = g.units.find((x) => x.id === i), b = u.bbox;
      const r = await fetch(`/api/projects/${encodeURIComponent(MG.job.id)}/letter`, { method: "POST", headers: { "Content-Type": "application/json", "X-Willtoon-Who": "agent" }, body: JSON.stringify({ pages: [{ page: g.name,
        lines: [{ id: i, tr: u.tr, lettering: { spec: { letter_height_px: 26, lines: [u.tr], center: [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], font } } }] }] }) });
      const said = r.ok ? "" : await r.text(); await mgOpen(MG.job.id, true); return said; }, [k, id, fontA]);
    await other(2, [{ id: d, font: fontB }]); const madeBy = [await own(1, c), await own(2, d)];
    const stands = async (k, id) => { const u = await unit(k, id); return [u.lettering || "", u.look?.spec?.font || "", u.font || ""]; }, l0 = [await stands(1, c), await stands(2, d)];
    check(J(l0) === J([["agent", fontA, ""], ["agent", fontA, fontB]]), "two lines with a lettering of their own, in a font the line's stored one does not name", { l0, madeBy });
    const choose = async (id, v) => { await page.focus(`#mg-units .mg-unit[data-u="${id}"]`); await page.selectOption(F(id, "font"), v); };   // (a row shows its fields when it is picked)
    await go(1); const f0 = [await val(c, "font")]; await choose(c, proj);
    await go(2); f0.push(await val(d, "font")); await choose(d, fontB); await go(0);
    await ev(async () => { await mgRefresh(); await mgOpen(MG.job.id, true); });
    const k7 = await kept(), s7 = await label();
    check(J(f0) === J([fontA, fontA]) && J(k7.dirty) === "[1,2]" && s7 === "Apply · 2 pages", "each field names the font the letters stand in; both new fonts are changes, also after the project was read again", { f0, k7, s7 });
    const task = await ev(() => { window.__before = structuredClone(MG.job); return kpPlan().send.map(({ p, s }) => [kpKey(MG.job.id, p.name), structuredClone({ job: MG.job.id, page: p.name, body: s.body, on: s.on })]); });
    sent.length = 0; await quiet(); await apply();
    const l1 = [await stands(1, c), await stands(2, d)], k8 = await kept();
    check(J(l1) === J([["agent", proj, ""], ["agent", fontB, fontB]]) && J(sent[0]?.body.pages.map((x) => x.units.map((u) => [u.id, u.font]))) === J([[[c, proj]], [[d, fontB]]]) && !k8.dirty.length && !k8.back,
      "one Apply: each lettering stays and stands in its new font, nothing is left to apply", { l1, sent, k8 });
    // (the hosted service, after its lettering: what of the task did not arrive? kpMissed; the project before the Apply = none of it)
    const missed = await ev((l) => [window.__before, MG.job].map((j) => l.map(([k, s]) => kpMissed(j, k, structuredClone(s)))), task);
    check(J(missed) === J([[true, true], [false, false]]), "a font that arrived is not taken for one that did not, and the other way round", missed);
    await ev(() => edThrow()); await go(1);
    // (a kept choice that a line has no longer: the project's font, never an empty field)
    const puts = await ev(([i, j, x]) => { const e = document.querySelector(`#mg-units select[data-font="${i}"]`), o = document.createElement("select"), r = [];
      lnFontPut(e, ""); r.push(e.value === x); lnFontPut(e, j); r.push(e.value === j); lnFontPut(e, x); o.innerHTML = '<option value="">a</option><option value="b">b</option>'; lnFontPut(o, x); r.push(o.selectedIndex === 0); return r; }, [c, fontB, proj]);
    check(J(puts) === "[true,true,true]", "a font put back finds a choice in either kind of field", puts);
    await ev(() => edThrow());

    // ---- such a lettering keeps its shape: it grows until a corner reaches the page's edge or a length its end, and its size
    // field stops at the same per cent as the server
    const spec = (k, id, more) => ev(async ([n, i, o]) => { const g = MG.job.pages[n], u = g.units.find((x) => x.id === i), b = u.bbox;
      if (o.right != null) { const x = g.w - o.right, y = 90; o = { quad: [[x - 100, y], [x, y], [x, y + 40], [x - 100, y + 40]] }; }
      await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/letter`, { pages: [{ page: g.name, lines: [{ id: i, tr: u.tr, lettering: { spec: { letter_height_px: 20, lines: [u.tr],
        ...(o.quad ? {} : { center: [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2] }), ...o } } }] }] }); await mgOpen(MG.job.id, true); }, [k, id, more]);
    const ends = [];
    for (const [more, want] of [[{ right: 10 }, [60, 120]], [{ right: 7 }, [60, 114]], [{ right: 0 }, [60, 100]], [{ letter_height_px: 8 }, [75, 200]],
      [{ outline: { color: "#ffffff", width_px: 30 } }, [60, 133]], [{ shadow: { color: "#000000", dx: -35, dy: 3 } }, [60, 114]]]) {
      const got = [];
      for (const x of [0.6, 2]) {
        await spec(1, c, more); await go(1);
        const f = await ev(([i, v]) => { const g = document.querySelector(`#mg-units [data-scale="${i}"]`); lnSizeSet(g, v * 100); const n = Number(g.value); lnSizeSet(g, 100); return [n, g.closest(".ln-size").title.split("\n")[0]]; }, [c, x]);
        await other(1, [{ id: c, scale: x }]); await ev(() => mgOpen(MG.job.id, true));
        got.push([...f, Math.round(((await unit(1, c)).scale || 1) * 100)]);
      }
      const ok = got.every((g, i) => g[0] === want[i] && g[2] === want[i] && g[1].endsWith(` ${want.join("–")} %`)); if (!ok) ends.push([more, want, got]);
    }
    check(!ends.length, "a size's two ends for six letterings: the field, its tip and the server say the same", ends);

    await spec(1, c, { right: 10 }); await spec(2, d, { right: 0 }); await go(1);
    const size = (id) => page.inputValue(F(id, "scale")), rowOf = (id) => `#mg-units .mg-unit[data-u="${id}"]`, sizes = [];
    await page.focus(rowOf(c)); for (let i = 0; i < 8; i++) await page.click(`${rowOf(c)} [data-size-step="5"]`); sizes.push(await size(c));
    await page.fill(F(c, "scale"), "200"); sizes.push(await ev((i) => lnEditUnits(mgCur()).find((u) => u.id === i).scale, c)); await page.press(F(c, "scale"), "Tab"); sizes.push(await size(c));
    const said = await val(c); await page.fill(F(c), said + " more"); await page.fill(F(c, "scale"), "150"); await page.press(F(c, "scale"), "Tab"); sizes.push(await size(c));
    await page.fill(F(c), said); sizes.push(await size(c));
    check(J(sizes) === J(["120", 1.2, "120", "150", "120"]), "+ and a typed number stop at 120 %, also before the field is left; beside a new text (this app letters it) any size; the text typed back: 120 % again", sizes);
    await go(2); await page.focus(rowOf(d)); for (let i = 0; i < 3; i++) await page.click(`${rowOf(d)} [data-size-step="5"]`);
    const full = [await size(d), (await kept()).dirty]; await page.fill(F(d), "typed beside it"); await go(0);
    sent.length = 0; await quiet(); await apply(); const kEnd = await kept(), cEnd = await unit(1, c);
    check(J(full) === J(["100", [1]]) && sent.length === 1 && J(sent[0].body.pages[0].units.map((u) => [u.id, u.scale])) === J([[c, 1.2]]) && cEnd.scale === 1.2 && cEnd.lettering === "agent" && !kEnd.dirty.length && !kEnd.back,
      "no room at all: the size stays and is no change; one Apply of two pages, nothing is left to apply", { full, sent, kEnd, scale: cEnd.scale });

    // (the hosted service, after its lettering, for a size asked for all the same, and for such a lettering dragged elsewhere)
    await spec(1, c, { right: 0 }); await go(1);
    const came = await ev(async ([i, font]) => {
      const j0 = structuredClone(MG.job), n = j0.pages[1].name, u0 = j0.pages[1].units.find((x) => x.id === i), k = kpKey(j0.id, n), a = u0.area, box = [a[0] - 20, a[1] + 15, a[2] - 20, a[3] + 15];
      const miss = (j, u) => { const r = kpMissed(j, k, { job: j.id, page: n, body: { page: n, units: [{ id: i, ...u }] }, on: { [i]: kpWas(u0) } }); kpSync(); const b = MG_BACK.get(k)?.body.units[0]; MG_BACK.delete(k); return [r, b ? Object.keys(b).join() : ""]; };
      const r = [miss(j0, { scale: 1.5 }), miss(j0, { scale: 1.5, font }), miss(j0, { box })];
      await postJSON(`/api/projects/${encodeURIComponent(j0.id)}/edit`, { page: n, units: [{ id: i, box }] }); await mgOpen(j0.id, MG.job?.id === j0.id);
      const u1 = MG.job.pages[1].units.find((x) => x.id === i); r.push(miss(MG.job, { box }), u1.lettering, u1.box ?? null, u1.look.off); kpFlags(); return r; }, [c, fontB]);
    check(J(came) === J([[false, ""], [true, "id,font"], [true, "id,box"], [false, ""], "agent", null, [-20, 15]]),
      "a size without room does not come back, a font that did not arrive does, without that size; a lettering that was moved does not", came);
    await ev(() => edThrow());

    // ---- a project of 14 pages: more than one request letters at once, so they join the line; all of them are saved
    const { makePage } = await import(path.join(REPO, "tests", "e2e", "png.mjs"));
    const big = await ev(async (list) => { const fd = new FormData(); fd.append("urls", ""); fd.append("title", "ZZ collect many"); fd.append("options", JSON.stringify({ ...mgFormOptions(), src: "ja", dst: "en" }));
      list.forEach((b64, i) => { const n = `${String(i + 1).padStart(3, "0")}.png`; fd.append("pages", new File([Uint8Array.from(atob(b64), (x) => x.charCodeAt(0))], n, { type: "image/png" }), n); });
      const r = await apiUpload("/api/projects", fd); await mgLoad(); await mgOpen(r.id); return r.id; }, Array.from({ length: 14 }, (_, i) => makePage(400, 560, [236, 232, 220], i + 1).toString("base64")));
    const up = await until((j) => MG.job?.id === j && MG.job.state === "done" && MG.job.pages.length === 14 && MG.job.pages.every((p) => p.done), big, 120000);
    await open(big);
    const firsts = await ev(() => MG.job.pages.map((p) => p.units[0]?.id ?? null));
    for (let i = 0; i < 14; i++) if (firsts[i] != null) { await go(i); await page.fill(F(firsts[i]), `many ${i + 1}`); }
    const nm = firsts.filter((x) => x != null).length, sm = await label(); sent.length = 0;
    await page.click("#mg-apply"); await until(() => !MG.applyRun, null, 60000); await until(() => MG.job.state === "done" && !mgJobActive(MG.job), null, 90000); await ev(() => mgOpen(MG.job.id, true));
    const got14 = await ev(() => MG.job.pages.map((p) => p.units[0]?.tr ?? null));
    check(up && nm === 14 && sm === "Apply · 14 pages" && sent.length === 1 && got14.every((x, i) => x === `many ${i + 1}`) && !(await kept()).dirty.length, `14 pages: one request, every page saved and lettered ("${sm}")`, { up, nm, sm, n: sent.length, got14, k: await kept() });

    // ---- another project, a deleted project, the end of the session: nothing is left
    await go(0); await page.fill(F(firsts[0]), "ZZ dropped"); await go(1);
    const n6 = dialogs.length; await ev((j) => mgOpen(j), jid);
    check(dialogs.length === n6 + 1 && await ev(([j, k]) => MG.job.id === k && ![...MG_BACK.values()].some((s) => s.job === j) && !MG.dirty.size, [big, jid]), "another project opened: asked once, then the changes not applied are gone", await kept());
    // (... and when the only page with changes is hidden by now)
    await open(big); const b0 = await ev(() => MG.job.pages[0].name), n10 = dialogs.length; await page.fill(F(firsts[0]), "ZZ hidden, dropped"); await elsewhere(b0, "hide"); await ev((j) => mgOpen(j), jid);
    const gone = [dialogs.length - n10, await ev(([j, k]) => MG.job.id === k && ![...MG_BACK.values()].some((s) => s.job === j), [big, jid])]; await open(big); await elsewhere(b0, "show"); await open();
    check(J(gone) === J([1, true]), "... also with the changes of a page that is hidden by now", gone);
    // (a page deleted elsewhere: one before the open page, then the open page itself)
    await open(big); const bn = await ev(() => MG.job.pages.map((p) => p.name)), bl = await lines(bn[6]); await go(5); await page.fill(F(firsts[5]), "ZZ sixth"); await quiet();
    await elsewhere(bn[0], "delete"); const g1 = await seen(), gv = await val(firsts[5]); await elsewhere(bn[5], "delete"); const g2 = await seen(), gs = await toasts();
    check(J(g1) === J({ open: bn[5], drawn: bn[5], no: "5 / 13", dirty: [4] }) && gv === "ZZ sixth" && J(g2) === J({ open: bn[6], drawn: bn[6], no: "5 / 12", dirty: [] }) && gs.includes(put(W.del, { pages: "5" })) && await lines(bn[6]) === bl,
      "a page deleted elsewhere: the open page's change stays with it; the open page itself deleted: its change reaches no other page, it is said", { g1, gv, g2, gs });
    // (an Apply is on its way, its page left, another project opened: nothing to ask; not applied: it is said, and the change is back with its project)
    await open(); await page.fill(F(a), "fails elsewhere"); held = await hold(ONE, NO); await quiet(); await page.click("#mg-apply"); await held.got; await page.click(next); await at(1);
    const n8 = dialogs.length; await ev((j) => mgOpen(j), big); held.go(); await until(() => !MG.applyRun); await sleep(300);
    const k9 = await kept(), t9 = await toasts(); await open(); const v9 = await val(a), d9 = (await kept()).dirty; await ev(() => edThrow());
    check(dialogs.length === n8 && !k9.dirty.length && t9.includes("made-up") && v9 === "fails elsewhere" && J(d9) === "[0]", "not applied while another project is open: said there, back with its own project", { k9, t9, v9, d9 });
    await open(big); await page.fill(F(firsts[0]), "ZZ dropped 2"); await go(1);
    await ev(() => mgAction("delete"));
    await until((j) => MG.job?.id !== j, big, 15000);
    check(await ev((j) => MG.job?.id !== j && ![...MG_BACK.values()].some((s) => s.job === j), big), "a deleted project takes its changes along", await kept());
    await open(); await page.fill(F(a), "ZZ gone"); await go(1); await page.fill(F(c), "ZZ gone too");
    const end = await ev(() => { const n = MG_BACK.size; mgWipe(); return { n, back: MG_BACK.size, dirty: MG.dirty.size, seen: document.body.innerText.includes("ZZ gone") }; });
    check(end.n >= 1 && !end.back && !end.dirty && !end.seen, "the end of the session: nothing is left of them", end);

    check(errors.length === 0, "no page error", errors.slice(0, 4));
    check(csp.length === 0, "no CSP violation", csp.slice(0, 4));
  } catch (e) {
    fails.push("crashed: " + (e && e.stack || e)); log("CRASH", e && e.stack || e);
    if (L) log("the page:", await L.ev(() => JSON.stringify({ page: MG.page, open: OV.open, dirty: [...MG.dirty], back: MG_BACK.size, state: MG.job?.state, toast: document.querySelector("#toast")?.textContent })).catch((x) => String(x)));
  } finally {
    await browser.close().catch(() => {});
    if (L) L.proc.kill();
  }
  log(`${pass}/${pass + fails.length} passed`);
  for (const f of fails) log("  failed:", f);
  process.exit(fails.length ? 1 : 0);
})();

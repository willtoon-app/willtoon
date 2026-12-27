// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of how far a project's work is (web/projects.js prOf, prTab; web/newproject.js), on your own PC: the local app
// (tests/ui_find.js localProject: the real server with the stand-in worker, no model, no GPU, made-up pages), under the
// site's Content-Security-Policy. First a real run, then made-up answers of the server.
// Checked: one percentage for the whole work, the same one in the project's head, the covers, ⏳ Now, the top bar's button and
// its box, the reader, the line beside Apply and the browser's tab; it never goes back, a late answer included, and is never
// 100 while anything runs; never a count of pages ("2/6"), in 15 languages; "You can start reading" from the moment every
// page can be read until the end, never for pages that were there all along; "Done" only when the signs' second round is over
// too, and one message for each of the two; a page of the list keeps its small circle until it is really finished; the
// browser's tab says what is true for the open project (waiting, asked for an answer, stopped, failed, another project at
// work), and the page's own title when none is open or the work was over before; without a number no number, no "NaN";
// another language in between; the number spoken every ten percent only; where a cover's state line wraps, no line begins or
// ends with the dot between its parts, in 15 languages; no page error, no CSP violation.
// Usage: node tests/ui_progress.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_PROGRESS_SHOTS=<folder> saves screenshots)
"use strict";
const fs = require("fs");
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, sleep, log } = require("./ui_find.js");

let pass = 0; const fails = [];
const J = (x) => JSON.stringify(x);
const check = (ok, msg, more) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg, more === undefined ? "" : J(more).slice(0, 1200)); } return ok; };
const SHOTS = process.env.UI_PROGRESS_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });

(async () => {
  const browser = await chromium.launch();
  let L = null;
  try {
    L = await localProject(browser, "ui_progress", { delay: 0.25 });
    if (!L) { log("SKIP: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); process.exit(0); }
    const { page, ev, jid, errors, csp, BASE } = L;
    const until = (f, a, ms = 20000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
    const shot = async (name) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, name + ".png") }); };
    const ready = () => page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof FD !== "undefined" && !!FD.core, null, { timeout: 20000 });
    const open = async () => { await ev(async (id) => { await mgLoad(); await mgOpen(id); }, jid); await until((id) => MG.job?.id === id && !!document.querySelector("#mg-units .mg-unit"), jid); };
    const toasts = () => ev(() => [...document.querySelectorAll("#toast-say > *")].map((x) => x.textContent)), quiet = () => ev(() => { document.querySelector("#toast").innerHTML = ""; });
    const own = await ev(() => t("doc.title"));

    // ---- a project that was finished before this tab saw it: the page's own title
    await page.goto(BASE + "/"); await ready(); await open();
    check(await page.title() === own, `a finished project opened: the page's own title ("${await page.title()}")`);

    // ---- a real run (every page translated again), all that the tab and the head said while it went
    await ev(() => {
      window.SEEN = [];
      const look = () => { const x = [document.title, document.querySelector("#mg-state").childNodes[0]?.textContent.trim() || "", MG.job.state, !!MG.job.signs]; if (JSON.stringify(x) !== JSON.stringify(SEEN[SEEN.length - 1])) SEEN.push(x); };
      new MutationObserver(look).observe(document.querySelector("title"), { childList: true, characterData: true, subtree: true });
      new MutationObserver(look).observe(document.querySelector("#mg-state"), { childList: true, characterData: true, subtree: true });
    });
    await ev(async () => { await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/redo`, { pages: MG.job.pages.map((p) => p.name), what: "translate" }); });
    const ran = await until(() => SEEN.some((x) => x[2] !== "done") && MG.job.state === "done" && !MG.job.signs, null, 60000);
    await sleep(300);
    const seen = await ev(() => SEEN), nums = seen.map((x) => x[0]).filter((x) => /^\d+%$/.test(x)).map((x) => parseInt(x, 10));
    check(ran && nums.length >= 2 && nums.every((n, i) => !i || n >= nums[i - 1]) && nums.every((n) => n <= 99), `a real run: the browser's tab counts up and never back (${J(nums)})`, seen);
    check(seen[seen.length - 1][0] === "Done" && seen.findIndex((x) => x[0] === "Done") >= seen.length - 2, '... and says "Done" at the end, not before', seen);
    check(!seen.some((x) => /\d\s*\/\s*\d/.test(x[1])), "... no count of pages", seen);
    // (translated again: the pages' pictures went at once, so that all can be read is news again; it can be the matter of a moment)
    const from = seen.findIndex((x) => x[1].includes("You can start reading"));
    check(from < 0 || (from > 2 && seen.slice(from).every((x) => x[2] === "done" || x[1].includes("You can start reading"))), "... that the pages can be read comes once all are there again, and stays until Done", seen);

    // ---- from here on the server's answers are made up: S = what they say of the project
    let S = null, more = [];
    const T0 = Math.floor(Date.now() / 1000) - 75;
    const put = (d, s) => { if (!s) return d; const { pagesDone, ...rest } = s; for (const k of ["progress", "note", "work", "signs", "error", "redo"]) delete d[k];
      Object.assign(d, { note: "", error: "", redo: [], run_started: T0, finished: T0 - 100, updated: Date.now() / 1000 }, rest);
      if (Array.isArray(d.pages)) d.pages.forEach((p, i) => { p.done = i < (pagesDone ?? 3); }); else d.n_done = pagesDone ?? 3; return d; };
    const active = (j) => ["queued", "waiting", "downloading", "reading", "erasing", "translating", "lettering"].includes(j.state);
    let slow = null;   // (an answer held back: a promise)
    await page.route((u) => /\/api\/projects(\/[^/]+)?$/.test(u.pathname), async (route) => {
      if (route.request().method() !== "GET") { await route.fallback(); return; }
      const hold = slow, s = S, r = await route.fetch(), d = await r.json().catch(() => null);
      if (d && Array.isArray(d.jobs)) {
        d.jobs = d.jobs.map((j) => (j.id === jid ? put(j, s) : j)).concat(more);
        const at = d.jobs.filter((j) => active(j) && j.state !== "queued"); d.current = at[0]?.id || null; d.queue = d.jobs.filter((j) => j.state === "queued").map((j) => j.id);
      } else if (d && d.id === jid) put(d, s);
      if (hold && d && !d.jobs) await hold;
      await (d ? route.fulfill({ response: r, json: d }) : route.fulfill({ response: r })).catch(() => {});
    });
    // (two refreshes at once, as the events and the poll now and then are: what is said must still be said once)
    const show = async (s) => { S = s; await ev(async () => { await Promise.all([mgRefresh(), mgRefresh()]); await mgNowSync(); }); await sleep(120); };
    /** Every place that says how far the project is: its words, and the number in them. */
    const places = () => ev((id) => {
      const say = (e) => (e ? e.textContent.replace(/[\s\u00a0\u202f]+/g, " ").trim() : null), $1 = (s) => document.querySelector(s);
      const run = $1("#mg-now-body .is-run") || $1("#mg-now-body"), bar = $1("#mg-now-body .mg-now-bar"), pop = $1("#now-pop .mg-now-bar");
      // (a bar glides to its new length: measured where it comes to rest)
      for (const b of [bar, pop]) b?.getAnimations().forEach((a) => { if (a.transitionProperty) a.finish(); });
      const wide = (b) => (!b ? null : b.classList.contains("ind") ? "moves" : Math.round((100 * b.getBoundingClientRect().width) / b.parentElement.getBoundingClientRect().width));
      const w = { tab: document.title.replace(/[\s\u00a0\u202f]+/g, " "), head: $1("#mg-state").childNodes[0]?.textContent.replace(/[\s\u00a0\u202f]+/g, " ").trim() || "", cover: say($1(`#mg-jobs li[data-id="${id}"] .mg-j-s`)),
        now: say(run.querySelector(".mg-now-s")), pill: say($1("#now-pill .now-num")), box: say($1("#now-pop .now-pop-s")), reader: say($1("#mgr-status")) };
      return { w, n: Object.fromEntries(Object.entries(w).map(([k, v]) => [k, (/(\d+) ?%/.exec(v || "") || [])[1] ?? null])), bar: [wide(bar), wide(pop)], live: say($1("#now-live")),
        ring: $1("#now-pill .now-ring").style.getPropertyValue("--p"), marks: [...document.querySelectorAll("#mg-now-body .now-pg")].map((x) => (x.classList.contains("done") ? "done" : x.classList.contains("on") ? "turns" : "open")),
        stop: !$1("#mg-stop").hidden, resume: !$1("#mg-resume").hidden, ended: say($1("#mg-now-body .mg-now-fin")) || "", all: Object.values(w).join(" | ") };
    }, jid);
    const all = (p, n, skip = []) => Object.entries(p.n).every(([k, v]) => skip.includes(k) || v === (n === null ? null : String(n)));
    const NOCOUNT = (p) => !/\d\s*\/\s*\d|NaN|undefined|null/.test(p.all);

    // ---- a first run: the number rises, is one everywhere, never goes back; the words follow
    await page.goto(BASE + "/"); await ready();
    S = { state: "queued", pagesDone: 0 }; await open(); await ev(() => mgNowSync());
    await page.click("#now-pill"); await until(() => !document.querySelector("#now-pop").hidden);
    await ev(() => { mgrOpen(); });
    await show(S);
    let p = await places();
    check(all(p, null) && p.w.tab === "Waiting in line" && p.w.head === "Waiting in line" && NOCOUNT(p), "in the queue: the tab and the head say so, no number", p);
    await show({ state: "waiting", pagesDone: 0, note: "waiting: another program is using the graphics card", work: { pct: 0, readable: false } }); p = await places();
    const waits = await ev(() => t("state.waiting"));
    check(p.w.tab === waits && !p.n.tab && p.w.head.startsWith(waits) && NOCOUNT(p), "it waits for the graphics card: the tab says so instead of a number", p);
    const steps = [];
    for (const [state, step, pct, want] of [["reading", 1, 0, 0], ["reading", 3, 12, 12], ["erasing", 2, 40, 40], ["translating", 1, 38, 40], ["translating", 3, 71, 71]]) {
      await show({ state, pagesDone: 0, progress: { step, of: 3 }, note: "", work: { pct, readable: false } }); p = await places(); steps.push([pct, p.n, p.bar, p.ring]);
      const word = await ev((s) => t("state." + s), state);
      check(all(p, want) && p.w.tab === `${want}%` && p.w.head === `${word} · ${want}%` && p.ring === String(want) && (want ? p.bar.every((b) => Math.abs(b - want) <= 2) : p.bar.every((b) => b === "moves")) && NOCOUNT(p),
        `the server says ${pct}: ${want}% in all seven places, the bars as long${pct < want ? " (never back)" : ""}`, p);
      check(J(p.marks) === J([0, 1, 2].map((i) => (i === step - 1 ? "turns" : "open"))), `... the page at work (${step}) turns, no page looks finished`, p.marks);
    }
    await shot("translating");
    // the number stands still (a page or a sign can take a minute): a light passes through the filled part, and a bar drawn
    // anew goes on where it was; with reduced motion nothing moves
    const light = () => ev(() => ["#mg-now-body .mg-now-bar", "#now-pop .mg-now-bar"].map((q) => {
      const b = document.querySelector(q), a = b.getAnimations({ subtree: true }).find((x) => x.animationName === "now-light"); if (!a) return null;
      const off = Math.abs((a.effect.getComputedTiming().progress || 0) * 2600 - (Date.now() % 2600));
      return { runs: a.playState === "running", off: Math.min(off, 2600 - off), inside: getComputedStyle(b).overflow === "hidden" };
    }));
    const lit = [];
    for (let i = 0; i < 3; i++) { await ev(() => { mgNowRender(); }); await sleep(450); lit.push(...await light()); }
    check(lit.length === 6 && lit.every((x) => x && x.runs && x.inside && x.off < 400), "the number stands still: a light goes through the filled part of both bars, also when they are drawn anew", lit);
    await page.emulateMedia({ reducedMotion: "reduce" }); await sleep(150);
    const still = await light(), long = (await places()).bar;
    check(still.every((x) => x === null) && long.every((b) => Math.abs(b - 71) <= 2), "less motion wished: the bars stand, as long as before", { still, long });
    await page.emulateMedia({ reducedMotion: "no-preference" });
    check(p.live.endsWith("· 70%") && !p.live.includes("71%"), `a screen reader hears it every ten percent (${p.live})`);
    // the line beside Apply says the stage and the same number
    await show({ ...S, pagesDone: 3 });
    await ev(() => { mgrClose(); if (!edOn()) edOpen({ quiet: true }); }); await until(() => edOn() && !!document.querySelector("#mg-units textarea[data-tr]"));
    await ev(() => { const x = document.querySelector("#mg-units textarea[data-tr]"); x.value += " made-up"; x.dispatchEvent(new Event("input", { bubbles: true })); }); await sleep(300);
    const why = await ev(() => ({ s: document.querySelector("#ed-why-s").textContent, off: document.querySelector("#mg-apply").disabled }));
    check(why.off && why.s === "Translating · 71%", `the line beside Apply: "${why.s}"`, why);
    await ev(async () => { edThrow(); await edClose({ force: true }); mgrOpen(); });
    // the first page is lettered, then every page can be read
    await show({ state: "lettering", pagesDone: 1, progress: { step: 2, of: 3 }, work: { pct: 80, readable: false } }); p = await places();
    check(all(p, 80) && J(p.marks) === J(["done", "turns", "open"]) && !p.all.includes("You can start reading"), "a finished page loses its circle, the next one turns", p);
    await show({ state: "lettering", pagesDone: 3, progress: { step: 3, of: 3 }, note: "made-up note", work: { pct: 82, readable: true } }); p = await places();
    check(all(p, 82) && ["head", "cover", "now", "box", "reader"].every((k) => p.w[k].startsWith("You can start reading · 82%")) && p.w.tab === "82%" && !p.all.includes("made-up note"), 'every page can be read: "You can start reading" beside the number, without the stage\'s note', p);
    await shot("readable");
    await show({ state: "lettering", pagesDone: 3, progress: { step: 3, of: 3 }, work: { pct: 100, readable: true } }); p = await places();
    check(all(p, 99) && !/\bDone\b/.test(p.all), "still at work: 99% at most, not Done", p);

    // ---- the run has ended, the signs get their better letters: not done yet
    await quiet();
    const fin = T0 + 60, later = (left, pct, extra = {}) => ({ state: "done", pagesDone: 3, finished: fin, signs: { left, of: 3, pages: ["003", "002", "001"].slice(0, left).reverse(), ...extra }, work: { pct, readable: true } });
    const names = await ev(() => MG.job.pages.map((x) => x.name));
    check(J(names) === J(["001", "002", "003"]), "(the made-up pages' names)", names);
    await show(later(2, 99)); p = await places();
    const said1 = await toasts();
    check(all(p, 99) && p.w.head.startsWith("You can start reading · 99%") && !/\bDone\b/.test(p.w.tab + p.w.head + p.w.cover + p.w.now) && !p.ended.includes("ZZ") && p.stop && !p.resume, "every page is there, the signs are still to come: the same words and number go on, Stop is there, nothing says Done", p);
    check(said1.length === 1 && said1[0].endsWith("You can start reading"), `one message, that it can be read (${J(said1)})`);
    check(J(p.marks) === J(["done", "turns", "open"]), "the two pages whose signs are to come have their circles again, one turns", p.marks);
    await quiet(); await show({ state: "done", pagesDone: 3, finished: fin }); p = await places();
    const said2 = await toasts();
    check(p.w.tab === "Done" && p.w.head === "Done" && p.n.head === null && !p.w.pill && !p.all.includes("You can start reading") && !p.stop && p.ended.includes("ZZ"), "the last sign is done: Done everywhere, no number left, among the ended ones", p);
    check(said2.length === 1 && /is done|finished|Done/i.test(said2[0]), `one message, that it is done (${J(said2)})`);

    // ---- a second round opened for the first time in this tab (reloaded meanwhile)
    await page.goto(BASE + "/"); await ready(); S = later(1, 91); await open(); await ev(() => mgNowSync()); p = await places();
    check(p.w.tab === "91%" && p.w.head.startsWith("You can start reading · 91%"), "a page loaded during the second round says the same", p);
    // a new run: its own count, from the start
    await show({ state: "translating", pagesDone: 3, run_started: T0 + 300, progress: { step: 1, of: 3 }, work: { pct: 4, readable: true }, redo: [{ page: "001", what: "translate" }] }); p = await places();
    check(p.w.tab === "4%" && p.w.head === "Translating · 4%", "a page translated again in a finished project: a new count, and no word that the pages can be read now", p);

    // ... its picture goes while it is made and comes back: still no news, the other pages were there all along; no message at the end
    await quiet();
    const one = { run_started: T0 + 300, redo: [{ page: "003", what: "translate" }] }, gone = { state: "lettering", pagesDone: 2, work: { pct: 60, readable: false } };
    await show({ ...one, ...gone }); await show({ ...one, state: "lettering", pagesDone: 3, work: { pct: 90, readable: true } }); p = await places();
    check(all(p, 90, ["box", "reader"]) && p.w.head === "Lettering · 90%" && !p.all.includes("You can start reading"), "... also when its picture is back", p);
    await show({ ...later(1, 95), run_started: T0 + 300, finished: fin + 300 }); const mid = await places();
    await show({ state: "done", pagesDone: 3, run_started: T0 + 300, finished: fin + 300 }); p = await places();
    const said3 = await toasts();
    check(mid.w.tab === "95%" && p.w.tab === "Done" && !said3.length, `... its signs get their better letters, then Done, without a message (${J(said3)})`, mid);
    // every page made again: that they can all be read is news again
    const every = { run_started: T0 + 400, redo: ["001", "002", "003"].map((x) => ({ page: x, what: "translate" })) };
    await show({ ...every, ...gone, pagesDone: 0 }); await show({ ...every, state: "lettering", pagesDone: 3, work: { pct: 90, readable: true } }); p = await places();
    check(p.w.head === "You can start reading · 90%", "every page translated again: the words come when all are back", p);

    // ---- what the tab says when it does not go on; without a number; an answer that comes late
    const says = async (s) => { await show(s); return places(); };
    p = await says({ state: "stopped", pagesDone: 1, work: { pct: 40, readable: false } });
    check(p.w.tab === "Stopped" && p.w.head === "Stopped" && all(p, null, ["reader"]), "stopped: the tab says so", p);
    p = await says({ state: "failed", pagesDone: 1, error: "made-up trouble", work: { pct: 40, readable: false } });
    check(p.w.tab === "Failed" && p.w.head.startsWith("Failed"), "failed: the tab says so", p);
    p = await says({ state: "awaiting", pagesDone: 0, other_lang: { found: "ko", src: "ja" } });
    check(p.w.tab === "Waiting for your answer" && !p.n.tab, "a question is open: the tab says that it waits for an answer", p);
    p = await says({ state: "translating", pagesDone: 0, run_started: T0 + 600, progress: { step: 2, of: 3 } });
    check(p.w.tab === "Translating" && p.w.head === "Translating" && all(p, null) && p.bar[0] === "moves" && NOCOUNT(p), "no number from the server: no number anywhere, the bar moves", p);
    p = await says({ state: "translating", pagesDone: 0, run_started: T0 + 600, progress: { step: 2, of: 3 }, work: { pct: "x", readable: null } });
    check(all(p, null) && NOCOUNT(p), "a number that is none is no number", p);
    await show({ state: "translating", pagesDone: 0, run_started: T0 + 700, work: { pct: 50, readable: false } });
    let let1; slow = new Promise((ok) => { let1 = ok; });
    S = { ...S, work: { pct: 44, readable: false } }; const old = ev(() => mgRefresh()); await sleep(300); slow = null;
    await show({ ...S, work: { pct: 61, readable: false } }); let1(); await old; await sleep(200); p = await places();
    check(p.w.tab === "61%" && p.w.head === "Translating · 61%", "an older answer that comes late does not set it back", p);
    // the live line of the server is quicker than the next reading
    await ev((id) => window.mgOnEvent("project", { id, state: "translating", progress: { step: 3, of: 3 }, work: { pct: 66, readable: false }, note: "", error: "" }), jid); p = await places();
    check(p.w.tab === "66%" && p.n.head === "66" && p.n.cover === "66", "the server's live line moves it at once", p);

    // ... and newer than an answer that was on its way: pages of a finished project made again, asked for just before
    await show({ state: "done", pagesDone: 3, run_started: T0 + 700, finished: fin + 700 }); await quiet();
    const line = (d) => ev(([id, x]) => { window.mgOnEvent("project", { id, progress: null, note: "", error: "", ...x }); }, [jid, d]);
    const hold = () => { let go; slow = new Promise((ok) => { go = ok; }); return go; };
    await ev(() => { window.TABS = []; window.TABW = new MutationObserver(() => TABS.push(document.title)); TABW.observe(document.querySelector("title"), { childList: true, characterData: true, subtree: true }); });
    const go1 = hold(), first = ev(() => mgRefresh()); await sleep(300);
    const go2 = hold(); S = { state: "queued", pagesDone: 0, run_started: T0 + 700, finished: fin + 700 }; await line({ state: "queued" }); await sleep(300); slow = null;
    go1(); await first; await sleep(200); p = await places();
    check(p.w.tab === "Waiting in line" && p.w.head === "Waiting in line", "the live line spoke while an older answer was on its way: the older one does not bring Done back", p);
    go2(); await sleep(300); const tabs1 = await ev(() => TABS);
    check(!tabs1.includes("Done"), `... at no moment (${J(tabs1)})`);
    // the other way round: it ended while an answer was on its way; Done at once, and its pages are asked for once more
    await show({ state: "lettering", pagesDone: 1, run_started: T0 + 800, finished: fin + 700, work: { pct: 71, readable: false } }); await quiet();
    const go3 = hold(), third = ev(() => mgRefresh()); await sleep(300); slow = null;
    S = { state: "done", pagesDone: 3, run_started: T0 + 800, finished: fin + 800 }; await line({ state: "done" });
    go3(); await third; const whole = await until(() => MG.job.pages.every((x) => x.done) && document.title === "Done", null, 3000); await sleep(200);
    const said4 = await toasts(), tabs2 = await ev(() => { TABW.disconnect(); return TABS; });
    check(whole && tabs2[tabs2.length - 1] === "Done" && !tabs2.slice(tabs2.indexOf("Done")).some((x) => /%/.test(x)) && said4.length === 1, `it ended while an answer was on its way: Done, every page there, one message (${J(tabs2)}, ${J(said4)})`);

    // ---- another project at work: its number in the top bar, the open one's own words in the tab
    more = [{ id: "zz-other", title: "ZZ other project", state: "reading", progress: { step: 1, of: 9 }, options: { src: "ja", dst: "en" }, reader: {}, timings: {}, urls: [], uploads: [], n_pages: 9, n_done: 0, run_started: T0, updated: T0, work: { pct: 23, readable: false } }];
    p = await says({ state: "done", pagesDone: 3, finished: fin + 900 });
    check(p.w.tab === "Done" && p.n.pill === "23" && p.w.head === "Done", "another project is at work: the top bar has its number, the tab speaks of the open one", p);
    p = await says(later(2, 88));
    check(p.w.tab === "88%" && p.n.pill === "23" && p.w.pill.includes("+1") && p.n.head === "88", "... the open one's second round waits for it: its own number in head and tab, counted among the waiting ones", p);
    more = [];

    // ---- 15 languages: the words, the number as the language writes it, never a count of pages
    await page.click("#now-pill"); await until(() => !document.querySelector("#now-pop").hidden);
    await ev(() => mgrOpen());
    const bad = [];
    // a language whose words come late: until they are there the page goes on in the language before, none of it in English
    await ev(() => setUiLang("pl")); await until(() => uiLang() === "pl" && !i18nPackNeeded("pl"), null, 10000);
    await show({ state: "translating", pagesDone: 2, run_started: T0 + 950, progress: { step: 2, of: 3 }, work: { pct: 40, readable: false } });
    const src = await ev(() => i18nPackTag("pt").getAttribute("src")), file = src.split("/").pop(); let late; const wait = new Promise((ok) => { late = ok; });
    await page.route((u) => u.pathname.endsWith("/" + file.split("?")[0]), async (r) => { await wait; await r.continue().catch(() => {}); });
    const words = () => ev(() => [t("prog.read"), nowT("panel"), document.querySelector("#mg-now-body .mg-now-s")?.textContent.replace(/[\d.,%\s·]+.*$/, "") || ""]);
    const pl = await words(); await ev(() => setUiLang("pt")); await sleep(200); await ev(() => mgNowRender()); const between = await words();
    late(); await until(() => !i18nPackNeeded("pt"), null, 10000); await sleep(150); const pt = await words(), en = await ev(() => [I18N.en["prog.read"], NOW_I18N.en.panel]);
    check(J(between) === J(pl) && pl[0] !== en[0] && pt[0] !== en[0] && pt[0] !== pl[0] && pt[2] !== pl[2], "a language whose words come late: the page stays in the one before until they are there, then all of it changes", { pl, between, pt });
    for (const lang of await ev(() => LANG_ORDER.slice())) {
      await show({ state: "translating", pagesDone: 2, run_started: T0 + 1000, progress: { step: 2, of: 3 }, work: { pct: 57, readable: false } });
      await ev((x) => setUiLang(x), lang); await until((x) => uiLang() === x && document.documentElement.lang === x && !i18nPackNeeded(x), lang, 10000); await sleep(150);   // (its words are there)
     
      const a = await places(), counts = await ev(() => [0, 1, 2, 3].flatMap((d) => [tn("now.lettered", 3, { done: d }), t("list.pages", { done: d, n: 3 })]).map((x) => x.replace(/[\s\u00a0\u202f]+/g, " ").trim()));
      const title = await ev(() => t("doc.title"));
      await show({ state: "lettering", pagesDone: 3, run_started: T0 + 1000, progress: { step: 3, of: 3 }, work: { pct: 83, readable: true } }); const b = await places(), word = await ev(() => t("prog.read"));
      const pct = await ev(() => prPct(83).replace(/[\s\u00a0\u202f]+/g, " "));
      const right = all(a, 57) && NOCOUNT(a) && a.w.tab !== title && all(b, 83) && NOCOUNT(b) && b.w.tab === pct && ["head", "cover", "now", "box", "reader"].every((k) => b.w[k].startsWith(word))
        && !counts.some((c) => a.all.includes(c) || b.all.includes(c)) && (lang === "en" || word !== "You can start reading");
      if (!right) bad.push([lang, a.w, b.w]);
      await show({ state: "done", pagesDone: 3, finished: fin + 2000 });   // (the next language begins a count of its own)
      const c = await places(); if (c.w.tab !== await ev(() => t("state.done"))) bad.push([lang, "done", c.w.tab]);
    }
    check(!bad.length, "15 languages: one number in every place, the words of the language, no count of pages; the tab follows the language", bad);
    await ev(() => setUiLang("en")); await until(() => uiLang() === "en");

    // ---- a cover's state line on narrow and wide screens: where it wraps, the dot between two parts is not seen
    await ev(() => { mgrClose(); ncPopShow(false); });
    const dots = () => ev(() => {
      const R = document.querySelector("#mg-jobs li[data-id] .mg-j-s"), cs = getComputedStyle(R), edge = R.getBoundingClientRect().left + parseFloat(cs.paddingLeft) + parseFloat(cs.borderLeftWidth), right = R.getBoundingClientRect().right;
      const rg = document.createRange(), tw = document.createTreeWalker(R, NodeFilter.SHOW_TEXT), seen = [], bad = []; let cut = 0;
      for (let n; (n = tw.nextNode());) for (let i = 0; i < n.length; i++) {
        if (/\s/.test(n.data[i])) continue;
        rg.setStart(n, i); rg.setEnd(n, i + 1); const r = rg.getBoundingClientRect(); if (!r.width) continue;
        // (left of the text's edge: cut off there; by its middle: some fonts' dot is one letter wide, all but its middle empty)
        if ((r.left + r.right) / 2 < edge - 2 && n.data[i] === "·" && getComputedStyle(R.querySelector(".mg-j-w") || R).clipPath !== "none") { cut++; continue; }
        seen.push({ c: n.data[i], l: r.left, r: r.right, y: (r.top + r.bottom) / 2, h: r.height });
        if (r.right > right + 0.5 || r.left < edge - 0.5) bad.push("outside: " + n.data[i]);
      }
      for (const d of seen.filter((x) => x.c === "·")) {
        const row = seen.filter((x) => x !== d && Math.abs(x.y - d.y) < d.h / 2), mid = (d.l + d.r) / 2;
        if (!row.some((x) => x.r <= mid)) bad.push("a line begins with the dot"); if (!row.some((x) => x.l >= mid)) bad.push("a line ends with the dot");
        if (row.some((x) => x.l < mid + 1.5 && x.r > mid - 1.5)) bad.push("the dot lies on a letter");
      }
      return { bad, cut, shown: seen.filter((x) => x.c === "·").length, text: R.textContent };
    });
    const badDots = []; let cuts = 0, shown = 0;
    for (const lang of await ev(() => LANG_ORDER.slice())) {
      await ev((x) => setUiLang(x), lang); await until((x) => uiLang() === x && !I18N_WAS && document.documentElement.lang === x, lang, 10000); await sleep(100);
      for (const [k, s] of [["at work", { state: "lettering", pagesDone: 3, run_started: T0 + 4000, progress: { step: 3, of: 3 }, work: { pct: 82, readable: true } }], ["done", { state: "done", pagesDone: 3, finished: fin + 4000, timings: { total: 111 } }]]) {
        await show(s);
        for (const w of [320, 360, 414, 768, 1400]) { await page.setViewportSize({ width: w, height: 800 }); await sleep(40); const d = await dots(); cuts += d.cut; shown += d.shown; if (d.bad.length) badDots.push([lang, k, w, d.bad, d.text]);
          if (SHOTS && w === 360) await page.locator("#mg-jobs li[data-id]").first().screenshot({ path: path.join(SHOTS, `cover_${lang}_${k.replace(" ", "_")}.png`) }).catch(() => {}); }
      }
    }
    check(!badDots.length && cuts > 0 && shown > 0, `15 languages, 320 to 1400 px: a cover's state line begins or ends no line with the dot (${cuts} wrapped before a part, ${shown} dots between two)`, badDots);
    await ev(() => setUiLang("en")); await until(() => uiLang() === "en");

    // ---- at 320 px the head's words stand whole; closed: the page's own title
    await page.setViewportSize({ width: 320, height: 640 });
    await show({ state: "lettering", pagesDone: 3, run_started: T0 + 5000, work: { pct: 83, readable: true } });
    const wide = await ev(() => { const h = document.querySelector("#mg-state"), n = document.querySelector("#now-pill .now-num").getBoundingClientRect(); return { page: document.documentElement.scrollWidth, head: h.scrollWidth <= h.clientWidth + 1, num: n.right <= innerWidth && n.left >= 0 }; });
    check(wide.page <= 320 && wide.head && wide.num, "at 320 px nothing is wider than the screen", wide);
    await shot("phone_320"); await page.setViewportSize({ width: 1400, height: 900 });
    const before = await page.title();
    await ev(() => { MG.job = null; mgRender(); });
    check(before === "83%" && await page.title() === own, `closed: the page's own title again ("${before}" -> "${await page.title()}")`);
    check(!errors.length, "no page error", errors); check(!csp.length, "no CSP violation", csp);
  } catch (e) {
    fails.push("the test stopped: " + (e && e.stack || e)); log("FAIL:", e && e.stack || e);
  } finally {
    await browser.close().catch(() => {}); if (L) L.proc.kill();
  }
  log(`${pass} passed, ${fails.length} failed`);
  fails.forEach((f) => log("  FAILED:", f));
  process.exitCode = fails.length ? 1 : 0;
})();

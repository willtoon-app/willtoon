// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of a press that begins on one project while another one is on its way to the screen: it counts for the
// project it began on, never for the one that comes under the same finger (web/projects.js mgOpen, web/app.js PRESS).
// Made-up pictures and names only; the real page and server; the projects' states, prices and the answers to the presses are
// made up, and the other project's answer is held back until the button is down.
// Checked, your own PC: Stop, Delete, the chosen project comes all the same. Hosted: ▶ Continue with its price, the price button
// and its window, by mouse and with Space; held for so long that the other project is there: nothing is sent; the next press,
// Enter and the top bar work as always. The price that was pressed is the one that is sent. Then the account changes on the page (signed in by keyboard and by mouse, the list of
// projects late or not coming): nothing of the last account is left in the page. No page error, no CSP violation.
// Both versions: the mouse is held until the other project is there, and a key goes down meanwhile (Space, Enter): the release
// still does nothing. A double click and Enter held down, the other project comes meanwhile: only the first click counts. Which
// project stays: a late answer of the one that was left takes nothing from the screen; the one that stays is as it is by now;
// a project deleted while it is being read again does not come back.
// Usage: node tests/ui_press_owner.js [chromium|firefox|webkit]   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the
// Python that runs the app; UI_PRESS_OWNER_ONLY=account = the change of the account alone)
"use strict";
const path = require("path");
const NAME = process.argv[2] || "chromium", engine = require(path.join(process.env.HOME, "node_modules", "playwright"))[NAME];
const F = require("./ui_find.js"), { sleep, log } = F;
let pass = 0; const fails = [], ONLY = process.env.UI_PRESS_OWNER_ONLY || "";
const check = (ok, msg, more) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg, more === undefined ? "" : JSON.stringify(more).slice(0, 700)); } return ok; };

/** the tools for one page: as[id] = what the answers say of a project; hold(id) = its answer waits, until the returned call */
async function tools(page) {
  const ev = (f, a) => page.evaluate(f, a), until = (f, a, ms = 6000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
  // (dead: the project whose answer does not come; gone: the one the list has no more)
  const T = { as: {}, held: {}, sent: [], list: null, dead: "", gone: "", ev, until };
  await page.route((u) => /\/api\/projects(\/[^/]+)?$/.test(u.pathname), async (r) => {
    if (r.request().method() !== "GET") return r.fallback();
    const id = decodeURIComponent(new URL(r.request().url()).pathname.split("/")[3] || "");
    if (!id && T.list === "none") return r.abort().catch(() => {});
    const x = await r.fetch().catch(() => null); if (!x) return r.abort().catch(() => {});
    const d = await x.json().catch(() => null), put = (j) => (T.as[j.id] ? Object.assign(j, T.as[j.id]) : j);
    if (d?.jobs) d.jobs = d.jobs.filter((j) => j.id !== T.gone).map(put); else if (d?.id) put(d);
    if (id && T.held[id]) await T.held[id]; else if (!id && T.list) await T.list;
    if (id && T.dead === id) return r.abort().catch(() => {});
    await (d ? r.fulfill({ response: x, json: d }) : r.fulfill({ response: x })).catch(() => {});
  });
  // the presses' own requests: written down, answered with yes
  await page.route((u) => /\/api\/projects\/[^/]+\/(stop|resume|delete)$/.test(u.pathname), async (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    const p = new URL(r.request().url()).pathname.split("/");
    T.sent.push({ id: decodeURIComponent(p[3]), what: p[4] });
    await r.fulfill({ response: await r.fetch({ url: r.request().url().replace(/\/[^/]+$/, ""), method: "GET", postData: undefined }).catch(() => undefined), status: 200, json: { ok: true, queued: 1 } }).catch(() => r.abort().catch(() => {}));
  });
  T.hold = (id) => { let go; T.held[id] = new Promise((ok) => { go = ok; }); return () => { delete T.held[id]; go(); }; };
  T.open = async (id) => { await ev(async (i) => { await mgLoad(); await mgOpen(i); }, id); if (!(await until((i) => MG.job?.id === i, id))) throw new Error("not opened: " + id); T.sent.length = 0; };
  T.now = () => ev(() => MG.job?.id);
  // the other project is chosen (its cover pressed); its answer waits
  T.choose = async (id) => { const go = T.hold(id); await page.locator(`#mg-jobs li[data-id="${id}"] .mg-j-title`).first().click(); await sleep(150); return go; };
  T.over = async (sel) => { const e = page.locator(sel); await e.scrollIntoViewIfNeeded(); const b = await e.boundingBox(); await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2); };
  T.row = (id) => page.locator(`#mg-jobs li[data-id="${id}"] .mg-j-title`).first().click();
  return T;
}

/** a double click, and Enter held down (the browser clicks again and again), on the button `sel` of project one, and project
 * two comes after the first click: two is not touched; a press of its own counts. ready: before each part; own: is it two's? */
async function twice(T, page, who, sel, name, one, two, ready = async () => {}, own = (x) => x.id === two) {
  await ready(); await T.open(one); let go = await T.choose(two); await T.over(sel); await page.mouse.down(); go(); await sleep(300); await page.mouse.up();
  let there = await T.until((i) => MG.job?.id === i, two); await T.over(sel); await page.mouse.down({ clickCount: 2 }); await page.mouse.up({ clickCount: 2 }); await sleep(700);
  check(there && T.sent.length === 1 && T.sent[0].id === one, `${who}: a double click on ${name}, the other project comes between the two: the first alone counts`, { there, sent: T.sent });
  await ready(); T.sent.length = 0; await page.click(sel); await sleep(700); check(T.sent.length === 1 && own(T.sent[0]), `${who}: ... a click of its own counts`, T.sent);
  await ready(); await T.open(one); go = await T.choose(two); await page.focus(sel); await page.keyboard.down("Enter"); await sleep(300); go();
  there = await T.until((i) => MG.job?.id === i, two); await page.focus(sel); for (let i = 0; i < 4; i++) { await page.keyboard.down("Enter"); await sleep(60); } await sleep(600);
  check(there && T.sent[0]?.id === one && T.sent.every((x) => x.id === one), `${who}: Enter held on ${name} while the other project comes: that one is not touched`, { there, sent: T.sent });
  await page.keyboard.up("Enter"); await ready(); T.sent.length = 0; await page.focus(sel); await page.keyboard.press("Enter"); await sleep(700);
  check(T.sent.length === 1 && own(T.sent[0]), `${who}: ... Enter pressed anew counts`, T.sent);
}
/** the mouse is held on `sel` of project one until project two is there; then a key goes down, there or elsewhere: the release of
 * the mouse is still project one's press, nothing is sent. The other way round: Space held, Enter meanwhile (that one is two's). */
async function overlap(T, page, who, sel, name, one, two, ready = async () => {}) {
  for (const [how, at, key] of [["Space on the same button", sel, " "], ["Space on the top bar", "#now-pill", " "], ["Enter with the keyboard nowhere", "", "Enter"]]) {
    await ready(); await T.open(one); const go = await T.choose(two); await T.over(sel); await page.mouse.down(); go();
    const there = await T.until((i) => MG.job?.id === i, two, 9000); await sleep(200);
    if (at) await page.focus(at); else await T.ev(() => document.activeElement?.blur());
    await page.keyboard.down(key); await sleep(120); if (key === "Enter") await page.keyboard.up(key);
    await page.mouse.up(); await sleep(600); check(there && !T.sent.length, `${who}: the mouse held on ${name} until the other project is there, ${how} meanwhile: the release does nothing`, { there, sent: T.sent });
    if (key === " ") { await T.ev(() => document.activeElement?.blur()); await page.keyboard.up(key); }
    await T.ev(() => { if (!document.querySelector("#now-pop").hidden) ncPopShow(false); }); await sleep(300);
  }
  await ready(); T.sent.length = 0; await page.click(sel); await sleep(700); check(T.sent.length === 1 && T.sent[0].id === two, `${who}: ... the next press counts`, T.sent);
  await ready(); await T.open(one); const go = await T.choose(two); await page.focus(sel); await page.keyboard.down(" "); go();
  const there = await T.until((i) => MG.job?.id === i, two, 9000); await sleep(200); await page.focus(sel); await page.keyboard.press("Enter"); await sleep(700); const n = T.sent.length;
  await page.keyboard.up(" "); await sleep(700); check(there && n === 1 && T.sent[0].id === two && T.sent.length === 1, `${who}: Space held on ${name} until the other project is there, Enter meanwhile: Enter alone counts`, { there, n, sent: T.sent });
}
/** which project stays on the screen, and as it is by now, when the open one is read again after
 * something that was pressed on it (as after Hide or Apply: the list, then the project). mark: the time of its last change */
async function stays(T, who, one, two) {
  const mark = (n) => { T.as[one] = { ...T.as[one], updated: 1700000000 + n }; }, again = () => T.ev((i) => { window.WENT = mgOpen(i, true); }, one);
  const newest = () => T.until((i) => MG.job?.id === i && MG.job.updated === 1700000002, one, 4000);
  mark(1); await T.open(one); let free; T.list = new Promise((ok) => { free = ok; });
  await T.ev((i) => { window.WENT = (async () => { await mgLoad(); await mgOpen(i, true); })(); }, one); await T.row(two);
  const there = await T.until((i) => MG.job?.id === i, two); T.list = null; free(); await T.ev(() => WENT); await sleep(400); const now = await T.now();
  check(there && now === two, `${who}: the project that was left is read again late: the one on the screen stays`, { there, stays: now === two });
  // read again while the other one is chosen, whose answer does not come
  await T.open(one); mark(2); let go = T.hold(one); await again(); await sleep(150); T.dead = two; await T.row(two); await sleep(500); go();
  check(await newest(), `${who}: the chosen project does not come while this one is being read again: this one stays, as it is by now`, await T.ev(() => MG.job?.updated)); T.dead = "";
  // to be read again after the other one, and then a third one is chosen, which does not come
  mark(1); await T.open(one); go = await T.choose(two); mark(2); await again(); T.dead = "zz-none"; await T.ev(() => mgOpen("zz-none")); go();
  check(await newest(), `${who}: ... nor does a third one, chosen after it: the same`, await T.ev(() => MG.job?.updated)); T.dead = "";
  for (const [how, dead] of [["comes late", ""], ["does not come", one]]) {
    await T.open(one); go = T.hold(one); await again(); await sleep(150); T.gone = one;
    await T.ev(() => { window.WENT = mgAction("delete"); }); await sleep(500); T.dead = dead; go(); await T.ev(() => WENT); await sleep(600);
    const n = await T.now(); check(T.sent.length === 1 && T.sent[0].id === one && T.sent[0].what === "delete" && n === two, `${who}: deleted while it is being read again, the answer ${how}: the next one opens, it does not come back`, { sent: T.sent, back: n === one, now: n });
    T.gone = T.dead = "";
  }
}

(async () => {
  const browser = await engine.launch(), errors = [], csp = [];
  const local = async () => {
    const L = await F.localProject(browser, "ui_press_owner"); if (!L) { log("SKIP: the own-PC part: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); return; }
    const page = L.page, one = L.jid, two = await L.ev(async () => {
      const c = document.createElement("canvas"); c.width = 400; c.height = 560; const x = c.getContext("2d"); x.fillStyle = "#fff"; x.fillRect(0, 0, 400, 560); const b = await new Promise((r) => c.toBlob(r));
      const fd = new FormData(); fd.append("urls", ""); fd.append("title", "ZZ second"); fd.append("options", JSON.stringify({ ...mgFormOptions(), src: "ja", dst: "en" })); fd.append("pages", new File([b], "001.png", { type: "image/png" }), "001.png");
      return (await apiUpload("/api/projects", fd)).id; });
    await page.waitForFunction((i) => MGN.ev[i]?.d.state === "done" && MG.jobs.some((j) => j.id === i && j.state === "done"), two, { timeout: 45000 });
    const T = await tools(page), at = (state) => ({ state, note: "", error: "", progress: { step: 1, of: 3 }, run_started: Date.now() / 1000 - 9, since: Date.now() / 1000 - 9 });
    T.as[one] = at("reading"); T.as[two] = at("queued");
    await T.open(one); let go = await T.choose(two);
    await T.over("#mg-stop"); await page.mouse.down(); go(); await sleep(500); const mid = await T.now(); await page.mouse.up();
    check(mid === one && await T.until((i) => MG.job?.id === i, two), "your own PC: the button is down on Stop: the other project waits, and comes after the press", mid === one);
    check(T.sent.length === 1 && T.sent[0].id === one && T.sent[0].what === "stop", "your own PC: Stop stops the project it was pressed on", T.sent);
    await T.open(one); go = await T.choose(two); await T.over("#mg-stop"); await page.mouse.down(); go();
    const there = await T.until((i) => MG.job?.id === i, two, 9000); await sleep(200); await page.mouse.up(); await sleep(400);
    check(there && !T.sent.length, "your own PC: held until the other project is there: nothing is stopped", { there, sent: T.sent });
    await page.click("#mg-stop"); await sleep(300); check(T.sent.length === 1 && T.sent[0].id === two, "your own PC: the next press on Stop is the other project's", T.sent);
    await twice(T, page, "your own PC", "#mg-stop", "Stop", one, two); await overlap(T, page, "your own PC", "#mg-stop", "Stop", one, two);
    // deleted while the other one is on its way: that one comes, not the top of the list
    T.as[one] = { state: "done" }; T.as[two] = { state: "done" };
    await T.open(one); go = await T.choose(two); await T.ev(() => { window.WENT = mgAction("delete"); }); await sleep(400); go(); await T.ev(() => WENT);
    check(T.sent.length === 1 && T.sent[0].id === one && await T.until((i) => MG.job?.id === i && !document.querySelector("#mg-viewer").hidden, two), "your own PC: deleted while another one is on its way: that one opens", { sent: T.sent, now: await T.now() === two });
    await stays(T, "your own PC", one, two);
    errors.push(...L.errors); csp.push(...L.csp);
  };
  const parts = ONLY ? [] : [local()];
  for (const r of await Promise.allSettled(parts)) if (r.status === "rejected") check(false, "a part ran to its end: " + String(r.reason?.stack || r.reason).split("\n").slice(0, 4).join(" "));
  // (WebKit's notice that a size is told one frame later is no error)
  const real = errors.filter((e) => !(NAME === "webkit" && /ResizeObserver loop completed/.test(e)));
  check(!real.length, "no page error", real); check(!csp.length, "no CSP violation", csp);
  await browser.close().catch(() => {});
  log(`${pass} passed, ${fails.length} failed`); process.exit(fails.length ? 1 : 0);
})().catch((e) => { log("FAIL:", e.stack); process.exit(1); });

// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of what a finger does to menus, sheets and pages, in Chromium and WebKit, on seven phones, a tablet and a desk (a mouse there),
// against the local app (tests/e2e/stand_in_server.py: no model, no GPU):
//   the project's ⋯ menu: wherever its button stands, the open menu lies inside the screen and never on the button; a second
//     press on the button closes it; a press anywhere outside closes it and does nothing else (no event of it arrives at the
//     page, nothing opens, no page turns, no question comes); the press right after it works as usual;
//   two fingers never turn a page, on the project page and in Reader mode: both down at once, the second one later, the first
//     or the second one lifted first, the second one beside the page; one finger still turns it, but not a page zoomed in;
//   the top bar's ⋯ and Now: a second press on the button closes them, a press beside them too, and does nothing else;
//   the Lines sheet of Edit mode, also on three phones held sideways: its button stays free and closes it, so do a tap on the
//     grey handle and a pull down; with the keyboard up the field typed in stays in sight; zoomed in, the window keeps its size;
//   + Text box and Draw: a second finger ends the box or the stroke and makes none; a pen's goes on under the hand that holds it;
//   with a mouse: the click that closes a menu goes on; the sheet's head lets go of a mouse whose button is up;
//   a tablet held sideways: Edit mode shows the page at 95 % of Reader mode's size or more, row 1's buttons 40 px high.
// Taps are real ones in both browsers. Swipes and two fingers: real touch events in Chromium (Input.dispatchTouchEvent); WebKit
// takes none from a script, there (and in Chromium too) the page gets made-up events with the same lists of fingers.
// Usage: node tests/ui_reader_touch.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_TOUCH_SHOTS=<folder> saves screenshots; UI_TOUCH_KIND=chromium|webkit runs one browser, UI_TOUCH_SIZES=360x800,… some sizes)
const fs = require("fs");
const path = require("path");
const PW = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, sleep, log } = require("./ui_find.js");
const SHOTS = process.env.UI_TOUCH_SHOTS || "", J = JSON.stringify;
const PHONES = [[320, 568], [360, 640], [360, 800], [375, 667], [390, 844], [412, 915], [430, 932]], TABLET = [820, 1180], DESK = [1280, 720], SIDE = [[568, 320], [640, 360], [667, 375]], LYING = [[1180, 820], [1080, 810]], TALL = [960, 1000];
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const ONLY = (process.env.UI_TOUCH_SIZES || "").split(",").filter(Boolean);
// (a command to the browser that gets no answer ends the size, not the run)
const within = (p, what, ms = 8000) => { let t; return Promise.race([p, new Promise((ok, bad) => { t = setTimeout(() => bad(new Error("no answer: " + what)), ms); })]).finally(() => clearTimeout(t)); };
let pass = 0;
const fails = [];
function check(ok, what) { if (ok) { pass++; log("ok  ", what); } else { fails.push(what); log("FAIL", what); } }

// ---- in the page
// the menu opened with its button at every height it can stand at -> the places where the menu lies on it or leaves the screen
const PLACES = async () => {
  const b = document.querySelector("#rd-more"), m = document.querySelector("#rd-menu"), nav = document.querySelector("header .topnav"), out = { n: 0, bad: [], low: 1e9 };
  const wait = () => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));
  const from = () => document.querySelector("body > header").getBoundingClientRect().bottom, to = getComputedStyle(nav).position === "fixed" ? nav.getBoundingClientRect().top : innerHeight;
  rdMenu(false); scrollTo(0, 0); await wait();
  for (let y = Math.ceil(from()) + 2; y <= to - b.offsetHeight; y += 24) {
    scrollTo({ top: scrollY + b.getBoundingClientRect().top - y, behavior: "instant" }); await wait();
    const r = b.getBoundingClientRect(); if (Math.abs(r.top - y) > 2) continue;   // (the page ends there)
    b.click(); await wait();
    const q = m.getBoundingClientRect(), s = b.getBoundingClientRect(), why = [];
    if (m.hidden) why.push("not open");
    if (q.left < s.right && q.right > s.left && q.top < s.bottom && q.bottom > s.top) why.push("on its button");
    if (!b.contains(document.elementFromPoint(s.left + s.width / 2, s.top + s.height / 2))) why.push("the button is covered");
    if (q.left < 0 || q.right > document.documentElement.clientWidth || q.top < from() - 1 || q.bottom > to + 1) why.push("outside the screen");
    const last = [...m.querySelectorAll(".rd-mi")].filter((x) => x.getClientRects().length).pop(); last.scrollIntoView({ block: "nearest" });
    const l = last.getBoundingClientRect(); if (l.top < q.top - 1 || l.bottom > q.bottom + 1) why.push("its last entry cannot be reached");
    out.n++; out.low = Math.min(out.low, Math.round(q.height));
    if (why.length) out.bad.push(`${Math.round(s.top)}: ${why.join(", ")}`);
    if (!m.hidden) b.click();
    await wait();
  }
  return out;
};
// what a press may change
const STATE = () => ({ page: MG.page, job: MG.job.id, reader: MGR.open, edit: ED.open, hash: location.hash, top: document.querySelector("#top-menu")?.classList.contains("open") || false, now: document.querySelector("#now-pop")?.hidden ?? true,
  dlg: [...document.querySelectorAll(".overlay")].filter((x) => x.getClientRects().length).map((x) => x.id), lang: document.documentElement.lang });
// a point of each different thing outside the menu (not its last 16 px: the browser counts a finger that lands there as on the menu)
const OUTSIDE = () => {
  const seen = new Set(), l = [], near = ["#rd-menu", "#rd-more"].map((q) => document.querySelector(q).getBoundingClientRect());
  for (let y = 8; y < innerHeight; y += 18) for (let x = 8; x < innerWidth; x += 26) {
    if (near.some((r) => x > r.left - 16 && x < r.right + 16 && y > r.top - 16 && y < r.bottom + 16)) continue;
    const h = document.elementFromPoint(x, y); if (!h || h.closest(".rd-more-wrap") || h === document.documentElement) continue;
    const e = h.closest("a, button, select, summary, input, .mg-j, .mg-imgwrap, .topnav") || h, n = e.id || `${e.tagName.toLowerCase()}.${String(e.className?.baseVal ?? e.className).split(" ")[0]}`;
    if (seen.has(n)) continue;
    seen.add(n); l.push({ x, y, n });
  }
  return l;
};
// made-up fingers: steps [type, the fingers now down, the ones that changed], each finger [x, y, where it went down]
const FINGERS = async (steps) => {
  for (const [type, now, changed, on] of steps) {
    const f = ([x, y], i) => ({ identifier: i, clientX: x, clientY: y, target: document.querySelector(on) });
    const e = new Event(type, { bubbles: true, cancelable: true });
    Object.defineProperties(e, { touches: { value: now.map(f) }, targetTouches: { value: now.map(f) }, changedTouches: { value: changed.map(f) } });
    document.querySelector(on).dispatchEvent(e);
    await new Promise((ok) => setTimeout(ok, 20));
  }
};

async function menu(L, at, press) {
  const { page, ev } = L, asks = () => ev(() => window.__asked.length);
  const p = await ev(PLACES);
  check(p.n >= 3 && !p.bad.length, `${at} the open menu is clear of its button and inside the screen at ${p.n - p.bad.length} of ${p.n} places` + (p.bad.length ? ` (${p.bad.slice(0, 4).join(" | ")})` : ""));
  check(p.low >= 130, `${at} the menu shows three entries or more at each of them (lowest ${p.low} px)`);
  const spot = () => ev(() => { const r = document.querySelector("#rd-more").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
  const isOpen = () => ev(() => !document.querySelector("#rd-menu").hidden);
  const put = async (part) => { await ev((f) => { rdMenu(false); const b = document.querySelector("#rd-more"); scrollTo({ top: scrollY + b.getBoundingClientRect().top - (70 + (innerHeight - 190) * f), behavior: "instant" }); }, part); await sleep(120); };
  const open = async () => { if (!await isOpen()) { await press(...await spot()); await sleep(250); } return isOpen(); };
  const asked = await asks();
  for (const f of [0, .5, 1]) {
    await put(f); const o = await open(), s = await spot();
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${at.replace(/ /g, "_")}_menu${f * 10}.jpg`), type: "jpeg", quality: 75, scale: "css" });
    await press(...s); await sleep(250);
    const q = await asks() > asked ? await ev(() => window.__asked.pop()) : "";
    check(o && !await isOpen() && !q, `${at} the button at ${Math.round(s[1])}: one press opens, the next closes` + (q ? ` (a question came: ${q.slice(0, 40)})` : ""));
  }
  if (at.includes(DESK.join("x"))) return;   // (a mouse: see mouse())
  // ---- beside it
  await put(.4);
  await ev(() => { window.__got = []; if (!window.__gotOn) { window.__gotOn = true; ["pointerdown", "touchstart", "mousedown", "click"].forEach((k) => document.addEventListener(k, (e) => { if (!e.target.closest?.(".rd-more-wrap")) window.__got.push(k); }, true)); } });
  await open(); const list = await ev(OUTSIDE), was = await ev(STATE), stays = [], did = [];
  for (const q of list) {
    if (!await open()) { stays.push(`${q.n}: the menu did not open`); break; }
    await ev(() => { window.__got = []; });
    await press(q.x, q.y); await sleep(480);
    if (await isOpen()) stays.push(`${q.n} at ${q.x},${q.y}, where now is ` + await ev(([x, y]) => { const h = document.elementFromPoint(x, y), m = document.querySelector("#rd-menu").getBoundingClientRect(); return `${h?.id || h?.className || h?.tagName}; the menu ${[m.left, m.top, m.right, m.bottom].map(Math.round)}`; }, [q.x, q.y]));
    const now = await ev(STATE), got = await ev(() => window.__got);
    if (J(now) !== J(was) || got.length || await asks() > asked) { did.push(`${q.n}: ${got.join("+") || J(now)}`); if (J(now) !== J(was)) break; }
  }
  check(list.length >= 4 && !stays.length, `${at} a press outside closes the menu, on ${list.length} things` + (stays.length ? ` (stays: ${stays.slice(0, 6).join(", ")})` : ""));
  check(!did.length, `${at} and does nothing else` + (did.length ? ` (${did.length}: ${did.slice(0, 4).join(" | ")})` : ""));
}
// the press after the closing one, at once
async function next(L, at, press) {
  const { ev } = L;
  await ev(() => { rdMenu(false); document.querySelector(".rd-turn").scrollIntoView({ block: "center", behavior: "instant" }); }); await sleep(200);
  const pt = await ev(() => { rdMenu(true); const b = [...document.querySelectorAll(".rd-turn button")].find((x) => !x.disabled && x.getClientRects().length); window.__was = MG.page; const r = b.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
  const free = await ev(OUTSIDE), a = free.find((q) => q.n === "main.") || free[0];
  await press(a.x, a.y); const shut = await ev(() => document.querySelector("#rd-menu").hidden), same = await ev(() => MG.page === window.__was);
  await press(...pt); await sleep(300);
  check(shut && same && await ev(() => MG.page !== window.__was), `${at} the press right after the closing one works (a page turned)`);
}

async function fingers(L, at, real) {
  const { ev, page } = L;
  const PARTS = [["the project page", "#mg-stage", () => { if (MGR.open) mgrClose(); MG.page = 1; mgRender(); document.querySelector("#mg-stage").scrollIntoView({ block: "center", behavior: "instant" }); }, () => MG.page],
    ["Reader mode", "#mgr-stage", () => { if (!MGR.open) mgrOpen("tr"); if (MGR.strip) mgrSetStrip(false); mgrTo(1); }, () => MGR.page]];
  for (const [nm, q, ready, where] of PARTS) {
    const c = async () => { await ev(ready); await sleep(250); return ev((s) => { const r = document.querySelector(s).getBoundingClientRect(), t = Math.max(r.top, 70), b = Math.min(r.bottom, innerHeight - 80); return { x: (r.left + r.right) / 2, y: (t + b) / 2, d: Math.min(150, innerWidth * .3) }; }, q); };
    const g = await c(), A = [g.x + g.d, g.y], A2 = [g.x - g.d, g.y + 8], B = [g.x - 20, g.y + 40], B2 = [g.x - 20 - g.d, g.y + 48], start = await ev(where);
    const ways = {
      "both at once": [["touchstart", [A, B], [A, B], q], ["touchmove", [A2, B2], [A2, B2], q], ["touchend", [], [A2, B2], q]],
      "the second one later, the first lifted first": [["touchstart", [A], [A], q], ["touchstart", [A, B], [B], q], ["touchend", [B], [A2], q], ["touchend", [], [B2], q]],
      "the second one later and lifted first": [["touchstart", [A], [A], q], ["touchstart", [A, B], [B], q], ["touchend", [A2], [B2], q], ["touchend", [], [A2], q]],
      "the second one beside the page": [["touchstart", [A], [A], q], ["touchstart", [A, [20, 20]], [[20, 20]], "body"], ["touchend", [A2], [[20, 20]], "body"], ["touchend", [], [A2], q]],
    };
    for (const [w, steps] of Object.entries(ways)) {
      await c(); await ev(FINGERS, steps); await sleep(150); const now = await ev(where);
      check(now === start, `${at} ${nm}, two fingers, ${w}: the page stays (${start} -> ${now})`);
    }
    await c(); await ev(FINGERS, [["touchstart", [A], [A], q], ["touchmove", [A2], [A2], q], ["touchend", [], [A2], q]]); await sleep(150);
    check(await ev(where) !== start, `${at} ${nm}: one finger still turns the page`);
    await c(); await ev(VIEW, { scale: 2, height: await ev(() => innerHeight / 2), width: await ev(() => innerWidth / 2) });
    await ev(FINGERS, [["touchstart", [A], [A], q], ["touchmove", [A2], [A2], q], ["touchend", [], [A2], q]]); await sleep(150); const zs = await ev(where); await ev(VIEW, null);
    check(zs === start, `${at} ${nm}, zoomed in: one finger turns nothing (${start} -> ${zs})`);
    if (!real) continue;
    const touch = (type, pts) => within(real.send("Input.dispatchTouchEvent", { type, touchPoints: pts.map(([x, y], id) => ({ x, y, id })) }), `${type} with ${pts.length}`);
    const go = async (a, z, n = 10) => { for (let i = 1; i <= n; i++) { touch("touchMove", a.map((p, k) => [p[0] + (z[k][0] - p[0]) * i / n, p[1] + (z[k][1] - p[1]) * i / n])).catch(() => {}); await sleep(24); } };   // (a move may stay unanswered while the browser zooms)
    await c(); await touch("touchStart", [A]); await sleep(40); await touch("touchStart", [A, B]); await go([A, B], [A2, B2]); await touch("touchEnd", []); await sleep(350);
    check(await ev(where) === start, `${at} ${nm}, a real two-finger drag: the page stays`);
    await c(); const m = [g.x, g.y], near = [[m[0] - 20, m[1]], [m[0] + 20, m[1]]], far = [[m[0] - g.d, m[1] - 20], [m[0] + g.d, m[1] + 20]];
    await touch("touchStart", near); await go(near, far); await touch("touchEnd", []); await sleep(400); const zoomed = await ev(() => visualViewport.scale), after = await ev(where);
    if (after === start) { await touch("touchStart", [A]); await go([A], [A2]); await touch("touchEnd", []); await sleep(350); check(await ev(where) === start, `${at} ${nm}, really zoomed in: a real finger turns nothing`); }
    await touch("touchStart", far); await go(far, near); await touch("touchEnd", []); await sleep(300);
    check(zoomed > 1.2 && after === start && await ev(where) === start, `${at} ${nm}, a real pinch: zoomed to ${zoomed.toFixed(1)}, the page stays (${start} -> ${after})`);
    await ev(() => {}); if (await ev(() => visualViewport.scale) > 1.05) await real.send("Emulation.setPageScaleFactor", { pageScaleFactor: 1 });
  }
  await ev(() => { if (MGR.open) mgrClose(); }); await sleep(200);
  // ---- a swipe over the page while the menu is open only closes it
  await ev(() => { MG.page = 1; mgRender(); document.querySelector("#rd-more").scrollIntoView({ block: "center", behavior: "instant" }); rdMenu(true); }); await sleep(200);
  const s = await ev(() => { const r = document.querySelector("#mg-stage").getBoundingClientRect(), y = Math.min(r.top + 60, innerHeight - 90); const x = [.8, .65, .5, .4].find((k) => document.elementFromPoint(innerWidth * k, y)?.closest?.("#mg-stage")); return { y, x, on: !!x }; }), W = page.viewportSize().width;
  const a = [W * (s.x || .8), s.y], z = [W * .1, s.y + 6];
  if (real && s.on) {
    const touch = (type, pts) => within(real.send("Input.dispatchTouchEvent", { type, touchPoints: pts.map(([x, y]) => ({ x, y })) }), type);
    await touch("touchStart", [a]); for (let i = 1; i <= 10; i++) { await touch("touchMove", [[a[0] + (z[0] - a[0]) * i / 10, a[1]]]); await sleep(16); } await touch("touchEnd", []);
  } else await ev(FINGERS, [["touchstart", [a], [a], "#mg-stage"], ["touchmove", [z], [z], "#mg-stage"], ["touchend", [], [z], "#mg-stage"]]);
  await sleep(500);
  const e = await ev(() => ({ open: !document.querySelector("#rd-menu").hidden, page: MG.page }));
  check(!e.open && e.page === 1, `${at} a swipe over the page with the menu open closes it and turns nothing ${J(e)}`);
}

// the page's own view of the screen, made up: the keyboard (less height) or a zoom (scale)
const VIEW = (o) => {
  window.__vv ||= Object.getOwnPropertyDescriptor(window, "visualViewport");
  if (!o) { Object.defineProperty(window, "visualViewport", window.__vv); edVv(); return; }
  Object.defineProperty(window, "visualViewport", { value: Object.assign(new EventTarget(), { width: innerWidth, height: innerHeight, offsetTop: 0, offsetLeft: 0, scale: 1 }, o), configurable: true });
  edVv();
};
// ---- the top bar's ⋯ and Now
async function pops(L, at, press) {
  const { page, ev } = L;
  await ev(() => { rdMenu(false); scrollTo(0, 0); }); await sleep(150);
  for (const [nm, btn, inside, isOpen] of [["the top menu", "#top-more", "#top-menu, #top-more", () => document.querySelector("#top-menu").classList.contains("open")], ["Now", "#now-pill", "#now-pop, #now-pill", () => !document.querySelector("#now-pop").hidden]]) {
    const c = await ev((q) => { const r = document.querySelector(q)?.getBoundingClientRect(); return r?.width ? [r.left + r.width / 2, r.top + r.height / 2] : null; }, btn);
    if (!c) continue;   // (a wide bar has no ⋯)
    if (at.includes(DESK.join("x"))) { await press(...c); await sleep(250); const o = await ev(isOpen); await press(...c); await sleep(450); check(o && !await ev(isOpen), `${at} ${nm}: one click on its button opens, the next closes`); continue; }
    await press(...c); await sleep(250); const o = await ev(isOpen); await press(...c); await sleep(450);
    check(o && !await ev(isOpen), `${at} ${nm}: one press on its button opens, the next closes`);
    await ev((q) => { window.__in = q; window.__got = []; if (!window.__gotP) { window.__gotP = true; ["pointerdown", "touchstart", "mousedown", "click"].forEach((k) => document.addEventListener(k, (e) => { if (!e.target.closest?.(window.__in)) window.__got.push(k); }, true)); } }, inside);
    await press(...c); await sleep(250);
    const list = await ev((q) => { const seen = new Set(), l = [], near = [...document.querySelectorAll(q + ", #top-more-items")].map((x) => x.getBoundingClientRect()).filter((r) => r.width);
      for (let y = 8; y < innerHeight; y += 22) for (let x = 8; x < innerWidth; x += 30) { if (near.some((r) => x > r.left - 16 && x < r.right + 16 && y > r.top - 16 && y < r.bottom + 16)) continue;
        const h = document.elementFromPoint(x, y); if (!h || h.closest(q) || h === document.documentElement) continue; const n = h.id || h.closest("[id]")?.id + " " + h.tagName; if (seen.has(n)) continue; seen.add(n); l.push({ x, y, n }); } return l.slice(0, 12); }, inside);
    if (await ev(isOpen)) { await press(...c); await sleep(450); }
    const was = await ev(STATE), stays = [], did = [];
    for (const q of list) {
      if (!await ev(isOpen)) { await press(...c); await sleep(250); }
      await ev(() => { window.__got = []; }); await press(q.x, q.y); await sleep(480);
      if (await ev(isOpen)) stays.push(q.n);
      const got = await ev(() => window.__got), now = await ev(STATE); now.top = was.top; now.now = was.now;
      if (got.length || J(now) !== J(was)) { did.push(`${q.n}: ${got.join("+") || J(now)}`); if (J(now) !== J(was)) break; }
    }
    if (await ev(isOpen)) { await press(...c); await sleep(300); }
    check(list.length >= 3 && !stays.length, `${at} ${nm}: a press beside it closes it, on ${list.length} things` + (stays.length ? ` (stays: ${stays.slice(0, 6).join(", ")})` : ""));
    check(!did.length, `${at} ${nm}: and does nothing else` + (did.length ? ` (${did.length}: ${did.slice(0, 4).join(" | ")})` : ""));
  }
}
// ---- a mouse: the click beside an open menu closes it and goes on, on the project's menu, the top menu and Now
async function mouse(L, at) {
  const { page, ev } = L;
  for (const [nm, open, isOpen] of [["the project's menu", () => rdMenu(true), () => !document.querySelector("#rd-menu").hidden], ["Now", () => ncPopShow(true), () => !document.querySelector("#now-pop").hidden], ["the top menu", () => topMenu(true), () => document.querySelector("#top-menu").classList.contains("open")]]) {
    await ev(() => { document.querySelector(".rd-turn").scrollIntoView({ block: "center", behavior: "instant" }); }); await sleep(200);
    await ev(open); await sleep(250); const o = await ev(isOpen);
    const p = await ev(() => { const b = [...document.querySelectorAll(".rd-turn button")].find((x) => !x.disabled && x.getClientRects().length), r = b.getBoundingClientRect(), a = [r.left + r.width / 2, r.top + r.height / 2]; window.__was = MG.page; return [...a, b.contains(document.elementFromPoint(...a))]; });
    await page.mouse.click(p[0], p[1]); await sleep(300); const turned = await ev(() => MG.page !== window.__was), shut = !await ev(isOpen);
    check(o && p[2] && turned && shut, `${at} ${nm}, a mouse: the click on a page button closes it and turns the page ${J({ open: o, free: p[2], turned, shut })}`);
  }
}
// ---- the project's menu with its button only partly in sight: a mouse's press beside it moves nothing under the click
async function partly(L, at) {
  const { page, ev } = L;
  for (const end of ["top", "bottom"]) {
    await ev((e) => { rdMenu(false); document.activeElement?.blur(); const r = document.querySelector("#rd-more").getBoundingClientRect(); scrollBy({ top: e === "top" ? r.top + r.height / 2 : r.top + r.height / 2 - innerHeight, behavior: "instant" }); }, end); await sleep(250);
    const cut = await ev(() => { const r = document.querySelector("#rd-more").getBoundingClientRect(); return (r.top < 0 && r.bottom > 0) || (r.top < innerHeight && r.bottom > innerHeight); });
    if (!cut) continue;   // (the page does not scroll that far)
    await ev(() => rdMenu(true)); await sleep(250);
    const y0 = await ev(() => scrollY); await page.mouse.move(3, 400); await page.mouse.down(); await sleep(150);
    const q = await ev(() => ({ y: scrollY, shut: document.querySelector("#rd-menu").hidden, back: document.activeElement?.id })); await page.mouse.up(); await sleep(150);
    check(q.shut && q.y === y0, `${at} the project's menu, its button half out of sight (${end}): the press beside it closes it, the page stays ${J([y0, q])}`); return;
  }
  check(false, `${at} the project's menu: its button could not be put half out of sight`);
}
// ---- a tall window with a mouse: pressed in the sheet's head, let go outside it, back over it
async function head(L, at) {
  const { page, ev } = L, down = () => ev(() => { const q = document.querySelector("#ed-lines"); return { top: Math.round(q.getBoundingClientRect().top), pulled: q.style.transform || "", words: String(getSelection()).trim() }; });
  await ev(async () => { if (!ED.open) await edOpen(); }); await sleep(700); await ev(() => { rdCardClose(false); edPick(null); edSheet(true); }); await sleep(500);
  const r = await ev(() => { const q = document.querySelector("#ed-lines .ln-dhead").getBoundingClientRect(); return [q.left + q.width / 2, q.top + 12, q.top, q.bottom]; }), one = await down();
  // (the browser can let go outside the page unheard; here the head hears nothing of it)
  await page.mouse.move(r[0], r[1]); await page.mouse.down(); await page.mouse.move(r[0], r[2] - 40); await page.mouse.up(); await page.mouse.move(r[0], r[1] + 4); await page.mouse.move(r[0], r[3] - 4, { steps: 4 }); await sleep(300);
  const two = await down(); check(await ev(() => ED.sheet) && J(one) === J(two), `${at} the sheet does not follow a mouse whose button is up ${J([one, two])}`);
  await page.mouse.move(r[0] - 200, r[1]); await page.mouse.down(); await page.mouse.move(r[0] + 100, r[1] + 20, { steps: 6 }); const mid = await down(); await page.mouse.up(); await sleep(500); const end = await down();
  check(mid.pulled && !mid.words && end.top === one.top && !end.pulled, `${at} pulled with the mouse it moves, no word is selected, let go it springs back ${J([mid, end])}`);
  await ev(async () => { edSheet(false); await edClose({ force: true }); }); await sleep(300);
}
// ---- a tablet held sideways: the page's size against Reader mode's, and row 1
async function lying(L, at) {
  const { ev } = L;
  await ev(async () => { if (ED.open) await edClose({ force: true }); MG.page = 1; mgRender(); mgrOpen("tr"); if (MGR.strip) mgrSetStrip(false); MGR.view = "tr"; MGR.fit = "page"; mgrRender(); }); await sleep(700);
  const reader = await ev(() => { const h = [...document.querySelectorAll("#mgr-stage img.mgr-img")].find((x) => x.getClientRects().length).getBoundingClientRect().height; mgrClose(); return h; });
  await ev(() => edOpen()); await sleep(900);
  const q = await ev(() => { const s = document.querySelector("#mg-stage .mg-tr img").getBoundingClientRect(), row = document.querySelector("#ed .ed-top").getBoundingClientRect(), low = [], out = [];
    for (const b of document.querySelectorAll("#ed .ed-top button")) { if (!b.getClientRects().length || getComputedStyle(b).visibility === "hidden") continue; const r = b.getBoundingClientRect(); if (r.width < 2) continue; if (r.height < 39.9 || r.width < 39.9) low.push(`${b.id || b.textContent.trim()} ${r.width}x${r.height}`); if (r.top < row.top - .5 || r.bottom > row.bottom + .5) out.push(b.id || b.textContent.trim()); }
    return { desk: !edPhone(), touch: edTouch(), edit: s.height, row: row.height, low, out }; });
  if (SHOTS) await L.page.screenshot({ path: path.join(SHOTS, `${at.replace(/ /g, "_")}_lying.jpg`), type: "jpeg", quality: 80, scale: "css" });
  check(q.desk && q.touch && q.edit >= reader * .95 - .01 && !q.low.length && !q.out.length, `${at} held sideways: the page at ${(100 * q.edit / reader).toFixed(1)} % of Reader mode's size, row 1's buttons 40 px or more ${J({ reader, ...q })}`);
  // side by side: the hand lands on one picture, then the pen draws on the other: the dashed box stands where the pen draws
  await ev(() => edView("side")); await sleep(600); await ev(() => document.querySelector("#ms-add").click()); await sleep(300);
  const pair = await ev(async () => {
    const w = [...document.querySelectorAll("#mg-stage .mg-imgwrap")].filter((x) => x.getClientRects().length), send = (el, t, how, x, y) => { const r = el.getBoundingClientRect(); el.dispatchEvent(new PointerEvent("pointer" + t, { bubbles: true, cancelable: true, pointerId: how === "pen" ? 91 : 92, pointerType: how, isPrimary: true, button: t === "move" ? -1 : 0, buttons: t === "up" ? 0 : 1, clientX: r.left + r.width * x, clientY: r.top + r.height * y })); };
    if (w.length !== 2) return { pictures: w.length };
    send(w[0], "down", "touch", .5, .5); const hand = w[0].contains(document.querySelector("#ms-rect"));
    send(w[1], "down", "pen", .3, .3); send(w[1], "move", "pen", .6, .45);
    const r = { pictures: 2, hand, pen: w[1].contains(document.querySelector("#ms-rect")), boxes: document.querySelectorAll(".ms-rect").length };
    send(w[0], "up", "touch", .5, .5); send(w[1], "up", "pen", .6, .45); await new Promise((ok) => setTimeout(ok, 400)); r.box = !!MS.box; msCardClose(); MS.box = null; if (MS.adding) msEndAdd(); return r; });
  check(pair.hand && pair.pen && pair.boxes === 1 && pair.box, `${at} side by side, the hand on one picture, the pen on the other: the dashed box is the pen's ${J(pair)}`);
  await ev(() => { edView("tr"); return edClose({ force: true }); }); await sleep(300);
}
// ---- Edit mode's Lines sheet
async function sheet(L, at, press, real) {
  const { page, ev } = L, open = () => ev(() => ED.sheet), shot = async (nm) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${at.replace(/ /g, "_")}_${nm}.jpg`), type: "jpeg", quality: 80, scale: "css" }); };
  await ev(async () => { if (!ED.open) await edOpen(); }); await sleep(700);
  if (!await ev(() => edPhone())) { log("    ", at, "has the desk's lines column"); return ev(() => edClose({ force: true })); }
  await ev(() => { rdCardClose(false); edPick(null); edSheet(false); document.querySelector("#ed-lines").scrollTop = 0; }); await sleep(400);   // (the list keeps its place from the size before)
  const b = await ev(() => { const r = document.querySelector("#ed-lines-btn").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
  const up = async () => { if (!await open()) { await press(...b); await sleep(450); } return open(); }, still = () => ev(() => ED.open && !document.querySelector("#ed-ask:not([hidden])"));
  const o = await up(), free = await ev(() => { const e = document.querySelector("#ed-lines-btn"), r = e.getBoundingClientRect(); let n = 0, all = 0; for (let y = r.top + 3; y < r.bottom - 2; y += 4) for (let x = r.left + 3; x < r.right - 2; x += 8) { all++; if (e.contains(document.elementFromPoint(x, y))) n++; } return Math.round(100 * n / all); });
  await shot("lines"); check(o && free === 100, `${at} the Lines sheet is open and leaves its button free (${free} %)`);
  const row = await ev(() => { const c = document.querySelector("#ed-lines"), q = c.getBoundingClientRect(), r = lnRows()[0].querySelector(".mg-u-src").getBoundingClientRect(), f = lnRows()[0].querySelector("textarea[data-tr]").getBoundingClientRect(); return { sheet: Math.round(q.height), src: r.top >= q.top && r.bottom <= Math.min(q.bottom, innerHeight), field: Math.round(Math.min(f.bottom, q.bottom, innerHeight) - f.top) }; });
  check(row.src && row.field >= 36, `${at} its first line can be read with its field ${J(row)}`);
  await press(...b); await sleep(450); check(!await open() && await still(), `${at} a second press on Lines closes the sheet, Edit mode stays`);
  const top = () => ev(() => { const r = document.querySelector("#ed-lines").getBoundingClientRect(); return [r.left + r.width / 2, r.top + 10]; });
  await up(); await press(...await top()); await sleep(450); check(!await open() && await still(), `${at} a tap on the grey handle closes it`);
  // pulled down by its handle: real touches in Chromium, made-up pointer events in WebKit
  const pull = async (dy) => {
    await up(); const [x, y] = await top();
    if (real) {
      const touch = (type, pts) => within(real.send("Input.dispatchTouchEvent", { type, touchPoints: pts.map(([a, c]) => ({ x: a, y: c })) }), type);
      await touch("touchStart", [[x, y]]); for (let i = 1; i <= 8; i++) { touch("touchMove", [[x, y + dy * i / 8]]).catch(() => {}); await sleep(45); } await touch("touchEnd", []);
    } else await ev(async ([a, c, d]) => { const t = document.elementFromPoint(a, c); for (const [k, v] of [["pointerdown", 0], ["pointermove", d / 2], ["pointermove", d], ["pointerup", d]]) { t.dispatchEvent(new PointerEvent(k, { bubbles: true, cancelable: true, pointerId: 77, pointerType: "touch", isPrimary: true, button: k === "pointermove" ? -1 : 0, clientX: a, clientY: c + v })); await new Promise((ok) => setTimeout(ok, 140)); } }, [x, y, dy]);
    await sleep(450); return { open: await open(), at: await ev(() => Math.round(document.querySelector("#ed-lines").getBoundingClientRect().top)), scrolled: await ev(() => document.querySelector("#ed-lines").scrollTop) };
  };
  const place = await up() && (await top())[1] - 10, little = await pull(30), far = await pull(110);
  check(little.open && Math.abs(little.at - place) <= 1, `${at} pulled down a little it springs back ${J(little)}`);
  check(!far.open && await still(), `${at} pulled down it closes ${J(far)}`);
  // typing in a line, the keyboard up (45 % of the height), the screen moved up by it or not
  for (const pan of [0, 1]) {
    await up(); const v = await ev(() => Math.round(innerHeight * .55));
    const f = await ev((first) => { if (first) { rdCardClose(false); edPick(null); } const q = lnRows().find((x) => !x.classList.contains("skip")).querySelector("textarea[data-tr]"), box = document.querySelector("#ed-lines"); box.scrollTop += q.getBoundingClientRect().top - box.getBoundingClientRect().top - box.clientHeight / 2; const r = q.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }, !pan);
    await press(...f); await sleep(500);
    if (!pan) check(await ev(() => document.activeElement?.matches("#ed-lines textarea[data-tr]")), `${at} the first press on a line's field in the sheet puts the cursor there`);
    await ev(VIEW, { height: v, offsetTop: pan ? await ev(() => innerHeight) - v : 0 }); await sleep(900);
    const k = await ev(() => { const vv = window.visualViewport, a = vv.offsetTop, z = a + vv.height, q = document.querySelector("#ed-lines").getBoundingClientRect(), f = document.activeElement, r = f.getBoundingClientRect(), h = document.elementFromPoint((r.left + r.right) / 2, Math.max(r.top, q.top) + 12);
      return { kb: document.querySelector("#ed").classList.contains("ed-kb"), sheet: [Math.round(q.top - a), Math.round(q.bottom - a)], of: Math.round(vv.height), field: Math.round(Math.min(r.bottom, z, q.bottom) - Math.max(r.top, a, q.top)), high: Math.round(r.height), on: f.contains(h), is: f.tagName }; });
    if (!pan) await shot("keyboard");
    check(k.kb && k.sheet[0] === 52 && k.sheet[1] === k.of && k.is === "TEXTAREA" && k.field >= Math.min(40, k.high) && k.on, `${at} the keyboard up${pan ? ", the screen moved" : ""}: the sheet has the room over it and the field is in sight ${J(k)}`);
    await ev(() => document.activeElement.blur()); await ev(VIEW, null); await sleep(250);
  }
  // the keyboard comes in two steps (a row of suggestions, another kind of keys)
  await up(); const g = await ev(() => { rdCardClose(false); edPick(null); const l = lnRows().filter((x) => !x.classList.contains("skip")), q = l[l.length - 1].querySelector("textarea[data-tr]"), box = document.querySelector("#ed-lines"); q.focus({ preventScroll: true }); box.scrollTop += q.getBoundingClientRect().bottom - box.getBoundingClientRect().top - box.clientHeight * .8; return innerHeight; });
  for (const part of [.72, .5]) { await ev(VIEW, { height: Math.round(g * part) }); await sleep(700); }
  const grown = await ev(() => { const q = document.querySelector("#ed-lines").getBoundingClientRect(), r = document.activeElement.getBoundingClientRect(); return { is: document.activeElement.tagName, seen: Math.round(Math.min(r.bottom, q.bottom, visualViewport.height) - Math.max(r.top, q.top)), high: Math.round(r.height) }; });
  check(grown.is === "TEXTAREA" && grown.seen >= Math.min(40, grown.high), `${at} the keyboard grows a second time: the field stays in sight ${J(grown)}`);
  await ev(() => document.activeElement.blur()); await ev(VIEW, null); await sleep(250);
  await ev(() => edSheet(false)); await sleep(300);
  // with Find open the sheet begins under Find's bar and ends at the window's edge
  await ev(() => { fdOpen(); edSheet(true); }); await sleep(600);
  // (its slide has ended: the same place in 5 frames one after the other)
  await ev(async () => { const q = document.querySelector("#ed-lines"); for (let i = 0, n = 0, was = null; i < 240 && n < 5; i++) { await new Promise((ok) => requestAnimationFrame(ok)); const t = q.getBoundingClientRect().top; n = t === was ? n + 1 : 0; was = t; } });
  const fd = await ev(() => { const b = document.querySelector("#fd").getBoundingClientRect(), q = document.querySelector("#ed-lines").getBoundingClientRect(), r = { bar: Math.round(b.bottom), sheet: [Math.round(q.top), Math.round(q.bottom)], of: innerHeight, sheeted: ED.sheet, find: !document.querySelector("#fd").hidden }; edSheet(false); fdClose(); return r; }); await sleep(300);
  check(fd.find && fd.sheeted && fd.sheet[1] === fd.of && Math.abs(fd.sheet[0] - fd.bar) <= 2, `${at} with Find open the sheet lies between its bar and the window's edge ${J(fd)}`);
  // zoomed in with two fingers: no keyboard, the window keeps its size and its place
  const size = () => ev(() => { const r = document.querySelector("#ed").getBoundingClientRect(); return [r.top, r.bottom, document.querySelector("#ed").classList.contains("ed-kb"), document.querySelector("#ed-tools").getClientRects().length > 0]; }), one = await size();
  await ev(VIEW, { scale: 2.5, height: await ev(() => innerHeight / 2.5), width: await ev(() => innerWidth / 2.5), offsetTop: 120, offsetLeft: 60 }); const two = await size(); await ev(VIEW, null);
  check(J(one) === J(two) && !two[2] && two[3], `${at} Edit mode zoomed in keeps its window and its tools ${J([one, two])}`);
}
// ---- two fingers in + Text box and Draw (Edit mode is open)
async function second(L, at, real) {
  const { page, ev } = L;
  await ev(() => { rdCardClose(false); edPick(null); edSheet(false); document.querySelector("#ed-page").scrollTop = 0; }); await sleep(250);
  const go = async (q, steps) => {   // steps: [what, finger, x, y]; the fingers down are kept for Chromium's list
    const down = new Map();
    for (const [k, id, x, y] of steps) {
      if (k === "up") down.delete(id); else down.set(id, [x, y]);
      if (real) { const pts = [...down].map(([i, [a, c]]) => ({ x: a, y: c, id: i })); const s = within(real.send("Input.dispatchTouchEvent", { type: k === "down" ? "touchStart" : k === "up" ? "touchEnd" : "touchMove", touchPoints: pts }), k); if (k === "move") s.catch(() => {}); else await s; }
      else await ev(([sel, t, i, a, c]) => document.querySelector(sel).dispatchEvent(new PointerEvent(t, { bubbles: true, cancelable: true, pointerId: 60 + i, pointerType: "touch", isPrimary: i === 0, button: t === "pointermove" ? -1 : 0, clientX: a, clientY: c })), [q, "pointer" + k, id, x, y]);
      await sleep(40);
    }
    await sleep(500);
  };
  const spot = (q) => ev((sel) => { const r = document.querySelector(sel).getBoundingClientRect(), a = document.querySelector("#ed-page").getBoundingClientRect(), t = Math.max(r.top, a.top) + 90, b = Math.min(r.bottom, a.bottom, innerHeight) - 20; return [(r.left + r.right) / 2, t, b]; }, q);
  const two = ([x, t, b]) => { const h = (b - t) / 4; return [["down", 0, x - 20, t + h], ["move", 0, x - 26, t + h], ["down", 1, x + 20, t + 2 * h], ["move", 0, x - 60, t + h - 10], ["move", 1, x + 60, t + 2 * h + 20], ["up", 0], ["move", 1, x + 70, t + 3 * h], ["up", 1]].map(([k, i, a, c]) => [k, i, a ?? x, c ?? t + h]); };
  const one = ([x, t, b]) => [["down", 0, x - 60, t + 10], ...[1, 2, 3, 4, 5, 6, 7, 8].map((k) => ["move", 0, x - 60 + 15 * k, t + 10 + (b - t - 20) * k / 8]), ["up", 0, x + 60, b - 10]];   // (0.4 s)
  const W = "#mg-stage .mg-tr .mg-imgwrap", box = () => ev(() => ({ adding: MS.adding, box: !!MS.box, card: !!document.querySelector("#ms-card"), rect: !!document.querySelector("#ms-rect") }));
  await ev(() => document.querySelector("#ms-add").click()); await sleep(300);
  // a pen and the hand that holds it (made-up events: no browser here sends a pen's); the hand first or the pen first
  const pen = (q, steps) => ev(async ([sel, l]) => { for (const [t, how, x, y] of l) { document.querySelector(sel).dispatchEvent(new PointerEvent("pointer" + t, { bubbles: true, cancelable: true, pointerId: how === "pen" ? 91 : 92, pointerType: how, isPrimary: true, button: t === "move" ? -1 : 0, buttons: t === "up" ? 0 : 1, clientX: x, clientY: y })); await new Promise((ok) => setTimeout(ok, 40)); } await new Promise((ok) => setTimeout(ok, 400)); }, [q, steps]);
  const hand = ([x, t, b], first) => { const p = [["down", "pen", x - 50, t + 10], ["move", "pen", x, (t + b) / 2]], h = [["down", "touch", x + 40, b - 5], ["move", "touch", x + 44, b - 4]]; return [...(first ? [...h, ...p] : [...p, ...h]), ["up", "touch", x + 44, b - 4], ["move", "pen", x + 50, b - 10], ["up", "pen", x + 50, b - 10]]; };
  for (const first of [false, true]) {
    await pen(W, hand(await spot(W), first)); const q = await ev(() => ({ adding: MS.adding, box: MS.box, card: !!document.querySelector("#ms-card") }));
    check(q.box && q.card && !q.adding && q.box[2] - q.box[0] > 40, `${at} + Text box, a pen${first ? " after the hand" : ", then the hand"} on the glass: the pen's box is made ${J(q)}`);
    await ev(() => { msCardClose(); MS.box = null; if (!MS.adding) document.querySelector("#ms-add").click(); }); await sleep(300);
  }
  await go(W, two(await spot(W))); const a = await box();
  check(a.adding && !a.box && !a.card && !a.rect, `${at} + Text box, two fingers: no box, no card, still waiting for one ${J(a)}`);
  if (!a.adding) { await ev(() => { msCardClose(); MS.box = null; document.querySelector("#ms-add").click(); }); await sleep(300); }
  // a swipe is no box: nearly straight up, straight across, too small; the tool stays taken and nothing is said
  const flat = async () => { if (real) await within(real.send("Emulation.setPageScaleFactor", { pageScaleFactor: 1 }), "zoom off"); await ev(() => { document.querySelector("#ed-page").scrollTop = 0; }); await sleep(250); };
  await flat();
  const said = () => ev(() => [...document.querySelectorAll("#toast div")].map((x) => x.textContent.trim()).filter(Boolean).join(" | "));
  const hush = () => ev(() => document.querySelectorAll("#toast div").forEach((x) => x.remove())); await hush();
  for (const [nm, aside, dy, quick] of [["up", 4, -150, false], ["up, quick, drifting aside", 0, -130, true], ["across", 120, 5, false], ["a tap", 1, 1, false]]) {
    const [x, t, b] = await spot(W), y = dy < 0 ? b - 6 : (t + b) / 2, far = dy < 0 ? Math.max(t - 40, y + dy) - y : dy, dx = quick ? Math.max(13, Math.abs(far) / 5) : aside;
    if (quick && !real) await ev(([sel, a, c, d, f]) => { const w = document.querySelector(sel); for (const [k, u, v] of [["pointerdown", 0, 0], ["pointermove", d / 2, f / 2], ["pointerup", d, f]]) w.dispatchEvent(new PointerEvent(k, { bubbles: true, cancelable: true, pointerId: 61, pointerType: "touch", isPrimary: true, button: k === "pointermove" ? -1 : 0, clientX: a + u, clientY: c + v })); }, [W, x - 50, y, dx, far]);
    else if (quick) { const T1 = (type, p) => within(real.send("Input.dispatchTouchEvent", { type, touchPoints: p }), type); await T1("touchStart", [{ x: x - 50, y }]); await T1("touchMove", [{ x: x - 50 + dx / 2, y: y + far / 2 }]); await T1("touchMove", [{ x: x - 50 + dx, y: y + far }]); await T1("touchEnd", []); }
    else await go(W, [["down", 0, x - 50, y], ["move", 0, x - 50 + dx / 2, y + far / 2], ["move", 0, x - 50 + dx, y + far], ["up", 0, x - 50 + dx, y + far]]);
    await sleep(200); const q = await box(), words = await said();
    check(q.adding && !q.box && !q.card && !q.rect && !words, `${at} + Text box, a swipe (${nm}): no box, the tool stays taken, nothing is said ${J({ ...q, words })}`);
    if (!q.adding) { await ev(() => { msCardClose(); MS.box = null; document.querySelector("#ms-add").click(); }); await hush(); await sleep(300); }
  }
  // two real fingers scroll the page and zoom while the tool is taken
  if (real) {
    const T2 = (type, p) => within(real.send("Input.dispatchTouchEvent", { type, touchPoints: p.map(([x, y], id) => ({ x, y, id })) }), type), pa = () => ev(() => [document.querySelector("#ed-page").scrollTop, visualViewport.scale, document.querySelector("#ed-page").scrollHeight - document.querySelector("#ed-page").clientHeight]);
    await flat(); const [x, t, b] = await spot(W), s0 = await pa(), h = Math.min(120, b - t - 10);
    if (s0[2] > 60) {
      await T2("touchStart", [[x - 30, b - 5], [x + 30, b - 5]]); for (let i = 1; i <= 10; i++) { T2("touchMove", [[x - 30, b - 5 - h * i / 10], [x + 30, b - 5 - h * i / 10]]).catch(() => {}); await sleep(24); } await T2("touchEnd", []).catch((e) => log("    ", at, String(e.message), "(what the page shows decides)")); await sleep(400);
      const s1 = await pa(), q = await box(); check(s1[0] > s0[0] + 20 && q.adding && !q.card, `${at} + Text box, two real fingers scroll the page, the tool stays taken ${J([s0, s1, q])}`);
    }
    const [x2, t2, b2] = await spot(W), m = (t2 + b2) / 2;
    await T2("touchStart", [[x2 - 20, m], [x2 + 20, m]]); for (let i = 1; i <= 10; i++) { T2("touchMove", [[x2 - 20 - 8 * i, m], [x2 + 20 + 8 * i, m]]).catch(() => {}); await sleep(24); } await T2("touchEnd", []).catch((e) => log("    ", at, String(e.message), "(what the page shows decides)")); await sleep(400);
    const s2 = await pa(), q2 = await box(); check(s2[1] > 1.2 && q2.adding && !q2.card, `${at} + Text box, two real fingers zoom, the tool stays taken ${J([s2, q2])}`);
    await flat();
  }
  await go(W, one(await spot(W))); const c = await box();
  check(c.box && c.card, `${at} + Text box, one finger after that: the box and its card ${J(c)}`);
  await ev(() => { MS.adding = false; MS.box = null; msCardClose(); msControls(); }); await sleep(250);
  await ev(() => document.querySelector("#dr-open").click()); await page.waitForFunction(() => DR.open && DR.ed?.ready, null, { timeout: 30000 }); await ev(() => drTool("brush")); await sleep(400);
  const D = "#dr-stage", n = () => ev(async () => { await DR.queue; return DR.ed.undo.length; }), n0 = await n();
  await go(D, two(await spot(D))); const n1 = await n(); await go(D, one(await spot(D))); const n2 = await n();
  check(n1 === n0 && n2 === n0 + 1, `${at} Draw, two fingers draw nothing, one finger after that draws ${J([n0, n1, n2])}`);
  for (const first of [false, true]) {
    const m0 = await n(); await pen(D, hand(await spot(D), first)); const m1 = await n(), u = await ev(() => ({ how: DR.how, drag: !!DR.drag }));
    check(m1 === m0 + 1 && u.how === "pen" && !u.drag, `${at} Draw, a pen${first ? " after the hand" : ", then the hand"} on the glass: one stroke, the pen's ${J([m0, m1, u])}`);
  }
  await ev(async (k) => { for (let i = 0; i < 20 && DR.ed.undo.length > k; i++) { await drQ(() => drUndo()); await DR.queue; } ovClose("dr-ed", false); }, n0); await sleep(300);
}

(async () => {
  for (const kind of ["chromium", "webkit"].filter((k) => !process.env.UI_TOUCH_KIND || k === process.env.UI_TOUCH_KIND)) {
    const browser = await PW[kind].launch();
    for (const [sizes, opts] of [[[...PHONES, TABLET], { hasTouch: true, isMobile: true, deviceScaleFactor: 2 }], [[DESK], {}]]) {
      const L = await localProject(browser, "ui_reader_touch", { viewport: { width: sizes[0][0], height: sizes[0][1] }, ...opts });
      if (!L) { log("no Python for the app: skipped"); process.exit(0); }
      const press = opts.hasTouch ? (x, y) => L.page.touchscreen.tap(x, y) : (x, y) => L.page.mouse.click(x, y);
      try {
        // (every question is answered with no: on a page without the repair a press can reach "Delete this project")
        await L.ev(() => { document.querySelector("#toast").style.display = "none"; window.__asked = []; window.confirm = (m) => { window.__asked.push(String(m)); return false; }; });
        const real = opts.hasTouch && kind === "chromium" ? await L.ctx.newCDPSession(L.page) : null;
        for (const [w, h] of sizes) {
          if (ONLY.length && !ONLY.includes(`${w}x${h}`)) continue;
          const at = `${kind} ${w}x${h}`;
          await L.page.setViewportSize({ width: w, height: h }); await sleep(400);
          try {
            await L.ev(() => { if (MGR.open) mgrClose(); MG.page = 1; mgRender(); }); await sleep(200);
            await menu(L, at, press); await next(L, at, press);
            await pops(L, at, press);
            if (!opts.hasTouch) { await mouse(L, at); await partly(L, at); }
            if (opts.hasTouch) { await fingers(L, at, real); await sheet(L, at, press, real); if (await L.ev(() => ED.open)) await second(L, at, real); }
          } catch (err) { check(false, `${at} the script stopped: ${String(err.message).slice(0, 300)}`); }
          if (real) await within(real.send("Emulation.setPageScaleFactor", { pageScaleFactor: 1 }), "zoom off").catch(() => {});
          await L.ev(async () => { if (window.__vv) Object.defineProperty(window, "visualViewport", window.__vv); if (ED.open) await edClose({ force: true }); }).catch(() => {}); await sleep(200);
        }
        if (opts.hasTouch) for (const [w, h] of SIDE) {
          if (ONLY.length && !ONLY.includes(`${w}x${h}`)) continue;
          const at = `${kind} ${w}x${h}`;
          await L.page.setViewportSize({ width: w, height: h }); await sleep(400);
          try { await L.ev(() => { if (MGR.open) mgrClose(); MG.page = 1; mgRender(); }); await sheet(L, at, press, real); if (await L.ev(() => ED.open)) await second(L, at, real); } catch (err) { check(false, `${at} the script stopped: ${String(err.message).slice(0, 300)}`); }
          if (real) await within(real.send("Emulation.setPageScaleFactor", { pageScaleFactor: 1 }), "zoom off").catch(() => {});
          await L.ev(async () => { if (window.__vv) Object.defineProperty(window, "visualViewport", window.__vv); if (ED.open) await edClose({ force: true }); }).catch(() => {}); await sleep(200);
        }
        for (const [w, h] of opts.hasTouch ? LYING : [TALL]) {
          if (ONLY.length && !ONLY.includes(`${w}x${h}`)) continue;
          const at = `${kind} ${w}x${h}`;
          await L.page.setViewportSize({ width: w, height: h }); await sleep(400);
          try { await (opts.hasTouch ? lying : head)(L, at); } catch (err) { check(false, `${at} the script stopped: ${String(err.message).slice(0, 300)}`); }
          await L.ev(async () => { if (ED.open) await edClose({ force: true }); }).catch(() => {}); await sleep(200);
        }
        if (SHOTS && kind === "webkit") L.csp = L.csp.filter((v) => !/style-src-elem inline/.test(v));   // (its screenshots add a style of their own, as in ui_why.js)
        check(L.errors.length === 0 && L.csp.length === 0, `${kind} no page error ${[...L.errors, ...L.csp].slice(0, 3).join(" | ")}`);
      } finally { await L.ctx.close().catch(() => {}); L.proc.kill(); }
    }
    await browser.close();
  }
  log(`${pass} ok, ${fails.length} failed`);
  fails.forEach((f) => log("  FAIL", f));
  process.exit(fails.length ? 1 : 0);
})();

// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the letter size shown at once in ✎ Edit mode (web/frames.js frAsk / frAuto1 / frSized, web/lines.js,
// web/reader.js) against the local app: the real server with the stand-in worker (no model, no GPU), its first two pages
// answered here with made-up lines of every kind (a balloon with room, a full one, a caption, a sound effect, a lettering
// of its own, a line kept as the original, a column of vertical text, a frame set by hand, a small balloon).
// Checked: A− / A+ on the bar, the row's − / + / ↺, a typed number and ↑ / ↓ in the field show the line's letters in the
// new size at once, with no request; the note of a move comes once, not at every press; a number half typed changes
// nothing; the bar stays under the pointer; larger only as far as the balloon goes, never smaller than automatic; a line
// that fills its place: A+ leaves its number, nothing is there to apply, and one sentence says why, not at every press;
// a smaller size counts from the size the letters have, a lettering of its own by exactly what is asked for; a frame that
// was only moved goes along with its letters; a frame pulled larger brings no letters above the size aimed at;
// moved and resized and another size together, what 💾 Apply then sends; the size put back = nothing left to apply; Undo
// and Redo; another page and back, changes on two pages; the page read again elsewhere, or translated again; a line being lettered; a line kept as the original; the picture
// not loaded yet; no erased page to be had; the zoom; Side by side; an Apply that fails; Reader mode shows none of it; a
// phone's bar and line card; the hosted page: the same, with no request; no page error, no CSP violation. Sizes no letters
// have in a line's report (a project file made by hand): every sum ends at once, and the page goes on.
// Usage: node tests/ui_size_preview.js [chromium|firefox|webkit|sums]   (sums: those sums alone, without a browser; Playwright from
// ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app; UI_SIZE_SHOTS=<folder> saves screenshots)
const fs = require("fs");
const path = require("path");
const KIND = process.argv[2] || "chromium";
const browserType = require(path.join(process.env.HOME, "node_modules", "playwright"))[KIND];
const F = require("./ui_find.js"), { localProject, sleep, log } = F;
const SHOTS = process.env.UI_SIZE_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
let pass = 0;
const fails = [], J = JSON.stringify;
function check(ok, what) { if (ok) { pass++; log("ok  ", what); } else { fails.push(what); log("FAIL", what); } }
const near = (a, b, d = 0.02) => typeof a === "number" && Math.abs(a - b) <= d;

const PW = 1000, PH = 1400;
// c = the middle of the letters, rows × rw = their rows (v: columns), size = the letters' size, target = the size aimed at
const LINES = [
  { id: 1, balloon: [60, 60, 460, 400], c: [260, 230], rows: 3, rw: 170, size: 30, target: 30 },
  { id: 2, balloon: [540, 60, 940, 400], c: [740, 230], rows: 5, rw: 280, size: 30, target: 40, mode: "small" },
  { id: 3, bbox: [60, 480, 460, 560], c: [260, 520], rows: 2, rw: 330, size: 26, target: 26 },
  { id: 4, kind: "sfx", bbox: [560, 460, 860, 620], c: [710, 540], rows: 1, rw: 200, size: 60, mode: "per-piece" },
  { id: 5, bbox: [60, 640, 400, 740], c: [230, 690], rows: 1, rw: 200, size: 40, mode: "agent",
    look: { by: "agent", spec: { letter_height_px: 28, lines: ["OPEN"], center: [230, 690] } } },
  { id: 6, bbox: [560, 660, 900, 740], c: [730, 700], rows: 1, rw: 200, size: 30, target: 30, keep: true },
  { id: 7, balloon: [60, 820, 380, 1300], c: [220, 1060], rows: 2, rw: 200, size: 32, target: 32, dir: "v" },
  { id: 8, box: [540, 860, 900, 1060], c: [720, 960], rows: 2, rw: 200, size: 28, target: 28, mode: "user" },
  { id: 9, balloon: [560, 1100, 960, 1380], c: [760, 1240], rows: 2, rw: 220, size: 30, target: 34, most: 33 },
  { id: 10, box: [404, 1230, 536, 1290], px: 24, c: [470, 1260], rows: 1, rw: 110, size: 24, target: 36, mode: "user" },
  { id: 11, balloon: [396, 760, 536, 900], c: [466, 830], rows: 2, rw: 104, size: 20, target: 20 },
];
const pitch = (l) => (l.dir === "v" ? 1.2 : 1.18) * l.size;
/** the letters' own box, and the report's `area` (a quarter of the size around them; a hand frame: the frame) */
const inkOf = (l) => { const a = l.rw / 2, b = (l.rows * pitch(l)) / 2, [x, y] = l.c; return l.dir === "v" ? [x - b, y - a, x + b, y + a] : [x - a, y - b, x + a, y + b]; };
const areaOf = (l) => (l.box ? l.box : inkOf(l).map((v, i) => Math.round(v + (i < 2 ? -l.size / 4 : l.size / 4))));
const unitOf = (l) => ({ id: l.id, kind: l.kind || "text", bbox: l.bbox || (l.balloon ? [l.balloon[0] + 90, l.balloon[1] + 90, l.balloon[2] - 90, l.balloon[3] - 90] : l.box),
  bubble: !!l.balloon, ...(l.balloon ? { balloon: l.balloon } : {}), src: `テスト${l.id}`, tr: `Made-up line ${l.id}`, low: false, keep: !!l.keep, area: areaOf(l), box: l.box || null, px: l.px || null,
  fit: { size: l.size, lines: l.rows, mode: l.mode || "fit", dir: l.dir || "h", ...(l.target ? { target: l.target } : {}), ...(l.most ? { most: l.most } : {}) }, scale: null, font: null, dir: null, pending: false, src_read: null,
  ...(l.look ? { lettering: "agent", look: l.look } : {}) });
/** the page drawn in the browser: with the letters (bars for their rows), or without -> PNG */
const drawPage = (page, letters) => page.evaluate(([W, H, L, on]) => {
  const c = document.createElement("canvas"); c.width = W; c.height = H; const g = c.getContext("2d");
  g.fillStyle = "rgb(214,220,228)"; g.fillRect(0, 0, W, H);
  for (const l of L) {
    if (l.balloon) { const [a, b, x, y] = l.balloon; g.beginPath(); g.ellipse((a + x) / 2, (b + y) / 2, (x - a) / 2, (y - b) / 2, 0, 0, 7); g.fillStyle = "#fff"; g.fill(); g.lineWidth = 4; g.strokeStyle = "#111"; g.stroke(); }
    if (!on) continue;
    g.fillStyle = "#111"; const p = (l.dir === "v" ? 1.2 : 1.18) * l.size;
    for (let i = 0; i < l.rows; i++) {
      const o = (i - (l.rows - 1) / 2) * p, t = l.size * .7;
      if (l.dir === "v") g.fillRect(l.c[0] + o - t / 2, l.c[1] - l.rw / 2, t, l.rw); else g.fillRect(l.c[0] - l.rw / 2, l.c[1] + o - t / 2, l.rw, t);
    }
  }
  return c.toDataURL("image/png").split(",")[1];
}, [PW, PH, LINES, letters]).then((b) => Buffer.from(b, "base64"));

/** The first two pages answered here. S.way = what 💾 Apply gets: "ok" (lettered at once) | "refuse" (an error) |
 * "queue" (on its way until S.land(ok)); S.slow = the lettered pictures wait for S.go(); S.noClean = no erased page. */
async function standIn(L, OUT, CLEAN) {
  const S = { way: "ok", slow: null, noClean: false, sent: [], posts: [], waiting: null, rev: 0, err: null, busy: false, reading: false };
  const mine = Object.fromEntries(["001", "002"].map((n) => [n, { name: n, w: PW, h: PH, v: 100, done: true, units: LINES.map(unitOf) }]));
  S.unit = (n, id) => mine[n].units.find((u) => u.id === id);
  // the first page read again by somebody else: "reading" = it has no lines; "read" = one line more, the others a number on
  S.lines = null;
  S.again = (how) => {
    const p = mine["001"]; S.lines = S.lines || p.units; S.reading = how === "reading"; S.rev += 1; p.v += 1; p.done = !S.reading;
    p.units = S.reading ? [] : how === "read" ? [{ ...S.lines[2], id: 1, src: "made-up", tr: "Made-up first", bbox: [1, 1, 40, 40], area: [1, 1, 40, 40] }, ...S.lines.map((u) => ({ ...u, id: u.id + 1 }))] : S.lines;
    if (how === "before") S.lines = null;
  };
  const take = (body) => {
    for (const e of body) {
      const p = mine[e.page]; if (!p) continue;
      for (const c of e.units || []) {
        const u = p.units.find((x) => x.id === c.id); if (!u) continue;
        const was = Number(u.scale) || 1; for (const k of ["tr", "keep", "scale", "font", "dir", "box"]) if (k in c) u[k] = c[k];
        if ("scale" in c || c.box) u.px = null; if (c.px) u.px = c.px;
        const v = Number(u.scale) || 1, one = u.fit.auto || u.fit.size, k = u.px ? u.px / u.fit.size : v / was, a = c.box || u.area, x = (a[0] + a[2]) / 2, y = (a[1] + a[3]) / 2, q = c.box ? 1 : k;
        u.area = [x - (a[2] - a[0]) * q / 2, y - (a[3] - a[1]) * q / 2, x + (a[2] - a[0]) * q / 2, y + (a[3] - a[1]) * q / 2].map(Math.round);
        u.fit = { ...u.fit, size: Math.round(u.fit.size * k), mode: c.box ? "user" : u.fit.mode, ...(v === 1 ? {} : { auto: one }) };
      }
      p.v += 1;
    }
    S.rev += 1;
  };
  S.land = (ok) => { if (ok) take(S.waiting); else S.err = "refused"; S.waiting = null; };
  L.page.on("request", (r) => { if (r.method() !== "GET") S.posts.push(r.url().replace(/^.*\/api\//, "")); });
  await L.ctx.route(/\/api\/projects\/[^/?]+(\?.*)?$/, async (route) => {
    const r = await route.fetch(); if (route.request().method() !== "GET" || !r.ok()) return route.fulfill({ response: r });
    const j = await r.json(); if (!Array.isArray(j.pages)) return route.fulfill({ response: r });
    j.pages = j.pages.map((p) => (mine[p.name] ? { ...p, ...mine[p.name] } : p));
    j.updated = Number(j.updated || 0) + S.rev;
    if (S.waiting) j.state = "lettering";
    if (S.reading) j.state = "reading";
    await route.fulfill({ response: r, json: j });
  });
  await L.ctx.route(/\/api\/projects\/[^/]+\/edits?$/, async (route) => {
    const b = JSON.parse(route.request().postData() || "{}"), list = b.pages || [b];
    if (list.every((x) => !mine[x.page])) return route.continue();
    S.sent.push(list);
    if (S.way === "refuse") return route.fulfill({ status: 500, contentType: "application/json", body: J({ error: "made-up refusal" }) });
    take(list); return route.fulfill({ contentType: "application/json", body: J({ queued: 0 }) });
  });
  await L.ctx.route(/\/api\/projects\/[^/]+\/file\/(out|clean)\/00[12]\.png/, async (route) => {
    const clean = /\/clean\//.test(route.request().url());
    if (clean && S.noClean) return route.fulfill({ status: 404, contentType: "application/json", body: "{}" });
    if (!clean && S.slow) await S.slow;
    await route.fulfill({ contentType: "image/png", headers: { "cache-control": "no-store" }, body: clean ? CLEAN : OUT }).catch(() => {});
  });
  return S;
}

// ---- sizes no letters have (5e-324, a million): the page's own sums under Node, each with a time limit
const MAD = [5e-324, 1e-6, 1, 1e6, 1e15, "1e300", -5, "x"];
function madSums() {
  const vm = require("vm"), any = new Proxy(function () {}, { get: (o, k) => (k === Symbol.toPrimitive ? () => "" : k === Symbol.iterator ? [][Symbol.iterator].bind([]) : any), apply: () => any, construct: () => any, set: () => true });
  const canvas = () => { const c = { width: 0, height: 0 }; c.getContext = () => ({ drawImage() {}, getImageData: (x, y, w, h) => ({ data: new Uint8ClampedArray(w * h * 4).fill(255) }) }); return c; };
  const doc = new Proxy({ createElement: canvas, querySelector: () => null, querySelectorAll: () => [], addEventListener() {} }, { get: (o, k) => (k in o ? o[k] : any), set: () => true });
  const box = { console, document: doc, addEventListener() {}, localStorage: any, matchMedia: any, $: () => null, t: (k) => k, T: (k) => k, esc: String, MG: any };
  box.window = box; vm.createContext(box);
  for (const f of ["lines.js", "frames.js"]) vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "web", f), "utf8"), box, { filename: f, timeout: 5000 });
  const late = [], odd = []; let n = 0, longest = 0;
  for (const pic of [null, { naturalWidth: PW, naturalHeight: PH }]) for (const bubble of [true, false]) for (const size of [...MAD, 30]) for (const target of [...MAD, 30]) for (const more of [{}, { scale: 1e-300 }, { scale: 1.5, fit: { scale: 1.5, auto: size, most: target } }, { mode: "user" }]) {
    const fit = { size, target, lines: 2, mode: more.mode || "fit", dir: "h", ...more.fit }, u = { id: 1, bubble, bbox: [420, 620, 580, 700], area: [440, 640, 560, 680], ...(bubble ? { balloon: [400, 600, 600, 720] } : {}), fit, scale: more.scale || null };
    Object.assign(box, { P: { w: PW, h: PH, units: [u] }, M: { u, from: u.area, to: [430, 630, 580, 690], was: Number(u.scale) || 1, now: 2 }, PIC: pic });
    const what = J({ pic: !!pic, bubble, ...more, size, target }), t0 = Date.now(); n++;
    try {
      const k = vm.runInContext("FR_SHOW.pic = PIC; [frAuto1(P, M, null), frInFrame(M, null), lnSizeAt(M.u, 2), lnSizeAt(M.u, .6)]", box, { timeout: 1500 });
      if (!k.every((v) => Number.isFinite(v) && v >= 0) || !k[0]) odd.push(what + " " + J(k.map(String)));
    } catch (e) { late.push(what + " " + e.message); if (late.length > 3) return check(false, `sizes no letters have: sums that do not end: ${late.join(" | ")}`); }
    longest = Math.max(longest, Date.now() - t0);
  }
  const same = [undefined, null, 0, -5, "x"].filter((size) => { Object.assign(box, { M: { id: 1, bubble: true, fit: { ...(size === undefined ? {} : { size }), mode: "fit" }, scale: null } }); return vm.runInContext("MG = null, lnSizeSame(M, 1.5)", box); });
  check(!same.length, `a report without a size: no other size counts as "changes nothing" (${J(same)})`);
  check(!late.length, `sizes no letters have, ${n} lines: every sum ends (the longest took ${longest} ms)${late.length ? ": " + late.slice(0, 3).join(" | ") : ""}`);
  check(!odd.length, `… with a number (${odd.length} without${odd.length ? ": " + odd.slice(0, 3).join(" | ") : ""})`);
}

(async () => {
  madSums();
  if (KIND === "sums") { log(`RESULT (${KIND}): ${pass} passed, ${fails.length} failed`); process.exit(fails.length ? 1 : 0); }
  const browser = await browserType.launch();
  let L = null, H = null;
  try {
    L = await localProject(browser, "ui_size_preview");
    if (!L) { log("no Python for the app: skipped"); process.exit(0); }
    const { page, ev, errors, csp } = L;
    const S = await standIn(L, await drawPage(page, true), await drawPage(page, false));
    const shot = async (n) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${KIND}_${n}.png`) }); };
    const settle = (ms = 250) => sleep(ms);
    const ready = () => page.waitForFunction(() => { const l = [...document.querySelectorAll("#mg-stage .mg-tr img")]; return l.length && l.every((i) => i.complete && i.naturalWidth); }, null, { timeout: 15000 });
    const again = async () => { await ev(async () => { MG.dirty.clear(); kpDrop?.(MG.job.id); FR.ed = null; await mgLoad(); await mgOpen(MG.job.id, true); if (!edOn()) edOpen({ quiet: true }); edView("tr", { noStore: true }); }); await ready(); await settle(); };
    // what stands on the translated page of a line: k = how many times its letters' size there, mid = how far their middle moved
    const see = (id) => ev((i) => {
      const p = mgCur(), wrap = document.querySelector("#mg-stage .mg-tr .mg-imgwrap"), w = wrap.getBoundingClientRect(), u = p.units.find((x) => x.id === i);
      const at = (el) => { const r = el.getBoundingClientRect(); return [(r.left - w.left) / w.width * p.w, (r.top - w.top) / w.height * p.h, (r.right - w.left) / w.width * p.w, (r.bottom - w.top) / w.height * p.h]; };
      const el = wrap.querySelector(`.mv-new[data-k="u:${i}"]`), box = wrap.querySelector(`.mg-box[data-u="${i}"]`), old = wrap.querySelector(`.mv-old[data-of="u:${i}"]`), a = u.area, f = document.querySelector(`#mg-units input[data-scale="${i}"]`);
      const b = el && at(el), ap = document.querySelector("#mg-apply");
      return { n: document.querySelectorAll(`.mv-new[data-k="u:${i}"]`).length, k: b ? (b[2] - b[0]) / (a[2] - a[0]) : 1, ky: b ? (b[3] - b[1]) / (a[3] - a[1]) : 1, b, box: box && at(box), old: old && old.tagName, wait: !!box?.classList.contains("wait"),
        pct: f?.value, bar: (document.querySelector("#ed-bb-pc")?.textContent || "").replace(/\s/g, ""), apply: !!ap && !ap.disabled, note: document.querySelector("#ed-note").hidden ? "" : document.querySelector("#ed-note-w").textContent };
    }, id);
    const pick = async (id) => { await ev((i) => { edPick(i); }, id); await settle(); };
    // the note and the bar over the chosen box: neither lies on the other
    const clear = () => ev(() => { const a = document.querySelector("#ed-note").getBoundingClientRect(), b = document.querySelector("#ed-bb").getBoundingClientRect(); return !(a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom); });
    const press = async (sel, n = 1) => { for (let i = 0; i < n; i++) await page.locator(sel).first().click(); await settle(120); };
    const put = async (id, v) => { await ev(([i, n]) => lnSizeSet(document.querySelector(`#mg-units input[data-scale="${i}"]`), n), [id, v]); await settle(60); };
    const WAIT = await ev(() => FRAMES_I18N.en["move.wait"].replace("{apply}", t("edit.apply"))), FULL = await ev(() => FRAMES_I18N.en["size.full"]);
    await again();
    const none = () => ev(() => !document.querySelector("#mg-stage .mv-show") && !document.querySelector("#mg-stage .mg-box.wait"));
    check(await none(), "✎ Edit mode as it opens: nothing is shown over the page");
    const sums = await ev(() => { const u = { id: 99, bubble: true, scale: 1.5, fit: { size: 45, target: 47, mode: "fit", scale: 1.5, auto: 45, most: 47 } }; return [0.8, 1, 1.4, 1.6].map((v) => lnSizeAt(u, v)); });
    check(J(sums) === "[36,45,45,47]", `a line at 150 % that kept its size though it has more room now: 80, 100, 140 % never larger letters than it has, 160 % the larger ones (${J(sums)})`);

    // ---- 1. A− / A+ on the bar
    await pick(1);
    S.posts.length = 0;
    await press('[data-ed-size="1"]');
    await page.waitForFunction(() => FR_SHOW.state === "here", null, { timeout: 10000 }).catch(() => {});
    let s = await see(1);
    check(near(s.k, 1.05, .03) && near(s.ky, 1.05, .03) && s.n === 1 && s.old === "CANVAS" && s.wait && s.apply && s.bar === "105%", `A+ once: the letters stand there at once, × ${s.k.toFixed(3)}, over the erased page, the box dashed, Apply on (${J([s.bar, s.old, s.wait, s.apply])})`);
    check(s.note === WAIT && await clear(), `the note of a move: "${s.note}", clear of the bar`);
    await ev(() => edNoteHide());
    const at0 = await page.locator('[data-ed-size="1"]').boundingBox();
    for (let i = 0; i < 5; i++) await page.mouse.click(at0.x + at0.width / 2, at0.y + at0.height / 2);
    await settle(); s = await see(1);
    check(s.bar === "130%" && near(s.k, 1.3, .03) && !s.note, `five more presses at the same place: ${s.bar}, × ${s.k.toFixed(3)}; the note is not said again ("${s.note}")`);
    const box1 = s.box, mid = (b) => [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
    check(near(box1[2] - box1[0], (areaOf(LINES[0])[2] - areaOf(LINES[0])[0]) * 1.3, 6) && near(mid(box1)[0], mid(areaOf(LINES[0]))[0], 2) && near(mid(box1)[1], mid(areaOf(LINES[0]))[1], 2), `the box goes along about its middle (${J(box1.map(Math.round))})`);
    await shot("bar_130");
    await page.mouse.move(4, 4); await settle();
    // (larger: as far as the balloon's paper goes, for every row of the letters)
    await put(1, 200); s = await see(1);
    const inside = (l, k) => { const b = l.balloon, i = inkOf(l), rx = (b[2] - b[0]) / 2, ry = (b[3] - b[1]) / 2, cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2, m = mid(i);
      return [[0, 0], [2, 0], [0, 1], [2, 1]].every(([x, y]) => (((m[0] + (i[x] - m[0]) * k - cx) / rx) ** 2 + ((m[1] + ((y ? i[3] - l.size * .24 : i[1] + l.size * .24) - m[1]) * k - cy) / ry) ** 2) <= 1); };
    check(s.k > 1.45 && s.k <= 2.01 && inside(LINES[0], s.k), `200 %: × ${s.k.toFixed(3)}, inside the balloon`);
    await put(1, 80); s = await see(1);
    check(near(s.k, .8, .03), `80 %: × ${s.k.toFixed(3)}`);
    await press('#mg-units [data-u="1"] [data-size-reset]').catch(() => {}); s = await see(1);
    check(s.pct === "100" && s.k === 1 && s.n === 0 && !s.wait && !s.apply && await none(), `↺ in the row: ${s.pct} %, nothing is shown any more, Apply is grey (${J([s.wait, s.apply])})`);

    // ---- 2. the row's − / +, a typed number, ↑ / ↓
    await press('#mg-units [data-u="1"] [data-size-step^="-"]', 2); s = await see(1);
    check(s.pct === "90" && near(s.k, .9, .03), `the row's −, twice: ${s.pct} %, × ${s.k.toFixed(3)}`);
    await press('#mg-units [data-u="1"] [data-size-step="5"]', 4); s = await see(1);
    check(s.pct === "110" && near(s.k, 1.1, .03), `the row's +, four times: ${s.pct} %, × ${s.k.toFixed(3)}`);
    await page.click('#mg-units input[data-scale="1"]', { clickCount: 3 });
    const typed = [];
    for (const c of "125") { await page.keyboard.type(c); await settle(60); typed.push((await see(1)).k); }
    check(near(typed[0], 1.1, .03) && near(typed[1], 1.1, .03) && near(typed[2], 1.25, .03), `125 typed: "1" and "12" change nothing, "125" does (× ${typed.map((v) => v.toFixed(2)).join(", ")})`);
    await page.keyboard.press("ArrowUp"); s = await see(1);
    check(s.pct === "130" && near(s.k, 1.3, .03), `↑ in the field: ${s.pct} %, × ${s.k.toFixed(3)}`);
    await page.keyboard.press("ArrowDown"); await page.keyboard.press("ArrowDown"); s = await see(1);
    check(s.pct === "120" && near(s.k, 1.2, .03), `↓ twice: ${s.pct} %, × ${s.k.toFixed(3)}`);
    check(!S.posts.filter((x) => !/settings/.test(x)).length, `all of it without a request (${J(S.posts)})`);
    await ev(() => document.activeElement?.blur());

    // ---- 3. every kind of line: never more than 💾 Apply gives
    await again(); await pick(2); await ev(() => edNoteHide());
    await press('[data-ed-size="1"]'); s = await see(2);
    check(s.pct === "100" && s.bar === "100%" && s.k === 1 && s.n === 0 && !s.wait && !s.apply && await none(), `a line that fills its balloon, A+: the number stays (${s.bar}), nothing is shown, Apply is grey (${J([s.k, s.wait, s.apply])})`);
    check(s.note === FULL && await clear(), `… and it is said why: "${s.note}"`);
    await ev(() => edNoteHide()); await press('[data-ed-size="1"]', 3); s = await see(2);
    check(!s.note && s.pct === "100" && !s.apply, `… three more presses: not said again ("${s.note}"), ${s.pct} %`);
    await page.click('#mg-units input[data-scale="2"]', { clickCount: 3 }); await page.keyboard.type("150"); await settle(60);
    const mid2 = await see(2); await ev(() => document.activeElement.blur()); await settle(); s = await see(2);
    check(mid2.k === 1 && !mid2.apply && s.pct === "100" && !s.apply, `… 150 typed: nothing to apply (${J([mid2.k, mid2.apply])}), the number goes back to ${s.pct} %`);
    await pick(3); await pick(2); await ev(() => edNoteHide());
    await page.click('#mg-units input[data-scale="2"]', { clickCount: 3 }); await page.keyboard.type("200"); await ev(() => document.activeElement.blur()); await settle(); s = await see(2);
    check(s.note === FULL && s.pct === "100", `… chosen again and 200 typed: said once more ("${s.note}")`);
    await ev(() => edNoteHide());
    await press('[data-ed-size="-1"]'); s = await see(2);
    check(s.pct === "95" && near(s.k, 29 / 30, .01) && s.apply && s.note === WAIT, `… A− counts from the size its letters have: ${s.pct} %, × ${s.k.toFixed(3)}, Apply is on`);
    await put(2, 60); s = await see(2);
    check(near(s.k, .6, .02), `… 60 %: 18 for 30 (× ${s.k.toFixed(3)})`);
    await put(2, 100); s = await see(2); check(!s.apply && await none(), "… back at 100 %: nothing left to apply");
    // (a line whose letterer says how large its letters get at most)
    await pick(9); await press('[data-ed-size="1"]'); s = await see(9);
    check(s.pct === "105" && near(s.k, 1.1, .01), `a line that can grow from 30 to 33, A+: ${s.pct} %, × ${s.k.toFixed(3)}`);
    await ev(() => edNoteHide()); await press('[data-ed-size="1"]'); s = await see(9);
    check(s.pct === "105" && near(s.k, 1.1, .01) && s.note === FULL && s.apply, `… once more: ${s.pct} % stays, "${s.note}"`);
    await put(9, 100);
    // (a line at the size aimed at in a small balloon, its report without the most its letters get: the page can not know that
    // they stay as they are, so the number goes on; but no larger letters are shown than there is room for)
    await pick(11); await press('[data-ed-size="1"]', 6); s = await see(11);
    check(s.pct === "130" && s.k <= 1.02 && s.note !== FULL && s.apply, `a small balloon the letters nearly fill, A+ six times: ${s.pct} %, its letters × ${s.k.toFixed(3)}, not said to be full`);
    await put(11, 80); s = await see(11); check(near(s.k, .8, .02), `… 80 %: × ${s.k.toFixed(3)}`);
    await put(11, 100);
    // (a frame that was only moved, applied earlier: it goes along with its letters)
    await pick(10); const b10 = (await see(10)).box; await press('[data-ed-size="1"]', 4); s = await see(10);
    check(s.pct === "120" && near(s.k, 1.2, .02) && near((s.box[2] - s.box[0]) / (b10[2] - b10[0]), 1.2, .02) && near(mid(s.box)[0], mid(b10)[0], 1), `a frame that was moved and applied before, A+ four times: its letters × ${s.k.toFixed(3)}, its frame along with them`);
    const e10 = await ev(() => lnEditUnits(mgCur()).find((u) => u.id === 10));
    check(e10.scale === 1.2 && e10.px === 29 && J(e10.box) === J(s.box.map(Math.round)), `… what 💾 Apply sends of it: ${J(e10)}`);
    await put(10, 100); s = await see(10); check(s.k === 1 && !s.apply && await none(), "… back at 100 %: nothing left to apply");
    await put(3, 200); s = await see(3);
    check(s.k > 1.02 && s.k < 1.55 && 260 - 165 * s.k >= 60 - 52 - 1, `a caption at 200 %: only as far as its place goes (× ${s.k.toFixed(3)}, ${J(s.b.map(Math.round))})`);
    await put(5, 150); s = await see(5);
    check(near(s.k, 1.5, .02) && near(s.ky, 1.5, .02), `a lettering of its own at 150 %: exactly that (× ${s.k.toFixed(3)})`);
    await put(7, 120); s = await see(7);
    check(near(s.k, 1.2, .04), `a vertical text at 120 %: × ${s.k.toFixed(3)}`);
    await put(8, 120); s = await see(8);
    check(near(s.k, 1.2, .06) && near(s.box[0], 540, 2) && near(s.box[2], 900, 2), `a frame set by hand keeps its sides, its letters grow in it (× ${s.k.toFixed(3)}, ${J(s.box.map(Math.round))})`);
    await put(8, 200); s = await see(8);
    check(s.k <= 1.81 && s.k > 1.2, `… at 200 %: as large as they fit it (× ${s.k.toFixed(3)})`);
    const kept = await ev(() => { const f = document.querySelector('#mg-units input[data-scale="6"]'); return !!f && f.disabled; });
    s = await see(6); check(s.n === 0 && !s.wait, `a line kept as the original: nothing of it is shown (its size field ${kept ? "is off" : "is on"})`);
    await shot("all_kinds");
    await again();
    // (a line set to "keep the original" after its size was changed: the original stays, nothing is shown)
    await put(1, 150);
    await ev(() => { const k = document.querySelector('#mg-units input[data-keep="1"]'); k.checked = true; k.dispatchEvent(new Event("change", { bubbles: true })); }); await settle();
    s = await see(1); check(s.n === 0, "a line whose size was changed and that is then kept as the original: nothing of it is shown");
    await ev(() => { const k = document.querySelector('#mg-units input[data-keep="1"]'); k.checked = false; k.dispatchEvent(new Event("change", { bubbles: true })); }); await settle();
    s = await see(1); check(near(s.k, 1.5, .04), `… not kept any more: shown again (× ${s.k.toFixed(3)})`);
    await again();

    // ---- 4. moved, resized and another size
    const LAST = LINES[1];
    const drag = async (id, hd, dx, dy) => {
      await pick(id); const bb = await page.locator(hd ? `#mg-stage .mg-tr .fr-box[data-k="u:${id}"] .fr-h[data-h="${hd}"]` : `#mg-stage .mg-tr .fr-box[data-k="u:${id}"]`).first().boundingBox();
      const x = bb.x + bb.width / 2, y = bb.y + bb.height / 2;
      await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + dx / 2, y + dy / 2, { steps: 3 }); await page.mouse.move(x + dx, y + dy, { steps: 3 }); await page.mouse.up(); await settle();
    };
    // (a frame pulled larger, the size as it was: letters that have the size aimed at stay so large, others grow up to it)
    await drag(8, "se", 60, 50); s = await see(8); check(near(s.k, 1, .01) && s.box[2] > 910, `a frame pulled larger round letters that have their full size: they stay so large (× ${s.k.toFixed(3)})`);
    await drag(2, "se", 60, 60); s = await see(2); check(s.k > 1.02 && s.k <= LAST.target / LAST.size + .01, `… round letters that were too small for it: larger, up to the size aimed at (× ${s.k.toFixed(3)})`);
    await again();
    await put(1, 120);
    const b0 = (await see(1)).box;
    await drag(1, null, 30, 20); s = await see(1);
    const b1 = s.box, d = [b1[0] - b0[0], b1[1] - b0[1]];
    check(d[0] > 20 && near(b1[2] - b1[0], b0[2] - b0[0], 2) && near(s.k, 1.2, .03), `a line at 120 % moved: its box as large as before (${J(d.map(Math.round))}), its letters × ${s.k.toFixed(3)}`);
    await put(1, 80); s = await see(1);
    check(near(s.k, .8, .03) && near(mid(s.box)[0], mid(b1)[0], 2) && near(mid(s.box)[1], mid(b1)[1], 2), `… then 80 %: × ${s.k.toFixed(3)}, about the middle of the place it was moved to`);
    await put(1, 100); s = await see(1);
    check(s.apply && near(s.k, 1, .02) && near(mid(s.b)[0], mid(b1)[0], 2), `… back to 100 %: the move stays, Apply is on (× ${s.k.toFixed(3)})`);
    await put(1, 120);
    const boxNow = await ev(() => frBoxOf("u:1", mgCur()));
    await drag(7, "se", 40, 30); await put(7, 150);
    // (the letters: what is shown of them has a quarter of their size as an empty edge around it, as `area` has)
    const s7 = await see(7), fr7 = s7.box, l7 = LINES.find((l) => l.id === 7), i7 = s7.b.map((v, i) => v + (i < 2 ? 1 : -1) * (l7.size / 4) * s7.k);
    check(i7[0] >= fr7[0] - 1.5 && i7[2] <= fr7[2] + 1.5 && i7[1] >= fr7[1] - 1.5 && i7[3] <= fr7[3] + 1.5 && s7.k > 1.1, `a box pulled larger by its corner, then 150 %: the letters stay inside it (× ${s7.k.toFixed(3)})`);
    const n0 = S.sent.length; await page.click("#mg-apply");
    for (let i = 0; i < 50 && S.sent.length === n0; i++) await sleep(100);
    const sent = (S.sent[S.sent.length - 1] || [{}])[0], su = (i) => sent.units?.find((u) => u.id === i);
    check(sent.page === "001" && J(su(1)?.box) === J(boxNow) && su(1)?.scale === 1.2 && su(1)?.px === 36 && !su(7)?.px && su(7)?.scale === 1.5 && Array.isArray(su(7)?.box) && sent.units.filter((u) => Object.keys(u).length > 1).length === 2,   // (a line not changed: its number alone)
      `💾 Apply sends the box as large as it was shown (${J(boxNow)}), and the size: ${J(sent)}`);
    await page.waitForFunction(() => !MG.applying && !MG.applyRun && !MG.dirty.has(MG.page), null, { timeout: 15000 }); await ready(); await settle();
    check(await none(), "after the Apply: the page as lettered, nothing over it");

    // ---- 5. another page and back; changes on two pages in one Apply
    await again();
    await put(2, 60); await ev(() => mgGo(1)); await ready(); await settle();
    check(await none(), "the next page: nothing of the first page's change is shown there");
    await put(1, 80); s = await see(1); check(near(s.k, .8, .03), `a change on the second page is shown (× ${s.k.toFixed(3)})`);
    await ev(() => mgGo(-1)); await ready(); await settle(); s = await see(2);
    check(s.pct === "60" && near(s.k, .6, .03), `back on the first page: its change is shown again (${s.pct} %, × ${s.k.toFixed(3)})`);
    const n1 = S.sent.length; await page.click("#mg-apply"); for (let i = 0; i < 50 && S.sent.length === n1; i++) await sleep(100);
    const two = S.sent[S.sent.length - 1] || [];
    check(two.length === 2 && two[0].units[0].scale === .6 && two[1].units[0].scale === .8 && two.every((x) => x.units.length === 1), `one Apply for both pages (${J(two.map((x) => [x.page, x.units]))})`);
    await page.waitForFunction(() => !MG.applying && !MG.applyRun, null, { timeout: 15000 }); await ready(); await settle();

    // ---- 6. an Apply that fails; a line being lettered; Undo / Redo
    await again();
    const was1 = (await ev(() => mgCur().units.find((u) => u.id === 1).scale)) || 1;   // (moved and applied above: its frame rides along)
    await put(1, 70); const kShown = (await see(1)).k;
    S.way = "refuse"; const n2 = S.sent.length; await page.click("#mg-apply"); for (let i = 0; i < 50 && S.sent.length === n2; i++) await sleep(100);
    await page.waitForFunction(() => !MG.applying && !MG.applyRun, null, { timeout: 15000 }); await settle(); S.way = "ok"; s = await see(1);
    check(s.pct === "70" && near(s.k, kShown, .01) && s.apply, `an Apply that is refused: the change stays and is shown (${s.pct} %, × ${s.k.toFixed(3)}), Apply is on`);
    // (a line on its way: as MG_SENT lays it over the page until it is lettered)
    await ev(() => { const p = mgCur(), sent = lnEditUnits(p).find((u) => u.id === 1); MG.dirty.clear(); kpDrop?.(MG.job.id); FR.ed = null; MG_SENT.set(MG.job.id + "|" + p.name, { job: MG.job.id, page: p.name, at: Date.now(), rev: 1e9, upd: 1e12, body: { page: p.name, units: [sent] } }); });
    await ev(() => mgOpen(MG.job.id, true)); await ready(); await settle(); s = await see(1);
    check(await ev(() => !!mgCur().units.find((u) => u.id === 1).sent) && near(s.k, .7 / was1, .04) && !s.wait, `a line being lettered shows the size it was sent with (× ${s.k.toFixed(3)}), its box not dashed`);
    await ev(() => { MG_SENT.clear(); }); await again();
    check(await none(), "… and nothing once it is done");

    // (the open page is read again by somebody else: while it has no lines the moved and resized line waits, then it finds its line)
    await drag(3, null, 24, 14); await put(3, 80);
    const c0 = await ev(() => lnEditUnits(mgCur()).find((u) => u.id === 3));
    await ev(() => mgGo(1)); await ready(); await ev(() => mgGo(-1)); await ready(); await settle();
    const c2 = await ev(() => lnEditUnits(mgCur()).filter((u) => Object.keys(u).length > 1));
    check(!!c0.px && J(c2) === J([c0]), `a line moved and at 80 %, another page and back: the same is sent of it (${J([c0, c2])})`);
    S.again("reading"); await ev(() => mgRefresh()); await page.waitForFunction(() => MG.job.state === "reading" && !mgCur().units.length, null, { timeout: 10000 }); await settle();
    S.again("read"); await ev(() => mgRefresh()); await page.waitForFunction(() => MG.job.state === "done" && mgCur().units.length > 11, null, { timeout: 10000 }); await ready(); await settle();
    const c1 = await ev(() => lnEditUnits(mgCur()).filter((u) => Object.keys(u).length > 1));
    check(!!c0.box && c0.scale === .8 && J(c1) === J([{ ...c0, id: 4 }]), `the page read again elsewhere: the line's new place and size are on it again (${J([c0, c1])})`);
    S.again("before"); await again();

    // ---- 7. the picture not loaded yet; no erased page; the zoom; Side by side; Reader mode
    let go; S.slow = new Promise((r) => { go = r; });
    await ev(async () => { MG.job.pages.forEach((p) => { p.v += 50; }); mgRender(); });
    await ev(() => { document.querySelectorAll("#mg-stage .mg-tr img").forEach((i) => { i.src = mgPath("out", mgCur()) + "&again=1"; }); });
    await put(1, 65); const early = (await see(1)).n;
    go(); S.slow = null; await ready(); await settle(); s = await see(1);
    check(early === 0 && s.n === 1 && s.k < .99, `the picture not loaded yet: shown as soon as it is (${early} → ${s.n}, × ${s.k.toFixed(3)})`);
    await again();
    // (a new address: Firefox and WebKit keep the picture they had under the old one)
    S.noClean = true; await ev(() => { MG.job.pages.forEach((p) => { p.v += 70; }); FR_SHOW.at = ""; mgRender(); }); await ready();
    await put(1, 60); await page.waitForFunction(() => FR_SHOW.state === "none", null, { timeout: 10000 }).catch(() => {}); await settle(); s = await see(1);
    check(s.old === "I" && s.n === 1 && s.k < .99, `no erased page to be had: the letters are shown all the same, their old place veiled (${s.old}, × ${s.k.toFixed(3)})`);
    S.noClean = false; await ev(() => { FR_SHOW.at = ""; }); await again();
    await put(3, 80); const k3 = (await see(3)).k;
    await ev(() => rdFitSet("width")); await settle(400); s = await see(3); check(near(s.k, k3, .01) && s.n === 1, `the page at another zoom: the same (× ${k3.toFixed(3)} and ${s.k.toFixed(3)})`);
    await ev(() => rdFitSet("page")); await ev(() => edView("side", { noStore: true })); await ready(); await settle(400); s = await see(3);
    check(s.n === 1 && near(s.k, k3, .01) && await ev(() => !document.querySelector("#mg-stage .mg-orig .mv-show")), `Side by side: in the translated page only (× ${s.k.toFixed(3)})`);
    await ev(() => edView("tr", { noStore: true })); await ev(() => { edClose({ force: true }); mgrOpen(); }); await settle(600);
    check(await ev(() => !document.querySelector("#mgr .mv-show, #mgr-stage .mv-show") && !document.querySelector("#mg-stage .mv-show")), "Reader mode shows none of it");
    await ev(() => mgrClose()); await again();

    // ---- 8. Undo and Redo, with the app's own server (its third page)
    await ev(() => { MG.page = 2; mgRender(); }); await ready(); await settle();
    const own = await ev(() => { const u = mgCur().units.find((x) => !x.keep && x.area); return u && u.id; });
    await put(own, 80); s = await see(own); check(near(s.k, .8, .03), `the third page: × ${s.k.toFixed(3)}`);
    await page.click("#mg-apply"); await page.waitForFunction((i) => !MG.applying && !MG.applyRun && MG.job.state === "done" && mgCur().units.find((u) => u.id === i)?.scale === .8, own, { timeout: 30000 }); await ready(); await settle();
    check(await none(), "applied: nothing over the page");
    const step = async (sel, want) => { await page.locator(sel).first().click(); await page.waitForFunction(([i, w]) => MG.job.state === "done" && (Number(mgCur().units.find((u) => u.id === i)?.scale) || 1) === w, [own, want], { timeout: 30000 }); await ready(); await settle(); };
    const UNDO = "#hi-undo", REDO = "#hi-redo";
    if (await page.locator(UNDO).count()) {
      await step(UNDO, 1); s = await see(own); check(s.pct === "100" && await none(), `Undo: ${s.pct} %, nothing over the page`);
      await step(REDO, .8); s = await see(own); check(s.pct === "80" && await none(), `Redo: ${s.pct} %, nothing over the page`);
      await put(own, 100); s = await see(own); check(near(s.k, 1.25, .06) || s.k === 1, `the size put back to 100 % by hand after it: × ${s.k.toFixed(3)}, Apply ${s.apply ? "on" : "grey"}`);
    } else check(false, "Undo's button was not found");
    await ev(() => { MG.dirty.clear(); kpDrop?.(MG.job.id); MG.page = 0; mgRender(); }); await again();
    // (the page is translated again: its question said that the changed lines are replaced)
    await put(10, 120); const on10 = await see(10); await ev(() => mgAction("redo", { page: "001" }));
    await page.waitForFunction(() => MG.job.state === "done", null, { timeout: 30000 }); await ready(); await settle(); s = await see(10);
    check(on10.apply && s.pct === "100" && !s.apply && await ev(() => !MG.dirty.has(MG.page)), `the page translated again after a new size of a line whose frame goes along: ${s.pct} %, nothing left to apply`);
    await again();

    // ---- 8b. a project file made by hand: sizes no letters have in the report of a line; the page goes on
    for (const [size, target] of [[5e-324, 1e6], [1e-6, 1e6], [1e6, 1e6]]) {
      await pick(1);
      const run = ev(async ([a, b]) => {
        const p = mgCur(), u = p.units.find((x) => x.id === 1), had = u.fit, t0 = performance.now(); u.fit = { ...had, size: a, target: b };
        const f = document.querySelector('#mg-units input[data-scale="1"]');
        for (const n of [105, 200, 60, 105]) lnSizeSet(f, n);
        const ms = Math.round(performance.now() - t0), l = document.querySelectorAll('.mv-new[data-k="u:1"]').length; u.fit = had; return [ms, l, f.value];
      }, [size, target]);
      const got = await Promise.race([run.catch((e) => e.message), sleep(8000).then(() => null)]);
      check(Array.isArray(got) && got[0] < 3000 && got[2] === "105", `letters of ${size} px, ${target} aimed at: four other sizes at once (${J(got)}: ms, letters shown, percent)`);
      if (!got) throw new Error("the page stands still");
      await again();
    }

    // ---- 9. a phone: the bar, and the line card's size field
    await page.setViewportSize({ width: 390, height: 844 }); await settle(500); await again();
    await pick(3); await settle(500);
    if (await page.locator('[data-ed-size="-1"]').first().isVisible().catch(() => false)) {
      await press('[data-ed-size="-1"]', 2); s = await see(3); check(s.pct === "90" && near(s.k, .9, .03), `a phone, A− twice on the bar: ${s.pct} %, × ${s.k.toFixed(3)}`);
    }
    const card = '#rd-card input[data-scale="3"]';
    if (await page.locator(card).count()) {
      await press('#rd-card [data-size-step^="-"]', 2); s = await see(3); check(s.k < .99, `… the line card's −: ${s.pct} %, × ${s.k.toFixed(3)}`);
      const k0 = s.k; await page.locator(card).fill("1"); await settle(60); const half = (await see(3)).k; await page.locator(card).fill("70"); await settle(60); s = await see(3);
      check(near(half, k0, .01) && near(s.k, .7, .03), `… a number typed there: "1" changes nothing, "70" does (× ${half.toFixed(3)}, ${s.k.toFixed(3)})`);
    }
    await shot("phone");
    await ev(() => { document.activeElement?.blur(); MG.dirty.clear(); kpDrop?.(MG.job.id); edClose({ force: true }); });
    check(!errors.length, "no page error" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : "")); const seen = csp.filter((v) => !(SHOTS && KIND === "webkit" && /style-src-elem inline/.test(v)));   // (its screenshots add a style of their own, as in ui_why.js)
    check(!seen.length, "no CSP violation" + (seen.length ? ": " + seen.slice(0, 3).join(" | ") : ""));
  } catch (e) {
    check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.stack);
  } finally {
    await browser.close().catch(() => {});
    L?.proc?.kill("SIGTERM"); H?.stand?.kill?.("SIGTERM");
    log(`RESULT (${KIND}): ${pass} passed, ${fails.length} failed`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
})();

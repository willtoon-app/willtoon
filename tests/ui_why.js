// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the "Why Willtoon?" window (web/why.js, why.css, why_i18n.js, web/why/; its loader in web/about.js):
//   both versions: nothing of it is fetched before it opens; the bottom bar opens it (the focus on ✕, Tab stays inside, Esc
//     and ✕ close it, the focus goes back to the bar); its six points in the page's language, all 15 languages, no text cut
//     or leaving its picture at 1440, 1024, 390 and 360 px and on a phone held sideways; a new language while it is open;
//     the line between the two languages follows the arrow keys, the mouse and a finger (up and down the finger scrolls), and
//     moves by itself until then; the small pictures move again and again while the window is
//     open, only those in view, on a computer and on a phone; reduced motion: nothing moves; no comparison and no video
//     until they are switched on (both then drawn);
//   (2) the app on your own computer (tests/e2e/stand_in_server.py: the real server, no model): never by itself; its own
//     points 4 to 6, the app's address, no button under it.
//   The code lines in its pictures stand in the files they name. No CSP violation, no page error, no outside request.
// Usage: node tests/ui_why.js   (Playwright from ~/node_modules; UI_WHY_BROWSER=firefox|webkit; TRANSAPP_PYTHON = a Python
// 3.11+ with aiohttp and Pillow for part 2; UI_WHY_SHOTS=<folder> saves screenshots)
const fs = require("fs");
const os = require("os");
const vm = require("vm");
const net = require("net");
const path = require("path");
const { spawn, spawnSync } = require("child_process");
const pw = require(path.join(process.env.HOME, "node_modules", "playwright"));
const REPO = path.join(__dirname, "..");
const KIND = process.env.UI_WHY_BROWSER || "chromium";
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } return ok; };
const skip = (msg) => log("SKIP:", msg);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SHOTS = process.env.UI_WHY_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
// (in WebKit Playwright puts a <style> of its own into the page for a screenshot: the site's policy refuses it, that is not the page's)
let shooting = false;
async function shoot(page, name) {
  if (!SHOTS) return;
  shooting = true; await page.screenshot({ path: path.join(SHOTS, name) }); await sleep(100); shooting = false;
}
const read = (f) => fs.readFileSync(path.join(REPO, f), "utf8");
const WORDS = new vm.Script(read("web/why_i18n.js") + "\n;WHY_I18N").runInNewContext({});
const LANGS = Object.keys(WORDS);
const OWN_POINTS = [["why.p2.h", "why.p2.t"], ["why.p3.h", "why.p3.t"], ["why.own4.h", "why.own4.t"], ["why.p5.h", "why.own5.t"], ["why.own6.h", "why.own6.t"]];

const scratch = [];
function scratchDir(prefix) {
  const base = process.env.TRANSAPP_TEST_TMP || os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const d = fs.mkdtempSync(path.join(base, prefix)); scratch.push(d); return d;
}
process.on("exit", (code) => {
  if (code !== 0 || process.env.TRANSAPP_KEEP_TMP === "1") return;
  for (const d of scratch) { try { fs.rmSync(d, { recursive: true, force: true, maxRetries: 5 }); } catch (e) { /* left for the next clean-up */ } }
});
const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}

// ---------------------------------------------------------------- what the page shows (run in the page)
const STATE = () => {
  const vis = (e) => !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
  const box = document.querySelector("#why-box"), a = document.activeElement;
  return { open: vis(box), ov: OV.open || null, h: document.querySelector("#ww-h")?.textContent || "",
    p1: [...document.querySelectorAll(".ww-one h3, .ww-one p")].map((e) => e.textContent),
    points: [...document.querySelectorAll(".ww-rest > li")].map((li) => [li.querySelector("h3").textContent, li.querySelector("p").textContent]),
    tryIt: document.querySelector("#ww-try")?.textContent || null, never: document.querySelector("#ww-never")?.textContent || null,
    ask: document.querySelector(".ww-ask")?.textContent, more: !!document.querySelector(".ww-more"), focus: a?.id || a?.className || "", inside: box.contains(a),
    imgs: [...box.querySelectorAll("img")].every((i) => i.complete && i.naturalWidth > 0) };
};
// a text cut, a word over a picture that leaves it, a button out of the window, the page wider than the screen
const FAULTS = () => {
  const out = [], box = document.querySelector(".ww"), B = box.getBoundingClientRect(), body = document.querySelector("#ww-body");
  box.querySelectorAll("h2, h3, p, button, .ww-lab, .ww-q > *, .ww-tag, .ww-url").forEach((e) => {
    if (e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== "inline" && e.clientWidth) out.push("cut: " + (e.className || e.tagName) + " " + e.textContent.slice(0, 40)); });
  box.querySelectorAll(".ww-pic .ww-in").forEach((i) => { const r = i.getBoundingClientRect();
    i.querySelectorAll(".ww-q, .ww-bb, .ww-tag, .ww-ask, .ww-url, .ww-lab").forEach((e) => { const s = e.getBoundingClientRect();
      if (!s.width) return;
      if (s.left < r.left - 1 || s.right > r.right + 1 || s.top < r.top - 1 || s.bottom > r.bottom + 1) out.push("leaves its picture: " + e.className);
      if (parseFloat(getComputedStyle(e).fontSize) < 7) out.push("too small: " + e.className + " " + getComputedStyle(e).fontSize); }); });
  box.querySelectorAll(".ww-foot button, .ww-x").forEach((e) => { const s = e.getBoundingClientRect();
    if (s.left < B.left - 1 || s.right > B.right + 1 || s.bottom > innerHeight + 1 || s.top < 0) out.push("out of the window: " + e.id);
    if (s.height < 40) out.push("low button: " + e.id); });
  if (body.scrollWidth > body.clientWidth + 1) out.push("wider than the window");
  body.scrollTop = 0;
  if (document.querySelector("#ww-h").getBoundingClientRect().bottom > body.getBoundingClientRect().bottom) out.push("the headline is not in view");
  const x = document.querySelector("#ww-x").getBoundingClientRect(), text = document.createRange();
  box.querySelectorAll("#ww-h, .ww-rest > li:first-child h3, .ww-rest > li:first-child p").forEach((e) => { text.selectNodeContents(e);
    if ([...text.getClientRects()].some((r) => r.right > x.left && r.left < x.right && r.bottom > x.top && r.top < x.bottom)) out.push("✕ lies on " + e.textContent.slice(0, 30)); });
  const wide = document.documentElement.clientWidth + 1;
  if (document.documentElement.scrollWidth > wide) {   // (the page behind has its own tests: only what the window makes wider counts)
    const by = [...document.querySelectorAll("body *")].filter((e) => e.getBoundingClientRect().right > wide && !e.closest(".ww-pic"));
    if (!by.length || by.some((e) => e.closest("#why-box"))) out.push("page wider than the screen: " + by.map((e) => e.id || e.className || e.tagName).slice(-3));
  }
  if (body.clientHeight < 150) out.push("no room to read: " + body.clientHeight);
  const lab = [...box.querySelectorAll(".ww-hero .ww-lab")].map((e) => e.getBoundingClientRect());
  if (lab.length === 2 && lab[0].right > lab[1].left - 4) out.push("the two languages' names touch");
  return out;
};
const norm = (s) => s.replace(/\u00a0/g, " ");
const sameWords = (s, lang, pts) => norm(s.h) === WORDS[lang]["why.head"] && s.p1.map(norm).join("|") === [WORDS[lang]["why.p1.h"], WORDS[lang]["why.p1.t"]].join("|")
  && JSON.stringify(s.points.map((p) => p.map(norm))) === JSON.stringify(pts.map((p) => p.map((k) => WORDS[lang][k])));
const SIZES = [[1440, 900], [1920, 1080], [1024, 768], [390, 844], [360, 640], [844, 390]];

// ---------------------------------------------------------------- both versions: the window from the bottom bar
async function fromBar(page, name, pts, foot) {
  const open = async () => { await page.click("#ab-why"); await page.waitForSelector("#ww-h", { state: "visible", timeout: 15000 }); };
  await open();
  await page.waitForFunction(() => [...document.querySelectorAll("#why-box img")].every((i) => i.complete), null, { timeout: 15000 });
  let s = await page.evaluate(STATE);
  check(s.open && s.ov === "why-box" && s.focus === "ww-x" && s.imgs && s.never === null && !s.more && (foot ? !!s.tryIt : s.tryIt === null),
    `${name}: Why Willtoon? opens the window, the focus on ✕, every picture in, no "Do not show", no comparison, no video ` + JSON.stringify({ ...s, points: s.points.length }));
  check(sameWords(s, "en", pts), `${name}: its headline and six points`);
  // Tab stays inside, both ways round
  const seen = new Set();
  for (let i = 0; i < 6; i++) { await page.keyboard.press("Tab"); const f = await page.evaluate(STATE); seen.add(f.focus); if (!f.inside) seen.add("OUTSIDE"); }
  await page.keyboard.press("Shift+Tab"); if (!(await page.evaluate(STATE)).inside) seen.add("OUTSIDE");
  check(!seen.has("OUTSIDE") && seen.has("ww-x") && seen.has("ww-range") && (!foot || seen.has("ww-try")), `${name}: Tab stays in the window (${[...seen].join(", ")})`);
  // the line between the languages, by the keyboard
  await page.focus("#ww-range");
  for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowRight");
  const cut = await page.evaluate(() => ({ v: document.querySelector("#ww-range").value, cut: document.querySelector("#ww-hero .ww-cut").style.left,
    say: document.querySelector("#ww-range").getAttribute("aria-valuetext"), label: document.querySelector("#ww-range").getAttribute("aria-label") }));
  check(cut.v === "49" && cut.cut === "49%" && cut.say === "Korean 49 %" && cut.label === "Korean / English", `${name}: the arrow keys move the line between the languages ` + JSON.stringify(cut));
  await page.keyboard.press("Escape");
  s = await page.evaluate(STATE);
  check(!s.open && !s.ov && s.focus === "ab-why", `${name}: Esc closes it, the focus goes back to the bar`);
  await open(); await page.click("#ww-x");
  check(!(await page.evaluate(STATE)).open, `${name}: ✕ closes it`);
  await open(); await page.mouse.click(4, 4);
  check(!(await page.evaluate(STATE)).open, `${name}: a click beside it closes it`);
  await page.setViewportSize({ width: 844, height: 390 });
  await open();
  const top = await page.evaluate(() => document.querySelector("#ww-body").scrollTop);
  check(top === 0, `${name}: on a low screen it opens at its headline (${top})`);
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 1440, height: 900 });
  // every language, changed while the window is open
  await open();
  for (const lang of LANGS) {
    await page.evaluate((l) => setUiLang(l), lang);
    await page.waitForFunction(([l, h]) => document.documentElement.lang === l && document.querySelector("#ww-h").textContent === h, [lang, WORDS[lang]["why.head"]], { timeout: 15000 });
    if (!["en", "ja", "ko"].includes(lang)) await page.waitForFunction((l) => !!I18N_PACKS[l], lang, { timeout: 15000 });
    await page.evaluate(() => document.fonts.ready);
    const bad = [];
    for (const [w, h] of SIZES) {
      await page.setViewportSize({ width: w, height: h }); await sleep(120);
      (await page.evaluate(FAULTS)).forEach((x) => bad.push(`${w}×${h} ${x}`));
      if (["en", "de", "ja"].includes(lang) || w === 390) await shoot(page, `${name.replace(/\W+/g, "_")}_${lang}_${w}.png`);
    }
    s = await page.evaluate(STATE);
    check(sameWords(s, lang, pts) && s.ask === WORDS[lang]["why.ask"] && s.open && s.inside, `${name}, ${lang}: the words follow the page's language, the focus stays in the window`);
    check(!bad.length, `${name}, ${lang}: nothing cut, nothing outside its picture at ${SIZES.map((x) => x.join("×")).join(", ")} ` + JSON.stringify(bad.slice(0, 6)));
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.evaluate(() => { setUiLang("en"); });
  // the video, switched on; no comparison with a model alone anywhere in the window (the owner, 12-23)
  await page.evaluate(() => { ovClose("why-box"); whyOpen(false, { video: { src: "/static/why/none.mp4", still: "/static/why/cat.webp" } }); });
  const more = await page.evaluate(() => ({ play: document.querySelector("#ww-play")?.textContent, opus: /opus/i.test(document.querySelector("#why-box").textContent) }));
  check(more.play === "Watch how it works" && !more.opus, `${name}: switched on, the video is drawn ` + JSON.stringify(more));
  await page.evaluate(() => ovClose("why-box"));
}
// the big picture's line: by itself again and again until somebody takes it; a mouse, a finger that goes sideways, a tap; a
// finger that goes up scrolls the window. Chromium: real touch events; WebKit: real taps, a drag as events made in the page
async function pull(browser, base, name) {
  for (const touch of [false, true]) {
    const ctx = await browser.newContext({ viewport: touch ? { width: 390, height: 700 } : { width: 1440, height: 900 }, locale: "en-US", hasTouch: touch, isMobile: touch });
    await ctx.addInitScript(() => { try { localStorage.setItem("transapp_why_off", "1"); } catch (e) { /* ignore */ } });
    const page = await ctx.newPage(), who = `${name}, ${touch ? "finger" : "mouse"}`;
    await page.goto(base + "/?lang=en");
    await page.waitForSelector("#ab-why", { state: "visible", timeout: 20000 });
    await page.click("#ab-why"); await page.waitForSelector("#ww-h", { state: "visible" });
    const at = () => page.evaluate(() => ({ cut: parseFloat(document.querySelector("#ww-hero .ww-cut").style.left), v: +document.querySelector("#ww-range").value,
      say: document.querySelector("#ww-range").getAttribute("aria-valuetext"), top: Math.round(document.querySelector("#ww-body").scrollTop), focus: document.activeElement?.id || "" }));
    const box = await page.locator("#ww-hero").boundingBox(), X = (p) => box.x + box.width * p / 100, Y = (p) => box.y + box.height * p / 100;
    const near = (s, p) => Math.abs(s.cut - p) < 1.2 && Math.abs(s.v - p) < 1.7 && s.say === `Korean ${s.v} %`;
    // by itself: two whole wipes, seen from the page (the second one long after the opening)
    const wipes = await page.evaluate(() => new Promise((ok) => { const h = document.querySelector("#ww-hero"), t0 = performance.now(); let n = 0, high = false;
      const look = () => { const c = parseFloat(h.querySelector(".ww-cut").style.left); if (c > 97) high = true; if (high && c < 3) { n++; high = false; }
        if (performance.now() - t0 > 14500) ok(n); else setTimeout(look, 40); }; look(); }));
    check(wipes >= 2, `${who}: untouched, the line wipes over the picture again and again (${wipes} in 14.5 s)`);
    let drag;
    if (!touch) drag = async (pts) => { await page.mouse.move(...pts[0]); await page.mouse.down(); for (const p of pts.slice(1)) await page.mouse.move(...p); await page.mouse.up(); };
    else if (KIND === "chromium") {
      const cdp = await ctx.newCDPSession(page), send = (type, p) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: p ? [{ x: p[0], y: p[1], id: 1 }] : [] });
      drag = async (pts) => { await send("touchStart", pts[0]); for (const p of pts.slice(1)) { await send("touchMove", p); await sleep(16); } await send("touchEnd"); };
    } else drag = (pts) => page.evaluate((ps) => { const h = document.querySelector("#ww-hero");
      const fire = (type, [x, y]) => document.elementFromPoint(ps[0][0], ps[0][1]).dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, pointerId: 7, pointerType: "touch", isPrimary: true, button: type === "pointermove" ? -1 : 0, clientX: x, clientY: y }));
      if (!h.contains(document.elementFromPoint(ps[0][0], ps[0][1]))) throw new Error("something lies over the picture");
      fire("pointerdown", ps[0]); ps.slice(1).forEach((p) => fire("pointermove", p)); fire("pointerup", ps[ps.length - 1]); }, pts);
    const path_ = (a, b, y0, y1, n = 14) => Array.from({ length: n + 1 }, (_, k) => [X(a + (b - a) * k / n), Y(y0 + (y1 - y0) * k / n)]);
    if (touch && KIND === "chromium") {   // up and down first: the line stays with itself, the window scrolls
      await drag(path_(50, 52, 85, 10)); await sleep(500);
      const s = await at();
      check(s.top > 40 && s.v === 46, `${who}: up over the picture scrolls the window, the line is not taken ` + JSON.stringify(s));
      await page.evaluate(() => { document.querySelector("#ww-body").scrollTop = 0; }); await sleep(200);
    }
    await drag(path_(46, 80, 25, 30)); let s = await at();
    check(near(s, 80) && s.top === 0, `${who}: pulled to the right from anywhere on the picture, the line follows ` + JSON.stringify(s));
    await drag(path_(78, 12, 60, 75)); s = await at();
    check(near(s, 12) && s.top === 0, `${who}: and back to the left ` + JSON.stringify(s));
    await drag(path_(40, 130, 50, 50)); s = await at();
    check(near(s, 100), `${who}: past the edge it stops at the edge ` + JSON.stringify(s));
    if (touch) await page.touchscreen.tap(X(30), Y(20)); else await page.mouse.click(X(30), Y(20));
    await sleep(150); s = await at();
    check(near(s, 30), `${who}: a ${touch ? "tap" : "click"} brings the line there ` + JSON.stringify(s));
    await sleep(5000); s = await at();
    check(near(s, 30), `${who}: once taken, it stays where it was left ` + JSON.stringify(s));
    if (!touch) {   // the button's release went to a context menu (Mac: Ctrl + click): the line does not follow the mouse without a button
      await page.evaluate(([x, y, x2]) => { const h = document.querySelector("#ww-hero"), fire = (type, cx, buttons) => h.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true,
        pointerId: 1, pointerType: "mouse", isPrimary: true, button: type === "pointermove" ? -1 : 0, buttons, clientX: cx, clientY: y }));
        fire("pointerdown", x, 1); fire("pointermove", (x + x2) / 2, 0); fire("pointermove", x2, 0); }, [X(30), Y(20), X(70)]);
      s = await at(); check(near(s, 30), `${who}: without a pressed button the line does not follow ` + JSON.stringify(s));
    }
    if (!touch) { await page.keyboard.press("ArrowRight"); const k = await at(); check(s.focus === "ww-range" && k.v === s.v + 1 && k.cut === k.v, `${who}: after a click the arrow keys go on from there ` + JSON.stringify(k)); }
    await ctx.close();
  }
}
// the small pictures move again and again while the window is open; on a phone only those in view; closed, nothing starts any more
async function loops(browser, base, name, moving) {
  for (const [w, h] of [[1440, 900], [390, 600]]) {
    const ctx = await browser.newContext({ viewport: { width: w, height: h }, locale: "en-US", hasTouch: w < 500 });
    await ctx.addInitScript(() => { try { localStorage.setItem("transapp_why_off", "1"); } catch (e) { /* ignore */ }
      window.STARTS = []; addEventListener("animationstart", (e) => { const p = e.target.closest?.(".ww-pic");
        if (p && /^ww-(grow|ask|mosaic)$/.test(e.animationName) && !e.target.matches(".ww-m2, .ww-m3, .ww-m4, .ww-m5")) STARTS.push(p.className.replace("ww-pic ", "")); }, true); });
    const page = await ctx.newPage();
    await page.goto(base + "/?lang=en");
    await page.waitForSelector("#ab-why", { state: "visible", timeout: 20000 });
    await page.click("#ab-why"); await page.waitForSelector("#ww-h", { state: "visible" });
    const count = async (ms) => { await page.evaluate(() => { STARTS.length = 0; }); await sleep(ms);
      return page.evaluate(() => { const n = {}; STARTS.forEach((x) => { n[x] = (n[x] || 0) + 1; }); return n; }); };
    const all = (n) => moving.every((c) => n[c] >= 2) && Object.keys(n).length === moving.length;
    if (w > 500) {
      await sleep(8000);   // (long after the first turn)
      const n = await count(9500);
      check(all(n), `${name}, ${w} px: every moving picture still moves again and again after 8 s ` + JSON.stringify(n));
    } else {
      const got = {}, seen = [];
      for (const c of moving) {
        await page.evaluate((k) => document.querySelector("." + k).scrollIntoView({ block: "center" }), c); await sleep(400);
        const n = await count(8200);
        got[c] = n[c] || 0;
        seen.push(await page.evaluate((ks) => { const b = document.querySelector("#ww-body").getBoundingClientRect();
          return ks.every((k) => { const r = document.querySelector("." + k).getBoundingClientRect(); return r.bottom > b.top && r.top < b.bottom; }); }, Object.keys(n)));
      }
      check(moving.every((c) => got[c] >= 2) && seen.every(Boolean), `${name}, ${w} px: each moves again and again while it is in view, none out of view ` + JSON.stringify({ got, seen }));
      await page.evaluate(() => { document.querySelector("#ww-body").scrollTop = 0; }); await sleep(600);
      const hidden = await page.evaluate((ks) => { const b = document.querySelector("#ww-body").getBoundingClientRect();
        return ks.filter((k) => document.querySelector("." + k).getBoundingClientRect().top >= b.bottom); }, moving);
      const top = await count(4500);
      check(hidden.length > 0 && hidden.every((k) => !top[k]), `${name}, ${w} px: at the top those further down rest ` + JSON.stringify({ hidden, top }));
      const last = moving[moving.length - 1];
      await page.evaluate((k) => document.querySelector("." + k).scrollIntoView({ block: "center" }), last); await sleep(400);
      const back = await count(8200);
      check(back[last] >= 2, `${name}, ${w} px: scrolled away and back: it moves again and again ` + JSON.stringify(back));
    }
    await page.emulateMedia({ reducedMotion: "reduce" }); await sleep(4000);
    const less = await count(4500);
    check(!Object.keys(less).length && !(await page.evaluate(() => document.getAnimations().filter((a) => a.playState === "running" && document.querySelector("#why-box").contains(a.effect?.target)).length)), `${name}, ${w} px: less motion asked for while it is open: they stop ` + JSON.stringify(less));
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await page.click("#ww-x");
    const after = await count(4500);
    check(!Object.keys(after).length, `${name}, ${w} px: closed, nothing moves any more ` + JSON.stringify(after));
    await ctx.close();
  }
}
// reduced motion: the finished pictures, nothing running
async function calm(browser, base, name) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "en-US", reducedMotion: "reduce" });
  await ctx.addInitScript(() => { try { localStorage.setItem("transapp_why_off", "1"); } catch (e) { /* ignore */ } });
  const page = await ctx.newPage();
  await page.goto(base + "/?lang=en");
  await page.waitForSelector("#ab-why", { state: "visible", timeout: 20000 });
  await page.click("#ab-why"); await page.waitForSelector("#ww-h", { state: "visible" });
  const m = await page.evaluate(() => ({ running: document.getAnimations().filter((a) => document.querySelector("#why-box").contains(a.effect?.target)).length,
    cut: document.querySelector("#ww-hero .ww-cut").style.left, pre: document.querySelectorAll(".ww-pre, .ww-mv").length }));
  check(m.running === 0 && m.cut === "46%" && m.pre === 0, `${name}: reduced motion: nothing moves, the pictures stand finished ` + JSON.stringify(m));
  await ctx.close();
}

(async () => {
  // ---- the files
  const why = read("web/why.js"), css = read("web/why.css"), html = read("web/index.html");
  check(!/style=/.test(why) && !/chapter/i.test(why + JSON.stringify(WORDS)) && !/url\(/.test(css) && !/https?:\/\/(?!127\.0\.0\.1)/.test(why.replace(/http:\/\/www\.w3\.org/g, "")),
    "web/why.js and why.css: no style=, no \"chapter\", no other host named");
  check((html.match(/<script type="text\/plain" data-why src="\/static\/why(?:\.css|_i18n\.js|\.js)" integrity="sha384-/g) || []).length === 3
    && !/<link[^>]+why\.css|<script src="\/static\/why/.test(html), "index.html: its three files are inert tags with their integrity values");
  check(LANGS.length === 15 && LANGS.every((l) => Object.keys(WORDS[l]).join() === Object.keys(WORDS.en).join() && Object.values(WORDS[l]).every((v) => v && v.trim() === v)),
    `its words: ${LANGS.length} languages, the same keys in each, none empty`);
  // the code in the pictures: these lines, one after the other, in the file
  const plain = (s) => s.replace(/<[^>]+>/g, "").replace(/&gt;/g, ">").replace(/&lt;/g, "<").replace(/&amp;/g, "&");
  const shown = [...why.matchAll(/code\(\d+, \[([\s\S]*?)\]\)/g)].map((m) => vm.runInNewContext(`[${m[1]}]`).map(plain));
  const holds = (file, lines) => { const all = read(file).split("\n").map((l) => l.trim()), want = lines.map((l) => l.trim());
    return all.some((_, i) => want.every((w, k) => all[i + k] === w)); };
  const FILES = ["transapp/llm.py"];
  check(shown.length === FILES.length && FILES.every((f, i) => holds(f, shown[i])), `the code shown stands in ${FILES.join(" and ")}, line for line`);

  const browser = await pw[KIND].launch();
  const errors = [], outside = [], csp = [];

  // ---------------------------------------------------------------- the app on your own computer
  const py = appPython();
  if (!py) skip("no Python 3.11+ with aiohttp and Pillow: the app on your own computer was not run (TRANSAPP_PYTHON)");
  else {
    const port = await freePort(), BASE = `http://127.0.0.1:${port}`;
    const local = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", scratchDir("ui_why_"), "--port", String(port), "--delay", "0.2"], { cwd: REPO, stdio: "ignore" });
    try {
      for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "en-US" });
      const asked = [];
      ctx.on("request", (r) => { const u = new URL(r.url()); if (/^https?:$/.test(u.protocol) && u.origin !== BASE) outside.push(r.url()); asked.push(u.pathname); });
      const page = await ctx.newPage();
      page.on("pageerror", (e) => errors.push(e.message));
      await page.goto(BASE + "/?lang=en");
      await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready, null, { timeout: 20000 });
      await sleep(4000);
      check(!(await page.evaluate(STATE)).open && !asked.some((p) => p.startsWith("/static/why")), "own computer: it never comes by itself, nothing of it is fetched");
      await fromBar(page, "own computer", OWN_POINTS, false);
      await page.click("#ab-why"); await page.waitForSelector("#ww-h", { state: "visible" });
      const own = await page.evaluate(() => ({ url: [...document.querySelectorAll("#why-box .ww-url")].map((e) => e.textContent), foot: !!document.querySelector("#ww-foot"),
        text: document.querySelector("#why-box").textContent, mosaic: document.querySelectorAll(".ww-mo").length }));
      check(own.url.join() === `127.0.0.1:${port},127.0.0.1:${port}` && !own.foot && own.mosaic === 0 && !/Try free|Your quote|Deleted in/.test(own.text),
        "own computer: this app's own address, no button, no quote, no deletion date " + JSON.stringify(own.url));
      await ctx.close();
      await calm(browser, BASE, "own computer");
      await pull(browser, BASE, "own computer");
      await loops(browser, BASE, "own computer", ["ww-p-ed", "ww-p-ag"]);
    } finally { local.kill(); }
  }
  await browser.close();
  check(!errors.length, "no page error " + JSON.stringify(errors.slice(0, 5)));
  check(!csp.length, "no violation of the site's Content-Security-Policy " + JSON.stringify(csp.slice(0, 5)));
  check(!outside.length, "no request to any outside address " + JSON.stringify(outside.slice(0, 5)));
  log(`${KIND}: ${pass} passed, ${fails.length} failed`);
  if (fails.length) { fails.forEach((f) => log("FAILED:", f)); process.exit(1); }
})().catch((e) => { console.error(e); process.exit(1); });

// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of a press while a project is at work: the clock of ⏳ Now and the readings of the list and of the open
// project draw again and again, and a press that lasts over such a drawing must count (web/app.js pressEnd, drawKeep).
// Made-up pictures and names only; the real page and server, one project's answers made up to say "at work".
// Checked: a press on a row of Now, its buttons, a cover, its star, the top bar's button and its box, the page's picture, the
// view and source buttons and a line's box counts though everything was drawn meanwhile, and the drawing follows right after it;
// the clock goes on while something is held for long; a cover pressed so opens its project; by keyboard the place in Now and in the
// box stays through the drawings, on the same button, Space counts, and the place goes along when the project ends; the bar
// grows and its light goes on; by touch (Chromium); no page error, no CSP violation.
// Usage: node tests/ui_press.js [chromium|firefox|webkit]   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python
// that runs the app; SHOTS=<folder>: pictures)
"use strict";
const path = require("path");
const NAME = process.argv[2] || "chromium", engine = require(path.join(process.env.HOME, "node_modules", "playwright"))[NAME];
const F = require("./ui_find.js"), { sleep, log } = F;
let pass = 0; const fails = [];
const check = (ok, msg, more) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg, more === undefined ? "" : JSON.stringify(more).slice(0, 600)); } return ok; };
const SHOTS = process.env.SHOTS || "";

/** the project `one` is open, `two` is another finished one; both can be stopped here (your own PC) or not (hosted) */
async function presses(where, page, one, two, stops) {
  const ev = (f, a) => page.evaluate(f, a), say = (s) => `${where}: ${s}`;
  const until = (f, a, ms = 6000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
  // one of the two is told to be at work, a percent more with every answer
  let at = "", pct = 10, answers = 0; const T0 = Math.floor(Date.now() / 1000) - 60;
  const put = (d) => { pct = Math.min(97, pct + 0.5); return Object.assign(d, { state: "translating", note: "", error: "", error_code: "", note_code: "", progress: { step: 1, of: 2 }, run_started: T0, since: T0, updated: Date.now() / 1000, work: { pct, readable: false } }); };
  await page.route((u) => /\/api\/projects(\/[^/]+)?$/.test(u.pathname), async (r) => {
    if (r.request().method() !== "GET") return r.fallback();
    const x = await r.fetch().catch(() => null); if (!x) return r.abort().catch(() => {});
    const d = await x.json().catch(() => null);
    if (d?.jobs) { d.jobs = d.jobs.map((j) => (j.id === at ? put(j) : j)); d.current = at || null; } else if (at && d?.id === at) put(d);
    await (d ? r.fulfill({ response: x, json: d }) : r.fulfill({ response: x })).catch(() => {}); answers++;
  });
  const open = async (id, work) => { at = work; await ev(async (i) => { await mgLoad(); await mgOpen(i, MG.job?.id === i); }, id); };
  // the clock's second and both readings, now (they come by themselves too, at any moment)
  const draw = async (whole) => { const n = answers; await ev(() => { mgNowTick(); mgNowSync(); mgRefresh(); }); for (let k = 0; k < 60 && answers < n + (whole ? 2 : 1); k++) await sleep(20); await sleep(120); };
  // a click is counted where it arrives, and goes no further while HIT.stop
  await ev(() => { window.HIT = { sel: "", n: 0, stop: false }; document.addEventListener("click", (e) => { if (!HIT.sel) return; if (e.target.closest?.(HIT.sel)) HIT.n++; if (HIT.stop) { e.preventDefault(); e.stopImmediatePropagation(); } }, true); });
  const spot = (sel, stop = true) => ev(([s, x]) => { Object.assign(HIT, { sel: s, n: 0, stop: x }); const e = document.querySelector(s); if (!e) return null; e.scrollIntoView({ block: "center" }); const r = e.getBoundingClientRect(); return { x: r.left + Math.min(r.width / 2, 40), y: r.top + Math.min(r.height / 2, 24) }; }, [sel, stop]);
  const num = () => ev(() => document.querySelector("#mg-now-body .is-run .mg-now-s")?.textContent || "");
  const press = async (name, sel) => {
    const p = await spot(sel); if (!p) { check(false, say(name + " is there")); return; }
    const was = await num();
    await page.mouse.move(p.x, p.y); await page.mouse.down(); await draw(true); await page.mouse.up(); await sleep(60);
    const n = await ev(() => HIT.n), after = await until((w) => (document.querySelector("#mg-now-body .is-run .mg-now-s")?.textContent || "") !== w, was, 3000);
    await ev(() => { HIT.sel = ""; HIT.stop = false; });
    check(n === 1 && after, say(`a press on ${name} counts over a drawing, and the drawing follows`), { n, after });
  };

  // ---- another project is at work
  await open(one, two); await ev(() => { MGN.open = true; mgNowRender(); });
  await press("a row of Now", "#mg-now-body .is-run");
  await press("a finished one's row", "#mg-now-body .is-fin");
  if (stops) await press("Stop in Now", "#mg-now-body [data-now-stop]");
  await press("a cover", `#mg-jobs li[data-id="${one}"] .mg-j-title`);
  await press("its star", `#mg-jobs li[data-id="${one}"] [data-fav-kind]`);
  await press("the top bar's Now", "#now-pill");
  await page.click("#now-pill");
  await press("Open in its box", `#now-pop .now-pop-acts [data-nc-open]`);
  if (stops) await press("Stop in its box", "#now-pop [data-nc-stop]");
  await press("Close in its box", "#now-pop [data-nc-close]");
  if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `press_${where.replace(/\W+/g, "_")}_${NAME}.png`) });

  // ---- the keyboard's place in the box, then in Now
  const stays = async (name, sel, bar = stops) => {   // (hosted: the list tells no other project's number, only the open one's)
    await ev((s) => { window.HERE = document.querySelector(s); HERE.focus(); window.BAR = document.querySelector("#mg-now-body .mg-now-bar"); window.WIDE = BAR.getBoundingClientRect().width; }, sel);
    const was = await num(); await draw(); await sleep(1300); await draw();
    const r = await ev((s) => ({ same: document.activeElement === HERE && document.querySelector(s) === HERE, bar: BAR.isConnected && BAR.getBoundingClientRect().width > WIDE, light: BAR.getAnimations({ subtree: true }).some((a) => a.playState === "running") }), sel);
    check(r.same && (await num()) !== was, say(`the keyboard stays on ${name} while the clock goes on`), r);
    check((r.bar || !bar) && r.light, say(bar ? "... the bar grows and its light goes on" : "... the bar's light goes on"), r);
  };
  await stays("Open in the box", "#now-pop .now-pop-acts [data-nc-open]");
  await ev(() => ncPopShow(false));
  await stays("a row of Now", "#mg-now-body .is-run");
  if (stops) {
    await stays("Stop in Now", "#mg-now-body [data-now-stop]");
    let asked = 0; const no = (d) => { asked++; }; page.on("dialog", no);   // (the page's own answer to a question: see ui_find.js; here the stop is refused)
    await page.route("**/stop", (r) => r.fulfill({ status: 200, contentType: "application/json", body: "{}" }));
    await page.keyboard.down(" "); await draw(); await page.keyboard.up(" "); await sleep(250); page.off("dialog", no);
    check(asked === 1, say("Space on Stop counts over a drawing: it asks once"), asked);
  }
  // another project takes over: its bar begins at its own length, it does not run back from the last one's
  await ev(() => ncPopShow(true)); at = one; pct = 5; await ev(() => mgRefresh()); await ev(() => mgNowSync());
  const back = await ev(() => { const b = document.querySelector("#now-pop .mg-now-bar"); return b.getAnimations().filter((a) => a.transitionProperty === "width").length; });
  check(back === 0, say("another project's bar does not run back from the last one's"), back);
  await ev(() => ncPopShow(false)); at = two; pct = 30; await open(one, two);
  // held for long: the clock does not stand
  const p = await spot("#mg-now-body .is-run"); await page.mouse.move(p.x, p.y); await page.mouse.down();
  await sleep(200); const held = await num(); const goes = await until((w) => (document.querySelector("#mg-now-body .is-run .mg-now-s")?.textContent || "") !== w, held, 4500);
  await page.mouse.up(); await sleep(400); await ev(() => { HIT.sel = ""; HIT.stop = false; });
  check(goes, say("held for long: the clock goes on"));
  // ---- the open project is at work
  await open(one, one); await ev(() => { MGN.open = true; mgNowRender(); }); await sleep(200);
  await press("the page's picture", "#mg-stage .mg-imgwrap > img");
  await press("a view's button", '#mg-view button[data-v="src"]');
  await press("where it is from", "#mg-source-toggle");
  await ev(() => edOpen({ quiet: true })); await until(() => !!document.querySelector("#mg-units textarea[data-tr]")?.checkVisibility()); await sleep(300);
  await press("a line's words", "#mg-units textarea[data-tr]");
  await ev(() => edClose({ force: true }));
  if (NAME === "chromium") {   // (a finger: only Chromium can be told to hold one)
    const cdp = await page.context().newCDPSession(page), q = await spot("#mg-now-body .is-run");
    await cdp.send("Emulation.setTouchEmulationEnabled", { enabled: true });
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [q] }); await draw(true);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] }); await sleep(200);
    check((await ev(() => HIT.n)) === 1, say("a finger on a row of Now counts over a drawing"));
    await cdp.send("Emulation.setTouchEmulationEnabled", { enabled: false }); await ev(() => { HIT.sel = ""; HIT.stop = false; });
  }
  await stays("the open project's row", "#mg-now-body .is-run", true);
  // it ends: the keyboard goes along to its row among the finished ones, also where a box opened over it before the row was drawn
  await ev(() => ovOpen("settings", true)); at = ""; await ev(() => { mgRefresh(); mgNowSync(); }); await until((i) => !!document.querySelector(`#mg-now-body .is-fin[data-now-open="${i}"]`), one); await ev(() => ovClose("settings"));
  // (hosted: "Your comic is ready" comes over it and is answered with Later; the keyboard is back on the row then)
  check(await until((i) => document.activeElement?.dataset?.nowOpen === i && document.activeElement.classList.contains("is-fin"), one, 3000), say("the project ends: the keyboard is on its row still"));
  // nothing held back: the press does what it says
  await open(one, two); const c = await spot(`#mg-jobs li[data-id="${two}"] .mg-j-title`, false);
  await page.mouse.move(c.x, c.y); await page.mouse.down(); await draw(true); await page.mouse.up();
  check(await until((i) => MG.job?.id === i, two), say("a cover pressed over a drawing opens its project"));
  at = "";
}

(async () => {
  const browser = await engine.launch(), errors = [], csp = [];
  const local = async () => {
    const L = await F.localProject(browser, "ui_press"); if (!L) { log("SKIP: the own-PC part: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); return; }
    const two = await L.ev(async () => {
      const c = document.createElement("canvas"); c.width = 400; c.height = 560; const x = c.getContext("2d"); x.fillStyle = "#fff"; x.fillRect(0, 0, 400, 560); const b = await new Promise((r) => c.toBlob(r));
      const fd = new FormData(); fd.append("urls", ""); fd.append("title", "ZZ second"); fd.append("options", JSON.stringify({ ...mgFormOptions(), src: "ja", dst: "en" })); fd.append("pages", new File([b], "001.png", { type: "image/png" }), "001.png");
      return (await apiUpload("/api/projects", fd)).id; });
    await L.page.waitForFunction((i) => api("/api/projects/" + i).then((x) => x.state === "done"), two, { timeout: 30000, polling: 300 });
    // (its own run's last word has reached the page: from here on only the made-up answers speak of it)
    await L.page.waitForFunction((i) => MGN.ev[i]?.d.state === "done" && MG.jobs.some((j) => j.id === i && j.state === "done"), two, { timeout: 15000 });
    await presses("your own PC", L.page, L.jid, two, true); errors.push(...L.errors); csp.push(...L.csp);
  };
  const parts = [local()];
  for (const r of await Promise.allSettled(parts)) if (r.status === "rejected") check(false, "a part ran to its end: " + String(r.reason?.stack || r.reason).split("\n").slice(0, 3).join(" "));
  // (WebKit's notice that a size is told one frame later is no error)
  const real = errors.filter((e) => !(NAME === "webkit" && /ResizeObserver loop completed/.test(e))); if (real.length < errors.length) log("(a notice of the browser:", errors.length - real.length + ")");
  check(!real.length, "no page error", real); check(!csp.length, "no CSP violation", csp);
  await browser.close().catch(() => {});
  log(`${pass} passed, ${fails.length} failed`); process.exit(fails.length ? 1 : 0);
})().catch((e) => { log("FAIL:", e.stack); process.exit(1); });

// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the second round on your own PC (web/signs_later.js, transapp/signs_later.py) against the local app
// (tests/e2e/stand_in_server.py --signs: the real server and the real planner of the signs with a scripted model that
// answers one sign after the other when the test says so; no model, no GPU). Made-up pages and names only.
// Checked: every page is there and the project is done while its signs are still to come, with one sentence that says so,
// ⏹ Stop beside it and no ▶ Continue; a page that gets its better signs changes its picture in place: the same elements,
// the new picture, with a half-typed line, its caret, the scroll, the chosen text box and the half-typed text in Edit
// mode, the reader's place (page and strip), the drawing editor's zoom and strokes all kept; nothing is drawn again while
// a page's signs are being planned; a page that is not in sight changes without a word; a download made meanwhile says
// that the signs are still being improved, one made later does not; ⏹ Stop and ▶ Continue; the sentence goes at the end;
// a server with an access key: the same in place, from memory; no page error, no CSP violation.
// Usage: node tests/ui_signs_later.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_SIGNS_LATER_SHOTS=<folder> saves screenshots)
const fs = require("fs");
const os = require("os");
const net = require("net");
const path = require("path");
const { spawn, spawnSync } = require("child_process");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const scratch = [];
function scratchDir(prefix) {
  const base = process.env.TRANSAPP_TEST_TMP || os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const d = fs.mkdtempSync(path.join(base, prefix));
  scratch.push(d);
  return d;
}
process.on("exit", (code) => {
  if (code !== 0 || process.env.TRANSAPP_KEEP_TMP === "1") return;
  for (const d of scratch) { try { fs.rmSync(d, { recursive: true, force: true, maxRetries: 5 }); } catch (e) { /* left for the next clean-up */ } }
});
const REPO = path.join(__dirname, "..");
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [], skips = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } return ok; };
const skip = (msg) => { skips.push(msg); log("SKIP:", msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SHOTS = process.env.UI_SIGNS_LATER_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const J = (o) => JSON.stringify(o);
const SAYS = "Signs and sound effects are still being improved.";

const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL, numpy, cv2"], { stdio: "ignore" }).status === 0) || null;
}
const CSP0 = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim();
function makePage(core) {   // a made-up page: two panels
  const W = 800, H = 1100, pic = core.newLayer(W, H), d = pic.data;
  const rect = (x0, y0, x1, y1, v) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const i = (y * W + x) * 4; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; } };
  rect(0, 0, W, H, 255);
  for (const [x0, y0, x1, y1] of [[10, 10, 790, 545], [10, 555, 790, 1090]]) { rect(x0, y0, x1, y0 + 4, 0); rect(x0, y1 - 4, x1, y1, 0); rect(x0, y0, x0 + 4, y1, 0); rect(x1 - 4, y0, x1, y1, 0); }
  return Buffer.from(core.encodePNG(pic));
}

(async () => {
  const browser = await chromium.launch();
  const running = [], errors = [], csp = [];
  try {
    const py = appPython();
    if (!py) { skip("the local app (no Python 3.11+ with aiohttp, Pillow, numpy and OpenCV found; set TRANSAPP_PYTHON)"); return; }
    const core = await import(path.join(REPO, "mcp", "draw_core.mjs"));
    const PIC = makePage(core).toString("base64");
    const CSP_L = CSP0.replace(/\{\{[A-Z_]+\}\}/g, "").replace(/;\s*upgrade-insecure-requests/, "");

    // the app and a page on it; `may(n)`: n more signs are answered
    async function stand(token = "") {
      const port = await freePort(), data = scratchDir("ui_signs_later_"), file = path.join(data, "may");
      let n = 0;
      const may = (k) => { n += k; fs.writeFileSync(file + ".new", String(n)); fs.renameSync(file + ".new", file); };
      may(0);
      const app = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", "0.05", "--signs", file],
        { cwd: REPO, stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, STAND_IN_TOKEN: token } });
      running.push(app);
      app.stdout.on("data", () => {}); app.stderr.on("data", (d) => { if (process.env.UI_SIGNS_LATER_VERBOSE) process.stderr.write("[local] " + d); });
      const BASE = `http://127.0.0.1:${port}`;
      for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
      const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: "en-US", acceptDownloads: true });
      await ctx.route(BASE + "/", async (route) => {   // (the page's CSP, as the hosted app sends it)
        try { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP_L } }); } catch (e) { /* closed */ }
      });
      await ctx.exposeBinding("__cspSeen", (s, v) => { csp.push(v); });
      await ctx.addInitScript((key) => { try { localStorage.setItem("transapp_ui_lang", "en"); if (key) localStorage.setItem("transapp_token_v1", key); } catch (e) { /* (none) */ }
        document.addEventListener("securitypolicyviolation", (e) => window.__cspSeen(e.violatedDirective + " " + e.blockedURI)); }, token);
      const page = await ctx.newPage();
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("dialog", (d) => d.accept());
      await page.goto(BASE + "/");
      await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof sgWorks === "function", null, { timeout: 20000 });
      const ev = (f, a) => page.evaluate(f, a);
      const until = (f, a, ms = 40000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
      const shot = async (name) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, name + ".png") }); };
      const add = (title, pages, more = {}) => ev(async ([b64, title, pages, more]) => {
        const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), fd = new FormData();
        fd.append("urls", ""); fd.append("title", title); fd.append("options", JSON.stringify({ ...mgFormOptions(), src: "ja", dst: "en", ...more }));
        for (let i = 1; i <= pages; i++) fd.append("pages", new File([bin], `00${i}.png`, { type: "image/png" }), `00${i}.png`);
        const r = await apiUpload("/api/projects", fd);
        await mgLoad(); await mgOpen(r.id); return r.id;
      }, [PIC, title, pages, more]);
      const left = (n) => until((k) => MG.job?.state === "done" && (MG.job.signs?.left || 0) === k && !mgJobActive(MG.job), n);
      const complete = (sel) => until((s) => [...document.querySelectorAll(s)].every((im) => im.complete && im.naturalWidth), sel, 15000);
      return { page, ev, until, shot, add, may, left, complete, ctx, BASE };
    }

    const { page, ev, until, shot, add, may, left, complete, ctx } = await stand();
    // what is on the screen now is marked; `kept` says which of the marked things are still the same elements
    const mark = (sels) => ev((sels) => { window.__m = Object.fromEntries(sels.map((s) => [s, document.querySelector(s)])); window.__v = MG.job.pages.map((p) => p.v); return sels.filter((s) => !window.__m[s]); }, sels);
    const kept = () => ev(() => Object.entries(window.__m).filter(([s, el]) => !el || !el.isConnected || document.querySelector(s) !== el).map(([s]) => s));
    const newPic = (sel, i) => until(([s, i]) => { const im = document.querySelector(s), p = MG.job.pages[i];
      return p.v !== window.__v[i] && im && im.getAttribute("src") === mgUrl("out", p) && im.complete && im.naturalWidth > 0; }, [sel, i], 20000);

    // ---- every page is there, the signs still to come
    const a = await add("ZZ made-up A", 4);
    check(await left(4), "the project is done with every page, its signs still to come");
    const head = () => ev(() => ({ st: document.querySelector("#mg-state").textContent, stop: !document.querySelector("#mg-stop").hidden, go: !document.querySelector("#mg-resume").hidden, poll: !!MG.poll }));
    let h = await head();
    check(h.st.includes(SAYS) && h.stop && !h.go && h.poll, `the head says it in one sentence, with Stop and without Continue (${J(h)})`);
    check(await until(() => MG.job.pages.every((p) => p.done), null, 10000), "every page can be read");
    // how far the whole work is: the signs belong to it, so nothing says Done yet, and a page keeps its circle until its signs came
    const far = () => ev(() => ({ tab: document.title, st: document.querySelector("#mg-state").childNodes[0].textContent.trim(), cover: document.querySelector(`#mg-jobs li[data-id="${MG.job.id}"] .mg-j-s`).textContent.trim(),
      open: document.querySelectorAll("#mg-now-body .now-pg:not(.done)").length, turns: document.querySelectorAll("#mg-now-body .now-pg.on").length, left: MG.job.signs?.pages || [] }));
    await until(() => document.querySelectorAll("#mg-now-body .now-pg:not(.done)").length === 4, null, 8000);
    let f = await far();
    check(/^\d+%$/.test(f.tab) && f.st === "You can start reading · " + f.tab && f.cover.startsWith(f.st) && f.open === 4 && f.turns === 1 && J(f.left) === J(["001", "002", "003", "004"]),
      `the signs are still to come: "You can start reading" with the number, the same in the browser's tab; the four pages keep their circles (${J(f)})`);
    await complete("#mg-stage img");
    await shot("head");

    // ---- the viewer: a line half typed, the page scrolled
    const IM = '#mg-stage img[data-dr="001"]';
    await page.click("#rd-edit");
    check(await until(() => window.edOn?.() && document.querySelector('#mg-units textarea[data-tr="1"]')), "Edit mode opens beside the second round");
    await ev(() => { edPick(1); frSelect("u:1"); });
    await page.locator('#mg-units textarea[data-tr="1"]').fill("HALF A LINE");
    await ev(() => { const ta = document.querySelector('#mg-units textarea[data-tr="1"]'); ta.focus(); ta.setSelectionRange(4, 6);
      const u = document.querySelector("#mg-units"); let e = document.querySelector("#mg-stage"); while (e && e.scrollHeight <= e.clientHeight + 40) e = e.parentElement;
      window.__sc = e; if (e) e.scrollTop = 60; window.__at = [e?.scrollTop, u.scrollTop, scrollX, scrollY]; });
    const miss = await mark([IM, '#mg-stage .fr-box[data-k="u:1"]', '#mg-stage .fr-box[data-k="u:2"]', '#mg-units textarea[data-tr="1"]']);
    check(!miss.length, `the page, its text boxes and its lines are on the screen (${J(miss)})`);
    const place = () => ev(() => { const ta = document.querySelector('#mg-units textarea[data-tr="1"]'); return { typed: ta.value, focus: document.activeElement === ta, caret: [ta.selectionStart, ta.selectionEnd],
      box: FR.sel, dirty: MG.dirty.has(MG.page), scroll: J2([window.__sc?.scrollTop, document.querySelector("#mg-units").scrollTop, scrollX, scrollY]) === J2(window.__at) }; function J2(x) { return JSON.stringify(x); } });
    const before = await place();
    check(before.typed === "HALF A LINE" && before.focus && before.box === "u:1" && before.dirty, `a half-typed line, its text box chosen (${J(before)})`);
    may(1);
    check(await newPic(IM, 0), "the page gets its better signs: the new picture is on the screen");
    await sleep(1300);
    let gone = await kept(), now = await place();
    check(!gone.some((s) => s.startsWith("#mg-stage")), `the picture changed in place: the page and its text boxes are the same elements (${J(gone)})`);
    check(J(now) === J(before), `the half-typed line, its caret, the chosen text box and the scroll are as they were (${J(now)})`);
    check(await ev(() => { const u = MG.job.pages[0].units.find((x) => x.id === 2); return MG.drawn.p.v === MG.job.pages[0].v && !!u; }), "the page is taken as drawn: nothing is drawn after it");
    await shot("edit_mode");
    // (typed on, applied: the line and the signs' letters are both in the page)
    await page.keyboard.press("End"); await page.keyboard.type(" MORE");
    await page.click("#mg-apply");
    check(await until(() => !MG.applying && !MG.dirty.has(MG.page) && MG.job.pages[0].units.find((x) => x.id === 1).tr === "HALF A LINE MORE"), "Apply takes the line; the second round goes on");
    check(await until(() => MG.job.state === "done" && MG.job.signs?.left === 3, null, 10000), `… three pages are still to come (${await ev(() => JSON.stringify(MG.job.signs))})`);

    // ---- nothing is drawn while a page's signs are planned, or when another page got its signs
    await ev(() => { MG.page = 3; mgRender(); });
    await complete("#mg-stage img");
    await mark(['#mg-stage img[data-dr="004"]', '#mg-units .mg-unit[data-u="1"]', '#mg-stage .fr-box[data-k="u:2"]']);
    may(1);
    check(await left(2), "page 2 gets its signs while page 4 is in sight");
    await sleep(600);
    check(!(await kept()).length, `… nothing on the screen is drawn again (${J(await kept())})`);
    await ev(async () => { await mgRefresh(); await mgRefresh(); });
    check(!(await kept()).length, "… nor by a look at the project");

    // ---- the reader, wide pages scrolled
    await page.click("#ed-close").catch(() => {});
    await until(() => !window.edOn?.(), null, 5000);
    await ev(() => { MG.page = 2; mgRender(); MGR.fit = "width"; MGR.view = "tr"; MGR.strip = false; mgrOpen("tr"); });
    const RD = '#mgr-stage img[data-dr="003"]';
    await complete("#mgr-stage img");
    await ev(() => { const s = document.querySelector("#mgr-stage"); s.scrollTop = 300; window.__at = s.scrollTop; });
    await mark([RD]);
    check(await ev(() => window.__at) > 100, "the reader shows page 3, scrolled");
    may(1);
    check(await newPic(RD, 2), "the reader's page gets its better signs");
    await sleep(300);
    check(!(await kept()).length && await ev(() => document.querySelector("#mgr-stage").scrollTop === window.__at && MGR.page === 2), `… in place, the page and the scroll kept (${J([await kept(), await ev(() => [document.querySelector("#mgr-stage").scrollTop, window.__at])])})`);
    await shot("reader");
    await ev(() => mgrClose());
    check(await until(() => document.querySelector('#mg-stage img[data-dr="003"]')?.getAttribute("src") === mgUrl("out", MG.job.pages[2]), null, 10000), "the reader closed: the page behind it has the new picture too");
    // ---- a download made between the rounds, and the end
    const say = () => ev(() => [...document.querySelectorAll("#toast-say > *, #toast-alert > *")].map((x) => x.textContent));
    const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 20000 }), ev(() => document.querySelector("#mg-download").click())]);
    check(!!dl && (await say()).some((x) => x.includes(SAYS)), `a download made meanwhile gives what is there and says that the signs are still being improved (${J(await say())})`);
    await dl.path().catch(() => {});
    await ev(() => document.querySelector("#ex-open").click());
    await until(() => !document.querySelector("#ex").hidden);
    const exp = async (sel) => { const [d] = await Promise.all([page.waitForEvent("download", { timeout: 30000 }), page.click(sel)]); await d.path().catch(() => {});
      await until(() => !EX.run, null, 10000); return ev(() => [document.querySelector("#ex-msg").textContent, document.querySelector("#ex-detail").hidden ? "" : document.querySelector("#ex-detail").textContent]); };
    const e1 = await exp('#ex button[data-ex="pages"]'), e2 = await exp('#ex button[data-ex="script"][data-fmt="csv"]');
    check(e1[1] === SAYS && e1[0].includes("."), `Export says it beside the saved file (${J(e1)})`);
    check(e2[1] === "", `… a text table has no signs to improve (${J(e2)})`);
    await shot("export");
    may(1);
    check(await until(() => MG.job.state === "done" && !MG.job.signs && !MG.poll), "the last page has its signs: nothing is left, and the project is not asked for any more");
    h = await head();
    check(!h.st.includes(SAYS) && !h.stop && !h.go, `the sentence and Stop are gone (${J(h)})`);
    f = await far();
    check(f.tab === "Done" && f.st === "Done" && f.cover.startsWith("Done") && !f.open, `only now the project is done, in the browser's tab too (${J(f)})`);
    const e3 = await exp('#ex button[data-ex="pages"]');
    check(e3[1] === "", `a download made now says nothing of it (${J(e3)})`);
    await page.keyboard.press("Escape");
    await until(() => document.querySelector("#ex").hidden);

    // ---- the drawing editor: a stroke, the zoom
    const b = await add("ZZ made-up B", 3);
    check(await left(3), "a second project: every page is there");
    await complete("#mg-stage img");
    await page.click("#rd-edit"); await until(() => window.edOn?.());
    await page.click("#dr-open");
    check(await until(() => DR.open && DR.ed?.ready && document.querySelector("#dr-stage .dr-page")?.complete, null, 20000), "the drawing editor opens on page 1");
    await ev(() => drZoom(2));
    const pen = await ev(() => { const r = document.querySelector("#dr-stage").getBoundingClientRect(); return [Math.max(r.left, 0) + 120, Math.max(r.top, 120) + 120]; });
    await page.mouse.move(pen[0], pen[1]); await page.mouse.down(); await page.mouse.move(pen[0] + 80, pen[1] + 10, { steps: 6 }); await page.mouse.up();
    await until(() => DR.ed.undo.length > 0, null, 5000);
    const dr = () => ev(() => { let e = document.querySelector("#dr-stage"); while (e && e.scrollHeight <= e.clientHeight + 4) e = e.parentElement;
      return { zoom: DR.zoom, steps: DR.ed.undo.length, at: [e?.scrollTop, e?.scrollLeft], open: DR.open }; });
    const d0 = await dr();
    await mark(["#dr-stage .dr-page", "#dr-stage canvas"]);
    check(d0.steps > 0 && d0.zoom === 2, `a stroke, zoomed in (${J(d0)})`);
    may(1);
    check(await until(() => MG.job.pages[0].v !== window.__v[0] && DR.ed.v === MG.job.pages[0].v && document.querySelector("#dr-stage .dr-page").getAttribute("src") === DR.ed.src && DR.ed.src === mgUrl("out", MG.job.pages[0]), null, 20000),
      "the drawing editor's page gets its better signs, for the eyes and for the tools");
    const d1 = await dr();
    check(!(await kept()).length && J(d1) === J(d0), `… the stroke, the zoom and the place are kept (${J([await kept(), d1])})`);
    await page.click("#dr-close"); await until(() => !DR.open, null, 5000);
    await page.click("#ed-close");
    check(await until(() => !document.querySelector("#ed-ask").hidden, null, 5000), "the stroke is not saved yet: the editor asks before it closes");
    await page.click("#ed-ask-throw"); await until(() => !window.edOn?.(), null, 5000);

    // ---- Stop and Continue
    await ev(async (id) => { await mgOpen(id); }, b);
    await page.click("#mg-stop");
    check(await until(() => MG.job.state === "stopped", null, 10000), "Stop ends the second round, soon");
    h = await head();
    check(!h.st.includes(SAYS) && !h.stop && h.go && await ev(() => MG.job.pages.every((p) => p.done)), `… every page is still there, Continue is offered (${J(h)})`);
    await page.click("#mg-resume");
    check(await until(() => sgWorks(MG.job) && MG.job.signs.left === 2), `Continue goes on with it (${await ev(() => JSON.stringify([MG.job.state, MG.job.signs]))})`);
    may(1000);
    check(await until(() => MG.job.state === "done" && !MG.job.signs, null, 60000), "… to its end");

    await ctx.close();

    // ---- a server with an access key: pictures from memory; the strip
    const K = await stand("a-made-up-key");
    await K.add("ZZ made-up C", 3);
    check(await K.left(3), "a server with an access key: every page is there");
    await K.until(() => document.querySelector('#mg-stage img[data-dr="001"]')?.src.startsWith("blob:"), null, 15000);
    await K.ev(() => { MGR.view = "tr"; MGR.fit = "width"; MGR.page = 0; MGR.strip = true; mgrOpen("tr"); if (!MGR.strip) document.querySelector("#mgr-strip").click(); });
    await K.until(() => document.querySelectorAll("#mgr-stage .mgr-strip-page").length === 3 && document.querySelector('#mgr-stage img[data-dr="001"]')?.src.startsWith("blob:"), null, 15000);
    await K.ev(() => { const s = document.querySelector("#mgr-stage"); s.scrollTop = 250; window.__at = s.scrollTop; window.__v = MG.job.pages.map((p) => p.v);
      const im = document.querySelector('#mgr-stage img[data-dr="001"]'); window.__im = im; window.__src = im.src; window.__pages = [...document.querySelectorAll("#mgr-stage .mgr-strip-page")]; });
    K.may(1);
    check(await K.until(() => MG.job.pages[0].v !== window.__v[0] && window.__im.src !== window.__src && window.__im.src.startsWith("blob:") && window.__im.complete && window.__im.naturalWidth > 0, null, 20000), "the strip's page gets its better signs, from memory");
    check(await K.ev(() => window.__pages.every((x) => x.isConnected) && window.__im.isConnected && document.querySelector("#mgr-stage").scrollTop === window.__at && window.__at > 100),
      `… in place, the scroll kept (${J(await K.ev(() => [document.querySelector("#mgr-stage").scrollTop, window.__at, window.__im.isConnected]))})`);
    await sleep(4500);   // (pictures no page shows any more are let go: not the one just put in)
    check(await K.ev(async () => { const im = new Image(); im.src = window.__im.src; try { await im.decode(); return im.naturalWidth > 0; } catch (e) { return false; } }), "… and its picture stays in memory while it is shown");
    await K.shot("strip");
    K.may(1000);
    check(await K.until(() => MG.job.state === "done" && !MG.job.signs, null, 60000), "… to its end");
    check(await K.ev(() => window.__pages.every((x) => x.isConnected) && document.querySelector("#mgr-stage").scrollTop === window.__at), "the whole strip changed in place");
    await K.ctx.close();
    check(!!a, "(two apps, three projects)");
  } catch (e) {
    fails.push("EXCEPTION " + (e?.stack || e)); log("EXCEPTION", e?.stack || e);
  } finally {
    check(!errors.length, `no page error (${J(errors.slice(0, 3))})`);
    check(!csp.length, `no CSP violation (${J(csp.slice(0, 3))})`);
    await browser.close().catch(() => {});
    for (const app of running) { app.kill("SIGINT"); }
    await sleep(500);
    for (const app of running) { if (app.exitCode === null) app.kill("SIGKILL"); }
    log(`${pass}/${pass + fails.length} passed${skips.length ? `, ${skips.length} skipped` : ""}`);
    for (const f of fails) log("  FAIL:", f);
    process.exit(fails.length ? 1 : 0);
  }
})();

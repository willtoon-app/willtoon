// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of long project names (style.css, newproject.css, web/namecap.js), under the site's Content-Security-Policy
// (web/_headers), on a phone of 320 and of 390 px and a desktop of 1280 px: a name at the cap (100 Latin characters in words; 50 Hangul with no
// space) shows whole, on as many lines as it needs, in the library card, the Now box (folded and unfolded), the Now list
// and the add-a-project file list; nothing is cut with an ellipsis (no text-overflow: ellipsis, no line clamp in effect),
// nothing runs past the window. The one exception, the reader's top bar (the buttons stay on the bar
// whatever the name's length): there the name keeps one line and ends with "…" (its text whole in the element), on a
// desktop the tools share its row, the tools and Close stay reachable and nothing in the bar overlaps. Then the cap in the page: the rename box shows the room left, refuses a name past the cap and keeps the text;
// a typed new project's name past the cap is refused before anything is sent. The local app: the real server
// (tests/e2e/stand_in_server.py: the stand-in worker and translator model, no model, no GPU). Every name is made up.
// Usage: node tests/ui_namewrap.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_NAMEWRAP_CSS=<file> adds those rules to the page, to show the test catches a look that cuts names)
const fs = require("fs");
const os = require("os");
const net = require("net");
const path = require("path");
const { spawn, spawnSync } = require("child_process");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));

const REPO = path.join(__dirname, "..");
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } return ok; };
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
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
// the API's origin is a made-up one, so the Contact box's frame source stays a whole address (a bare path is refused)
const CSP = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim()
  .replace(/\{\{API_ORIGIN\}\}/g, "https://api.example.invalid").replace(/\{\{[A-Z_]+\}\}/g, "")
  .replace(/;\s*upgrade-insecure-requests/, "");
const EXTRA_CSS = process.env.UI_NAMEWRAP_CSS ? fs.readFileSync(process.env.UI_NAMEWRAP_CSS, "utf8") : "";

// the names: 100 Latin characters in words (= the cap), 50 Hangul with no space (= the cap; it must break inside the
// word), two file names with no space at all
const LAT = "A made-up project name that is long enough to wrap on a phone ".repeat(2).slice(0, 99) + "z";
const KO = Array.from({ length: 50 }, (_, i) => String.fromCharCode(0xac00 + ((i * 397) % 11172))).join("");
const FILES = ["a-made-up-file-name-".repeat(6) + "001.png", "x".repeat(140) + ".png"];

// the box of each element named: does it show its whole text, unclipped and inside the window
const MEASURE = (sel) => [...document.querySelectorAll(sel)].filter((el) => el.offsetParent !== null || getComputedStyle(el).position === "fixed").map((el) => {
  const cs = getComputedStyle(el), r = el.getBoundingClientRect();
  const cut = (e) => { const c = getComputedStyle(e); return c.textOverflow === "ellipsis" && c.overflowX !== "visible" && c.whiteSpace === "nowrap"; };
  return { sel, text: el.textContent, sw: el.scrollWidth, cw: el.clientWidth, sh: el.scrollHeight, ch: el.clientHeight,
    ellipsis: cut(el) || (el.parentElement && cut(el.parentElement) && el.parentElement.scrollWidth > el.parentElement.clientWidth + 1),
    clamp: (cs.webkitLineClamp && cs.webkitLineClamp !== "none") ? cs.webkitLineClamp : "", left: r.left, right: r.right, top: r.top, bottom: r.bottom,
    vw: document.documentElement.clientWidth };
});
const whole = (m) => m.sw <= m.cw + 1 && m.sh <= m.ch + 1 && !m.ellipsis && !m.clamp && m.left >= -0.5 && m.right <= m.vw + 0.5;
const why = (m) => m ? JSON.stringify({ sw: m.sw, cw: m.cw, sh: m.sh, ch: m.ch, ellipsis: m.ellipsis, clamp: m.clamp, left: Math.round(m.left), right: Math.round(m.right), vw: m.vw }) : "not shown";
const meets = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;

async function openPage(browser, BASE, width, height) {
  const ctx = await browser.newContext({ viewport: { width, height }, locale: "en-US", hasTouch: width < 600, isMobile: width < 600, bypassCSP: !!EXTRA_CSS });
  await ctx.route(BASE + "/", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP } }); });
  const page = await ctx.newPage();
  const errors = [], csp = [], sent = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && /Content Security Policy|integrity/i.test(m.text())) csp.push(m.text()); });
  page.on("request", (r) => { if (r.method() === "POST") sent.push(new URL(r.url()).pathname); });
  await page.goto(BASE + "/");
  await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof NameCap !== "undefined", null, { timeout: 20000 });
  if (EXTRA_CSS) await page.addStyleTag({ content: EXTRA_CSS });
  await page.evaluate("window.__measure = " + MEASURE.toString());   // (run by the test driver, not by the page)
  return { ctx, page, errors, csp, sent, ev: (f, a) => page.evaluate(f, a) };
}

(async () => {
  const py = appPython();
  if (!py) { console.log("SKIP: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); process.exit(0); }
  const { makePage } = await import(path.join(REPO, "tests", "e2e", "png.mjs"));
  const port = await freePort(), data = scratchDir("ui_namewrap_"), BASE = `http://127.0.0.1:${port}`;
  const proc = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", "0"], { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
  proc.stdout.on("data", () => {}); proc.stderr.on("data", (d) => { if (process.env.UI_NAMEWRAP_VERBOSE) process.stderr.write("[local] " + d); });
  for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
  const browser = await chromium.launch();
  try {
    // ---- two projects at the cap
    const P = await openPage(browser, BASE, 390, 844);
    check(await P.ev(([a, b]) => NameCap.units(a) === 100 && NameCap.units(b) === 100 && NameCap.fits(a) && NameCap.fits(b), [LAT, KO]),
      "both names are at the cap (100 width units)");
    const pic = makePage(400, 560, [236, 232, 220], 1).toString("base64");
    const ids = await P.ev(async ([names, b64]) => {
      const out = [];
      for (const name of names) {
        const fd = new FormData();
        fd.append("urls", ""); fd.append("title", name); fd.append("options", JSON.stringify({ ...mgFormOptions(), src: "ja", dst: "en" }));
        fd.append("pages", new File([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], "001.png", { type: "image/png" }), "001.png");
        out.push((await apiUpload("/api/projects", fd)).id);
      }
      return out;
    }, [[LAT, KO], pic]);
    await P.page.waitForFunction(async (list) => { await mgLoad(); return list.every((id) => MG.jobs.find((j) => j.id === id)?.state === "done"); }, ids, { timeout: 90000, polling: 500 });
    await P.ctx.close();

    for (const [w, h] of [[320, 640], [390, 844], [1280, 800]]) {
      const S = await openPage(browser, BASE, w, h);
      const { page, ev } = S;
      await ev(() => mgLoad());
      await page.waitForFunction((list) => list.every((id) => document.querySelector(`.mg-j-title[aria-describedby^="mg-jd-${id}"]`) || [...document.querySelectorAll(".mg-j-title")].length >= 2), ids, { timeout: 15000 });
      await sleep(300);
      // ---- 1. the library card
      const cards = await ev(MEASURE, ".mg-j-title");
      for (const [name, label] of [[LAT, "Latin"], [KO, "Hangul"]]) {
        const m = cards.find((c) => c.text.trim() === name);
        check(m && whole(m), `${w} px, the library card: the ${label} name at the cap shows whole (${why(m)})`);
      }
      // ---- 2. the reader's top bar
      for (const [id, name, label] of [[ids[0], LAT, "Latin"], [ids[1], KO, "Hangul"]]) {
        await ev(async (jid) => { await mgOpen(jid); mgrOpen(); }, id);
        await page.waitForFunction(() => !document.querySelector("#mg-reader")?.hidden && document.querySelector("#mgr-title")?.textContent.length > 0, null, { timeout: 15000 });
        await sleep(300);
        // the top bar is the one place a name gives way: one line, ending with "…", the text itself whole, inside the window
        const m = (await ev(MEASURE, "#mgr-title"))[0];
        const lh = await ev(() => parseFloat(getComputedStyle(document.querySelector("#mgr-title")).lineHeight));
        check(m && m.text === name && m.ellipsis && m.sw > m.cw + 1 && m.ch <= 1.5 * lh && m.left >= -0.5 && m.right <= m.vw + 0.5,
          `${w} px, the top bar: the ${label} name keeps one line and ends with an ellipsis (${why(m)})`);
        const bar = await ev(() => {
          const box = (e) => { const r = e.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom }; };
          const hit = (e) => { const r = e.getBoundingClientRect(); const x = Math.min(Math.max(r.left + r.width / 2, 1), document.documentElement.clientWidth - 1);
            const t = document.elementFromPoint(x, r.top + r.height / 2); return !!t && (t === e || e.contains(t)); };
          const close = document.querySelector("#mgr-close"), tools = document.querySelector(".mgr-top .mgr-tools");
          const first = [...tools.querySelectorAll("button, select, input")].find((e) => e.offsetParent !== null);
          return { title: box(document.querySelector("#mgr-title")), close: box(close), tools: box(tools), closeHit: hit(close), firstHit: first ? hit(first) : false,
            vw: document.documentElement.clientWidth };
        });
        check(bar.closeHit && bar.close.right <= bar.vw + 0.5 && bar.firstHit,
          `${w} px, the top bar with the ${label} name: Close and the first tool are on screen and take the tap`);
        check(!meets(bar.title, bar.close) && !meets(bar.title, bar.tools),
          `${w} px, the top bar with the ${label} name: the name overlaps neither the tools nor Close`);
        if (w > 760) check(bar.tools.top < bar.title.bottom && bar.title.top < bar.tools.bottom && bar.close.top < bar.title.bottom,
          `${w} px, the top bar with the ${label} name: one row (the tools and Close share the name's row)`);
        await ev(() => mgrClose());
      }
      // ---- 3. the Now box (folded and unfolded) and the Now list, with the two projects at work (their states set in
      //      the page for the measure; put back after)
      const now = await ev(([a, b]) => {
        const measure = window.__measure;
        const ja = MG.jobs.find((j) => j.id === a), jb = MG.jobs.find((j) => j.id === b);
        const keep = [ja.state, jb.state, MG.info.current, MG.info.queue, MGN.open];
        ja.state = "translating"; jb.state = "queued"; MG.info.current = a; MG.info.queue = [b]; MGN.open = false;
        mgNowRender();
        const folded = measure(".mg-now-t");
        const items = [...document.querySelectorAll(".mg-now-it")].filter((e) => e.offsetParent !== null).map((it) => {
          const t = it.querySelector(".mg-now-t")?.getBoundingClientRect(), x = it.querySelector(".mg-now-x")?.getBoundingClientRect();
          return t && x ? { t: { left: t.left, right: t.right, top: t.top, bottom: t.bottom }, x: { left: x.left, right: x.right, top: x.top, bottom: x.bottom } } : null;
        }).filter(Boolean);
        MGN.open = true; mgNowRender();
        const open = measure(".mg-now-t");
        let pop = null;
        if (typeof NC !== "undefined" && NC.pill) { ncPopShow(true); pop = measure(".now-pop-t, .now-pop-list button"); ncPopShow(false); }
        [ja.state, jb.state, MG.info.current, MG.info.queue, MGN.open] = keep;
        mgNowRender();
        return { folded, open, pop, items };
      }, [ids[0], ids[1]]);
      const f = now.folded.find((m) => m.text.includes(LAT));
      check(f && whole(f), `${w} px, the Now box folded: the running project's name shows whole (${why(f)})`);
      check(now.items.length > 0 && now.items.every((i) => !meets(i.t, i.x)), `${w} px, the Now box folded: the name does not overlap its stop button`);
      for (const [name, label] of [[LAT, "Latin"], [KO, "Hangul"]]) {
        const m = now.open.find((x) => x.text.includes(name));
        check(m && whole(m), `${w} px, the Now box unfolded: the ${label} name shows whole (${why(m)})`);
        const p = now.pop && now.pop.find((x) => x.text.includes(name));
        check(p && whole(p), `${w} px, the Now list: the ${label} name shows whole (${why(p)})`);
      }
      // ---- 4. the add-a-project file list, and the typed name refused past the cap
      const before = S.sent.length;
      const files = await ev(([names, over]) => {
        const measure = window.__measure;
        ncShow(true);
        MG.files = names.map((n) => new File([new Uint8Array(8)], n, { type: "image/png" }));
        mgRenderFiles();
        const t = $("#mg-title"); t.value = over; t.dispatchEvent(new Event("input"));
        return { list: measure(".mg-files"), room: $("#mg-new-room").hidden ? "" : $("#mg-new-room").textContent, over: $("#mg-new-room").classList.contains("over") };
      }, [FILES, LAT + "q"]);
      const fl = files.list[0];
      check(fl && FILES.every((n) => fl.text.includes(n)) && whole(fl), `${w} px, the file list: every file name whole, inside its box (${why(fl)})`);
      check(files.room === "1 too many" && files.over, `${w} px, a new project's name one past the cap: the room says so (${JSON.stringify(files.room)})`);
      await ev(() => mgStart());
      await sleep(400);
      const after = await ev(() => ({ value: $("#mg-title").value, toast: $("#toast").textContent }));
      check(S.sent.slice(before).every((p) => p !== "/api/projects") && after.value === LAT + "q" && /at most 100 characters/.test(after.toast),
        `${w} px, a new project's name past the cap: refused before anything is sent, the text kept, the cap said`);
      await ev(() => { MG.files = []; mgRenderFiles(); $("#mg-title").value = ""; ncShow(false); });
      // ---- 5. the rename box
      await ev(async (jid) => { await mgOpen(jid); mgRenameStart(); }, ids[0]);
      await page.fill("#mg-title-input", LAT + "q");
      const r1 = await ev(() => ({ room: $("#mg-title-room").textContent, shown: !$("#mg-title-room").hidden, over: $("#mg-title-room").classList.contains("over"),
        invalid: $("#mg-title-input").getAttribute("aria-invalid") }));
      check(r1.shown && r1.room === "1 too many" && r1.over && r1.invalid === "true", `${w} px, the rename box one past the cap: "1 too many" (${JSON.stringify(r1)})`);
      const b2 = S.sent.length;
      await page.press("#mg-title-input", "Enter");
      await sleep(400);
      const r2 = await ev(() => ({ open: !$("#mg-title-input").hidden, value: $("#mg-title-input").value, toast: $("#toast").textContent }));
      check(r2.open && r2.value === LAT + "q" && /at most 100 characters/.test(r2.toast) && !S.sent.slice(b2).some((p) => p.endsWith("/rename")),
        `${w} px, the rename box past the cap: refused, nothing sent, the box open with the text kept`);
      await page.fill("#mg-title-input", "A made-up name");
      const r3 = await ev(() => $("#mg-title-room").textContent);
      check(r3 === "86 left", `${w} px, the rename box: the room left as the name is typed (${JSON.stringify(r3)})`);
      await page.fill("#mg-title-input", LAT);
      await page.press("#mg-title-input", "Enter");
      await page.waitForFunction(() => $("#mg-title-input").hidden, null, { timeout: 10000 });
      check(await ev(() => $("#mg-title-room").hidden), `${w} px, the rename box saved: the room hint goes`);
      check(S.errors.length === 0 && S.csp.length === 0, `${w} px: no page error, nothing the security policy refused (${JSON.stringify([...S.errors, ...S.csp]).slice(0, 300)})`);
      await S.ctx.close();
    }
  } catch (e) {
    check(false, "the test ran through: " + (e && e.stack || e));
  } finally {
    await browser.close();
    proc.kill();
  }
  console.log(`${pass}/${pass + fails.length} passed`);
  if (fails.length) { fails.forEach((f) => console.log("  failed:", f)); process.exit(1); }
  process.exit(0);
})();

// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the font the page loads for Vietnamese lettering (transapp/worker/fonts.py vi_comic: a large file, shared
// with Traditional Chinese). The local app (tests/e2e/stand_in_server.py: no model, no GPU) with one made-up page translated
// into Vietnamese and into Spanish. Checked in Chromium, WebKit and Firefox: reading a page loads no lettering font; the
// Spanish project never asks for the Vietnamese one, also with a line being changed in Edit mode; the Vietnamese project
// asks for it once, when Edit mode opens, and its lines' text fields are then shown in it; no page error.
// Usage: node tests/ui_vi_font.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_VI_KIND = one browser only)
const fs = require("fs");
const os = require("os");
const net = require("net");
const path = require("path");
const { spawn, spawnSync } = require("child_process");
const PW = require(path.join(process.env.HOME, "node_modules", "playwright"));
const REPO = path.join(__dirname, "..");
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
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
const appPython = () => [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean)
  .find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
// a made-up page: white paper with two closed boxes (the stand-in reader finds its lines)
function makePage(core) {
  const W = 800, H = 1100, pic = core.newLayer(W, H), d = pic.data;
  const rect = (x0, y0, x1, y1, v) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const i = (y * W + x) * 4; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; } };
  rect(0, 0, W, H, 255);
  for (const [x0, y0, x1, y1] of [[100, 150, 380, 400], [420, 450, 700, 700]]) { rect(x0, y0, x1, y0 + 6, 0); rect(x0, y1 - 6, x1, y1, 0); rect(x0, y0, x0 + 6, y1, 0); rect(x1 - 6, y0, x1, y1, 0); }
  return Buffer.from(core.encodePNG(pic));
}
const FILE = /ResourceHanRoundedTW-Bold\./;
const SAID = { vi: "Con mèo này đói bụng lắm rồi!", es: "¡Este gato tiene mucha hambre!" };

(async () => {
  const py = appPython();
  if (!py) { log("SKIP: the local app (no Python 3.11+ with aiohttp and Pillow found; set TRANSAPP_PYTHON)"); return finish(); }
  const core = await import(path.join(REPO, "mcp", "draw_core.mjs"));
  const PIC = makePage(core).toString("base64"), port = await freePort(), BASE = `http://127.0.0.1:${port}`;
  const local = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", scratchDir("ui_vi_font_"), "--port", String(port), "--delay", "0.1"],
    { cwd: REPO, stdio: "ignore" });
  try {
    for (let k = 0; k < 150; k++) { try { if ((await fetch(BASE + "/api/info")).ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    await Promise.all(["chromium", "webkit", "firefox"].filter((k) => !process.env.UI_VI_KIND || k === process.env.UI_VI_KIND).map(async (kind) => {
      const browser = await PW[kind].launch(), errors = [];
      try {
        for (const dst of ["es", "vi"]) {
          const ctx = await browser.newContext({ viewport: { width: 1400, height: 950 }, locale: "en-US" }), page = await ctx.newPage(), asked = [];
          page.on("pageerror", (e) => errors.push(e.message));
          page.on("dialog", (d) => d.accept());
          page.on("request", (r) => { const u = new URL(r.url()); if (u.pathname.startsWith("/fonts/")) asked.push(decodeURIComponent(u.pathname.slice(7))); });
          await page.goto(BASE + "/");
          await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof mgRenderUnits === "function", null, { timeout: 30000 });
          await page.evaluate(async ([b64, to]) => {
            const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), fd = new FormData();
            fd.append("urls", ""); fd.append("title", "ZZ font test project"); fd.append("options", JSON.stringify({ ...mgFormOptions(), src: "ko", dst: to, font: undefined }));
            fd.append("pages", new File([bin], "001.png", { type: "image/png" }), "001.png");
            const r = await apiUpload("/api/projects", fd);
            await mgLoad(); await mgOpen(r.id);
          }, [PIC, dst]);
          await page.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages[0]?.done && MG.job.pages[0].units.length >= 2, null, { timeout: 60000 });
          await page.evaluate(() => { MG.view = "tr"; mgRender(); });
          await sleep(500);
          check(asked.length === 0, `${kind} ${dst}: reading the page loads no lettering font (${asked.join() || "none"})`);
          await page.click("#rd-edit");
          await page.waitForFunction(() => ED.open);
          await page.waitForSelector("#mg-units textarea[data-tr]");
          await sleep(500);
          await page.fill("#mg-units textarea[data-tr] >> nth=0", SAID[dst]);
          await sleep(1500);
          const shown = await page.evaluate(() => { const c = getComputedStyle(document.querySelector("#mg-units textarea[data-tr]")); return c.fontFamily + " " + c.fontWeight; });
          const big = asked.filter((f) => FILE.test(f)).length;
          if (dst === "vi") {
            check(big === 1, `${kind} vi: the Vietnamese font is loaded once (${big})`);
            check(await page.evaluate(() => [...document.fonts].some((f) => /Resource Han Rounded TW/.test(f.family) && f.status === "loaded")), `${kind} vi: ... and is ready for the page`);
            check(/^["']?Resource Han Rounded TW["']?,.* 700$/.test(shown), `${kind} vi: a line's text field is shown in it (${shown})`);
          } else check(big === 0, `${kind} ${dst}: the Vietnamese font is never asked for (${asked.join() || "none"})`);
          await ctx.close();
        }
        check(errors.length === 0, `${kind}: no page error ${errors.slice(0, 2).join(" | ")}`);
      } finally { await browser.close(); }
    }));
  } catch (e) {
    fails.push("crashed: " + e.message); log("FAIL: crashed", (e && e.stack || String(e)).split("\n").slice(0, 4).join(" "));
  } finally { local.kill("SIGTERM"); }
  finish();
})();

function finish() {
  log(`RESULT: ${pass} passed, ${fails.length} failed`);
  process.exit(fails.length ? 1 : 0);
}

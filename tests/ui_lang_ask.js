// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the question on a wrong page language on your own PC (web/lang_ask.js) against the local app
// (tests/e2e/stand_in_server.py: the real server with the stand-in worker and translator, no model, no GPU; what the
// stand-in's look at the balloons finds is a file, FAKE_WORKER_LANG). Made-up pages and names only.
// Checked: a project whose pages speak another language than the one chosen waits, with the question and its two buttons
// in the project's head, "Waiting for your answer" as its state (head, list, ⏳ Now) and no ▶ Continue beside it; the
// words in every language of the page, with the languages' own names; a page drawn again takes no focus away; Keep and
// Change send one {src} each, pressed twice or not, and the project goes on to its end in that language; answered in
// another tab: no error, the project as it is now; a project in its own language is never asked; a phone: buttons 44 px
// high, nothing wider than the screen; no page error, no CSP violation.
// Usage: node tests/ui_lang_ask.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_LANG_ASK_SHOTS=<folder> saves screenshots)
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
const SHOTS = process.env.UI_LANG_ASK_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const J = (o) => JSON.stringify(o);

const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
const CSP0 = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim();
function makePage(core) {   // a made-up page with two framed places for text (the stand-in reader finds a line in each)
  const W = 800, H = 1100, pic = core.newLayer(W, H), d = pic.data;
  const rect = (x0, y0, x1, y1, v) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const i = (y * W + x) * 4; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; } };
  rect(0, 0, W, H, 255);
  for (const [x0, y0, x1, y1] of [[100, 150, 380, 400], [420, 450, 700, 700]]) { rect(x0, y0, x1, y0 + 6, 0); rect(x0, y1 - 6, x1, y1, 0); rect(x0, y0, x0 + 6, y1, 0); rect(x1 - 6, y0, x1, y1, 0); }
  return Buffer.from(core.encodePNG(pic));
}

(async () => {
  const browser = await chromium.launch();
  let local = null;
  const errors = [], csp = [], posts = [];
  try {
    const py = appPython();
    if (!py) { skip("the local app (no Python 3.11+ with aiohttp and Pillow found; set TRANSAPP_PYTHON)"); return; }
    const core = await import(path.join(REPO, "mcp", "draw_core.mjs"));
    const PIC = makePage(core);
    const port = await freePort(), data = scratchDir("ui_lang_ask_"), said = path.join(data, "said.json");
    // what the stand-in sees in the balloons: Japanese on every page, or the project's own language
    const say = (what) => fs.writeFileSync(said, J(Object.fromEntries(["001", "002", "003"].map((p) => [p, what === "own" ? "own" : [["kana", "ちょっと待って"], ["kana", "どこへ行くの"]]]))));
    say("ja");
    local = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", "0.2"],
      { cwd: REPO, stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, FAKE_WORKER_LANG: said } });
    local.stdout.on("data", () => {}); local.stderr.on("data", (d) => { if (process.env.UI_LANG_ASK_VERBOSE) process.stderr.write("[local] " + d); });
    const BASE = `http://127.0.0.1:${port}`;
    for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    const CSP_L = CSP0.replace(/\{\{[A-Z_]+\}\}/g, "").replace(/;\s*upgrade-insecure-requests/, "");
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: "en-US" });
    await ctx.route(BASE + "/", async (route) => {   // (the page's CSP, as the hosted app sends it)
      try { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP_L } }); } catch (e) { /* closed */ }
    });
    await ctx.exposeBinding("__cspSeen", (s, v) => { csp.push(v); });
    await ctx.addInitScript(() => { try { localStorage.setItem("transapp_ui_lang", "en"); } catch (e) { /* (none) */ }
      document.addEventListener("securitypolicyviolation", (e) => window.__cspSeen(e.violatedDirective + " " + e.blockedURI)); });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (d) => d.accept());
    page.on("request", (r) => { if (r.method() === "POST" && /\/resume$/.test(r.url())) posts.push(r.postData()); });
    await page.goto(BASE + "/");
    await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof langqOf === "function", null, { timeout: 20000 });
    const ev = (f, a) => page.evaluate(f, a);
    const until = (f, a, ms = 40000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
    const shot = async (name) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, name + ".png") }); };
    const add = (title, src) => ev(async ([b64, title, src]) => {
      const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), fd = new FormData();
      fd.append("urls", ""); fd.append("title", title); fd.append("options", JSON.stringify({ ...mgFormOptions(), src, dst: "en" }));
      for (const n of ["001", "002", "003"]) fd.append("pages", new File([bin], n + ".png", { type: "image/png" }), n + ".png");
      const r = await apiUpload("/api/projects", fd);
      await mgLoad(); await mgOpen(r.id); return r.id;
    }, [PIC.toString("base64"), title, src]);
    const look = () => ev(() => ({ st: MG.job.state, q: MG.job.other_lang || null, shown: !document.querySelector("#langq").hidden,
      ask: document.querySelector("#langq-ask")?.textContent || "", b: [...document.querySelectorAll("#langq button")].map((x) => [x.textContent, x.className, x.disabled]),
      state: document.querySelector("#mg-state").textContent, resume: document.querySelector("#mg-resume").getClientRects().length,
      redo: document.querySelectorAll("#mg-retranslate, #mg-reread").length && [...document.querySelectorAll("#mg-retranslate, #mg-reread")].filter((x) => x.getClientRects().length).length }));

    // ---- the question
    const a = await add("ZZ made-up A", "ko");
    check(await until(() => MG.job?.state === "awaiting" && !document.querySelector("#langq").hidden), "a Korean project with Japanese balloons waits, and the question shows");
    let v = await look();
    check(J(v.q) === J({ found: "ja", src: "ko" }) && v.ask === "The text on these pages looks like Japanese. You chose Korean."
      && J(v.b) === J([["Change to Japanese and continue", "primary sm", false], ["Keep Korean", "ghost sm", false]]), `its words and two buttons (${J(v)})`);
    check(v.state.includes("Waiting for your answer") && v.resume === 0 && v.redo === 0, `the state says what it waits for; no Continue, Re-translate or Re-read beside it (${J([v.state, v.resume, v.redo])})`);
    const rows = await ev(() => ({ list: document.querySelector("#mg-jobs")?.textContent || "", now: document.querySelector("#mg-now")?.textContent || "" }));
    check(rows.list.includes("Waiting for your answer") && rows.now.includes("Waiting for your answer"), `the project list and "⏳ Now" say it too (${J([rows.list, rows.now].map((x) => x.replace(/\s+/g, " ").slice(0, 200)))})`);
    await shot("ask_en");
    // (drawn again and again while it waits: the focus stays on the button)
    await page.focus('#langq [data-langq="src"]');
    await ev(async () => { await mgLoad(); await mgOpen(MG.job.id, true); mgRenderHead(); mgRenderHead(); });
    check(await ev(() => document.activeElement?.dataset?.langq === "src"), "a page drawn again takes no focus away");
    // (the server's word comes before the project is read again: the question is there at once, and goes at once)
    const heard = await ev(() => {
      const id = MG.job.id, q = MG.job.other_lang, up = () => !document.querySelector("#langq").hidden, out = [];
      window.mgOnEvent("project", { id, state: "translating", progress: 0, note: "", error: "", other_lang: null }); out.push(up());
      window.mgOnEvent("project", { id, state: "awaiting", progress: 0, note: "", error: "", other_lang: q }); out.push(up());
      window.mgOnEvent("project", { id, state: "awaiting", progress: 0, note: "", error: "", other_lang: null }); out.push(up());
      window.mgOnEvent("project", { id, state: "awaiting", progress: 0, note: "", error: "", other_lang: q }); out.push(up());
      document.querySelector('#langq [data-langq="src"]').focus();
      return out;
    });
    check(J(heard) === J([false, true, false, true]), `the question follows the server's word at once (${J(heard)})`);
    // ---- in every language of the page
    const words = [], held = [];
    for (const l of ["en", "de", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"]) {
      await ev((x) => setUiLang(x), l);
      await until((x) => uiLang() === x && !i18nPackNeeded(x) && document.documentElement.lang.toLowerCase() === x.toLowerCase(), l, 15000);
      await until(() => document.querySelector("#langq-ask")?.textContent === t("langq.ask", { found: langName("ja"), chosen: langName("ko") }), null, 5000);
      const w = await ev(() => ({ ask: document.querySelector("#langq-ask").textContent, b: [...document.querySelectorAll("#langq button")].map((x) => x.textContent),
        want: [t("langq.ask", { found: langName("ja"), chosen: langName("ko") }), t("langq.change", { found: langName("ja"), chosen: langName("ko") }), t("langq.keep", { found: langName("ja"), chosen: langName("ko") })],
        names: [langName("ja"), langName("ko")], st: document.querySelector("#mg-state").textContent.includes(t("langq.waits")) }));
      words.push(w.ask);
      held.push(await ev(() => document.activeElement?.dataset?.langq || ""));
      if (!(J([w.ask, ...w.b]) === J(w.want) && w.st && !/[{}]/.test(w.want.join("")) && w.names.every((n) => w.ask.includes(n)))) check(false, `${l}: ${J(w)}`);
    }
    check(words.length === 15 && new Set(words).size === 15, `the question in ${words.length} languages, each in its own words, with the languages' names and the state's word`);
    check(held.every((x) => x === "src"), `its words change, the focus stays on the button (${J(held)})`);
    await ev(() => setUiLang("en"));
    await until(() => uiLang() === "en" && document.querySelector("#langq-ask")?.textContent.startsWith("The text on these pages"));

    // ---- a phone
    await page.setViewportSize({ width: 360, height: 740 });
    await sleep(300);
    const ph = await ev(() => ({ wide: document.documentElement.scrollWidth, box: document.querySelector("#langq").getBoundingClientRect().right,
      b: [...document.querySelectorAll("#langq button")].map((x) => { const r = x.getBoundingClientRect(); return [Math.round(r.height), Math.round(r.right), x.scrollWidth <= x.clientWidth + 1]; }) }));
    check(ph.wide <= 360 && ph.box <= 360 && ph.b.every(([h, r, fits]) => h >= 44 && r <= 360 && fits), `360 px wide: buttons 44 px high, nothing wider than the screen (${J(ph)})`);
    await shot("ask_phone");
    await page.setViewportSize({ width: 1280, height: 900 });

    // ---- Keep, pressed twice
    await ev(() => { const b = document.querySelector('#langq [data-langq="src"]'); b.click(); b.click(); document.querySelector('#langq [data-langq="found"]').click(); });
    check(await until(() => MG.job.state === "done" && MG.job.pages.every((p) => p.done)), "Keep Korean: the project goes on to its end");
    v = await look();
    const src = () => ev(() => [MG.job.options.src, MG.job.pages.every((p) => p.done)]);
    check(J(posts) === J(['{"src":"ko"}']) && J(await src()) === J(["ko", true]) && !v.shown && v.q === null,
      `pressed twice, and the other button after it: one answer, still Korean, the question gone (${J([posts, await src(), v.shown])})`);

    // ---- Change
    posts.length = 0;
    await add("ZZ made-up B", "ko");
    await until(() => MG.job?.state === "awaiting" && !document.querySelector("#langq").hidden);
    await page.focus('#langq [data-langq="found"]');
    await page.keyboard.press("Enter");
    check(await until(() => MG.job.state === "done" && MG.job.pages.every((p) => p.done)), "Change to Japanese and continue, by the keyboard: it goes on to its end");
    check(J(posts) === J(['{"src":"ja"}']) && J(await src()) === J(["ja", true]) && !(await look()).shown, `one answer, the project is Japanese now (${J([posts, await src()])})`);

    // ---- answered in another tab meanwhile
    posts.length = 0;
    const c = await add("ZZ made-up C", "ko");
    await until(() => MG.job?.state === "awaiting" && !document.querySelector("#langq").hidden);
    const toasts = await ev(async (id) => {
      const was = MG.job, o = window.toast, out = [];
      window.toast = (m, e, ms) => { out.push([typeof m === "function" ? m() : String(m), !!e]); return o(m, e, ms); };
      const first = await postJSON(`/api/projects/${id}/resume`, { src: "ja" }).then(() => true, (e) => e.message);
      MG.job = was;   // (this tab has not heard of it yet)
      await langqAnswer("src");
      window.toast = o;
      return { first, out };
    }, c);
    check(toasts.first === true && toasts.out.every(([, err]) => !err), `answered in another tab first: no error here (${J(toasts)})`);
    check(await until(() => MG.job.state === "done" && MG.job.pages.every((p) => p.done)) && (await src())[0] === "ja" && !(await look()).shown, "… and the first answer stands");

    // (… also when that project is through already)
    const late = await ev(async () => {
      const was = { ...MG.job, state: "awaiting", other_lang: { found: "ja", src: "ko" } }, o = window.toast, out = [];
      window.toast = (m, e, ms) => { out.push([typeof m === "function" ? m() : String(m), !!e]); return o(m, e, ms); };
      MG.job = was;
      await langqAnswer("src");
      window.toast = o;
      return out;
    });
    v = await look();
    check(late.every(([, err]) => !err) && v.st === "done" && !v.shown && (await src())[0] === "ja", `answered long ago: no error, the project as it is (${J([late, v.st, v.shown])})`);

    // ---- its own language: never asked
    say("own");
    posts.length = 0;
    await add("ZZ made-up D", "ko");
    check(await until(() => MG.job.state === "done" && MG.job.pages.every((p) => p.done)) && !(await look()).shown && posts.length === 0, "a project in the language chosen is never asked");

    check(csp.length === 0, "no CSP violation" + (csp.length ? ": " + [...new Set(csp)].slice(0, 5).join(" | ") : ""));
    check(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
    void a;
  } catch (e) {
    check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.stack || e.message);
    log("page errors:", errors.slice(0, 5).join(" | "));
  } finally {
    await browser.close();
    if (local) { local.kill("SIGTERM"); await sleep(300); }
    fails.forEach((f) => log("  failed:", f));
    skips.forEach((f) => log("  skipped:", f));
    log(`${pass} passed, ${fails.length} failed, ${skips.length} skipped`);
    process.exit(fails.length ? 1 : 0);
  }
})();

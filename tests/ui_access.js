// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of a local server with an access key (server.token; web/access.js, web/access_i18n.js) against the real
// app server (tests/e2e/stand_in_server.py: the stand-in worker and translator model, no model, no GPU), under the site's
// Content-Security-Policy (web/_headers), with two made-up pages drawn here.
// Checked: the key box after the first 401 (focus, "Remember on this device" off by default, its words in English,
// Japanese, Korean); no request of a run that opens a project, turns pages, opens the reader (pages and strip), gets
// live events and downloads the .cbz carries the key or "token=" in its address, every API call carries the header,
// pictures show from blob: addresses; the download goes through a one-time ticket (a second use is refused); "Remember"
// off: the same tab keeps the key over a reload, a new tab asks again; on: a new tab does not ask; "Forget the access
// key" clears it, the box asks again, Esc cancels. Without a key configured: no box, plain picture and download
// addresses, as before.
// Usage: node tests/ui_access.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app)
const fs = require("fs");
const os = require("os");
const net = require("net");
const vm = require("vm");
const path = require("path");
const { spawn, spawnSync } = require("child_process");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
// this run's scratch folders (the local app's data): removed when the run passes; a failing run keeps them for its log, and
// TRANSAPP_KEEP_TMP=1 keeps them always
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
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } };
const skip = (msg) => { skips.push(msg); log("SKIP:", msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const KEY = "made-up-access-key-7Qx2";

const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
function startLocal(py, port, data, token) {
  const p = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", "0"],
    { cwd: REPO, stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, STAND_IN_TOKEN: token } });
  p.stdout.on("data", () => {}); p.stderr.on("data", (d) => { if (process.env.UI_ACCESS_VERBOSE) process.stderr.write("[local] " + d); });
  return p;
}
const CSP0 = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim();
const CSP_L = CSP0.replace(/\{\{[A-Z_]+\}\}/g, "").replace(/;\s*upgrade-insecure-requests/, "");

// two made-up pages (300 × 420): white paper with a dark box, the second with two
function makePages(core) {
  return [1, 2].map((n) => {
    const W = 300, H = 420, pic = core.newLayer(W, H), d = pic.data;
    const rect = (x0, y0, x1, y1, v) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const i = (y * W + x) * 4; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; } };
    rect(0, 0, W, H, 255);
    for (let k = 0; k < n; k++) rect(40 + k * 120, 60, 120 + k * 120, 160, 30);
    return Buffer.from(core.encodePNG(pic)).toString("base64");
  });
}

// a context of the site under its policy, recording every request (address, header, kind)
async function siteContext(browser, BASE, csp, sent) {
  const ctx = await browser.newContext({ viewport: { width: 1300, height: 900 }, locale: "en-US", acceptDownloads: true });
  await ctx.route(BASE + "/", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP_L } }); });
  await ctx.exposeBinding("__cspSeen", (src, v) => { csp.push(v); });
  await ctx.addInitScript(() => document.addEventListener("securitypolicyviolation", (e) => window.__cspSeen(e.violatedDirective + " " + e.blockedURI)));
  ctx.on("request", (r) => { const rec = { url: r.url(), method: r.method(), auth: "", kind: r.resourceType(), status: 0 }; sent.push(rec); r.allHeaders().then((h) => { rec.auth = h.authorization || ""; }, () => {});
    r.response().then((res) => { rec.status = res ? res.status() : 0; }, () => {}); });
  return ctx;
}
const upload = (page, pics, title) => page.evaluate(async ({ pics, title }) => {
  const fd = new FormData();
  fd.append("urls", ""); fd.append("title", title); fd.append("options", JSON.stringify(mgFormOptions()));
  pics.forEach((b64, i) => { const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)); fd.append("pages", new File([bin], `00${i + 1}.png`, { type: "image/png" }), `00${i + 1}.png`); });
  const r = await apiUpload("/api/projects", fd);
  await mgLoad(); await mgOpen(r.id);
  return r.id;
}, { pics, title });
// every picture of `sel` shown and drawn (width > 1: not the blank stand-in); kind "blob" / "plain" = how its address looks
const picsShown = (page, sel, kind) => page.waitForFunction(([s, k]) => {
  const ims = [...document.querySelectorAll(s)];
  return ims.length > 0 && ims.every((im) => im.complete && im.naturalWidth > 1
    && (k === "blob" ? im.src.startsWith("blob:") : im.src.includes("/api/projects/") && !/[?&](token|ticket)=/.test(im.src)));
}, [sel, kind], { timeout: 20000 }).then(() => true, () => false);

(async () => {
  const browser = await chromium.launch();
  const locals = [];
  const errors = [], csp = [];
  try {
    // ---- the words: English, Japanese, Korean in that order, the same keys and {placeholders}, none empty; none of the
    // held claims (written in pieces so this file names none)
    const A = new vm.Script(fs.readFileSync(path.join(REPO, "web", "access_i18n.js"), "utf8") + "\n;ACCESS_I18N").runInNewContext({ document: { addEventListener() {} } });
    const vars = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join();
    const keys = (l) => Object.keys(A[l]).sort().join("|");
    check(Object.keys(A).join() === "en,ja,ko" && ["ja", "ko"].every((l) => keys(l) === keys("en"))
      && Object.keys(A.en).every((k) => ["en", "ja", "ko"].every((l) => String(A[l][k]).trim() && vars(A[l][k]) === vars(A.en[k]))),
      `web/access_i18n.js: English, Japanese, Korean in that order, the same ${Object.keys(A.en).length} keys and {placeholders}, none empty`);
    const words = Object.values(A).flatMap((L) => Object.values(L)).join(" ") + fs.readFileSync(path.join(REPO, "web", "access.js"), "utf8");
    const HELD = new RegExp(["end-to-" + "end", "zero-" + "knowledge", "can never " + "see", "gene" + "rat", "tra" + "c(e|ing)", "vec" + "tor"].join("|"), "i");
    check(!HELD.test(words) && /stays in this browser/.test(A.en["access.note"]), "the key box says the key stays in this browser; no held claim in its words or code");

    const py = appPython();
    if (!py) { skip("the local app (no Python 3.11+ with aiohttp and Pillow found; set TRANSAPP_PYTHON)"); return; }
    const core = await import(path.join(REPO, "mcp", "draw_core.mjs"));
    const PICS = makePages(core);
    const port = await freePort(), BASE = `http://127.0.0.1:${port}`;
    locals.push(startLocal(py, port, scratchDir("ui_access_"), KEY));
    const port2 = await freePort(), BASE2 = `http://127.0.0.1:${port2}`;
    locals.push(startLocal(py, port2, scratchDir("ui_access0_"), ""));
    for (const b of [BASE, BASE2]) for (let k = 0; k < 150; k++) { try { const r = await fetch(b + "/"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    check((await fetch(BASE + "/api/info")).status === 401 && (await fetch(BASE + "/api/info?token=" + KEY)).status === 401
      && (await fetch(BASE + "/api/info", { headers: { Authorization: "Bearer " + KEY } })).status === 200, "the server with a key: no header 401, ?token= 401, the header 200");

    // ================================================================ a server with an access key
    const sent = [];
    const ctx = await siteContext(browser, BASE, csp, sent);
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (d) => d.accept());
    const ev = (f, a) => page.evaluate(f, a);
    const boxOpen = (p) => p.waitForFunction(() => !document.querySelector("#access").hidden, null, { timeout: 15000 }).then(() => true, () => false);
    const giveKey = async (p, remember) => {
      await p.fill("#ak-key", KEY);
      if (remember) await p.check("#ak-remember");
      await p.click("#ak-ok");
    };
    await page.goto(BASE + "/");
    check(await boxOpen(page), "the first 401: the access key box opens (no browser prompt)");
    check(await ev(() => document.activeElement?.id === "ak-key" && !document.querySelector("#ak-remember").checked && OV.open === "access"
      && document.querySelector('#access [data-i18n="access.note"]').textContent.includes("stays in this browser")),
      "the focus is in the key field; \"Remember on this device\" is off by default; the note says the key stays in this browser");
    // its words follow the page's language
    const boxWords = () => ev(() => ["access.h2", "access.remember", "access.ok"].map((k) => document.querySelector(`#access [data-i18n="${k}"]`).textContent).join("|"));
    const wordsIn = {};
    for (const l of ["ja", "ko", "en"]) { await ev((c) => setUiLang(c, false), l); wordsIn[l] = await boxWords(); }
    check(["en", "ja", "ko"].every((l) => wordsIn[l] === ["access.h2", "access.remember", "access.ok"].map((k) => A[l][k]).join("|")),
      "the key box in English, Japanese and Korean (the page's language)");
    await giveKey(page, false);
    await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready, null, { timeout: 20000 });
    check(await ev((k) => sessionStorage.getItem("transapp_token_v1") === k && localStorage.getItem("transapp_token_v1") === null && document.querySelector("#access").hidden, KEY),
      "\"Remember\" off: the key is kept for this tab only (sessionStorage), not on the device (localStorage)");
    // live events: counted from here
    await ev(() => { window.__evN = 0; const o = window.mgOnEvent; window.mgOnEvent = (...a) => { window.__evN++; return o?.(...a); }; });
    const jid = await upload(page, PICS, "ZZ access key project");
    await page.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages.every((p) => p.done), null, { timeout: 60000 });
    check(await ev(() => window.__evN > 0), "live events arrive (the stream read with the header)");
    await ev(() => { MG.view = "side"; mgRender(); });
    check(await picsShown(page, ".mg-fig img", "blob"), "page 1: the source and the translated page show, from blob: addresses");
    await ev(() => mgGo(1));
    await page.waitForFunction(() => MG.page === 1);
    check(await picsShown(page, ".mg-fig img", "blob"), "page 2 (turned): both pictures show from blob: addresses");
    // the reader: one page, the next one, then the strip
    await ev(() => { MG.page = 0; mgRender(); mgrOpen("side"); });
    check(await picsShown(page, "#mgr-stage img", "blob"), "the reader shows its pages from blob: addresses");
    await ev(() => mgrGo(1));
    check(await picsShown(page, "#mgr-stage img", "blob"), "the reader's next page too");
    await ev(() => { MGR.strip = true; MGR.shown = ""; mgrRender(); });
    check(await picsShown(page, "#mgr-stage img", "blob"), "the reader's strip: every page from a blob: address");
    await ev(() => { MGR.strip = false; mgrClose(); });
    // the .cbz: a one-time ticket
    check(await ev(() => !/[?&](token|ticket)=/.test(document.querySelector("#mg-download").getAttribute("href") || "")), "the download link's address carries no token");
    await page.click("#rd-more");
    const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 15000 }), page.click("#mg-download")]);
    const dlUrl = dl.url(), dlFile = await dl.path();
    const head = dlFile ? fs.readFileSync(dlFile).subarray(0, 2).toString("latin1") : "";
    check(/\/download\?ticket=[\w-]+\.\d+\.[\w-]+$/.test(dlUrl) && !dlUrl.includes(KEY) && head === "PK" && /\.cbz$/.test(dl.suggestedFilename()),
      `the .cbz downloads through a one-time ticket (${dl.suggestedFilename()})`);
    check((await fetch(dlUrl)).status === 401, "the same ticket a second time: refused");
    // a page's drawing layer: saved, then read back with the header (web/draw.js drFetchLayer)
    check(await ev(async (b64) => {
      const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), pg = MG.job.pages[0].name;
      await drLocalStore.save(MG.job.id, pg, { base_rev: 0, w: 300, h: 420, layers: { mul: new Blob([bin], { type: "image/png" }) } });
      const st = await drLocalStore.load(MG.job.id, pg);
      return !!st.layers.mul && st.layers.mul.width === 300;
    }, PICS[0]), "a page's drawing layer is read back with the header");
    // only the page's own picture paths are fetched with the key: addresses that markup names are refused before any request
    const w45 = await ev(async () => {
      const fig = document.querySelector(".mg-fig");
      const a = document.createElement("img"); a.src = ACCESS_BLANK + "#apic=" + encodeURIComponent("http://127.0.0.2:9/a.png"); fig.prepend(a);
      const b = document.createElement("img"); b.dataset.apic = "//127.0.0.2:9/b.png"; fig.prepend(b);
      b.src = "blob:" + location.origin + "/00000000-0000-4000-8000-000000000000";
      const direct = await accessPicLoad("http://127.0.0.2:9/c.png").then(() => "fetched", (e) => e.message);
      // a project-file prefix that walks to another route once resolved (../, %2e%2e): refused as well
      const walks = ["/api/projects/a/file/../../../settings", "/api/projects/a/file/%2e%2e/%2e%2e/%2e%2e/info", "/api/projects/a/file/./x.png"];
      for (const w of walks) { const r = await accessPicLoad(w).then(() => "fetched", (e) => e.message); if (r !== "not a page picture") return "walk " + w + ": " + r; }
      await new Promise((r) => setTimeout(r, 800));
      a.remove(); b.remove();
      return direct;
    });
    check(w45 === "not a page picture" && !sent.some((r) => r.url.includes("127.0.0.2")) && !csp.some((v) => v.includes("127.0.0.2")),
      `a picture address that is not this server's project file (#apic=, data-apic, direct): refused before any request (${w45})`);
    await sleep(500);
    // every request so far
    const api = sent.filter((r) => r.url.startsWith(BASE + "/api/"));
    const bad = sent.filter((r) => /[?&]token=/i.test(r.url) || r.url.includes(KEY));
    // excused: a download with its one-time ticket and /api/info before the key (the page asks nothing else before it:
    // web/agent_presence.js)
    const noHeader = api.filter((r) => r.auth !== "Bearer " + KEY && !/\/download\?ticket=/.test(r.url) && !(r.url === BASE + "/api/info" && !r.auth));
    check(bad.length === 0, `no request (${sent.length}) carries the key or token= in its address` + (bad.length ? ": " + bad.slice(0, 3).map((r) => r.url).join(" ") : ""));
    check(api.length > 10 && noHeader.length === 0 && api.some((r) => r.url.includes("/file/") && r.auth) && api.some((r) => r.url.endsWith("/api/events") && r.auth)
      && api.some((r) => /\/file\/draw\/[^/?]+\.mul\.png/.test(r.url) && r.auth),
      `every API request (${api.length}: pictures and events included) carries the Authorization header; only GET /api/info was asked before the key` + (noHeader.length ? ": " + noHeader.slice(0, 3).map((r) => r.kind + " " + r.url).join(" ") : ""));
    // a reload in the same tab: kept (sessionStorage); pictures show again
    await page.reload();
    await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && MG.job, null, { timeout: 20000 });
    check(await ev(() => document.querySelector("#access").hidden), "\"Remember\" off, a reload of the same tab: no box (this tab still holds the key)");
    check(await picsShown(page, ".mg-fig img", "blob"), "…and the pictures show again");
    // a new tab: asked again; this time remembered
    const p2 = await ctx.newPage();
    p2.on("pageerror", (e) => errors.push(e.message));
    await p2.goto(BASE + "/");
    check(await boxOpen(p2), "\"Remember\" off, a new tab: the box asks again");
    await giveKey(p2, true);
    await p2.waitForFunction(() => typeof MG !== "undefined" && MG.ready && MG.job, null, { timeout: 20000 });
    check(await p2.evaluate((k) => localStorage.getItem("transapp_token_v1") === k && sessionStorage.getItem("transapp_token_v1") === null, KEY),
      "\"Remember\" on: the key is kept on this device (localStorage)");
    await p2.close();
    const p3 = await ctx.newPage();
    p3.on("pageerror", (e) => errors.push(e.message));
    await p3.goto(BASE + "/");
    await p3.waitForFunction(() => typeof MG !== "undefined" && MG.ready && MG.job, null, { timeout: 20000 });
    check(await p3.evaluate(() => document.querySelector("#access").hidden), "\"Remember\" on, a new tab: no box");
    await p3.evaluate(() => { MG.view = "side"; mgRender(); });
    check(await picsShown(p3, ".mg-fig img", "blob"), "…and the pictures show");
    // ⚙ Settings: forget the key; the box asks again; Esc cancels it
    await p3.click("#btn-settings");
    check(await p3.evaluate(() => { const s = document.querySelector("#set-sec-access"); return !s.hidden && s.getClientRects().length > 0; }), "⚙ Settings offers \"Forget the access key on this device\"");
    await Promise.all([p3.waitForNavigation({ timeout: 10000 }), p3.click("#set-access-forget")]);
    check(await boxOpen(p3), "after forgetting: the page asks for the key again");
    check(await p3.evaluate(() => localStorage.getItem("transapp_token_v1") === null && sessionStorage.getItem("transapp_token_v1") === null), "…and neither storage holds it");
    await p3.keyboard.press("Escape");
    check(await p3.waitForFunction(() => document.querySelector("#access").hidden && APP.noServer, null, { timeout: 5000 }).then(() => true, () => false),
      "Esc closes the box: nothing is opened without the key");
    await p3.close();
    const bad2 = sent.filter((r) => /[?&]token=/i.test(r.url) || r.url.includes(KEY));
    check(bad2.length === 0, `still no address with the key or token= after the reloads and new tabs (${sent.length} requests)`);
    await ctx.close();
    void jid;

    // ================================================================ no key configured (the default): as before
    const sent0 = [];
    const ctx0 = await siteContext(browser, BASE2, csp, sent0);
    const q = await ctx0.newPage();
    q.on("pageerror", (e) => errors.push(e.message));
    await q.goto(BASE2 + "/");
    await q.waitForFunction(() => typeof MG !== "undefined" && MG.ready, null, { timeout: 20000 });
    check(await q.evaluate(() => document.querySelector("#access").hidden && document.querySelector("#set-sec-access").hidden), "no key configured: no key box, no forget row");
    await upload(q, PICS, "ZZ open project");
    await q.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages.every((p) => p.done), null, { timeout: 60000 });
    await q.evaluate(() => { MG.view = "side"; mgRender(); });
    check(await picsShown(q, ".mg-fig img", "plain"), "no key: the pictures show from their plain addresses, as before");
    check(await q.evaluate(() => /^\/api\/projects\/[^/]+\/download$/.test(new URL(document.querySelector("#mg-download").href).pathname) && new URL(document.querySelector("#mg-download").href).search === "?link=1"),
      "no key: the download link is the plain address (with the page's own link=1, so a busy server lets it wait its turn)");
    await q.click("#rd-more");
    const [dl0] = await Promise.all([q.waitForEvent("download", { timeout: 15000 }), q.click("#mg-download")]);
    check(/\/download\?link=1$/.test(dl0.url()) && /\.cbz$/.test(dl0.suggestedFilename()), "no key: the .cbz downloads from the plain link");
    check(!sent0.some((r) => /[?&](token|ticket)=/.test(r.url)) && !sent0.some((r) => r.url.endsWith("/download-ticket")), "no key: no token, no ticket anywhere");
    await ctx0.close();

    check(csp.length === 0, "the site's Content-Security-Policy reported no violation" + (csp.length ? ": " + [...new Set(csp)].slice(0, 5).join(" | ") : ""));
    check(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  } catch (e) {
    check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.stack);
    log("page errors:", errors.slice(0, 5).join(" | "), "| CSP:", [...new Set(csp)].slice(0, 5).join(" | "));
  } finally {
    await browser.close();
    for (const l of locals) l.kill("SIGTERM");
    skips.forEach((s) => log("  skipped:", s));
    log(`RESULT: ${pass} passed, ${fails.length} failed, ${skips.length} skipped`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
})();

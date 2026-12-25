// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the New project form while a sending runs (web/newproject.js mgStart): only what was sent leaves it. Pages
// added meanwhile stand in the form afterwards, with their line and Clear, and go with the next Start, alone; a name or a
// link typed meanwhile stays, the sent ones go; nothing added: the form is empty; Clear meanwhile, then another page: that page
// stays; a sending that fails leaves everything.
// One press starts one project: a double tap, Enter and a tap together, a press during a slow sending after the list was read
// again, another project opened and back to the form: sent once, and nothing said of a failure; ▶ Continue pressed twice asks once.
//   1. The own PC: the real server with the stand-in worker (tests/ui_find.js localProject; made-up pages, no model, no GPU).
// Usage: node tests/ui_form_goes_on.js [chromium|firefox|webkit]   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the
// Python that runs the app)
"use strict";
const path = require("path");
const playwright = require(path.join(process.env.HOME, "node_modules", "playwright"));
const F = require("./ui_find.js");
const { sleep, log } = F;
const KIND = process.argv[2] || "chromium";
let pass = 0; const fails = [];
const J = (x) => JSON.stringify(x);
const check = (ok, msg, more) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg, more === undefined ? "" : J(more).slice(0, 700)); } };

/** One page (the own PC's or the hosted one). door: {arm(mode), hit(), open()}: the sending waits at the door; mode "fail": it is refused.
 *  sent: what each sending took, {n (files), title, urls}; starts: the hosted projects that began; jid: a finished project; pic(name) -> a small picture for the file field */
async function scenes({ at, page, door, sent, starts, jid, pic, more }) {
  const ev = (f, a) => page.evaluate(f, a);
  const until = (f, a, ms = 30000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
  const form = () => ev(() => ({ files: MG.files.map((f) => f.name), line: document.querySelector("#mg-files").textContent, clear: !document.querySelector("#mg-clear-files").hidden,
    title: document.querySelector("#mg-title").value, urls: document.querySelector("#mg-urls").value }));
  const add = (...l) => page.setInputFiles("#mg-file", l), name = (v) => page.fill("#mg-title", v);
  const go = async (mode, ms) => { door.arm(mode); await page.click("#mg-go"); await door.hit(ms); };
  // (a start shows the new project; the form is behind New project)
  const show = async () => { if (!await ev(() => !!document.querySelector("#mg-go").getClientRects().length)) await page.locator('header a[href="#manga"]').first().click(); };
  const end = async () => { door.open(); const ok = await until(() => MG.uploading === null && !document.querySelector("#mg-go").disabled); await sleep(300); await show(); return ok; };
  const has = (f, names) => J(f.files) === J(names) && names.every((n) => f.line.includes(n)) && f.clear === names.length > 0 && (names.length > 0 || f.line === "");

  // pages added while the first two are on their way
  await show();
  await add(pic("002.png"), pic("001.png")); await name("ZZ first");
  await go(); await add(pic("later-1.png")); await sleep(100); await add(pic("later-2.png")); await end();
  let f = await form();
  check(has(f, ["later-1.png", "later-2.png"]) && sent.length === 1 && sent[0].n === 2 && sent[0].title === "ZZ first", `${at}: two pages added while two are being sent: they stand in the form, with their line and Clear; two were sent`, { f, sent });
  check(f.title === "", `${at}: the name that was sent has left the form`, f);
  // they go with the next Start, alone; a name typed meanwhile stays
  await name("ZZ second");
  await go(); await name("ZZ third"); await end(); f = await form();
  check(sent.length === 2 && sent[1]?.n === 2 && sent[1].title === "ZZ second", `${at}: the next Start sends these two, nothing a second time`, sent);
  check(has(f, []) && f.title === "ZZ third", `${at}: no page is left; the name typed meanwhile is`, f);
  // Clear meanwhile, then another page
  await add(pic("a.png")); await go(); await page.click("#mg-clear-files"); await add(pic("b.png")); await end(); f = await form();
  check(has(f, ["b.png"]) && f.title === "", `${at}: Clear meanwhile and another page: that page stands there`, f);
  // refused: everything stays
  await name("ZZ fourth"); await go("fail"); await add(pic("c.png")); await end(); f = await form();
  check(has(f, ["b.png", "c.png"]) && f.title === "ZZ fourth", `${at}: a sending that fails leaves the pages of both and the name`, f);
  await go(); await end(); f = await form();
  check(has(f, []) && f.title === "" && f.urls === "" && sent[sent.length - 1]?.n === 2, `${at}: sent again, nothing added: the form is empty`, { f, sent });
  // ---- one press, one project
  await ev(() => { window.__said = []; new MutationObserver((l) => l.forEach((m) => m.addedNodes.forEach((x) => { if (x.className === "err") window.__said.push(x.textContent); }))).observe(document.querySelector("#toast"), { childList: true, subtree: true }); });
  const once = async (what, press) => {
    await show(); const n = sent.length, begun = starts?.length; await add(pic("d.png")); await name("ZZ once"); await ev(() => { window.__said.length = 0; });
    door.arm(); await press(); await door.hit(); await sleep(400); await end(); await sleep(700); f = await form();
    const bad = await ev(() => window.__said.filter(Boolean));
    check(sent.length === n + 1 && (!starts || starts.length === begun + 1) && has(f, []), `${at}: ${what}: sent once`, { sent: sent.length - n, begun: starts && starts.length - begun, f });
    check(!bad.length, `${at}: ${what}: nothing is said of a failure`, bad);
  };
  const tap2 = () => ev(() => { const b = document.querySelector("#mg-go"); b.click(); b.click(); });
  await once("a double tap", tap2);
  await once("Enter and a tap together", async () => { await page.focus("#mg-go"); await Promise.all([page.keyboard.press("Enter"), ev(() => document.querySelector("#mg-go").click())]); });
  await once("pressed again during a slow sending, the list read again meanwhile", async () => { await page.click("#mg-go"); await door.hit(); await ev(() => mgLoad()); await sleep(200); await tap2(); });
  await once("another project opened, back to the form and pressed again", async () => {
    await page.click("#mg-go"); await door.hit(); await ev(async (id) => { await mgOpen(id); await mgLoad(); }, jid); await sleep(200); await show(); await tap2(); });
  // a sending that failed: the next press starts it
  await add(pic("d.png")); await name("ZZ again"); { const n = sent.length; await go("fail"); await end(); await go(); await end(); f = await form(); check(sent.length > n + 1 && has(f, []), `${at}: after a sending that failed the next press sends it`, { more: sent.length - n, f }); }
  if (more) await more({ ev, until, form, add, go, end, has, tap2 });
}
const gate = () => {
  let hit, open, mode = null, held = null;
  const g = { arm: (m) => { mode = m || "go"; held = new Promise((r) => { open = r; }); g.at = new Promise((r) => { hit = r; }); }, hit: (ms = 8000) => Promise.race([g.at, sleep(ms)]), open: () => open(),
    /** the first request of a sending waits here -> "go" | "fail" */
    wait: async () => { hit(); await held; return mode; } };
  return g;
};

(async () => {
  const browser = await playwright[KIND].launch();
  let L = null, H = null;
  try {
    L = await F.localProject(browser, "ui_form_goes_on");
    if (!L) { log("SKIP: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); process.exit(0); }
    {
      const { page, ev, ctx, BASE, jid } = L, sent = [], door = gate();
      const png = Buffer.from(await ev(async () => { const c = document.createElement("canvas"); c.width = 300; c.height = 420; const g = c.getContext("2d"); g.fillStyle = "#eee"; g.fillRect(0, 0, 300, 420); return c.toDataURL("image/png").split(",")[1]; }), "base64");
      // (the stand-in worker reads and letters without models: the page is told that they are there, or Start stays off)
      await ctx.route(BASE + "/api/info", async (r) => { const a = await r.fetch(), j = await a.json(); Object.assign(j.installed, { layout: true, lama: true, llm: true }); await r.fulfill({ response: a, json: j }); });
      await page.reload(); await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && !!MG.job && !document.querySelector("#mg-go").disabled, null, { timeout: 20000 });
      // (what the form's request holds, read in the page: the browser's tools do not show the files of a request)
      await ev(() => { const send = XMLHttpRequest.prototype.send; window.__sent = [];
        XMLHttpRequest.prototype.send = function (b) { if (b instanceof FormData && b.has("options")) window.__sent.push({ n: b.getAll("pages").length, title: b.get("title"), urls: b.get("urls") }); return send.call(this, b); }; });
      await ctx.route((u) => u.origin === BASE && u.pathname === "/api/projects", async (r) => {
        if (r.request().method() !== "POST") return r.continue();
        const mode = await door.wait(); sent.splice(0, sent.length, ...await ev(() => window.__sent));
        if (mode === "fail") return r.fulfill({ status: 500, contentType: "application/json", body: J({ error: "made-up failure" }) });
        // (a link would be fetched: such a start is answered in here, with the project that is there)
        return sent[sent.length - 1].urls ? r.fulfill({ status: 200, contentType: "application/json", body: J({ id: jid }) }) : r.continue();
      });
      await scenes({ at: "own PC", page, door, sent, jid, pic: (n) => ({ name: n, mimeType: "image/png", buffer: png }), more: async ({ form, add, go, end, has }) => {
        const l = (n) => `https://links.example/${n}.png`;
        await add({ name: "d.png", mimeType: "image/png", buffer: png }); await page.fill("#mg-urls", `${l(1)}\n${l(2)}`);
        await go(); await page.fill("#mg-urls", `${l(1)}\n${l(2)}\n${l(3)}`); await end();
        const f = await form(), s = sent[sent.length - 1];
        check(has(f, []) && f.urls === l(3) && s.urls === `${l(1)}\n${l(2)}`, "own PC: a link typed meanwhile stays, the two that were sent are gone", { f, s });
        await go(); await end();
        check((await form()).urls === "" && sent[sent.length - 1].urls === l(3), "own PC: ... and it goes with the next Start, alone", { f: await form(), sent });
        // ▶ Continue twice (its answer waits a moment)
        const asked = []; await ctx.route((u) => u.origin === BASE && u.pathname === `/api/projects/${jid}/resume`, async (r) => { asked.push(1); await sleep(300); await r.fulfill({ status: 200, contentType: "application/json", body: "{}" }); });
        await ev((id) => mgOpen(id), jid); await ev(() => { document.querySelector("#mg-resume").click(); document.querySelector("#mg-resume").click(); }); await sleep(900);
        const two = asked.length; await ev(() => document.querySelector("#mg-resume").click()); await sleep(700);
        check(two === 1 && asked.length === 2, "own PC: ▶ Continue pressed twice asks once; pressed again after its answer it asks again", [two, asked.length]);
      } });
      check(!L.errors.length && !L.csp.length, "own PC: no page error, no CSP violation", [L.errors, L.csp]);
    }
  } catch (e) {
    fails.push("crashed: " + (e && e.stack || e)); log("CRASH", e && e.stack || e);
  } finally {
    await browser.close().catch(() => {});
    if (L) L.proc.kill("SIGTERM");
    if (H) { H.stand.removeAllListeners("exit"); H.stand.kill("SIGTERM"); }
    log(`${pass}/${pass + fails.length} passed`); fails.forEach((x) => log("  failed:", x));
    process.exit(fails.length ? 1 : 0);
  }
})();

// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the page part of the agent's lettering ("Lines on this page"): the lines your AI agent lettered itself
// (web/lines.js lnLookChip / lnLookBtn and 💾 Apply's `look`, web/lines.css, the words in web/i18n.js and the packs, the
// history's "letter" step in web/history.js) against the local app: the real server (tests/e2e/stand_in_server.py: the
// stand-in worker and translator model, no model, no GPU) with one made-up page whose two lines are lettered through
// POST /api/projects/{id}/letter (header X-Willtoon-Who: agent), as the agent's letter_lines does.
// Checked: the 🤖 chip and "Use this app's lettering" only on a line with its own lettering; a plain Apply keeps the
// lettering of an unchanged line and drops a changed line's (the toast says so: looks_dropped); the button sends
// look "app" for its line only, the line is then "app_by_agent" (no chip, no button) and the history names the step
// "lettering changed"; a lettering made for an earlier text ("stale") shows ⚠ with its fault's words, once (not beside
// its own fault chip); a new size or font of a line lettered by numbers keeps that lettering and changes only that, its
// font field names the font it stands in; the four new fault chips show words, and clipped / on_letters get "Move the text"; every new key
// in en / ja / ko with the same placeholders; no page error, no CSP report.
// Usage: node tests/ui_agent_looks.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app)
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
const J = (o) => JSON.stringify(o);

const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
function startLocal(py, port, data) {
  const p = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", "0.2"],
    { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
  p.stdout.on("data", () => {}); p.stderr.on("data", (d) => { if (process.env.UI_LOOKS_VERBOSE) process.stderr.write("[local] " + d); });
  return p;
}
const CSP0 = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim();
// a made-up page: white paper with two closed boxes (the stand-in reader finds its lines)
function makePage(core) {
  const W = 800, H = 1100, pic = core.newLayer(W, H), d = pic.data;
  const rect = (x0, y0, x1, y1, v) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const i = (y * W + x) * 4; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; } };
  rect(0, 0, W, H, 255);
  for (const [x0, y0, x1, y1] of [[100, 150, 380, 400], [420, 450, 700, 700]]) { rect(x0, y0, x1, y0 + 6, 0); rect(x0, y1 - 6, x1, y1, 0); rect(x0, y0, x0 + 6, y1, 0); rect(x1 - 6, y0, x1, y1, 0); }
  return Buffer.from(core.encodePNG(pic));
}
// the keys step 6 added (web/lines.js, web/history.js); the packs' copies are checked by tests/test_i18n_packs.mjs
const NEW_KEYS = ["unit.agentLook", "unit.agentLookT", "unit.agentDrawnT", "unit.appLook", "unit.appLookOn", "unit.appLookTitle", "toast.looksDropped",
  "fault.look_stale", "fault.look_staleT", "fault.look_failed", "fault.look_failedT", "fault.clipped", "fault.clippedT",
  "fault.on_letters", "fault.on_lettersT", "hist.what.letter", "hist.what.letter1", "hist.what.letterN"];
const TEXT_A = "A MADE UP LINE", TEXT_B = "ANOTHER MADE UP LINE", TEXT_B2 = "A NEW MADE UP TEXT";

(async () => {
  // ---- the words: every new key in en / ja / ko, the same placeholders; lines.js names each one it uses
  const I = new vm.Script(fs.readFileSync(path.join(REPO, "web", "i18n.js"), "utf8") + "\n;I18N")
    .runInNewContext({ document: { addEventListener() {}, documentElement: {} }, localStorage: { getItem() { return null; } }, navigator: { languages: ["en"] }, window: {} });
  const vars = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join();
  const missing = NEW_KEYS.filter((k) => !["en", "ja", "ko"].every((l) => typeof I[l][k] === "string" && I[l][k].trim()) || vars(I.ja[k]) !== vars(I.en[k]) || vars(I.ko[k]) !== vars(I.en[k]));
  check(missing.length === 0, `the ${NEW_KEYS.length} new keys exist in en / ja / ko with the same placeholders` + (missing.length ? ": " + missing.join(", ") : ""));
  const lsrc = fs.readFileSync(path.join(REPO, "web", "lines.js"), "utf8");
  const named = ["unit.agentLook", "unit.agentLookT", "unit.agentDrawnT", "unit.appLook", "unit.appLookOn", "unit.appLookTitle", "toast.looksDropped", "fault.look_stale", "fault.look_staleT"];
  check(named.every((k) => lsrc.includes(`"${k}"`)), "web/lines.js names the chip, the button, its title, the toast and the stale words");
  check(!/chapter/i.test(NEW_KEYS.map((k) => I.en[k]).join(" ")), "the new English words say no 'chapter'");

  const py = appPython();
  if (!py) { skip("the local app (no Python 3.11+ with aiohttp and Pillow found; set TRANSAPP_PYTHON): the page checks need its routes"); return finish(); }
  const browser = await chromium.launch();
  let local = null;
  const errors = [], csp = [];
  try {
    const core = await import(path.join(REPO, "mcp", "draw_core.mjs"));
    const PIC = makePage(core);
    const port = await freePort();
    local = startLocal(py, port, scratchDir("ui_looks_"));
    const BASE = `http://127.0.0.1:${port}`;
    for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    const info = await (await fetch(BASE + "/api/info")).json();
    check(info.features?.letter === true, "the local app says features.letter");
    const CSP_L = CSP0.replace(/\{\{[A-Z_]+\}\}/g, "").replace(/;\s*upgrade-insecure-requests/, "");
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 950 }, locale: "en-US" });
    await ctx.route(BASE + "/", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP_L } }); });
    await ctx.exposeBinding("__cspSeen", (src, v) => { csp.push(v); });
    await ctx.addInitScript(() => document.addEventListener("securitypolicyviolation", (e) => window.__cspSeen(e.violatedDirective + " " + e.blockedURI)));
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (d) => d.accept());
    const ev = (f, a) => page.evaluate(f, a);
    await page.goto(BASE + "/");
    await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof mgRenderUnits === "function", null, { timeout: 20000 });
    const jid = await ev(async (b64) => {
      const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), fd = new FormData();
      fd.append("urls", ""); fd.append("title", "ZZ agent lettering test project"); fd.append("options", JSON.stringify(mgFormOptions()));
      fd.append("pages", new File([bin], "001.png", { type: "image/png" }), "001.png");
      const r = await apiUpload("/api/projects", fd);
      await mgLoad(); await mgOpen(r.id); return r.id;
    }, PIC.toString("base64"));
    await page.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages[0]?.done && MG.job.pages[0].units.length >= 2, null, { timeout: 60000 });
    const lines = await ev(() => MG.job.pages[0].units.map((u) => ({ id: u.id, bbox: u.bbox, keep: !!u.keep })));
    const [A, B] = lines.filter((u) => !u.keep);
    check(!!A && !!B, `the made-up page has two lines to letter (${J(lines.map((u) => u.id))})`);
    if (!A || !B) return;

    // ---- the agent letters both lines (its own spec), as letter_lines does
    const mid = (b) => [Math.round((b[0] + b[2]) / 2), Math.round((b[1] + b[3]) / 2)];
    const spec = (text, b) => ({ spec: { letter_height_px: 26, lines: [text], center: mid(b) } });
    const lr = await fetch(`${BASE}/api/projects/${jid}/letter`, { method: "POST", headers: { "Content-Type": "application/json", "X-Willtoon-Who": "agent" },
      body: J({ pages: [{ page: "001", lines: [{ id: A.id, tr: TEXT_A, lettering: spec(TEXT_A, A.bbox) }, { id: B.id, tr: TEXT_B, lettering: spec(TEXT_B, B.bbox) }] }] }) });
    const la = await lr.json();
    check(lr.ok && la.lines === 2, `POST …/letter as the agent stores both lines' lettering (${lr.status} ${J(la).slice(0, 160)})`);
    const settle = async () => {
      await page.waitForFunction(async () => { await mgOpen(MG.job.id, true); return MG.job.state === "done" && MG.job.pages[0]?.done; }, null, { timeout: 60000, polling: 500 });
      await ev(() => { MG.view = "tr"; mgRender(); });
      if (!(await ev(() => ED.open))) { await page.click("#rd-edit"); await page.waitForFunction(() => ED.open); }   // (the lines: ✎ Edit mode)
    };
    // (✎ Edit mode shows a row's tools on its chosen row: a row is chosen by the focus, as with the arrow keys)
    const pickRow = async (id) => { await page.focus(`#mg-units .mg-unit[data-u="${id}"]`); await sleep(80); };
    await settle();
    const rows = () => ev(() => [...document.querySelectorAll("#mg-units .mg-unit")].map((r) => {
      const c = r.querySelector("[data-look]"), b = r.querySelector("[data-app-look]");
      return { id: r.dataset.u, look: c?.dataset.look || "", lookText: c?.textContent || "", lookTitle: c?.title || "", btn: !!b, btnText: b?.textContent || "",
        on: !!b?.classList.contains("on"), pressed: b?.getAttribute("aria-pressed") || "", changed: r.classList.contains("ln-changed") };
    }));
    const lettering = () => ev(() => Object.fromEntries(MG.job.pages[0].units.map((u) => [String(u.id), u.lettering || null])));
    const row = (rs, u) => rs.find((r) => r.id === String(u.id)) || {};
    let rs = await rows(), st = await lettering();
    check(st[A.id] === "agent" && st[B.id] === "agent", `the detail says lettering "agent" for both lines (${J(st)})`);
    check([A, B].every((u) => row(rs, u).look === "agent" && row(rs, u).lookText === I.en["unit.agentLook"] && row(rs, u).lookTitle === I.en["unit.agentLookT"]),
      "both rows show the 🤖 chip with its words and its title");
    check([A, B].every((u) => row(rs, u).btn && row(rs, u).btnText === I.en["unit.appLook"] && row(rs, u).pressed === "false"), "both rows have \"Use this app's lettering\", not pressed");
    check(rs.filter((r) => r.id !== String(A.id) && r.id !== String(B.id)).every((r) => !r.look && !r.btn), "a line without its own lettering has neither the chip nor the button");

    // ---- a plain Apply: line B's text changed, line A as it is (its number only)
    const toasts = () => ev(() => document.querySelector("#toast")?.textContent || "");
    const applyBody = async (act) => {
      const req = page.waitForRequest((r) => r.method() === "POST" && /\/api\/projects\/[^/]+\/edit$/.test(r.url()), { timeout: 15000 });
      const res = page.waitForResponse((r) => r.request().method() === "POST" && /\/api\/projects\/[^/]+\/edit$/.test(r.url()), { timeout: 15000 });
      await act();
      const body = JSON.parse((await req).postData() || "{}"), ans = await (await res).json().catch(() => ({}));
      return { body, ans };
    };
    await page.fill(`#mg-units textarea[data-tr="${B.id}"]`, TEXT_B2);
    let ap = await applyBody(() => page.click("#mg-apply"));
    const uA = (ap.body.units || []).find((u) => u.id === A.id), uB = (ap.body.units || []).find((u) => u.id === B.id);
    check(uA && !("tr" in uA) && !("look" in uA) && uB && uB.tr === TEXT_B2 && !("look" in uB), `Apply sends line B's text, nothing of line A, no look (${J(uA)} ${J(uB)})`);
    check(ap.ans.looks_dropped === 1, `the answer counts the dropped lettering (${J(ap.ans)})`);
    await sleep(400);
    check((await toasts()).includes(I.en["toast.looksDropped"]), "the toast says that this app letters the changed line now");
    await settle();
    st = await lettering(); rs = await rows();
    check(st[A.id] === "agent" && st[B.id] === null, `a plain Apply keeps line A's lettering and drops changed line B's (${J(st)})`);
    check(row(rs, A).look === "agent" && row(rs, A).btn && !row(rs, B).look && !row(rs, B).btn, "the chip and the button follow: A keeps them, B has none");

    // ---- "Use this app's lettering" on line A
    await pickRow(A.id); await page.click(`#mg-units [data-app-look="${A.id}"]`);
    rs = await rows();
    check(row(rs, A).on && row(rs, A).pressed === "true" && row(rs, A).btnText === I.en["unit.appLookOn"] && row(rs, A).changed,
      "the button turns on (pressed, its words say on Apply) and the row says Changed");
    check(await ev(() => !document.querySelector("#mg-apply").disabled), "💾 Apply is enabled");
    await pickRow(A.id); await page.click(`#mg-units [data-app-look="${A.id}"]`);
    rs = await rows();
    check(!row(rs, A).on && row(rs, A).pressed === "false" && !row(rs, A).changed, "a second click turns it off again (not Changed)");
    await pickRow(A.id); await page.click(`#mg-units [data-app-look="${A.id}"]`);
    ap = await applyBody(() => page.click("#mg-apply"));
    const withLook = (ap.body.units || []).filter((u) => "look" in u);
    check(withLook.length === 1 && withLook[0].id === A.id && withLook[0].look === "app", `Apply sends look "app" for line A only (${J(withLook)})`);
    check(!ap.ans.looks_dropped, "nothing is counted as dropped");
    await settle();
    st = await lettering(); rs = await rows();
    check(st[A.id] === "app_by_agent", `line A is now "app_by_agent": this app's lettering chosen for it (${J(st)})`);
    check(!row(rs, A).look && !row(rs, A).btn, "line A shows neither the chip nor the button any more");
    const look = await ev((id) => MG.job.pages[0].units.find((u) => u.id === id)?.look || null, A.id);
    check(look && look.default === true && look.by === "user", `its stored look is this app's, chosen by the user (${J(look)})`);

    // ---- the agent letters line B again, its text unchanged (lettering only)
    const lr2 = await fetch(`${BASE}/api/projects/${jid}/letter`, { method: "POST", headers: { "Content-Type": "application/json", "X-Willtoon-Who": "agent" },
      body: J({ pages: [{ page: "001", lines: [{ id: B.id, lettering: spec(TEXT_B2, B.bbox) }] }] }) });
    check(lr2.ok, `the agent letters line B again without a new text (${lr2.status})`);
    await settle();
    st = await lettering(); rs = await rows();
    check(st[B.id] === "agent" && row(rs, B).look === "agent" && row(rs, B).btn && st[A.id] === "app_by_agent", `line B has its 🤖 chip again, line A stays this app's (${J(st)})`);

    // ---- the history: a step that changed only lettering is a "letter" step
    const h = await (await fetch(`${BASE}/api/projects/${jid}/history/001`)).json();
    const steps = (h.steps || []).map((s) => `${s.who}:${s.what}:${s.n ?? ""}`);
    // (the agent's first call also set the lines' text, so its step is an "edit")
    check(steps.join() === "agent:edit:2,user:edit:1,user:letter:1,agent:letter:1",
      `the history: the agent's first step, the user's text edit, the user's choice and the agent's second lettering as "letter" steps of 1 line (${J(steps)})`);
    check(await ev(() => histWhat({ what: "letter", n: 1 })) === I.en["hist.what.letter1"] && await ev(() => histWhat({ what: "letter", n: 2 })) === I.en["hist.what.letterN"].replace("{n}", "2"),
      "🕘 names a letter step \"lettering changed: n lines\" (not \"a change\")");

    // ---- another size, then another font of line B: its lettering stays, only that changes in it
    const lineB = () => ev((id) => { const u = MG.job.pages[0].units.find((x) => x.id === id), r = document.querySelector(`#mg-units .mg-unit[data-u="${id}"]`), f = r.querySelector("select[data-font]");
      return { state: u.lettering || null, spec: u.look?.spec || null, scale: u.scale || null, font: f.value, first: f.options[0].value, fonts: [...f.options].map((o) => o.value),
        pct: r.querySelector("input[data-scale]").value, tip: r.querySelector(".ln-size").title, changed: r.classList.contains("ln-changed") }; }, B.id);
    const before = await lineB(), project = await ev(() => MG.job.options?.font || targetOf(mgDst()).default_font);
    check(before.state === "agent" && before.font === project && before.first === project && !before.changed, `the font field of a line lettered by numbers names the font it stands in (${J([before.font, project])})`);
    check(before.tip.startsWith(I.en["unit.size"]) && !before.tip.includes(I.en["unit.sizeTitle"]), `its size field does not speak of the balloon's room (${J(before.tip)})`);
    await pickRow(B.id); await page.fill(`#mg-units input[data-scale="${B.id}"]`, "130"); await page.press(`#mg-units input[data-scale="${B.id}"]`, "Tab");
    ap = await applyBody(() => page.click("#mg-apply"));
    let sent = (ap.body.units || []).find((u) => u.id === B.id);
    check(J(sent) === J({ id: B.id, scale: 1.3 }) && !ap.ans.looks_dropped, `Apply sends the size alone, nothing is dropped (${J(sent)} ${J(ap.ans)})`);
    await settle();
    let nowB = await lineB();
    const H0 = before.spec?.letter_height_px, H1 = nowB.spec?.letter_height_px;
    check(nowB.state === "agent" && Math.abs(H1 - H0 * 1.3) < 0.2 && nowB.pct === "130" && J(nowB.spec.lines) === J(before.spec.lines), `130 %: the same lettering, its letters 1.3 times as high (${H0} -> ${H1})`);
    const other = nowB.fonts.find((f) => f && f !== project);
    await pickRow(B.id); await page.selectOption(`#mg-units select[data-font="${B.id}"]`, other);
    ap = await applyBody(() => page.click("#mg-apply"));
    sent = (ap.body.units || []).find((u) => u.id === B.id);
    check(J(sent) === J({ id: B.id, font: other }) && !ap.ans.looks_dropped, `Apply sends the font alone, nothing is dropped (${J(sent)} ${J(ap.ans)})`);
    await settle();
    nowB = await lineB();
    check(nowB.state === "agent" && nowB.spec.font === other && nowB.font === other && nowB.spec.letter_height_px === H1 && !nowB.changed, `the lettering stands in the new font at the same size, and the field names it (${J([nowB.spec.font, nowB.font])})`);
    await pickRow(B.id); await page.selectOption(`#mg-units select[data-font="${B.id}"]`, project);
    await page.fill(`#mg-units input[data-scale="${B.id}"]`, "100"); await page.press(`#mg-units input[data-scale="${B.id}"]`, "Tab");
    ap = await applyBody(() => page.click("#mg-apply"));
    await settle();
    nowB = await lineB();
    check(nowB.state === "agent" && nowB.font === project && nowB.spec.letter_height_px === H0 && nowB.pct === "100" && !nowB.scale, `the project's font and 100 % again: as it was made (${J([nowB.font, nowB.spec.letter_height_px, nowB.scale])})`);

    // ---- a stale lettering, the new fault chips (the page's own drawing of a detail: no server round)
    const draw = (pt) => ev(([id, p]) => {
      const u = MG.job.pages[0].units.find((x) => x.id === id);
      u.lettering = p.lettering; u.fit = { ...(u.fit || {}), faults: p.faults, overflow: false };
      if ("look" in p) u.look = p.look;
      mgRenderUnits();
      const r = document.querySelector(`#mg-units .mg-unit[data-u="${id}"]`);
      return { look: r.querySelector("[data-look]")?.dataset.look || "", lookText: r.querySelector("[data-look]")?.textContent || "",
        chips: [...r.querySelectorAll("[data-fault]")].map((c) => [c.dataset.fault, c.textContent.trim(), c.title]),
        btn: !!r.querySelector("[data-app-look]"), move: !!r.querySelector("[data-move-line]") };
    }, [B.id, pt]);
    let d = await draw({ lettering: "stale", faults: [] });
    check(d.look === "stale" && d.lookText.includes(I.en["fault.look_stale"]) && d.btn, `a stale lettering before the page's lettering: ⚠ with the fault's words and the button (${J(d)})`);
    d = await draw({ lettering: "stale", faults: ["look_stale"] });
    check(!d.look && d.chips.length === 1 && d.chips[0][1] === I.en["fault.look_stale"] && d.btn, `once its fault is there, only the fault chip says it (${J(d)})`);
    for (const f of ["look_failed", "clipped", "on_letters"]) {
      d = await draw({ lettering: "agent", faults: [f] });
      check(d.chips.length === 1 && d.chips[0][1] === I.en["fault." + f] && d.chips[0][2] === I.en["fault." + f + "T"], `the fault chip ${f} shows its words and title`);
      check(d.move === (f !== "look_failed"), `"Move the text" ${f === "look_failed" ? "not " : ""}offered for ${f}`);
    }
    // a lettering the translator model planned for a line on the artwork (look.by "model"): its own 🖌 chip and
    // "Use this app's lettering" with its own title; an out-of-date plan is quietly replaced (no chip, no button)
    const lookWas = await ev((id) => MG.job.pages[0].units.find((x) => x.id === id).look, B.id);
    d = await draw({ lettering: "agent", faults: [], look: { state: "agent", by: "model", t: 1 } });
    const mt = await ev((id) => { const r = document.querySelector(`#mg-units .mg-unit[data-u="${id}"]`);
      return [r.querySelector("[data-look]")?.title || "", r.querySelector("[data-app-look]")?.title || "", r.querySelector("[data-app-look]")?.textContent || ""]; }, B.id);
    check(d.look === "model" && d.lookText === I.en["unit.modelLook"] && mt[0] === I.en["unit.modelLookT"] && d.chips.length === 0,
      `a line the translator model planned: the 🖌 chip with its words and title, no 🤖 (${J(d)})`);
    check(d.btn && mt[1] === I.en["unit.appLookModelTitle"] && mt[2] === I.en["unit.appLook"],
      `... and "Use this app's lettering" with the model's own title (${J(mt)})`);
    // a lettering your agent drew as an SVG: a new size or font gives the line back, and its title says so
    await draw({ lettering: "agent", faults: [], look: { state: "agent", by: "agent", t: 1, svg_bytes: 900, region: [0, 0, 100, 100] } });
    const drawnT = await ev((id) => document.querySelector(`#mg-units .mg-unit[data-u="${id}"] [data-look]`)?.title || "", B.id);
    check(drawnT === I.en["unit.agentDrawnT"] && drawnT !== I.en["unit.agentLookT"], `a lettering drawn as an SVG has its own title (${J(drawnT)})`);
    d = await draw({ lettering: "stale", faults: [], look: { state: "stale", by: "model", t: 1 } });
    check(!d.look && !d.btn && d.chips.length === 0, `an out-of-date model plan: no chip, no ⚠, no button (this app letters it, quietly) (${J(d)})`);
    d = await draw({ lettering: "agent", faults: [], look: lookWas });
    check(d.look === "agent" && d.btn, "an agent line drawn again has its chip and button");
    // keep original ticked: the button is not offered (Keep drops the lettering anyway)
    const kept = await ev((id) => { const u = MG.job.pages[0].units.find((x) => x.id === id); u.keep = true; mgRenderUnits();
      const r = document.querySelector(`#mg-units .mg-unit[data-u="${id}"]`); const b = !!r.querySelector("[data-app-look]"); u.keep = false; mgRenderUnits(); return b; }, B.id);
    check(!kept, "a kept line has no \"Use this app's lettering\"");

    // ---- the same in Japanese and Korean: the chip's words follow the page's language
    const lang = async (x) => { await ev((v) => { const s = document.querySelector("#ui-lang"); s.value = v; s.dispatchEvent(new Event("change", { bubbles: true })); }, x); await sleep(400); };
    for (const l of ["ja", "ko"]) {
      await lang(l);
      const txt = await ev((id) => { const u = MG.job.pages[0].units.find((x) => x.id === id); u.lettering = "agent"; u.fit = { ...(u.fit || {}), faults: [] }; mgRenderUnits();
        const r = document.querySelector(`#mg-units .mg-unit[data-u="${id}"]`); return [r.querySelector("[data-look]")?.textContent || "", r.querySelector("[data-app-look]")?.textContent || ""]; }, B.id);
      check(txt[0] === I[l]["unit.agentLook"] && txt[1] === I[l]["unit.appLook"], `${l}: the chip and the button in its words (${J(txt)})`);
    }
    await lang("en");

    check(errors.length === 0, "no page error" + (errors.length ? ": " + errors.join(" | ") : ""));
    check(csp.length === 0, "no CSP report" + (csp.length ? ": " + csp.join(" | ") : ""));
  } catch (e) {
    check(false, "the run: " + (e && e.stack || e) + (errors.length ? " — page errors: " + errors.join(" | ") : "") + (csp.length ? " — CSP: " + csp.join(" | ") : ""));
  } finally {
    await browser.close();
    if (local) local.kill();
  }
  finish();
})();

function finish() {
  if (skips.length) log(`skipped: ${skips.join(" | ")}`);
  console.log(`${pass}/${pass + fails.length} passed` + (fails.length ? " — failed: " + fails.join(" | ") : ""));
  process.exitCode = fails.length ? 1 : 0;
}

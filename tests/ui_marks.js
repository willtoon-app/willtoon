// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the marked lines (web/marks.js, marks_i18n.js, marks.css, agent_presence.js; the server's
// /api/projects/{id}/marks routes and GET /api/agent/presence) against the local app: the real server
// (tests/e2e/stand_in_server.py: the stand-in worker and translator model, no model, no GPU) with two made-up pages.
// Checked: a tick on every line and the page tick; the optional comment (saved, kept over a reload, its keys stay its own);
// the two buttons in ✎ Edit mode's lines' foot (the number, ✓, the dot, dimmed without an agent yet the panel opens; gone
// with Edit mode closed); the panel (the connection line, by page, Copy the request, Go to line = the line chosen in Edit
// mode, the three lists); an agent seen (the dot);
// an agent's edit finishes a mark, its reply answers one; the review (Original | New lettering, Keep), hold to see the
// original, Undo this change (also after a later change: asked first), Tick again, Remove, Clear finished;
// "Redo with this app" (unsaved changes refused, the dialog, a changed line = done, an unchanged one = answered with
// "wording only"); the words in English, Japanese and Korean; a phone's width; no page error, no CSP violation.
// Usage: node tests/ui_marks.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_MARKS_SHOTS=<folder> saves screenshots)
const fs = require("fs");
const os = require("os");
const net = require("net");
const vm = require("vm");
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
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } };
const skip = (msg) => { skips.push(msg); log("SKIP:", msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SHOTS = process.env.UI_MARKS_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const J = (o) => JSON.stringify(o);
// the project routes of this code base (the marks routes are /api/projects/… from the start)
const PROJECTS = "/api/projects";

const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
function startLocal(py, port, data, delay) {
  const p = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", data, "--port", String(port), "--delay", String(delay)],
    { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
  p.stdout.on("data", () => {}); p.stderr.on("data", (d) => { if (process.env.UI_MARKS_VERBOSE) process.stderr.write("[local] " + d); });
  return p;
}
const CSP0 = fs.readFileSync(path.join(REPO, "tests", "e2e", "page_csp.txt"), "utf8").trim();
function makePage(core) {
  const W = 800, H = 1100, pic = core.newLayer(W, H), d = pic.data;
  const rect = (x0, y0, x1, y1, v) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const i = (y * W + x) * 4; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; } };
  rect(0, 0, W, H, 255);
  for (const [x0, y0, x1, y1] of [[100, 150, 380, 400], [420, 450, 700, 700]]) { rect(x0, y0, x1, y0 + 6, 0); rect(x0, y1 - 6, x1, y1, 0); rect(x0, y0, x0 + 6, y1, 0); rect(x1 - 6, y0, x1, y1, 0); }
  return Buffer.from(core.encodePNG(pic));
}

(async () => {
  const browser = await chromium.launch();
  let local = null;
  const errors = [], csp = [];
  try {
    // ---- the words: every key marks.js names, in all three languages, the same placeholders
    const M = new vm.Script(fs.readFileSync(path.join(REPO, "web", "marks_i18n.js"), "utf8") + "\n;MARKS_I18N").runInNewContext({ document: { documentElement: {} }, window: {} });
    const src = fs.readFileSync(path.join(REPO, "web", "marks.js"), "utf8");
    // (a word said now: mkT("key", …); a toast's recipe: tLater(mkT, "key", …))
    const named = [...new Set([...src.matchAll(/(?:mkTn?\(|tLater\(mkTn?, )"([A-Za-z_.]+)"/g)].map((m) => m[1]).filter((k) => !/\.$/.test(k)))];
    const built = ["app.same", "app.kept", "app.no_source", "app.failed", "sec.waiting", "sec.done", "sec.answered",
      "st.waiting", "st.queued", "st.doneAgent", "st.doneApp", "st.answeredAgent", "st.answeredApp", "st.undone", "conn.on", "conn.off", "err.load", "err.unsafe"];
    const keys = [...new Set([...named, ...built])];
    const vars = (s) => (String(s).match(/\{\w+\}/g) || []).sort().join();
    const missing = keys.filter((k) => !["en", "ja", "ko"].every((l) => typeof M[l][k] === "string" && M[l][k].trim()) || vars(M.ja[k]) !== vars(M.en[k]) || vars(M.ko[k]) !== vars(M.en[k]));
    check(named.length >= 50 && missing.length === 0, `the ${keys.length} words of the marked lines (${named.length} named in marks.js) exist in en / ja / ko with the same placeholders` + (missing.length ? ": " + missing.join(", ") : ""));
    const unused = Object.keys(M.en).filter((k) => !keys.includes(k) && !keys.includes(k.replace(/\.one$/, "")));
    check(unused.length === 0, "no word of marks_i18n.js is unused" + (unused.length ? ": " + unused.join(", ") : ""));
    check(["en", "ja", "ko"].every((l) => Object.keys(M[l]).every((k) => !/chapter|チャプター|챕터/i.test(M[l][k]))), "no word says \"chapter\"");

    const py = appPython();
    if (!py) { skip("the local app (no Python 3.11+ with aiohttp and Pillow found; set TRANSAPP_PYTHON): the page checks need its routes"); return; }
    const core = await import(path.join(REPO, "mcp", "draw_core.mjs"));
    const PIC = makePage(core);
    const port = await freePort();
    const data = scratchDir("ui_marks_");
    local = startLocal(py, port, data, 0.3);
    const BASE = `http://127.0.0.1:${port}`;
    for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    const CSP_L = CSP0.replace(/\{\{[A-Z_]+\}\}/g, "").replace(/;\s*upgrade-insecure-requests/, "");
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 950 }, locale: "en-US" });
    await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: BASE }).catch(() => {});
    await ctx.route(BASE + "/", async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), "content-security-policy": CSP_L } }); });
    await ctx.exposeBinding("__cspSeen", (s, v) => { csp.push(v); });
    await ctx.addInitScript(() => document.addEventListener("securitypolicyviolation", (e) => window.__cspSeen(e.violatedDirective + " " + e.blockedURI + " " + (e.sample || ""))));
    const page = await ctx.newPage();
    let dialogs = [], answer = true;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (d) => { dialogs.push(d.message()); if (answer) d.accept(); else d.dismiss(); });
    const ev = (f, a) => page.evaluate(f, a);
    const until = (f, a, ms = 20000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
    const shot = async (name) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, name + ".png") }); };
    const ready = () => page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && typeof mkAfterRender === "function" && !!window.AgentPresence, null, { timeout: 20000 });
    await page.goto(BASE + "/");
    await ready();
    const jid = await ev(async ([b64, projects]) => {
      const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), fd = new FormData();
      fd.append("urls", ""); fd.append("title", "ZZ marks test project"); fd.append("options", JSON.stringify(mgFormOptions()));
      for (const n of ["001.png", "002.png"]) fd.append("pages", new File([bin], n, { type: "image/png" }), n);
      const r = await apiUpload(projects, fd);
      await mgLoad(); await mgOpen(r.id); return r.id;
    }, [PIC.toString("base64"), PROJECTS]);
    await page.waitForFunction(() => MG.job && MG.job.state === "done" && MG.job.pages.length === 2 && MG.job.pages.every((p) => p.done && p.units.length > 0), null, { timeout: 90000 });
    // (the ticks, the page tick and the marked lines' buttons: ✎ Edit mode's lines column)
    const editOpen = async () => { if (!(await ev(() => ED.open))) { await page.click("#rd-edit"); await until(() => ED.open); } };
    await ev(async () => { await mgOpen(MG.job.id, true); MG.page = 0; mgRender(); });
    await editOpen();
    // the server, asked directly: as the page's person, or as an agent (the bridge's header)
    const srv = async (p, body, agent) => {
      const r = await fetch(BASE + p, { method: body === undefined ? "GET" : "POST", headers: { ...(body === undefined ? {} : { "Content-Type": "application/json" }), ...(agent ? { "X-Willtoon-Who": "agent" } : {}) },
        body: body === undefined ? undefined : J(body) });
      return { status: r.status, body: await r.json().catch(() => null) };
    };
    const MARKS = `/api/projects/${jid}/marks`;
    // an edit of page 001 asked of the server directly; while the project is being lettered (409, or 400 "not now") it is asked again
    const edit = async (units, agent) => {
      let r = null;
      for (let k = 0; k < 80; k++) { r = await srv(`${PROJECTS}/${jid}/edit`, { page: "001", units }, agent); if (r.status !== 409 && r.status !== 400) break; await sleep(250); }
      return r;
    };
    const marks = async () => (await srv(MARKS)).body;
    const markOf = async (id, pg = "001") => (await marks())?.pages?.[pg]?.lines?.[String(id)] || null;
    const units = await ev(() => MG.job.pages[0].units.map((u) => ({ id: u.id, tr: u.tr, keep: !!u.keep, src: u.src })));
    const [L1, L2] = units.filter((u) => u.src && !u.keep).map((u) => u.id);
    check(units.length >= 3 && L1 != null && L2 != null, `page 001 has ${units.length} lines, two of them lettered (${L1}, ${L2})`);
    const T = (k, v) => ev(([key, vars]) => mkT(key, vars), [k, v]);
    const rowSel = (id) => `#mg-units .mg-unit[data-u="${id}"]`;
    const top = () => ev(() => { const t = document.querySelector("#mk-top"), a = document.querySelector("#mk-agent"), b = document.querySelector("#mk-app");
      return !t ? null : { shown: !t.hidden && t.getClientRects().length > 0, badge: a.querySelector(".mk-badge").textContent, ok: a.querySelector(".mk-badge").classList.contains("ok"),
        off: a.classList.contains("off"), dot: document.querySelector("#agent-btn .as-dot").classList.contains("on"), title: a.title, app: !b.hidden, label: a.querySelector(".mk-lbl").textContent, appLabel: b.querySelector(".mk-lbl").textContent }; });

    // ---- the table: a tick on every line, the page tick, nothing else yet
    const t0 = await ev(() => ({ rows: lnRows().length, ticks: document.querySelectorAll("#mg-units .mg-unit .ln-mk input[data-mk]").length,
      all: !!document.querySelector("#mk-all") && !document.querySelector("#mk-all").hidden, allText: document.querySelector("#mk-all span")?.textContent, boxes: document.querySelectorAll(".mk-note, .mk-rec").length,
      aria: document.querySelector("#mg-units input[data-mk]")?.getAttribute("aria-label"), enabled: [...document.querySelectorAll("#mg-units input[data-mk]")].every((i) => !i.disabled) }));
    await until(() => [...document.querySelectorAll("#mg-units input[data-mk]")].every((i) => !i.disabled));
    check(t0.rows === units.length && t0.ticks === units.length && t0.all && t0.allText === M.en.all && t0.boxes === 0 && /Mark line \d+ to be redone/.test(t0.aria || ""),
      `every line has a tick with a name, the head has its cell, "All lines on this page" shows, no box yet (${J(t0)})`);
    check((await top())?.shown === false, "no marked line: no marks button");
    check((await srv("/api/agent/presence")).body?.seen === false, "GET /api/agent/presence: no agent seen yet");

    // ---- a tick: the comment box, the buttons, saved at once
    await page.click(`${rowSel(L1)} input[data-mk]`);
    check(await until((id) => document.activeElement?.matches?.(`textarea[data-mknote="${id}"]`), L1), "a tick opens the comment box of the line and puts the keyboard in it");
    let tp = await top();
    check(tp.shown && tp.badge === "1" && !tp.ok && tp.off && !tp.dot && tp.app && tp.label === M.en["btn.agent"] && tp.appLabel === M.en["btn.app"] && tp.title.includes(M.en["btn.off"]),
      `the lines' foot: 🤖 with the number 1, dimmed with the reason (no agent), and ⚙ Redo with this app (${J(tp)})`);
    // the top bar's "My AI Agent" button with its state label (web/agent_status.js): always there in the local app, its state in words and in shape
    const AS = () => ev(() => { const b = document.querySelector("#agent-btn"), d = b?.querySelector(".as-dot"), r = b?.getBoundingClientRect(), cs = d && getComputedStyle(d), lab = b && getComputedStyle(b.querySelector(".as-lab")), ico = b && getComputedStyle(b.querySelector(".as-ico")), stc = b && getComputedStyle(b.querySelector(".as-st"));
      return { shown: !!b && !b.hidden && !!r && r.width > 0 && r.height > 0, on: !!d?.classList.contains("on"), title: b?.title, aria: b?.getAttribute("aria-label"), lab: b?.querySelector(".as-lab").textContent,
        labShown: !!lab && lab.display !== "none" && lab.position !== "absolute", st: b?.querySelector(".as-st").textContent, stShown: !!stc && stc.display !== "none" && stc.position !== "absolute", icoShown: !!ico && ico.display !== "none", fill: cs?.backgroundColor, ring: cs?.borderTopColor, ringW: cs?.borderTopWidth, dotW: d ? Math.round(d.getBoundingClientRect().width) : 0,
        h: r ? Math.round(r.height) : 0, in: !!r && r.left >= 0 && r.right <= innerWidth + 1 }; });
    const as0 = await AS();
    check(as0.shown && !as0.on && as0.title === "My AI Agent: Not connected" && as0.aria === as0.title && as0.lab === "My AI Agent" && as0.labShown !== as0.icoShown && as0.st === "Not connected" && as0.stShown === as0.labShown && (as0.labShown ? as0.dotW > 40 : as0.dotW === 13),
      `the top bar's My AI Agent button, no agent seen yet: shown, a grey pill that says "Not connected" (a grey dash on a tight bar), hover and screen-reader words "My AI Agent: Not connected" (${J(as0)})`);
    check((await markOf(L1))?.state === "waiting", "the tick is saved at once on the server (no Apply)");
    check(await ev(() => !MG.dirty.size && document.querySelector("#mg-apply").disabled), "a tick is no unsaved change of the page");
    await page.keyboard.type("made-up wish one");
    await page.keyboard.press("ArrowDown"); await page.keyboard.press("ArrowUp"); await page.keyboard.press("Enter");
    check(await ev((id) => document.activeElement?.matches?.(`textarea[data-mknote="${id}"]`), L1), "the arrow keys and Enter typed in a comment stay in the comment");
    await page.keyboard.press("Backspace");
    let ok = false;
    for (let k = 0; k < 40 && !ok; k++) { await sleep(150); ok = (await markOf(L1))?.note === "made-up wish one"; }
    check(ok, "the comment is saved by itself a moment after typing");
    check(await ev(() => !MG.dirty.size), "a comment is no unsaved change of the page either");
    await shot("01_tick_comment");

    // ---- a reload keeps the tick and the comment
    await page.reload(); await ready();
    await ev(async (id) => { await mgLoad(); await mgOpen(id); }, jid);
    await editOpen();
    check(await until((id) => document.querySelector(`#mg-units input[data-mk="${id}"]`)?.checked && document.querySelector(`textarea[data-mknote="${id}"]`)?.value === "made-up wish one", L1),
      "after a reload the line is still ticked and shows its comment");

    // ---- the page tick: all lines, the page's comment; unticked again: all gone
    await page.click("#mk-all-box");
    check(await until((n) => document.querySelectorAll("#mg-units input[data-mk]:checked").length === n && !!document.querySelector("#mk-page-ta"), units.length), "the page tick marks every line and shows the page's comment box");
    check((await markOf(L1))?.note === "made-up wish one", "a line ticked before keeps its comment when the page is ticked");
    await page.fill("#mk-page-ta", "made-up page wish"); await page.dispatchEvent("#mk-page-ta", "change");
    ok = false;
    for (let k = 0; k < 40 && !ok; k++) { await sleep(150); ok = (await marks())?.pages?.["001"]?.note === "made-up page wish"; }
    check(ok && (await top()).badge === String(units.length), "the page's comment is saved; the number counts every marked line");
    await page.click("#mk-all-box");
    check(await until(() => document.querySelectorAll("#mg-units input[data-mk]:checked").length === 0 && !document.querySelector("#mk-page-ta") && document.querySelector("#mk-top").hidden), "the page tick again unticks every line: no box, no button");
    const m0 = await marks();
    check(!Object.keys(m0.pages?.["001"]?.lines || {}).length && !(m0.pages?.["001"]?.note), "… and the server holds no mark and no page comment any more");

    // ---- two marked lines; the panel
    const tickNote = async (id, note) => {
      await page.click(`${rowSel(id)} input[data-mk]`);
      await until((i) => document.activeElement?.matches?.(`textarea[data-mknote="${i}"]`), id);
      if (note) { await page.keyboard.type(note); await page.dispatchEvent(`textarea[data-mknote="${id}"]`, "change"); }
      for (let k = 0; k < 40; k++) { const m = await markOf(id); if (m?.state === "waiting" && (m.note || "") === (note || "")) return true; await sleep(150); }
      return false;
    };
    const tickWhy = () => ev(() => { const a = document.activeElement; return { pick: RD.pick, sel: [...document.querySelectorAll("#mg-units .mg-unit.sel")].map((r) => r.dataset.u),
      ticked: [...document.querySelectorAll("#mg-units input[data-mk]:checked")].map((x) => x.dataset.mk), notes: [...document.querySelectorAll("#mg-units textarea[data-mknote]")].map((x) => x.dataset.mknote + "=" + x.value),
      focus: a ? a.tagName.toLowerCase() + (a.id ? "#" + a.id : "") + (a.dataset?.mk ? "[mk=" + a.dataset.mk + "]" : "") + (a.dataset?.mknote ? "[note=" + a.dataset.mknote + "]" : "") : "" }; });
    const t1 = await tickNote(L1, "made-up wish a"), w1 = await tickWhy(), t2 = t1 && await tickNote(L2, "made-up wish b"), w2 = await tickWhy();
    check(t1 && t2, `two lines ticked, each with its comment (${J({ t1, w1, t2, w2, m1: await markOf(L1), m2: await markOf(L2) })})`);
    await page.click("#mk-agent");
    check(await until(() => !document.querySelector("#mk-pop")?.hidden && !!document.querySelector("#mk-pop .mk-sec")), "🤖 opens the panel although no agent is connected");
    const p1 = await ev(() => { const pop = document.querySelector("#mk-pop"); return { conn: pop.querySelector(".mk-conn").textContent, how: !!pop.querySelector("[data-mk-how]"), off: pop.querySelector(".mk-off")?.textContent,
      req: pop.querySelector("#mk-req")?.textContent, pages: [...pop.querySelectorAll(".mk-pages li")].map((li) => li.textContent), secs: [...pop.querySelectorAll(".mk-sec h4")].map((h) => h.textContent.trim()),
      items: pop.querySelectorAll(".mk-sec:first-of-type .mk-item").length, notes: [...pop.querySelectorAll(".mk-item .mk-txt")].map((x) => x.textContent), exp: document.querySelector("#mk-agent").getAttribute("aria-expanded"),
      focus: document.activeElement?.id, role: pop.getAttribute("role") }; });
    check(p1.conn.includes(M.en["conn.off"]) && p1.how && p1.off === M.en["btn.off"] && p1.req.includes(jid) && /list_marked_lines/.test(p1.req) && p1.pages.length === 1 && /Page 1/.test(p1.pages[0]) && /2 lines/.test(p1.pages[0])
      && p1.items === 2 && p1.notes.includes("made-up wish a") && p1.notes.includes("made-up wish b") && p1.exp === "true" && p1.focus === "mk-pop-title" && p1.role === "dialog" && p1.secs.length === 3,
      `the panel: no agent connected + Agent connection, the request with the project's id, Page 1: 2 lines, the two waiting lines with their comments (${J({ ...p1, notes: p1.notes.length })})`);
    await page.click("#mk-pop [data-mk-copy]");
    const clip = await ev(() => navigator.clipboard.readText().catch(() => null));
    if (clip == null) skip("the clipboard cannot be read in this browser: Copy the request not compared");
    else check(clip === p1.req, "Copy the request puts the one-line request on the clipboard");
    await shot("02_panel_waiting");
    await page.click(`#mk-pop [data-mk-go="001|${L2}"]`);
    check(await ev((id) => ED.open && RD.pick === id && document.querySelector(`#mg-units .mg-unit[data-u="${id}"]`).classList.contains("mk-flash") && !document.querySelector("#mk-pop").hidden, L2),
      "Go to line chooses the line in ✎ Edit mode (its box and its row, the row marked for a moment); the panel stays");
    await page.keyboard.press("Escape");
    check(await ev(() => document.querySelector("#mk-pop").hidden && document.activeElement?.id === "mk-agent"), "Esc closes the panel and the keyboard is back on the button");

    // ---- an agent is seen: the dot; its edit finishes a mark, its reply answers one
    const seen0 = await srv(`${PROJECTS}/${jid}`, undefined, true);
    check(seen0.status === 200 && await until(() => !document.querySelector("#mk-agent").classList.contains("off") && document.querySelector("#agent-btn .as-dot").classList.contains("on")),
      "a request of the agent bridge (its header) = an agent is connected: the robot button is no longer dimmed, the top bar's My AI Agent dot is green");
    check(await ev(() => !document.querySelector("#mk-agent .mk-dot")), "the robot button has no dot of its own (the top bar's button shows the state)");
    check((await srv("/api/agent/presence")).body?.seen === true && !(await top()).title.includes(M.en["btn.off"]), "GET /api/agent/presence says so; the button's tooltip no longer names the missing agent");
    const as1 = await AS();
    check(as1.on && as1.title === "My AI Agent: Connected" && as1.aria === as1.title && as1.st === "Connected" && as1.fill !== as0.fill,
      `the My AI Agent button after an agent was seen: the pill turns green and says "Connected", words "My AI Agent: Connected" (${J(as1)})`);
    // a tight bar (web/app.js topFit adds fit-tools) keeps the 🤖 and the dot, the name stays for screen readers; a wide one the name and the dot
    const wide = await ev(() => { const h = document.querySelector("body > header"), b = document.querySelector("#agent-btn"), cs = (s) => getComputedStyle(b.querySelector(s));
      const read = () => ({ lab: cs(".as-lab").position !== "absolute" && cs(".as-lab").display !== "none", st: cs(".as-st").position !== "absolute", gl: cs(".as-gl").display !== "none", ico: cs(".as-ico").display !== "none", w: Math.round(b.getBoundingClientRect().width), name: b.getAttribute("aria-label") });
      h.classList.remove("fit-tools", "fit-tabs", "fit-fold", "fit-tight"); const a = read(); h.classList.add("fit-tools"); const t = read(); window.topFit?.(); return { wide: a, tight: t }; });
    check(wide.wide.lab && wide.wide.st && !wide.wide.gl && !wide.wide.ico && !wide.tight.lab && !wide.tight.st && wide.tight.gl && wide.tight.ico && wide.tight.w <= 40 && wide.tight.name === "My AI Agent: Connected",
      `the bar's two looks: wide = the name and the pill, tight = 🤖 and a round check mark (${wide.tight.w} px, as wide as the plug it replaced), the name stays for screen readers (${J(wide)})`);
    await ev(() => { AgentPresence.seen("*", Date.now() - 11 * 60 * 1000); });   // (older than the last sighting: ignored) …
    check((await ev(() => AgentPresence.state(""))) === "connected" && (await ev(() => AgentPresence.state("anything"))) === "connected" && (await ev(() => AgentPresence.LIVE)) === 600000,
      "the local presence state: seen just now = connected, for every project (the bridge reaches them all), LIVE = 10 minutes");
    // the rule itself, with made-up times: never seen = off, seen 11 minutes ago = ready, 9 minutes ago = connected
    const rule = await ev(() => { const P = AgentPresence, was = P.get; const r = {};
      for (const [k, ago] of [["off", null], ["ready", 11 * 60000], ["connected", 9 * 60000]]) { P.get = () => ({ connected: ago !== null, lastSeen: ago === null ? 0 : Date.now() - ago }); r[k] = P.state("p"); }
      P.get = was; return r; });
    check(rule.off === "off" && rule.ready === "ready" && rule.connected === "connected", `AgentPresence.state: never seen = off, 11 min ago = ready, 9 min ago = connected (${J(rule)})`);
    const asReady = await ev(() => { const P = AgentPresence, was = P.get; P.get = () => ({ connected: true, lastSeen: Date.now() - 11 * 60000 }); P.changed(); const r = document.querySelector("#agent-btn .as-dot").classList.contains("on"); P.get = was; P.changed(); return r; });
    check(asReady === false, "seen 11 minutes ago (ready): the pill stays grey, only 'connected' turns it green");
    await ev(() => ED.open && edClose());   // (the top bar is the project page's: ✎ Edit mode's window covers it)
    await page.click("#agent-btn");
    check(await until(() => !document.querySelector("#settings").hidden), "the local click opens Settings (at Agent connection)");
    await page.keyboard.press("Escape");
    await editOpen();
    const tr1 = await ev((id) => MG.job.pages[0].units.find((u) => u.id === id).tr, L1);
    const lm = await srv(MARKS, undefined, true);
    check(lm.status === 200 && lm.body?.pages?.["001"]?.lines?.[String(L1)]?.note === "made-up wish a", "the agent reads the marks with their comments");
    const e1 = await edit([{ id: L1, tr: "made-up agent words" }], true);
    check(e1.status === 200 && await until((id) => { const row = document.querySelector(`#mg-units .mg-unit[data-u="${id}"]`); return !row.querySelector("input[data-mk]").checked && !!row.querySelector(".mk-rec"); }, L1),
      "the agent changes line 1: its tick is gone, a record shows under the line");
    const r1 = await ev((id) => { const row = document.querySelector(`#mg-units .mg-unit[data-u="${id}"]`), rec = row.querySelector(".mk-rec");
      return { chip: rec.querySelector(".mk-chip").textContent, fin: rec.querySelector(".mk-chip").classList.contains("fin"), text: rec.textContent, peek: !!rec.querySelector("[data-mk-peek]"), undo: !!rec.querySelector("[data-mk-undo]"),
        again: !!rec.querySelector("[data-mk-again]"), remove: !!rec.querySelector("[data-mk-remove]") }; }, L1);
    check(r1.chip === M.en["st.doneAgent"] && r1.fin && r1.text.includes("made-up wish a") && r1.peek && r1.undo && r1.again && r1.remove, `the record: "Redone by my agent", my comment, Hold: original, Undo this change, Tick again, Remove (${J({ ...r1, text: "" })})`);
    check((await top()).badge === "1", "the number counts the waiting lines only (1)");
    const bad = await srv(MARKS, { ops: [{ op: "set", page: "001", line: units[units.length - 1].id, note: "x" }] }, true);
    check(bad.status >= 400 && bad.status < 500, `the agent cannot mark a line itself (${bad.status})`);
    const rp = await srv(MARKS, { ops: [{ op: "reply", page: "001", line: L2, text: "made-up answer of the agent" }] }, true);
    check(rp.status === 200 && await until((id) => !!document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .mk-rec .mk-chip.ans`), L2), "the agent answers line 2 without changing it: the line shows the answer");
    const r2 = await ev((id) => document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .mk-rec`).textContent, L2);
    tp = await top();
    check(r2.includes(M.en["st.answeredAgent"]) && r2.includes("made-up answer of the agent") && r2.includes("made-up wish b") && tp.shown && tp.badge === "✓" && tp.ok && !tp.app && tp.title.startsWith(M.en["btn.doneTitle"]),
      `"My agent answered" with the answer and my comment; nothing waits: the button stays with ✓ and ⚙ is gone (${J(tp)})`);
    await shot("03_done_answered");

    // ---- the review in the panel: Original | New lettering, Keep
    await page.click("#mk-agent");
    await until(() => !!document.querySelector("#mk-pop .mk-pair"));
    const p2 = await ev(() => { const pop = document.querySelector("#mk-pop"), crops = [...pop.querySelectorAll(".mk-pair .mk-crop")];
      return { caps: [...pop.querySelectorAll(".mk-pair figcaption")].map((c) => c.textContent), srcs: crops.map((c) => c.querySelector("img").getAttribute("src")), sized: crops.every((c) => parseFloat(c.querySelector("img").style.width) > 100 && c.style.aspectRatio),
        keep: !!pop.querySelector("[data-mk-keep]"), keepAll: !!pop.querySelector("[data-mk-keep-all]"), undo: !!pop.querySelector("[data-mk-undo2]"), ans: [...pop.querySelectorAll(".mk-sec")][2].textContent, clear: !!pop.querySelector("[data-mk-clear]"),
        counts: [...pop.querySelectorAll(".mk-sec h4")].map((h) => h.textContent.replace(/\D+/g, " ").trim().split(" ")[0]) }; });
    check(p2.caps.join("|") === [M.en["rv.orig"], M.en["rv.new"]].join("|") && p2.srcs.length === 2 && /\/file\/src\//.test(p2.srcs[0]) && /\/file\/out\//.test(p2.srcs[1]) && p2.sized && p2.keep && p2.keepAll && p2.undo
      && p2.ans.includes("made-up answer of the agent") && p2.clear && p2.counts.join() === "0,1,1",
      `the Done list: Original | New lettering as two pieces of the page pictures, ✓ Keep, Keep all the rest, Undo this change; the Answered list with the answer (${J({ ...p2, ans: "", srcs: p2.srcs.length })})`);
    ok = false;
    for (let k = 0; k < 40 && !ok; k++) { await sleep(150); const m = await marks(); ok = !!m.pages["001"].lines[String(L1)].seen && !!m.pages["001"].lines[String(L2)].seen; }
    check(ok, "opening the panel = the results were looked at (saved)");
    await shot("04_panel_review");
    await page.click("#mk-pop [data-mk-keep]");
    check(await until(() => !!document.querySelector("#mk-pop .mk-item.kept") && !document.querySelector("#mk-pop [data-mk-keep]") && !document.querySelector("#mk-pop [data-mk-keep-all]")), "✓ Keep: the line shows Kept, nothing is left for Keep all the rest");
    await page.click("#mk-pop [data-mk-close]");
    check(await until(() => document.querySelector("#mk-top").hidden), "the panel was opened once and nothing waits: the button leaves the top bar; the records stay under their lines");
    check(await ev(([a, b]) => !!document.querySelector(`#mg-units .mg-unit[data-u="${a}"] .mk-rec`) && !!document.querySelector(`#mg-units .mg-unit[data-u="${b}"] .mk-rec`), [L1, L2]), "… the two records are still there");

    // ---- hold to see the original: in the line's place on the translated page; in a card when that place is off the screen
    const peekNow = () => ev(() => { const name = (x) => x ? x.tagName.toLowerCase() + (x.id ? "#" + x.id : "") + (x.classList.length ? "." + [...x.classList].join(".") : "") : "";
      const el = document.querySelector("#mg-stage .mg-tr .mg-imgwrap .mk-peek"), card = document.querySelector(".mk-peek-card");
      if (!el) return { none: true, anyPeek: document.querySelectorAll(".mk-peek").length, card: !!card, wrap: !!document.querySelector("#mg-stage .mg-tr .mg-imgwrap"), view: MG.view, focus: name(document.activeElement), down: !!document.querySelector("[data-mk-peek].down") };
      const r = el.getBoundingClientRect(), w = el.parentElement.getBoundingClientRect(), c = card?.getBoundingClientRect();
      const hit = name(document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2));
      return { hit, src: el.querySelector("img").getAttribute("src"), in: r.width > 10 && r.height > 10 && r.left >= w.left - 1 && r.right <= w.right + 1 && r.top >= w.top - 1 && r.bottom <= w.bottom + 1,
        onScreen: (r.top + r.bottom) / 2 > 0 && (r.top + r.bottom) / 2 < innerHeight, down: !!document.querySelector("[data-mk-peek].down"),
        card: !card ? null : { src: card.querySelector(".mk-crop img")?.getAttribute("src"), in: c.left >= 0 && c.right <= innerWidth + 1 && c.top >= 0 && c.bottom <= innerHeight + 1 && c.height > 40, lab: card.querySelector(".mk-lab").textContent } }; });
    const gone = () => ev(() => !document.querySelector(".mk-peek") && !document.querySelector(".mk-peek-card") && !document.querySelector("[data-mk-peek].down"));
    // ✎ Edit mode on a wide window: the page and the lines side by side, the line's place and its button on the screen together
    await page.setViewportSize({ width: 1400, height: 950 }); await sleep(300);
    await page.locator(`${rowSel(L1)} [data-mk-peek]`).scrollIntoViewIfNeeded();
    let pk = await page.locator(`${rowSel(L1)} [data-mk-peek]`).boundingBox();
    await page.mouse.move(pk.x + pk.width / 2, pk.y + pk.height / 2); await page.mouse.down();
    const peek = await peekNow();
    await shot("05_peek");
    await page.mouse.up();
    check(peek && /\/file\/src\//.test(peek.src) && peek.in && peek.onScreen && peek.down && !peek.card && await gone(), `while the button is held the original shows in the line's place over the translated page; released: gone (${J(peek)})`);
    await page.focus(`${rowSel(L1)} [data-mk-peek]`); await page.keyboard.down("Space");
    const peek2 = await peekNow();
    await page.keyboard.up("Space");
    check(peek2 && peek2.in && await gone(), "the same with the Space key held on the button");
    await page.setViewportSize({ width: 1400, height: 950 }); await sleep(300);   // the line's place is far above the button
    await page.locator(`${rowSel(L2)}`).scrollIntoViewIfNeeded();
    await page.locator(`${rowSel(L1)} [data-mk-peek]`).scrollIntoViewIfNeeded();
    pk = await page.locator(`${rowSel(L1)} [data-mk-peek]`).boundingBox();
    await page.mouse.move(pk.x + pk.width / 2, pk.y + pk.height / 2); await page.mouse.down();
    const peek3 = await peekNow();
    await shot("05b_peek_card");
    await page.mouse.up();
    if (peek3 && peek3.onScreen) skip("the line's place is on the screen in this layout too: the card was not needed");
    else check(peek3 && peek3.card && /\/file\/src\//.test(peek3.card.src || "") && peek3.card.in && peek3.card.lab === M.en["rv.orig"] && await gone(), `the line's place is off the screen: the original shows in a small card by the button; released: gone (${J(peek3)})`);

    // a phone: the lines in ✎ Edit mode's Lines sheet over the page; held, the original shows at the line's place when
    // that is in sight, else in the small card by the button
    await page.setViewportSize({ width: 390, height: 844 }); await sleep(400);
    await ev(() => edLines(true)); await sleep(400);
    await page.locator(`${rowSel(L1)} [data-mk-peek]`).scrollIntoViewIfNeeded();
    // (the sheet has stopped moving: the button where it stays)
    for (let k = 0, was = ""; k < 20; k++) { pk = await page.locator(`${rowSel(L1)} [data-mk-peek]`).boundingBox(); if (J(pk) === was) break; was = J(pk); await sleep(150); }
    // (and nothing lies over it: a toast from a step before goes after a few seconds)
    for (let k = 0; k < 40 && !(await ev(([x, y]) => !!document.elementFromPoint(x, y)?.closest?.("[data-mk-peek]"), [pk.x + pk.width / 2, pk.y + pk.height / 2])); k++) await sleep(200);
    const at4 = await ev(([x, y]) => { const name = (x) => x ? x.tagName.toLowerCase() + (x.id ? "#" + x.id : "") + (x.classList.length ? "." + [...x.classList].join(".") : "") : ""; const h = document.elementFromPoint(x, y); return name(h) + " < " + name(h?.parentElement); }, [pk.x + pk.width / 2, pk.y + pk.height / 2]);
    await page.mouse.move(pk.x + pk.width / 2, pk.y + pk.height / 2); await page.mouse.down();
    const peek4 = await peekNow();
    await shot("05c_peek_phone");
    await page.mouse.up();
    check(peek4 && peek4.down && (peek4.card ? peek4.card.in && peek4.card.lab === M.en["rv.orig"] : peek4.onScreen && peek4.in) && await gone(),
      `a phone (✎ Edit mode's Lines sheet): held, the original shows (at the line's place or in the card by the button); released: gone (${J({ ...peek4, at4 })})`);
    await ev(() => edLines(false));
    await page.setViewportSize({ width: 1400, height: 950 }); await sleep(400);

    // ---- Undo this change: one step back to the line as it was before the change
    // (pressed twice, as an impatient hand does: one undo, no word of a second that failed)
    const undoPosts = [], undoHeard = (r) => { if (r.method() === "POST" && /\/undo$/.test(r.url())) undoPosts.push(r.url()); }; page.on("request", undoHeard);
    await ev((q) => { document.querySelector("#toast").innerHTML = ""; const el = document.querySelector(q); el.click(); el.click(); }, `${rowSel(L1)} [data-mk-undo]`);
    check(await until(([id, tr]) => MG.job.pages[0].units.find((u) => u.id === id).tr === tr && document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .mk-rec .mk-chip`)?.textContent === mkT("st.undone"), [L1, tr1]),
      "Undo this change puts the line's text back and the record says \"Change undone\"");
    await sleep(600); page.off("request", undoHeard);
    check(undoPosts.length === 1 && await ev(() => !document.querySelector("#toast .err")), `… pressed twice: one undo, no error said (${undoPosts.length})`);
    check(await ev((id) => { const rec = document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .mk-rec`); return !rec.querySelector("[data-mk-undo]") && !rec.querySelector("[data-mk-peek]") && !!rec.querySelector("[data-mk-again]"); }, L1)
      && dialogs.length === 0, "… without a question; an undone change cannot be undone again, Tick again stays");
    const h1 = await srv(`${PROJECTS}/${jid}/history/001`);
    check(h1.body?.can_undo === true && h1.body.steps.filter((s) => !s.undone).length >= 2, "the per-line undo is one step of the page's history (the page's own Undo can take it back)");

    // ---- changed again after the agent's change: asked first
    await page.click(`${rowSel(L1)} [data-mk-again]`);
    await until((id) => document.querySelector(`#mg-units input[data-mk="${id}"]`)?.checked, L1);
    const e2 = await edit([{ id: L1, tr: "made-up agent words two" }], true);
    await until((id) => !!document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .mk-rec [data-mk-undo]`), L1);
    const e3 = await edit([{ id: L1, tr: "made-up hand words" }]);
    await until((id) => MG.job.pages[0].units.find((u) => u.id === id).tr === "made-up hand words", L1);
    answer = false; dialogs = [];
    await page.click(`${rowSel(L1)} [data-mk-undo]`);
    await until(() => true, null, 500); await sleep(600);
    check(dialogs.length === 1 && dialogs[0] === M.en.undoAsk.replace("{id}", String(L1)) && await ev((id) => MG.job.pages[0].units.find((u) => u.id === id).tr === "made-up hand words", L1),
      "a line changed again after the agent's change: Undo this change asks first; No leaves the line");
    answer = true; dialogs = [];
    await page.click(`${rowSel(L1)} [data-mk-undo]`);
    check(await until(([id, tr]) => MG.job.pages[0].units.find((u) => u.id === id).tr === tr, [L1, tr1]) && dialogs.length === 1, "Yes puts the line back to what it was before the agent's change");

    // ---- Redo with this app
    const e4 = await edit([{ id: L2, tr: "made-up hand words two" }]);
    check(e2.status === 200 && e3.status === 200 && e4.status === 200, `the edits asked of the server directly were taken (${e2.status}, ${e3.status}, ${e4.status})`);
    await until((id) => MG.job.pages[0].units.find((u) => u.id === id).tr === "made-up hand words two", L2);
    await page.click(`${rowSel(L2)} [data-mk-again]`);
    await until((id) => document.activeElement?.matches?.(`textarea[data-mknote="${id}"]`), L2);
    await page.keyboard.type("made-up: more casual"); await page.dispatchEvent(`textarea[data-mknote="${L2}"]`, "change");
    for (let k = 0; k < 40; k++) { if ((await markOf(L2))?.note === "made-up: more casual") break; await sleep(150); }
    tp = await top();
    check(tp.shown && tp.badge === "1" && tp.app, "Tick again: the line waits again with a new comment; ⚙ is back");
    await ev(() => { MG.dirty.add(0); });
    await page.click("#mk-app");
    check(await ev(() => !document.querySelector("#mk-dlg") || document.querySelector("#mk-dlg").hidden) && await until((w) => [...document.querySelectorAll(".toast, #toast, [role=status], [role=alert]")].some((x) => x.textContent.includes(w)), M.en["app.unsaved"].split(" (")[0], 3000),
      "⚙ with unsaved changes on a page: refused with the reason, no dialog");
    await ev(() => { MG.dirty.clear(); });
    await page.click("#mk-app");
    const d1 = await ev(() => { const d = document.querySelector("#mk-dlg"); return !d || d.hidden ? null : { title: d.querySelector("h3").textContent, text: d.textContent, modal: d.querySelector("[role=dialog]").getAttribute("aria-modal"), go: d.querySelector("[data-mk-app-go]").textContent, ps: d.querySelectorAll(".mk-dlg-box > p").length, focus: document.activeElement?.hasAttribute("data-mk-app-go") }; });
    check(d1 && d1.title.includes(M.en["appdlg.title"]) && d1.text.includes(M.en["appdlg.limit"]) && d1.ps === 1 && d1.modal === "true" && d1.go === "Redo 1 line" && d1.focus,
      `the dialog: 1 marked line, "cannot follow lettering wishes", no price in the local app, the keyboard on its button (${J(d1 && { ...d1, text: "" })})`);
    await shot("06_app_dialog");
    for (let k = 0; k < 3; k++) await page.keyboard.press("Tab");
    check(await ev(() => !!document.activeElement?.closest?.("#mk-dlg") && ED.open), "Tab stays in the ⚙ dialog over ✎ Edit mode");
    await page.keyboard.press("Escape");
    check(await ev(() => document.querySelector("#mk-dlg").hidden && document.activeElement?.id === "mk-app") && (await markOf(L2))?.queued !== "app" && await ev(() => ED.open), "Esc closes the dialog (✎ Edit mode stays open); nothing was started");
    await page.click("#mk-app"); await page.click("#mk-dlg [data-mk-app-go]");
    check(await until((id) => document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .mk-rec .mk-chip`)?.textContent === mkT("st.doneApp"), L2, 60000), "Redo 1 line: this app's translator redoes it; the record says \"Redone by this app\"");
    // (the mark is settled when the new words are in; the page is lettered after that)
    await until((id) => MG.job.state === "done" && MG.job.pages[0].done && MG.job.pages[0].units.find((u) => u.id === id).tr !== "made-up hand words two", L2, 60000);
    const a1 = await ev((id) => ({ tr: MG.job.pages[0].units.find((u) => u.id === id).tr, state: MG.job.state, chip: document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .mk-rec .mk-chip`)?.textContent, undo: !!document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .mk-rec [data-mk-undo]`) }), L2);
    const mA = await markOf(L2);
    tp = await top();
    check(a1.tr !== "made-up hand words two" && a1.undo && mA.state === "done" && mA.by === "app" && !mA.queued && mA.note === "made-up: more casual" && tp.badge === "✓",
      `the line has the translator's new words, can be undone, the mark is done by the app with my comment kept; the button shows ✓ (${J({ a1: { ...a1, tr: a1.tr.length }, m: { ...mA, note: "", was: !!mA.was, got: !!mA.got }, badge: tp.badge })})`);
    // the same line once more: the translator answers the same words = answered, "wording only"
    await page.click(`${rowSel(L2)} [data-mk-again]`);
    await until((id) => document.querySelector(`#mg-units input[data-mk="${id}"]`)?.checked, L2);
    await page.click("#mk-app"); await page.click("#mk-dlg [data-mk-app-go]");
    check(await until((id) => document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .mk-rec .mk-chip`)?.textContent === mkT("st.answeredApp"), L2, 60000)
      && await ev((id) => document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .mk-rec`).textContent.includes(mkT("app.same")), L2),
      "a line the translator leaves as it is: \"This app answered\" with \"This app changes wording only\"");
    await until(() => MG.job.state === "done" && MG.job.pages[0].done, null, 60000);
    await shot("07_app_results");

    // ---- the words in Japanese and Korean
    for (const l of ["ja", "ko"]) {
      await ev((x) => setUiLang(x), l);
      await until((w) => document.querySelector("#mk-all span")?.textContent === w, M[l].all);
      const w = await ev((id) => ({ all: document.querySelector("#mk-all span").textContent, chip: document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .mk-rec .mk-chip`)?.textContent,
        aria: document.querySelector("#mg-units input[data-mk]").getAttribute("aria-label"), agent: document.querySelector("#mk-agent .mk-lbl").textContent }), L2);
      check(w.all === M[l].all && w.chip === M[l]["st.answeredApp"] && w.agent === M[l]["btn.agent"], `the words in ${l}: the page tick, the record, the button (${J(w)})`);
      const wantAs = { ja: ["自分のAIエージェント", "自分のAIエージェント: 接続中"], ko: ["내 AI 에이전트", "내 AI 에이전트: 연결됨"] }[l];
      const as = await AS();
      check(as.lab === wantAs[0] && as.title === wantAs[1] && as.aria === wantAs[1], `the My AI Agent button in ${l}: its name and its hover / screen-reader state (${J([as.lab, as.title])})`);
      await shot("08_lang_" + l);
    }
    await ev(() => setUiLang("en"));
    await until((w) => document.querySelector("#mk-all span")?.textContent === w, M.en.all);

    // ---- Remove from the list, Clear finished
    await page.click(`${rowSel(L2)} [data-mk-remove]`);
    check(await until((id) => !document.querySelector(`#mg-units .mg-unit[data-u="${id}"] .ln-mkbox`).firstChild, L2) && !(await markOf(L2)), "Remove from the list: the record is gone from the line and from the server");
    await tickNote(units[units.length - 1].id, "");
    await page.click("#mk-agent");
    await until(() => !!document.querySelector("#mk-pop [data-mk-clear]"));
    await page.click("#mk-pop [data-mk-clear]");
    check(await until(() => !document.querySelector("#mk-pop [data-mk-clear]") && document.querySelectorAll("#mk-pop .mk-sec .mk-item").length === 1), "Clear finished: only the waiting line is left in the panel");
    const mC = await marks();
    check(Object.values(mC.pages["001"].lines).every((m) => m.state === "waiting") && Object.keys(mC.pages["001"].lines).length === 1, "… and on the server");
    await page.keyboard.press("Escape");

    // ---- the other page has its own ticks; leaving the project takes the buttons away
    await ev(() => { MG.page = 1; mgRender(); });
    check(await ev(() => document.querySelectorAll("#mg-units input[data-mk]").length === lnRows().length && !document.querySelector("#mg-units input[data-mk]:checked")) && (await top()).badge === "1",
      "page 2: its own unticked lines; the number still counts the whole project");
    await ev(() => { document.querySelector("#mg-viewer").hidden = true; });
    check(await until(() => document.querySelector("#mk-top").hidden), "the project's view closed: the marked lines' buttons go");
    await ev(() => { document.querySelector("#mg-viewer").hidden = false; MG.page = 0; mgRender(); });
    await until(() => !document.querySelector("#mk-top").hidden);
    await page.click("#mk-agent"); await until(() => !document.querySelector("#mk-pop")?.hidden);
    await ev(() => edClose({ force: true }));
    check(await until(() => !ED.open && document.querySelector("#mk-top").hidden && document.querySelector("#mk-pop").hidden),
      "✎ Edit mode closed: the marked lines' buttons and their panel go with it (the project page only reads)");
    await editOpen(); await until(() => !document.querySelector("#mk-top").hidden);

    // ---- a phone's width
    await page.setViewportSize({ width: 390, height: 800 }); await sleep(300);
    // (a phone: ✎ Edit mode's lines are a sheet; the buttons are in its foot)
    if (await ev(() => !ED.sheet)) await page.click("#ed-lines-btn");   // (a closed sheet keeps its size, unseen)
    await sleep(400);
    const ph = await ev(() => { const a = document.querySelector("#mk-agent"), cell = [...document.querySelectorAll("#mg-units .mg-unit .ln-mk")].find((c) => c.getClientRects().length), r = a.getBoundingClientRect(), c = cell?.getBoundingClientRect();
      return { vis: getComputedStyle(a).visibility, lbl: getComputedStyle(a.querySelector(".mk-lbl")).display, badge: a.querySelector(".mk-badge").textContent, in: r.left >= 0 && r.right <= innerWidth + 1, h: Math.round(r.height), cellW: c ? Math.round(c.width) : null, cellH: c ? Math.round(c.height) : null,
        over: document.documentElement.scrollWidth - innerWidth, name: a.getAttribute("aria-label") }; });
    check(ph.vis === "visible" && ph.lbl === "none" && ph.badge === "1" && ph.in && ph.h >= 40 && ph.over <= 1 && /marked line/.test(ph.name || "") && (ph.cellW == null || (ph.cellW >= 44 && ph.cellH >= 44)),
      `390 px, ✎ Edit mode's Lines sheet: the button is its icon with the number (its name stays for screen readers), inside the screen, a finger's size; the page does not scroll sideways (${J(ph)})`);
    await page.click("#mk-agent");
    await until(() => !document.querySelector("#mk-pop")?.hidden);
    const sh = await ev(() => { const r = document.querySelector("#mk-pop").getBoundingClientRect(); return { l: Math.round(r.left), r: Math.round(innerWidth - r.right), b: Math.round(innerHeight - r.bottom), h: Math.round(r.height) }; });
    check(sh.l <= 1 && sh.r <= 1 && sh.b <= 1 && sh.h <= 800, `390 px: the panel is a sheet at the bottom, as wide as the screen (${J(sh)})`);
    await shot("09_phone_panel");
    await page.keyboard.press("Escape");
    await ev(() => edClose({ force: true })); await sleep(200);   // (the top bar again)
    // the My AI Agent button on a phone (360 px): behind ⋯ with the other tools: its 🤖, its name and the dot, a finger's size
    await page.setViewportSize({ width: 360, height: 740 });
    await ev(() => window.topFit?.());
    await sleep(300);
    await page.click("#top-more");
    await until(() => document.querySelector("#top-menu").classList.contains("open"));
    const asP = await AS();
    const over360 = await ev(() => document.documentElement.scrollWidth - innerWidth);
    check(asP.shown && asP.icoShown && asP.labShown && asP.stShown && asP.st === "Connected" && asP.dotW > 40 && asP.in && asP.h >= 44 && over360 <= 1 && asP.title === "My AI Agent: Connected",
      `360 px: behind ⋯ the button shows its 🤖, its name and the pill, a finger's size, nothing cut off or scrolling sideways (${J(asP)} over ${over360})`);
    await shot("09b_phone_agent_button");
    await page.click("#top-more");
    await page.setViewportSize({ width: 1400, height: 950 });

    // a server without marked lines (one from before them, or a test server): no ticks, no page tick, no button, and no
    // word about it (an error toast there covered the buttons of a phone's Export box)
    await page.route("**/api/projects/*/marks", (r) => r.fulfill({ status: 404, contentType: "text/plain", body: "404: Not Found" }));
    await ev(() => {   // every error toast that appears from now on is counted
      window.__mkErrToasts = 0;
      new MutationObserver((ms) => { for (const m of ms) for (const n of m.addedNodes) if (n.nodeType === 1 && n.classList.contains("err")) window.__mkErrToasts++; })
        .observe(document.querySelector("#toast"), { childList: true, subtree: true });
    });
    await ev(() => { window.mkWipe(); mgRender(); });
    await until(() => MK.off === MG.job.id, null, 5000);
    await sleep(300);
    const old = await ev(() => ({ off: MK.off === MG.job.id, ticks: document.querySelectorAll("#mg-units .ln-mk, #mg-units .ln-mkbox").length, rows: document.querySelectorAll("#mg-units .mg-unit").length,
      all: !!document.querySelector("#mk-all"), on: document.querySelector("#mg-units").classList.contains("mk-on"), top: !document.querySelector("#mk-top")?.hidden,
      errs: window.__mkErrToasts }));
    check(old.off && old.ticks === 0 && old.rows > 0 && !old.all && !old.on && !old.top && old.errs === 0,
      `a server without marked lines: the lines show without ticks, no page tick, no marks button, no error toast (${J(old)})`);
    await page.unroute("**/api/projects/*/marks");
    await ev(() => { window.mkWipe(); mgRender(); });
    check(await until(() => !!MK.set && document.querySelectorAll("#mg-units .ln-mk input").length > 0, null, 10000),
      "the same page on a server with them again: the ticks are back");

    check(errors.length === 0, "no page error" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
    check(csp.length === 0, "no Content-Security-Policy violation" + (csp.length ? ": " + [...new Set(csp)].slice(0, 3).join(" | ") : ""));
  } catch (e) {
    fails.push("the run stopped: " + (e.stack || e));
    log("FAIL: the run stopped:", e.stack || e);
    if (errors.length) log("page errors:", errors.slice(0, 5).join(" | "));
  } finally {
    await browser.close().catch(() => {});
    if (local) local.kill();
  }
  log(`${pass} passed, ${fails.length} failed` + (skips.length ? `, ${skips.length} skipped` : ""));
  for (const f of fails) log("FAILED:", f);
  process.exit(fails.length ? 1 : 0);
})();

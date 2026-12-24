// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of "who translates" (web/who.js, who_i18n.js, who.css), with stub routes that answer as
// transapp/who.py does (tests/test_who_routes.py checks the server side):
//   1. The new-project form: the four choices, 🤖 dimmed while no agent was ever seen (a click keeps ⚙ and says why),
//      ▶'s words per choice, the options sent (who always, the style note only when written), the reset after a start,
//      the Settings default (🤖 as default with no agent = ⚙ with a note), the agent's state off / ready / connected and
//      the form following a change of it.
//   2. ⚙ Settings › New projects: the row, the value saved, the form following it.
//   3. A waiting project: the head's state, the waiting lines, Copy the request, the agent-gone line, no ▶ Continue, the
//      list badge, the folded grid (locked page, click order, Shift + click, All, keyboard), the POST of the changed pages.
//   4. The style note of a project: shown, kept while typed, saved, removed.
//   5. Mix before its start: the grid open, every page sent with Start translating.
//   6. A server without features.who: nothing of it shows and nothing is sent.
//   7. A phone at 360 px: no sideways scroll, choices and tiles 44 px, four tiles a row.
//   8. The words: every key the file uses exists; none says "chapter".
// Usage: node tests/ui_who.js   (Playwright from ~/node_modules; UI_WHO_SHOTS=<folder> saves ⚙ Settings → Agent connection
// in light / dark at 1400 / 390 / 360 px, its fold closed / open, with a made-up folder)
const fs = require("fs");
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const REPO = path.join(__dirname, "..");
const WEB = path.join(REPO, "web");
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } return ok; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SHOTS = process.env.UI_WHO_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });

// ---------------------------------------------------------------- the stub server
const LANGS = ["en", "ja", "ko"];
const FONTS = { en_comic: "Comic (rounded hand)" };
const T = (dir) => ({ direction: dir, directions: [dir], fonts: FONTS, size_factor: 0.9, caps: false, honorifics: false });
const WHO_FEAT = { modes: ["app", "agent", "me", "mix"], finish_rest: true, style_note: true, letter_when: "page" };
const info = (opt) => ({
  version: "test", installed: { layout: true, lama: true, llm: true, ocr: { "manga-ocr": true, vlm: true } },
  langs: Object.fromEntries(LANGS.map((c) => [c, { name: c, native: c, source: { page_rtl: false, strip_ratio: 3, ocr: ["vlm"], honorifics: false }, target: T("horizontal") }])),
  sources: LANGS, faces: [], pairs: [], default: { src: "ja", dst: "en" }, honorifics: ["drop", "keep"],
  ...(opt.folder !== undefined ? { folder: opt.folder } : {}),   // (GET /api/info `folder`: this computer or behind the key)
  features: { links: false, koharu: false, ...(opt.noWho ? {} : { who: opt.noFinish ? { ...WHO_FEAT, finish_rest: false, style_note: false } : WHO_FEAT }),
    }, limits: { max_pages: 300 }, models: { default: { label: "m", default: true } },
});
const PG = (name, who, o) => ({ name, src: name + ".png", w: 800, h: 1200, done: false, v: 1, units: [], who, ...o });
const U = (id, src, tr, o) => ({ id, kind: "text", bbox: [10, 10 + id * 100, 60, 90 + id * 100], bubble: true, src, tr, low: false, keep: false,
  fit: { size: 40, mode: "fit", dir: "h" }, scale: null, font: null, dir: null, pending: false, src_read: null, ...o });
// a ✍ page: five lines to fill (three filled), one unread line and one kept as drawn that do not count
const ME_UNITS = [U(1, "made-up a", "made-up A"), U(2, "made-up b", "made-up B"), U(3, "made-up c", "made-up C"), U(4, "made-up d", ""),
  U(5, "made-up e", ""), U(6, "", ""), U(7, "made-up kept", "", { keep: true })];
const AG_UNITS = [1, 2, 3, 4, 5, 6].map((i) => U(i, "made-up " + i, i < 6 ? "made-up T" + i : ""));
const AW = { agent: { pages: 2, pages_done: 0, lines: 12, filled: 9, lettered: 7 }, me: { pages: 1, pages_done: 0, lines: 5, filled: 3, lettered: 0 } };
const BASE = { finished: 0, reader: { rtl: false, strip: false }, urls: [], uploads: [], timings: {} };
const JOBS = {
  "zz-wait": { ...BASE, id: "zz-wait", title: "ZZ made-up project", state: "awaiting", note_code: "await_both", awaiting: AW,
    options: { src: "ja", dst: "en", font: "en_comic", who: "mix", style_note: "keep it casual" },
    who_pages: { "001": "app", "002": "agent", "003": "agent", "004": "me" },
    pages: [PG("001", "app", { done: true }), PG("002", "agent", { lines: { of: 6, filled: 5, lettered: 4 }, units: AG_UNITS }),
      PG("003", "agent", { lines: { of: 6, filled: 4, lettered: 3 } }), PG("004", "me", { lines: { of: 5, filled: 3, lettered: 0 }, units: ME_UNITS })] },
  "zz-mix": { ...BASE, id: "zz-mix", title: "ZZ made-up mix", state: "awaiting", note_code: "await_choose", awaiting: { choose: 3 },
    options: { src: "ja", dst: "en", font: "en_comic", who: "mix" }, who_pages: {},
    pages: [PG("001", "choose"), PG("002", "choose"), PG("003", "choose")] },
  "zz-plain": { ...BASE, id: "zz-plain", title: "ZZ made-up plain", state: "done", options: { src: "ja", dst: "en", font: "en_comic" },
    pages: [PG("001", "app", { done: true })] },
  "zz-new": { ...BASE, id: "zz-new", title: "ZZ new", state: "queued", options: { src: "ja", dst: "en", font: "en_comic" }, pages: [] },
};
const json = (b, status = 200) => ({ status, body: JSON.stringify(b) });
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");

async function stubPage(page, opt) {
  page.posts = [];
  page.settings = { targets: {}, sources: {}, form: {} };
  await page.route("**/api/**", async (route) => {
    const req = route.request(), p = new URL(req.url()).pathname, m = req.method();
    if (/\/file\/(src|out)\//.test(p)) return route.fulfill({ status: 200, contentType: "image/png", body: PNG });
    let body = null; const raw = (req.postDataBuffer() || Buffer.alloc(0)).toString("latin1");
    try { body = JSON.parse(raw || "{}"); } catch (e) { body = null; }
    if (m === "POST" || m === "PUT") page.posts.push({ path: p, method: m, body, raw });
    const r = answer(p, m, body, page, opt);
    return route.fulfill({ status: r.status, contentType: "application/json", body: r.body });
  });
  await page.route(/^http:\/\/transapp\.test\/(\?.*)?$/, (r) => r.fulfill({ contentType: "text/html",
    body: fs.readFileSync(path.join(WEB, "index.html"), "utf8").replace(/\s+integrity="sha384-[^"]*"/g, "") }));
  for (const f of fs.readdirSync(WEB)) {
    const full = path.join(WEB, f);
    if (!fs.statSync(full).isFile() || !/\.(js|css|svg|png|json|webmanifest)$/.test(f)) continue;
    const type = { js: "text/javascript", css: "text/css", svg: "image/svg+xml", png: "image/png", json: "application/json", webmanifest: "application/manifest+json" }[f.split(".").pop()];
    await page.route("http://transapp.test/static/" + f, (r) => r.fulfill({ contentType: type + "; charset=utf-8", body: fs.readFileSync(full) }));
  }
  // web/mcp/: the tool list agent.js imports (the module, and so the top bar's My AI Agent button, needs it)
  await page.route(/^http:\/\/transapp\.test\/static\/mcp\/[a-z_]+\.(mjs|json)$/, (r) => {
    const name = new URL(r.request().url()).pathname.split("/").pop(), real = path.join(WEB, "mcp", name);
    if (!fs.existsSync(real)) return r.fulfill({ status: 404, body: "" });
    return r.fulfill({ contentType: (name.endsWith(".json") ? "application/json" : "text/javascript") + "; charset=utf-8", body: fs.readFileSync(real) });
  });
  await page.route(/^http:\/\/transapp\.test\/static\/i18n\/[a-z-]+\.js$/, (r) => {
    const real = path.join(WEB, "i18n", new URL(r.request().url()).pathname.split("/").pop());
    return r.fulfill({ contentType: "text/javascript", body: fs.existsSync(real) ? fs.readFileSync(real) : "/* none */" });
  });
}
function answer(p, m, body, page, opt) {
  if (p === "/api/info") return json(info(opt));
  if (p === "/api/settings") { if (m === "PUT" && body) page.settings = body; return json(page.settings); }
  if (p === "/api/projects" && m === "POST") return json({ id: "zz-new" });
  if (p === "/api/projects") return json({ jobs: Object.values(JOBS).map((j) => ({ ...j, pages: undefined, n_pages: j.pages.length, n_done: j.pages.filter((x) => x.done).length })), current: null, queue: [] });
  const act = p.match(/^\/api\/projects\/([^/]+)\/(who|finish|style_note)$/);
  if (act && m === "POST") {
    if (act[2] === "style_note") return json({ style_note: String(body?.style_note || "").trim() });
    return json({ who_pages: body?.pages || {}, queued: true, retranslate: [], marked: [], skipped: [] });
  }
  const one = p.match(/^\/api\/projects\/([^/]+)$/);
  if (one && JOBS[one[1]]) return json(JOBS[one[1]]);
  if (/\/history\//.test(p)) return json({ cursor: 0, can_undo: false, can_redo: false, locked: "", queued: 0, steps: [] });
  if (p === "/api/favorites") return json({ projects: {}, order: [] });
  if (p === "/api/orders") return json({ projects: [], library: [] });
  return json({});
}
// the one AgentPresence is the page's own (web/agent_presence.js; the server's GET /api/agent/presence answers
// {} here = never seen): the test sets what it has seen through its own seen() / wipe()
const PRESENCE = `window.__presSet = (o) => { const P = window.AgentPresence; P.wipe(); if (o.connected && o.lastSeen) P.seen("*", o.lastSeen); };`;

// ---------------------------------------------------------------- the run
(async () => {
  const browser = await chromium.launch();
  const errors = [];
  const open = async (opt = {}) => {
    const w = opt.w || 1400;
    const ctx = await browser.newContext({ viewport: { width: w, height: 900 }, locale: "en-US", isMobile: w <= 520, hasTouch: w <= 520 });
    await ctx.addInitScript(PRESENCE);
    await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: "http://transapp.test" }).catch(() => {});
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource|EventSource|event-stream/.test(m.text())) errors.push(m.text()); });
    await stubPage(page, opt);
    await page.goto("http://transapp.test/?lang=en", { waitUntil: "networkidle" });
    await sleep(300);
    if (!(await page.isVisible("#mg-go").catch(() => false))) await page.click('header a[href="#manga"]').catch(() => {});
    await sleep(150);
    return { ctx, page };
  };
  const evq = (page) => (f, a) => page.evaluate(f, a);
  const wait = async (page, fn, a, ms = 4000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await page.evaluate(fn, a)) return true; await sleep(50); } return false; };
  const toasts = (page) => page.evaluate(() => document.querySelector("#toast")?.textContent || "");
  const marks = (page) => page.evaluate(() => [...document.querySelectorAll("#who-grid .who-mark")].map((x) => x.textContent).join(""));
  const openProject = async (page, id) => {
    await page.evaluate((i) => mgOpen(i), id);
    await wait(page, (i) => MG.job?.id === i && MG.job.pages, id);
    await sleep(200);
  };

  try {
    // ============================================================ 1. the form
    let { ctx, page } = await open();
    let ev = evq(page);
    check(await ev(() => !document.querySelector("#who-form").hidden && document.querySelectorAll("#who-form .who-opt").length === 4),
      "the form shows the four choices (⚙ / 🤖 / ✍ / ▦)");
    check(await ev(() => document.querySelector("#who-legend").textContent === "Who translates?"), "the choice has its legend");
    check(await ev(() => typeof trFormOptions === "undefined" && !document.querySelector("#tr-form")), "this build: no translator choice form (the hosted service's), nothing added to the options");
    check(await ev(() => document.querySelector('input[name="who-pick"][value="app"]').checked && /→/.test(document.querySelector("#mg-go").textContent)),
      "⚙ This app is chosen at first and ▶ keeps its own words (the language pair)");
    check(await ev(() => { const l = document.querySelector('.who-opt[data-who="agent"]');
      return l.classList.contains("dim") && l.querySelector("input").getAttribute("aria-disabled") === "true" && /Connect your AI agent first: use the My AI Agent button/.test(l.title); }),
      "🤖 is dimmed while no agent was ever seen, with the reason as its tooltip (still focusable)");
    await page.click('.who-opt[data-who="agent"]', { force: true });
    await sleep(100);
    check(await ev(() => document.querySelector('input[name="who-pick"][value="app"]').checked && !document.querySelector('input[name="who-pick"][value="agent"]').checked),
      "a click on the dimmed 🤖 keeps ⚙");
    check(/Connect your AI agent first: use the My AI Agent button/.test(await toasts(page)), "…and says how to make it possible");
    await page.click('.who-opt[data-who="me"]');
    await sleep(100);
    check(await ev(() => document.querySelector('input[name="who-pick"][value="me"]').checked
      && document.querySelector("#mg-go").textContent === "Prepare for my translation"
      && /You type every translation/.test(document.querySelector("#who-hint").textContent)), "✍ Me: chosen, ▶ says \"Prepare for my translation\", the hint follows");
    check(await ev(() => { const o = mgFormOptions(); return o.who === "me" && !("style_note" in o); }), "the options carry who: me and no empty note");
    await page.fill("#who-note", "  casual between friends  ");
    check(await ev(() => mgFormOptions().style_note === "casual between friends"), "a written note goes with the options, trimmed");
    await page.click('.who-opt[data-who="app"]');
    check(await ev(() => mgFormOptions().who === "app"), "⚙ is sent too (it must win over a Settings default of 🤖)");
    await page.click('.who-opt[data-who="mix"]');
    check(await ev(() => document.querySelector("#mg-go").textContent === "Start" && mgFormOptions().who === "mix"), "▦ Mix: ▶ says Start, who: mix");
    // the start: one form upload whose options hold the choice and the note; then the form is back to its default
    await page.click('.who-opt[data-who="me"]');
    await ev(() => { MG.files = [new File([new Uint8Array([137, 80, 78, 71])], "001.png", { type: "image/png" })]; mgRenderFiles(); });
    await ev(() => mgStart());
    await wait(page, () => MG.job?.id === "zz-new");
    const up = page.posts.find((x) => x.path === "/api/projects" && x.method === "POST");
    check(!!up && /"who":"me"/.test(up.raw) && /"style_note":"casual between friends"/.test(up.raw), "the start sends who and the note in the project's options");
    check(await ev(() => document.querySelector('input[name="who-pick"][value="app"]').checked && document.querySelector("#who-note").value === ""),
      "after a start the form is back to ⚙ with an empty note");
    // a Settings default of 🤖 with no agent: ⚙ chosen, with the note; the agent connects: 🤖 taken (the choice untouched)
    await ev(() => { APP.settings.form = { ...(APP.settings.form || {}), who: "agent" }; mgFormTexts(); });
    check(await ev(() => document.querySelector('input[name="who-pick"][value="app"]').checked && !document.querySelector("#who-usual").hidden
      && /usual choice is My AI agent/.test(document.querySelector("#who-usual").textContent)), "Settings default 🤖 with no agent: ⚙ chosen and a note says why");
    check(await ev(() => whoAgentState().state === "off" && AgentPresence.state(null) === "off"), "the agent's state is off (never seen)");
    await ev(() => window.__presSet({ connected: true, lastSeen: Date.now() }));
    await sleep(100);
    check(await ev(() => whoAgentState().state === "connected" && AgentPresence.state(null) === "connected"), "seen just now: connected (also as AgentPresence.state)");
    check(await ev(() => document.querySelector('input[name="who-pick"][value="agent"]').checked && document.querySelector("#who-usual").hidden
      && !document.querySelector('.who-opt[data-who="agent"]').classList.contains("dim") && document.querySelector("#mg-go").textContent === "Prepare for my AI agent"),
      "the agent seen: 🤖 no longer dimmed and, untouched, the form takes the default 🤖 (▶ \"Prepare for my AI agent\")");
    await ev(() => window.__presSet({ connected: true, lastSeen: Date.now() - 20 * 60 * 1000 }));
    check(await ev(() => whoAgentState().state === "ready" && !document.querySelector('.who-opt[data-who="agent"]').classList.contains("dim")),
      "seen 20 minutes ago: ready, and 🤖 is still offered");
    await ev(() => window.__presSet({ connected: false, lastSeen: 0 }));
    check(await ev(() => document.querySelector('input[name="who-pick"][value="app"]').checked), "the agent gone for good (off) again: back to ⚙");

    // ============================================================ 2. ⚙ Settings › New projects
    await ev(() => settingsRender());
    check(await ev(() => !document.querySelector("#who-set-row").hidden && document.querySelectorAll("#set-who option").length === 4
      && document.querySelector("#set-who").value === "agent"), "Settings: the row offers the four choices with the stored default");
    await ev(() => { document.querySelector("#set-who").value = "me"; });
    await ev(() => settingsSave());
    await sleep(200);
    const put = page.posts.filter((x) => x.path === "/api/settings" && x.method === "PUT").pop();
    check(put?.body?.form?.who === "me" && put.body.form.finder !== undefined, "Saving sends form.who beside the finder's default");
    check(put?.body?.form?.translator === undefined && await ev(() => !document.querySelector("#tr-set-row")), "this build: no translator row in Settings, no form.translator saved");
    check(await ev(() => document.querySelector('input[name="who-pick"][value="me"]').checked), "the form follows the new default at once");
    // ⚙ Settings › Agent connection, the local app (step 4): shown, its state with the dot, the bridge line
    await ev(() => settingsOpen());
    await sleep(150);
    check(await ev(() => !document.querySelector("#set-sec-agent").hidden && !document.querySelector("#who-agent-set").hidden),
      "the local app: Settings › Agent connection shows (the 🤖 hints point there)");
    check(await ev(() => document.querySelector("#set-agent-open").closest(".set-row").hidden), "…without the relay box's row (the top bar's button opens this section)");
    check(await ev(() => /Not connected — no AI agent has used this app yet/.test(document.querySelector(".who-ag-state").textContent)
      && document.querySelector(".who-ag-state").classList.contains("off")), "never seen: ○ Not connected");
    // the agent connection: 💬 one line, the sentence + Copy, then the fold "Set it up by hand" (closed)
    const card = await ev(() => {
      const b = document.querySelector("#who-agent-set"), q = (s) => [...b.querySelectorAll(s)].map((e) => e.textContent.trim());
      return { lead: q(".ac-lead"), intro: q(".ac-intro"), say: q("#who-ag-say"), fold: q(".ac-fold > summary"), open: b.querySelector(".ac-fold").open,
        h: q(".ac-h"), apps: q(".ac-apps li"), notes: q(".ac-note"), other: q(".ac-other"), cmds: q(".ac-cmd code"), labs: q(".ac-lab"),
        order: [...b.children].map((e) => e.className || e.tagName) };
    });
    check(card.lead.join() === "💬 Just ask your AI agent to connect to Willtoon." && card.intro.join() === "If your agent asks how, copy this sentence:"
      && card.fold.join() === "Set it up by hand" && card.open === false && card.order.indexOf("ac-fold") === card.order.length - 1,
      `the card: the one line, the sentence's lead-in, then ONE fold "Set it up by hand", closed (${card.order.join(" > ")})`);
    check(card.say.join() === "Connect yourself to my Willtoon app on this computer. Follow AGENTS.md in the folder it is installed in (also at https://willtoon.com/connect).",
      "no folder told (GET /api/info without `folder`): the sentence asks the agent to find it");
    check(card.h.join("|") === "Desktop apps|Agents that run commands: one line each" && /^Claude Desktop: Settings → Developer → Edit Config/.test(card.apps[0])
      && /^ChatGPT desktop app: Settings → MCP servers → Add server, choose STDIO/.test(card.apps[1])
      && card.apps[2] === "Claude or ChatGPT in a browser can't reach an app on your computer: use willtoon.com for them."
      && card.other.join() === "Any other app or agent that supports MCP can connect too: just ask it to connect to Willtoon.",
      "the fold: Desktop apps first (Claude Desktop, the ChatGPT desktop app, the browser line), then the agents' lines, then the verbatim bottom line");
    check(card.labs.slice(0, 4).join("|") === "Claude Code|Codex|Gemini CLI|VS Code · Copilot"
      && card.cmds[0] === 'claude mcp add --scope user --transport stdio willtoon -- node "<folder>/mcp/willtoon_mcp.mjs" --server http://transapp.test'
      && card.cmds[1] === 'codex mcp add willtoon -- node "<folder>/mcp/willtoon_mcp.mjs" --server http://transapp.test'
      && card.cmds[2] === 'gemini mcp add -s user willtoon node "<folder>/mcp/willtoon_mcp.mjs" -- --server http://transapp.test'
      && JSON.parse(card.cmds[3].replace(/^code --add-mcp '|'$/g, "")).args.join(" ") === "<folder>/mcp/willtoon_mcp.mjs --server http://transapp.test"
      && JSON.parse(card.cmds[5]).mcpServers.willtoon.command === "node"
      && card.notes.some((n) => n === "Replace <folder> with the folder this app is installed in.") && card.notes.some((n) => /WILLTOON_TOKEN/.test(n))
      && !/path\/to/.test(card.cmds.join(" ")),
      "the agents' lines: this page's own address inside the commands only, \"<folder>\" with its note while the folder is not told, never /path/to/"
      + (card.cmds.length === 6 ? "" : ` (${JSON.stringify(card)})`));
    // no line meant for people holds a local address (the lead, the sentence, the fold's name, headings, app lines, notes,
    // the bottom line): only the command blocks do; also every English-only word of web/who_i18n.js AC_EN
    const people = [...card.lead, ...card.intro, ...card.say, ...card.fold, ...card.h, ...card.apps, ...card.notes, ...card.other].join("\n");
    const LOCAL = /127\.0\.0\.1|localhost|transapp\.test|:\d{2,5}\b/;
    check(!LOCAL.test(people) && !LOCAL.test(await ev(() => Object.values(AC_EN).join("\n"))),
      "no people-facing line (lead, sentence, fold name, headings, app lines, notes, bottom line; all of AC_EN) holds 127.0.0.1, localhost, this page's host or a :port");
    // (the pattern is written so that the export's word check does not read it as the hosted page's log-in words)
    check(!/streamable http|no sign.?in/i.test(people + "\n" + await ev(() => Object.values(AC_EN).join("\n"))),
      "no people-facing line names the transport (Streamable HTTP) or a missing log-in step (misleading for people)");
    await page.click("#who-agent-set .ac-fold > summary");
    await ev(() => window.__presSet({ connected: true, lastSeen: Date.now() - 60 * 1000 }));   // (the part drawn again)
    await sleep(150);
    check(await ev(() => document.querySelector("#who-agent-set .ac-fold").open && document.activeElement?.matches?.("#who-agent-set .ac-fold > summary")),
      "the fold opens (Enter / click) and stays open, its summary keeping the focus, when the card is drawn again");
    await ev(() => window.__presSet({ connected: true, lastSeen: Date.now() - 2 * 60 * 1000 }));
    await sleep(100);
    check(await ev(() => /^Connected — your AI agent was here 2 minutes ago$/.test(document.querySelector(".who-ag-state").textContent.trim())
      && document.querySelector(".who-ag-state").classList.contains("connected")), `seen 2 minutes ago: ● Connected, said in words (${await ev(() => document.querySelector(".who-ag-state").textContent.trim())})`);
    await ev(() => window.__presSet({ connected: true, lastSeen: Date.now() - 3 * 3600 * 1000 }));
    await sleep(100);
    check(await ev(() => /Not connected now — your AI agent was last here 3 hours ago/.test(document.querySelector(".who-ag-state").textContent)),
      "seen 3 hours ago: ○ Not connected now, with when");
    await page.click("#who-agent-set .ac-line [data-ac-copy]");
    await sleep(150);
    // (this test's origin is no secure context, so no clipboard: the text is then selected, to copy by hand)
    const clipped = () => ev(() => (navigator.clipboard ? navigator.clipboard.readText() : Promise.reject(new Error("none"))).then((v) => ({ v, how: "clip" }), () => ({ v: getSelection().toString(), how: "sel" })));
    const c1 = await clipped();
    check(/^Connect yourself to my Willtoon app/.test(c1.v) && (c1.how === "sel" || await ev(() => /Copied\./.test(document.querySelector("#who-agent-set .ac-copied")?.textContent || ""))),
      `Copy copies the sentence ("Copied." beside it), or selects it where there is no clipboard (${c1.how})`);
    await page.click("#who-agent-set .ac-cmd [data-ac-copy]");
    await sleep(150);
    check(/^claude mcp add --scope user --transport stdio willtoon -- node /.test((await clipped()).v),
      "each agent's line has its own Copy");
    {
      const F = "/home/someone/My Apps/willtoon";
      const o = await open({ folder: F });
      const ev2 = evq(o.page);
      await ev2(() => settingsOpen());
      await o.page.waitForTimeout(200);
      const c2 = await ev2(() => ({ say: document.querySelector("#who-ag-say")?.textContent, cmds: [...document.querySelectorAll("#who-agent-set .ac-cmd code")].map((e) => e.textContent),
        notes: [...document.querySelectorAll("#who-agent-set .ac-note")].map((e) => e.textContent) }));
      check(c2.say === `Connect yourself to my Willtoon app on this computer. It is installed in ${F}. Follow AGENTS.md in that folder (also at https://willtoon.com/connect).`,
        "the folder told: the sentence names it, and no local address");
      check(c2.cmds[0] === `claude mcp add --scope user --transport stdio willtoon -- node "${F}/mcp/willtoon_mcp.mjs" --server http://transapp.test`
        && JSON.parse(c2.cmds[5]).mcpServers.willtoon.args[0] === `${F}/mcp/willtoon_mcp.mjs` && !c2.notes.some((n) => /<folder>/.test(n)),
        "…the lines carry the real folder (in quotes: it has a space; plain in the JSON block), no \"<folder>\" note");
      await o.ctx.close();
    }
    // a folder name with shell characters ($ ` " \ ! '): bash reads each shown line back with the folder exactly as it is
    // (every agent's command and the VS Code line's JSON); a Windows folder with $ or ` gets PowerShell's single quotes
    {
      const SRV = "http://127.0.0.1:8190";
      const odd = ["/home/someone/it's $HOME `id` \"x\" \\y !z (1)/willtoon", "/home/someone/a$b/willtoon", "/home/someone/My Apps/willtoon", "/home/someone/plain/willtoon"];
      const sets = await ev(([fs, s]) => fs.map((f) => window.acCmds({ folder: f, server: s })), [odd, SRV]);
      const argv = (line) => {   // the words bash makes of a line (no globbing), or null when bash is missing
        const r = require("child_process").spawnSync("bash", ["-c", "set -f; printf '%s\\0' " + line], { encoding: "utf8" });
        return r.status === 0 ? r.stdout.split("\0").slice(0, -1) : null;
      };
      const bad = [];
      odd.forEach((f, i) => {
        const br = `${f}/mcp/willtoon_mcp.mjs`, rows = Object.fromEntries(sets[i]);
        const want = { "Claude Code": ["claude", "mcp", "add", "--scope", "user", "--transport", "stdio", "willtoon", "--", "node", br, "--server", SRV],
          "Codex": ["codex", "mcp", "add", "willtoon", "--", "node", br, "--server", SRV],
          "Gemini CLI": ["gemini", "mcp", "add", "-s", "user", "willtoon", "node", br, "--", "--server", SRV] };
        for (const [k, w] of Object.entries(want)) { const a = argv(rows[k]); if (a === null || JSON.stringify(a) !== JSON.stringify(w)) bad.push(`${k} ${i}: ${JSON.stringify(a)}`); }
        const vs = argv(rows["VS Code · Copilot"]);
        let js = null; try { js = JSON.parse(vs[2]); } catch (e) { /* bad */ }
        if (!vs || vs.length !== 3 || vs[1] !== "--add-mcp" || !js || js.args[0] !== br) bad.push(`VS Code ${i}: ${JSON.stringify(vs)}`);
      });
      check(!bad.length && sets[2][0][1].includes(` node "/home/someone/My Apps/willtoon/mcp/willtoon_mcp.mjs" `) && sets[3][0][1].includes(" node /home/someone/plain/willtoon/mcp/willtoon_mcp.mjs "),
        `a folder holding $ \` " \\ ! ' ( ): bash reads every shown line back with the folder as it is; a plain folder stays plain, a space alone in double quotes ${JSON.stringify(bad.slice(0, 3))}`);
      const win = await ev(([fs, s]) => fs.map((f) => window.acCmds({ folder: f, server: s })[0][1]), [["C:\\Users\\a$b\\willtoon", "C:\\Users\\it's $x\\willtoon", "C:\\Program Files\\willtoon", "C:\\willtoon"], SRV]);
      check(win[0].includes(" node 'C:\\Users\\a$b\\willtoon\\mcp\\willtoon_mcp.mjs' ") && win[1].includes(" node 'C:\\Users\\it''s $x\\willtoon\\mcp\\willtoon_mcp.mjs' ")
        && win[2].includes(" node \"C:\\Program Files\\willtoon\\mcp\\willtoon_mcp.mjs\" ") && win[3].includes(" node C:\\willtoon\\mcp\\willtoon_mcp.mjs "),
        `a Windows folder: $ or \` in PowerShell's single quotes (' as ''), a space in double quotes, else plain ${JSON.stringify(win)}`);
    }
    check(await ev(() => !document.querySelector("#who-agent-set .ac-clip[role], #who-agent-set .ac-clip[tabindex], #who-agent-set .ac-clip[aria-expanded]")
      && [...document.querySelectorAll("#who-agent-set .ac-clip .ac-t")].every((t) => t.scrollHeight <= t.clientHeight + 1)),
      "desktop: every line to copy shows whole, nothing extra to tap");
    // the phone (design A "Copy first"): the same order, the sentence's full-width accent Copy first, the state after it,
    // 2-3-line previews that open when tapped, one full-width fold, each app's Copy on its name's row; nothing scrolls sideways
    for (const w of [390, 360]) {
      const o = await open({ w, folder: "/home/someone/My Apps/willtoon" });
      const ev2 = evq(o.page);
      await ev2(() => settingsOpen());
      await o.page.waitForTimeout(250);
      const r1 = await ev2(() => {
        const b = document.querySelector("#who-agent-set"), q = (x) => b.querySelector(x), R = (e) => e.getBoundingClientRect();
        const say = q("#who-ag-say"), main = q(".ac-main"), st = q(".who-ag-state"), clips = [...b.querySelectorAll(".ac-clip")];
        return { roles: clips.every((c) => c.getAttribute("role") === "button" && c.tabIndex === 0 && c.getAttribute("aria-expanded") === "false"),
          cut: say.querySelector(".ac-t").scrollHeight > say.querySelector(".ac-t").clientHeight + 1,
          lines: Math.round(say.querySelector(".ac-t").clientHeight / parseFloat(getComputedStyle(say.querySelector(".ac-t")).lineHeight)),
          mainW: Math.round(R(main).width), sayW: Math.round(R(say).width), mainH: Math.round(R(main).height), mainBg: getComputedStyle(main).backgroundColor,
          mainUnder: R(main).top >= R(say).bottom - 1, stAfter: R(st).top >= R(main).bottom - 1,
          sumH: Math.round(R(q(".ac-fold > summary")).height), over: document.documentElement.scrollWidth - innerWidth };
      });
      check(r1.roles && r1.cut && r1.lines === 3 && Math.abs(r1.mainW - r1.sayW) <= 2 && r1.mainH >= 48 && r1.mainBg === "rgb(194, 56, 31)"
        && r1.mainUnder && r1.stAfter && r1.sumH >= 48 && r1.over <= 0,
        `phone ${w} px: the sentence as a 3-line preview (a button, closed), its Copy full-width accent under it, the connection's state after them, the fold's row ≥ 48 px, no sideways scroll (${JSON.stringify(r1)})`);
      await o.page.click("#who-ag-say");
      await o.page.waitForTimeout(100);
      check(await ev2(() => { const c = document.querySelector("#who-ag-say"), t = c.querySelector(".ac-t"); return c.getAttribute("aria-expanded") === "true" && t.scrollHeight <= t.clientHeight + 1; }),
        `phone ${w} px: a tap on the preview shows the whole sentence (aria-expanded)`);
      await o.page.focus("#who-ag-say");
      await o.page.keyboard.press("Enter");
      check(await ev2(() => document.querySelector("#who-ag-say").getAttribute("aria-expanded") === "false"), `phone ${w} px: Enter closes it again`);
      await o.page.click("#who-agent-set .ac-fold > summary");
      await o.page.waitForTimeout(150);
      const r2 = await ev2(() => [...document.querySelectorAll("#who-agent-set .ac-cmd")].map((c) => {
        const R = (e) => e.getBoundingClientRect(), lab = R(c.querySelector(".ac-lab")), btn = R(c.querySelector("[data-ac-copy]")), code = R(c.querySelector("code"));
        return { row: Math.abs((lab.top + lab.bottom) / 2 - (btn.top + btn.bottom) / 2) < 8 && code.top >= btn.bottom - 1, h: Math.round(btn.height),
          two: Math.round(c.querySelector(".ac-t").clientHeight / parseFloat(getComputedStyle(c.querySelector(".ac-t")).lineHeight)) };
      }));
      const over2 = await ev2(() => document.documentElement.scrollWidth - innerWidth);
      check(r2.length === 6 && r2.every((x) => x.row && x.h >= 44 && x.two <= 2) && over2 <= 0,
        `phone ${w} px, the fold open: each app's Copy (≥ 44 px) on its name's row, its line below as a 2-line preview; no sideways scroll (${JSON.stringify(r2)})`);
      await o.ctx.close();
    }
    if (SHOTS) {   // the part for a review: light / dark, desktop / 390 / 360, the fold closed / open; a made-up folder
      for (const scheme of ["light", "dark"]) for (const w of [1400, 390, 360]) for (const open1 of [false, true]) {
        const o = await open({ w, folder: "/home/someone/My Apps/willtoon" });
        await o.page.emulateMedia({ colorScheme: scheme });
        await evq(o.page)(() => settingsOpen());
        await o.page.waitForTimeout(250);
        if (open1) { await o.page.click("#who-agent-set .ac-fold > summary"); await o.page.waitForTimeout(150); }
        const extra = await evq(o.page)(() => Math.max(0, ...[...document.querySelectorAll("#settings, #settings *")]
          .map((e) => e.scrollHeight - e.clientHeight).filter((d) => d > 0)));
        await o.page.setViewportSize({ width: w, height: 900 + extra + 8 });
        await o.page.waitForTimeout(200);
        await o.page.locator("#set-sec-agent").screenshot({ path: path.join(SHOTS, `settings_${scheme}_${w}_${open1 ? "open" : "closed"}.png`) });
        await o.ctx.close();
      }
    }
    // the top bar's "My AI Agent" button (web/agent_status.js) opens this section in the local app
    await ev(() => ovClose("settings", false));
    await sleep(150);
    check(await ev(() => !!document.querySelector("#agent-btn") && !document.querySelector("#agent-btn").hidden), "the local app shows the top bar's My AI Agent button");
    await page.click("#agent-btn");
    await sleep(300);
    check(await ev(() => !document.querySelector("#settings").hidden && !document.querySelector("#set-sec-agent").hidden && !document.querySelector("#who-agent-set").hidden),
      "its click opens ⚙ Settings with the Agent connection part");
    await ctx.close();

    // ============================================================ 3. a waiting project
    ({ ctx, page } = await open());
    ev = evq(page);
    await openProject(page, "zz-wait");
    check(await ev(() => !document.querySelector("#who-box").hidden), "a waiting project shows the who box");
    check(await ev(() => !document.querySelector("#tr-box")), "this build: no translator line on the project");
    check(await ev(() => /Waiting for translations/.test(document.querySelector("#mg-state").textContent)), "the head's state reads \"Waiting for translations\"");
    check(await ev(() => /🤖 7\/12/.test(document.querySelector("#mg-state").textContent) && /✍ 3\/5/.test(document.querySelector("#mg-state").textContent)),
      "the state line carries the counts (🤖 7/12 · ✍ 3/5)");
    check(await ev(() => /🤖 Waiting for your AI agent — 7 of 12 lines/.test(document.querySelector("#who-wait").textContent)
      && /✍ Your translation — 3 of 5 lines filled/.test(document.querySelector("#who-wait").textContent)),
      "the waiting lines: the agent's lettered of its lines, yours filled of yours");
    check(await ev(() => !!document.querySelector('#who-wait [data-who-act="copy"]') && !!document.querySelector("#who-wait .who-gone")),
      "Copy the request is offered, with the not-connected line while the agent is off");
    check(await ev(() => document.querySelector("#mg-resume").hidden), "▶ Continue is not offered (nothing to run)");
    check(await ev(() => /🤖 7\/12/.test(mgStatusLine(MG.jobs.find((j) => j.id === "zz-wait")))), "the list cover shows the same counts");
    await page.click('#who-wait [data-who-act="copy"]');
    await sleep(150);
    check(/Paste it into your AI agent app|Paste this into your AI agent app/.test(await toasts(page)), "Copy the request copies (or shows the words to copy)");
    // the grid, folded
    check(await ev(() => !!document.querySelector("#who-grid-box") && !document.querySelector("#who-grid-box").open), "the page grid is folded (later changes)");
    await page.click("#who-grid-box > summary");
    await sleep(100);
    check(await ev(() => document.querySelectorAll("#who-grid .who-tile").length === 4), "one tile per page");
    check(await marks(page) === "✓🤖🤖✍", `the marks: page 1 translated (locked ✓), 2-3 🤖, 4 ✍ (got ${await marks(page)})`);
    check(await ev(() => document.querySelector('#who-grid .who-tile[data-i="0"]').getAttribute("aria-disabled") === "true"), "the translated page is locked");
    check(await ev(() => document.querySelector("#who-save").disabled), "Save the choices waits for a change");
    check(await ev(() => !!document.querySelector('#who-grid .who-tile[data-i="0"] img')), "each tile shows its page");
    await page.click('#who-grid .who-tile[data-i="3"]');
    check(await marks(page) === "✓🤖🤖⚙", "agent off: ✍ → ⚙ (🤖 left out of the order)");
    check(await ev(() => !document.querySelector("#who-save").disabled && document.querySelector("#who-sum").textContent === "⚙ 2 · 🤖 2 · ✍ 0"),
      "a change: Save offered, the sum follows");
    await page.click('#who-grid .who-tile[data-i="0"]', { force: true });
    check(await marks(page) === "✓🤖🤖⚙" && /Already translated by this app/.test(await toasts(page)), "a click on the locked page changes nothing and says why");
    await page.click('[data-who-all="agent"]', { force: true });
    check(await marks(page) === "✓🤖🤖⚙" && await ev(() => document.querySelector('[data-who-all="agent"]').getAttribute("aria-disabled") === "true"),
      "All 🤖 is refused while no agent was ever seen");
    await page.click('[data-who-all="me"]');
    check(await marks(page) === "✓✍✍✍", "All ✍: every page but the locked one");
    await ev(() => window.__presSet({ connected: true, lastSeen: Date.now() }));
    await sleep(100);
    check(await ev(() => !document.querySelector("#who-wait .who-gone") && document.querySelector('[data-who-all="agent"]').getAttribute("aria-disabled") === "false"),
      "the agent connects: the not-connected line goes, All 🤖 offered (the grid kept its marks)");
    check(await marks(page) === "✓✍✍✍" && await ev(() => document.querySelector("#who-grid-box").open), "…the draft and the open grid survive the redraw");
    await page.click('#who-grid .who-tile[data-i="1"]');   // ✍ → ⚙
    await page.click('#who-grid .who-tile[data-i="3"]', { modifiers: ["Shift"] });
    check(await marks(page) === "✓⚙⚙⚙", "Shift + click gives the pages between the same mark");
    // keyboard: → moves, Space changes, Shift + Space fills from the last changed page
    await page.focus('#who-grid .who-tile[data-i="1"]');
    await page.keyboard.press("ArrowRight");
    check(await ev(() => document.activeElement?.dataset.i === "2"), "→ moves to the next tile");
    await page.keyboard.press("Space");
    check(await marks(page) === "✓⚙🤖⚙", "Space changes the mark (⚙ → 🤖)");
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("Shift+Space");
    await sleep(450);
    check(await marks(page) === "✓⚙🤖🤖", `Shift + Space fills from the last page (got ${await marks(page)})`);
    await page.keyboard.press("ArrowLeft");
    check(await ev(() => document.activeElement?.dataset.i === "2"), "← moves back");
    page.posts.length = 0;
    await page.click("#who-save");
    await wait(page, () => !!document.querySelector("#toast")?.textContent.includes("Saved"));
    const sent = page.posts.find((x) => x.path === "/api/projects/zz-wait/who");
    check(!!sent && JSON.stringify(sent.body) === JSON.stringify({ pages: { "002": "app", "004": "agent" } }),
      `Save sends only the changed pages (${JSON.stringify(sent?.body)})`);
    check(/Saved: 2 pages changed/.test(await toasts(page)), "…and says how many");

    // ============================================================ 4. the style note
    await openProject(page, "zz-wait");
    check(await ev(() => document.querySelector("#who-note-box").classList.contains("has") && document.querySelector("#who-pnote").value === "keep it casual"),
      "the project's note is shown (and marked as set)");
    await page.click("#who-note-box > summary");
    await page.fill("#who-pnote", "polite to the teacher");
    await ev(() => whoRender());
    check(await ev(() => document.querySelector("#who-pnote").value === "polite to the teacher" && document.querySelector("#who-note-box").open),
      "a redraw keeps the note being written and the open box");
    page.posts.length = 0;
    await page.click('[data-who-act="nsave"]');
    await wait(page, () => /Style note saved/.test(document.querySelector("#toast")?.textContent || ""));
    check(JSON.stringify(page.posts.find((x) => x.path.endsWith("/style_note"))?.body) === JSON.stringify({ style_note: "polite to the teacher" })
      && await ev(() => MG.job.options.style_note === "polite to the teacher"), "Save the note posts it and the project keeps it");
    await page.fill("#who-pnote", "   ");
    await page.click('[data-who-act="nsave"]');
    await wait(page, () => /Style note removed/.test(document.querySelector("#toast")?.textContent || ""));
    check(await ev(() => MG.job.options.style_note === "" && !document.querySelector("#who-note-box").classList.contains("has")), "an empty note removes it");

    // ============================================================ 4b. the Lines panel's counter (step 3)
    await page.click("#rd-edit"); await sleep(200);   // (✎ Edit mode: the counter in the lines column's head)
    const goPage = async (i) => { await ev((x) => { MG.page = x; mgRender(); }, i); await sleep(150); };
    const lnText = () => ev(() => { const el = document.querySelector("#who-ln"); return el && !el.hidden ? el.textContent : ""; });
    await goPage(3);
    check(await lnText() === "✍ 3 of 5 lines filled", `a ✍ page: the panel counts its lines (kept and unread lines left out) (got "${await lnText()}")`);
    await page.fill('#mg-units textarea[data-tr="4"]', "typed here");
    await sleep(100);
    check(await lnText() === "✍ 4 of 5 lines filled", "typing a line (not saved yet) moves the counter");
    await page.fill('#mg-units textarea[data-tr="4"]', "   ");
    await sleep(100);
    check(await lnText() === "✍ 3 of 5 lines filled", "only spaces do not count as filled");
    await page.fill('#mg-units textarea[data-tr="4"]', "typed again");
    await page.focus('#mg-units textarea[data-tr="5"]'); await sleep(100);   // (line 5 chosen: its row's tools show)
    await page.check('#mg-units input[data-keep="5"]');
    await sleep(100);
    check(await lnText() === "✍ 4 of 4 lines filled" && await ev(() => document.querySelector("#who-ln").classList.contains("all")),
      "a line kept as drawn leaves the count; all filled is marked");
    await ev(() => MG.dirty.clear());
    await goPage(1);
    check(await lnText() === "🤖 translated 5 · lettered 4 of 6", `a 🤖 page: translated and lettered (got "${await lnText()}")`);
    await goPage(0);
    check(await lnText() === "", "a page of this app: no counter");
    await ev(() => { MG.dirty.clear(); return edClose({ force: true }); });

    // ============================================================ 4c. Finish the rest (step 5)
    await openProject(page, "zz-wait");
    check(await ev(() => !!document.querySelector('#who-wait [data-who-act="finish"]')), "the agent owes pages: Finish the rest with this app is offered");
    let asked = "";
    page.once("dialog", (d) => { asked = d.message(); d.dismiss(); });
    page.posts.length = 0;
    await page.click('#who-wait [data-who-act="finish"]');
    await sleep(200);
    check(asked === "Let this app translate the 3 empty lines on 2 pages and letter the 2 translated lines still waiting for your AI agent's lettering? Lines already filled stay as they are.",
      `the confirm says both halves with the pages' counts ("${asked}")`);
    check(!page.posts.some((x) => x.path.endsWith("/finish")), "Cancel sends nothing");
    // one half only: every line translated, two still waiting for the agent's lettering
    await ev(() => { MG.job.pages[1].lines = { of: 6, filled: 6, lettered: 4 }; MG.job.pages[2].lines = { of: 6, filled: 6, lettered: 6 }; });
    page.once("dialog", (d) => { asked = d.message(); d.dismiss(); });
    await page.click('#who-wait [data-who-act="finish"]');
    await sleep(200);
    check(asked === "Let this app letter the 2 translated lines still waiting for your AI agent's lettering? Lines already filled stay as they are.",
      `…each half only when it has lines ("${asked}")`);
    await ev(() => { MG.job.pages[1].lines = { of: 6, filled: 5, lettered: 5 }; MG.job.pages[2].lines = { of: 6, filled: 6, lettered: 6 }; });
    page.once("dialog", (d) => { asked = d.message(); d.dismiss(); });
    await page.click('#who-wait [data-who-act="finish"]');
    await sleep(200);
    check(asked === "Let this app translate the 1 empty line on 1 page? Lines already filled stay as they are.", `…and one line, one page in the singular ("${asked}")`);
    page.once("dialog", (d) => d.accept());
    await page.click('#who-wait [data-who-act="finish"]');
    await wait(page, () => /finishing/i.test(document.querySelector("#toast")?.textContent || ""));
    const fin = page.posts.find((x) => x.path === "/api/projects/zz-wait/finish");
    check(!!fin && JSON.stringify(fin.body) === "{}", "OK posts finish with an empty body and says so");

    // ============================================================ 5. Mix before its start
    await ev(() => window.__presSet({ connected: false, lastSeen: 0 }));
    await openProject(page, "zz-mix");
    check(await ev(() => !!document.querySelector(".who-grid-box.open") && !document.querySelector("#who-grid-box")), "Mix before its start: the grid is open (not folded)");
    check(await ev(() => /Choose who translates each page/.test(document.querySelector("#who-wait").textContent)), "the waiting line asks to choose");
    check(await ev(() => document.querySelector("#who-save").textContent === "Start translating" && !document.querySelector("#who-save").disabled),
      "Start translating is offered at once");
    check(await marks(page) === "⚙⚙⚙", "undecided pages start as ⚙");
    check(await ev(() => /▦/.test(mgStatusLine(MG.jobs.find((j) => j.id === "zz-mix")))), "the list cover marks it ▦");
    await page.click('#who-grid .who-tile[data-i="1"]');
    page.posts.length = 0;
    await page.click("#who-save");
    await wait(page, () => /Started/.test(document.querySelector("#toast")?.textContent || ""));
    check(JSON.stringify(page.posts.find((x) => x.path === "/api/projects/zz-mix/who")?.body) === JSON.stringify({ pages: { "001": "app", "002": "me", "003": "app" } }),
      "Start translating sends every page's choice");
    // a plain project: only the style note
    await openProject(page, "zz-plain");
    check(await wait(page, () => !document.querySelector("#who-box").hidden && !document.querySelector("#who-grid") && !document.querySelector("#who-wait").textContent
      && !!document.querySelector("#who-note-box")), "a project of this app alone: only its style note (no grid, no waiting lines)");
    await ctx.close();

    // ============================================================ 6. the switches off ([agent] finish_rest / style_note = false)
    ({ ctx, page } = await open({ noFinish: true }));
    ev = evq(page);
    check(await ev(() => document.querySelector("#who-note-part").hidden && !("style_note" in mgFormOptions())), "style_note off: no note box in the form, none sent");
    await openProject(page, "zz-wait");
    check(await ev(() => !document.querySelector('#who-wait [data-who-act="finish"]') && !!document.querySelector('#who-wait [data-who-act="copy"]') && !document.querySelector("#who-note-box")),
      "finish_rest / style_note off: no Finish the rest, no note editor (Copy the request stays)");
    await ctx.close();

    // ============================================================ 6b. a server without features.who
    ({ ctx, page } = await open({ noWho: true }));
    ev = evq(page);
    check(await ev(() => document.querySelector("#who-form").hidden && !("who" in mgFormOptions()) && /→/.test(document.querySelector("#mg-go").textContent)),
      "no features.who: no choice, nothing sent, ▶ unchanged");
    await ev(() => settingsOpen());
    await sleep(150);
    check(await ev(() => document.querySelector("#who-set-row").hidden && !document.querySelector("#set-sec-agent").hidden && !document.querySelector("#who-agent-set").hidden),
      "…no Settings row; the local Agent connection part still shows (the top bar's button opens it in every local app)");
    await openProject(page, "zz-wait");
    check(await ev(() => document.querySelector("#who-box").hidden), "…no who box in a project");
    await ctx.close();

    // ============================================================ 7. a phone
    ({ ctx, page } = await open({ w: 360 }));
    ev = evq(page);
    const sizes = await ev(() => [...document.querySelectorAll("#who-form .who-opt")].map((l) => [Math.round(l.getBoundingClientRect().width), Math.round(l.getBoundingClientRect().height)]));
    check(sizes.length === 4 && sizes.every(([w, h]) => w >= 44 && h >= 44), `360 px: every choice is a 44 px target (${JSON.stringify(sizes)})`);
    check(await ev(() => document.scrollingElement.scrollWidth <= window.innerWidth + 1), "360 px: the form scrolls no sideways");
    await openProject(page, "zz-wait");
    await ev(() => { const d = document.querySelector("#who-grid-box"); if (d) { d.open = true; d.dispatchEvent(new Event("toggle")); } });
    await sleep(150);
    const tiles = await ev(() => [...document.querySelectorAll("#who-grid .who-tile")].map((b) => [Math.round(b.getBoundingClientRect().width), Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().top)]));
    check(tiles.length === 4 && tiles.every(([w, h]) => w >= 44 && h >= 44) && new Set(tiles.map((x) => x[2])).size === 1, `360 px: four tiles a row, each 44 px (${JSON.stringify(tiles)})`);
    check(await ev(() => document.scrollingElement.scrollWidth <= window.innerWidth + 1), "360 px: the project view scrolls no sideways");
    check(await ev(() => [...document.querySelectorAll("#who-box button, #who-form .who-name")].every((b) => b.scrollWidth <= b.clientWidth + 1)),
      "360 px: no word cut off in the box's buttons and the choices");
    await ctx.close();

    // ============================================================ 8. the words
    const src = fs.readFileSync(path.join(WEB, "who.js"), "utf8");
    const words = fs.readFileSync(path.join(WEB, "who_i18n.js"), "utf8");
    const en = new Function(words.replace(/\bconst WHO_I18N\b/, "var WHO_I18N").replace(/function whoI18nJoin[\s\S]*$/, "") + "; return WHO_I18N.en;")();
    const used = new Set([...src.matchAll(/\btn?\("((?:who|state)\.[A-Za-z.]*[A-Za-z])"\s*[,)]/g)].map((m) => m[1]));
    for (const m of WHO_FEAT.modes) { used.add("who." + m); used.add("who.hint." + m); }
    ["who.goAgent", "who.goMe", "who.goMix", "who.allApp", "who.allAgent", "who.allMe", "who.start", "who.save", "who.saved.one", "state.awaiting"].forEach((k) => used.add(k));
    const missing = [...used].filter((k) => !(k in en));
    check(!missing.length, `every key who.js uses has English words (${used.size} keys${missing.length ? "; missing " + missing.join(", ") : ""})`);
    check(!Object.values(en).some((v) => /chapter/i.test(v)), "no word says \"chapter\" (the name is project)");
    check(!errors.length, `no page errors (${errors.slice(0, 3).join(" | ")})`);
  } catch (e) {
    fails.push("crash: " + (e.stack || e.message));
    log("CRASH", e.stack || e.message);
  } finally {
    await browser.close();
  }
  log(`${pass} passed, ${fails.length} failed`);
  if (fails.length) { fails.forEach((f) => log("  -", f)); process.exit(1); }
})();

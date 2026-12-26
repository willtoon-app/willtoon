// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of ⚙ Settings against the local app (tests/e2e/stand_in_server.py: the real server, its real GET /api/info
// and its real stored settings; no model, no GPU), English page:
// - every language's letter-size list holds the steps, the language's own usual size (de 0.85, fr 0.88, id 0.92, pl 0.87,
//   vi 0.92 …) labelled "(usual)" and the stored value (also one between the steps), sorted, the stored one shown;
// - Settings opened and saved without touching anything: every stored setting stays as it was (each size the usual, the
//   one stored between the steps kept);
// - the From → Into pair: a changed half says "changed" (its legend and its entry in the list), "Back to the usual"
//   restores the usual and keeps the focus in the pair, the "Changed from the usual" line opens the half it names, a
//   change of the page's language keeps the open choices;
// - the layout: no link bar under the title "Settings"; on a desktop every control in a column of at most 300 px; at
//   390 px every control under its label, the dialog without sideways scrolling, every list box and button 44 px high.
// No page error.
// Usage: node tests/ui_settings.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app)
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
const J = (o) => JSON.stringify(o);
const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
const BETWEEN = 0.95;   // a stored size between the steps (as another page or device may have saved; the server keeps 2 decimals)

(async () => {
  const browser = await chromium.launch();
  let local = null;
  const errors = [];
  try {
    const py = appPython();
    if (!py) { skip("the local app (no Python 3.11+ with aiohttp and Pillow found; set TRANSAPP_PYTHON)"); return; }
    const port = await freePort();
    local = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", scratchDir("ui_settings_"), "--port", String(port), "--delay", "0.2"],
      { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
    local.stdout.on("data", () => {}); local.stderr.on("data", (d) => { if (process.env.UI_SETTINGS_VERBOSE) process.stderr.write("[local] " + d); });
    const BASE = `http://127.0.0.1:${port}`;
    for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    const INFO = await (await fetch(BASE + "/api/info")).json();
    const getSet = async () => (await fetch(BASE + "/api/settings")).json();
    const TG = Object.keys(INFO.langs).filter((c) => INFO.langs[c].target);
    const usual = (c) => INFO.langs[c].target.size_factor ?? 1;
    const odd = TG.filter((c) => ![0.7, 0.8, 0.9, 1, 1.1, 1.2, 1.3].includes(usual(c)));
    check(odd.length >= 3, `the server has languages whose usual size is between the steps (${odd.map((c) => c + " " + usual(c)).join(", ")})`);
    const put = await fetch(BASE + "/api/settings", { method: "PUT", headers: { "content-type": "application/json" }, body: J({ targets: { de: { size: BETWEEN } } }) });
    check(put.ok, `a German size between the steps stored first (${BETWEEN})`);
    const before = await getSet();

    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: "en-US" });
    await ctx.addInitScript(() => { try { localStorage.setItem("transapp_ui_lang", "en"); } catch (e) { /* (none) */ } });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (d) => d.accept());
    const said = [];
    page.on("console", (m) => { if (m.type() === "error") said.push(m.text().slice(0, 200)); });
    page.on("requestfailed", (r) => said.push("failed " + r.url().slice(0, 120)));
    page.on("response", (r) => { if (r.status() >= 400) said.push(r.status() + " " + r.url().slice(0, 120)); });
    await page.goto(BASE + "/");
    const up = await page.waitForFunction(() => typeof APP !== "undefined" && APP.started && APP.info && typeof settingsOpen === "function", null, { timeout: 20000 }).then(() => true, () => false);
    if (!up) throw new Error("the page did not start: " + J(await page.evaluate(() => ({ app: typeof APP !== "undefined" && { started: APP.started, info: !!APP.info }, title: document.title, body: document.body.className }))) + " " + J(said.slice(0, 8)));
    const ev = (f, a) => page.evaluate(f, a);
    await page.click("#btn-settings");
    await page.waitForFunction(() => !document.querySelector("#settings").hidden);

    // ---- the title, no link bar
    check(await ev(() => document.querySelector("#set-h2").textContent === t("top.settings") && t("top.settings") === "Settings"
      && !document.querySelector("#settings nav, #settings .set-nav, #settings [data-set-jump]")),
      "the dialog is titled Settings (the top bar's word), no link bar under it");

    // ---- each language's size list
    const sizes = [];
    for (const c of TG) {
      await page.selectOption("#set-into", c);
      sizes.push(await ev(([x, u, stored]) => {
        const s = document.querySelector(`#set-body .set-lang[data-lang="${x}"] [data-set="size"]`);
        const v = [...s.options].map((o) => +o.value), lab = [...s.options].filter((o) => o.textContent.includes("(usual)")).map((o) => +o.value);
        return { c: x, sorted: v.every((n, i) => !i || v[i - 1] < n), hasUsual: v.includes(u), lab, shown: +s.value, stored };
      }, [c, usual(c), before.targets[c].size]));
    }
    const badSizes = sizes.filter((r) => !r.sorted || !r.hasUsual || r.lab.length !== 1 || r.lab[0] !== usual(r.c) || r.shown !== r.stored);
    check(sizes.length === TG.length && !badSizes.length,
      `every language's size list: sorted, its usual size in it labelled "(usual)" once, the stored size shown (${sizes.length} languages) ${J(badSizes)}`);
    const de = sizes.find((r) => r.c === "de");
    check(de && de.shown === BETWEEN && de.lab[0] === usual("de"), `German: the stored ${BETWEEN} shown, the usual ${usual("de")} still in the list as "(usual)"`);

    // ---- Save without touching anything: nothing stored changes
    await page.selectOption("#set-into", "en");   // (moving between languages is looking, not changing)
    await page.click("#set-save"); await sleep(500);
    const after = await getSet();
    const same = JSON.stringify(after) === JSON.stringify(before);
    const sz = TG.map((c) => [c, after.targets[c].size]);
    check(same, `Save without touching anything: every stored setting stays as it was ${same ? "" : J({ before: before.targets, after: after.targets })}`);
    check(sz.every(([c, v]) => v === (c === "de" ? BETWEEN : usual(c))),
      `every stored size is the usual one (${odd.map((c) => c + " " + after.targets[c].size).join(", ")}), German's ${BETWEEN} kept`);

    // ---- the pair: "changed", Back to the usual, the changed line
    await page.click("#btn-settings"); await page.waitForFunction(() => !document.querySelector("#settings").hidden);
    await page.selectOption("#set-into", "en");
    const capsBefore = await ev(() => document.querySelector('#set-body .set-lang[data-lang="en"] [data-set="caps"]').checked);
    await page.click('#set-body .set-lang[data-lang="en"] [data-set="caps"]');
    const chg = await ev(() => ({ tag: document.querySelector('#set-body .set-lang[data-lang="en"] legend .set-tag')?.textContent || "",
      opt: document.querySelector('#set-into option[value="en"]').textContent, line: !document.querySelector("#set-chg").hidden,
      links: [...document.querySelectorAll("#set-chg [data-set-go]")].map((b) => b.dataset.setGo + ":" + b.dataset.lang).join(","),
      back: !!document.querySelector('#set-body [data-set-usual="tgt"]'), focus: document.activeElement?.dataset?.set || "" }));
    check(chg.tag === "changed" && chg.opt.endsWith("— changed") && chg.line && chg.links.includes("tgt:en") && chg.links.includes("tgt:de") && chg.back && chg.focus === "caps",
      `a change in the Into half: "changed" in its legend and its list entry, the changed line names it (and German), Back to the usual offered, the focus stays ${J(chg)}`);
    // the page's language changes: the open choice is kept
    await ev(() => setUiLang("ko")); await sleep(300);
    const kept = await ev(() => document.querySelector('#set-body .set-lang[data-lang="en"] [data-set="caps"]').checked);
    await ev(() => setUiLang("en")); await sleep(300);
    check(kept === !capsBefore, "the page's language changes while Settings is open: the unsaved choice stays");
    await page.click('#set-body [data-set-usual="tgt"]');
    const back = await ev(() => ({ caps: document.querySelector('#set-body .set-lang[data-lang="en"] [data-set="caps"]').checked,
      tag: !!document.querySelector('#set-body legend .set-tag'), focus: document.activeElement?.id, links: [...document.querySelectorAll("#set-chg [data-set-go]")].map((b) => b.dataset.lang).join(",") }));
    check(back.caps === capsBefore && !back.tag && back.focus === "set-into" && back.links === "de",
      `Back to the usual: the half as usual again, no "changed", the focus on the Into list, the line names only German ${J(back)}`);
    await page.click('#set-chg [data-set-go="tgt"][data-lang="de"]');
    check(await ev(() => document.querySelector("#set-into").value === "de" && document.activeElement?.id === "set-into" && !!document.querySelector('#set-body .set-lang[data-lang="de"]')),
      "a language in the changed line opens its half (German), the focus on the Into list");
    await page.selectOption("#set-from", "ko");
    check(await ev(() => !!document.querySelector('#set-read .set-src[data-lang="ko"] [data-src="rtl"]') && document.querySelector("#set-read legend").textContent.includes("Korean")),
      "the From list opens that language's reading direction");

    // ---- layout: desktop, the control column; phone, controls under their labels, 44 px, no sideways scroll
    // (the who row: web/who.js draws its label and list box inside one box that spans the row; its list box is measured)
    const desk = await ev(() => [...document.querySelectorAll("#settings .set-row:not([hidden]):not(.set-who) > :not(.set-k), #settings #set-who")].filter((e) => e.getClientRects().length)
      .filter((e) => e.getBoundingClientRect().width > 300.5).map((e) => `${e.parentElement.id || e.parentElement.className} > ${e.id || e.className || e.tagName} ${Math.round(e.getBoundingClientRect().width)}`));
    check(!desk.length, `desktop: every control in a column of at most 300 px ${J(desk)}`);
    await page.setViewportSize({ width: 390, height: 844 }); await sleep(300);
    const ph = await ev(() => {
      const box = document.querySelector("#settings .set-box"), out = { scroll: box.scrollWidth - box.clientWidth, side: [], small: [] };
      for (const row of document.querySelectorAll("#settings .set-row:not([hidden])")) {
        const k = row.querySelector(":scope > .set-k"), v = row.querySelector(":scope > :not(.set-k)");
        if (k && v && v.getClientRects().length && v.getBoundingClientRect().top < k.getBoundingClientRect().bottom - 1) out.side.push(row.id || row.className);
      }
      for (const e of box.querySelectorAll("select, button")) {
        if (e.getClientRects().length && e.getBoundingClientRect().height < 43.5) out.small.push((e.id || e.className) + " " + Math.round(e.getBoundingClientRect().height));
      }
      return out;
    });
    check(ph.scroll <= 0 && !ph.side.length && !ph.small.length, `390 px: no sideways scroll, every control under its label, every list box and button 44 px high ${J(ph)}`);
    // 360 px in each of the 15 page languages: the head's title whole and clear of Save / Close ("Einstellungen" was cut
    // by them), and each light / dark choice on one line ("Dem System folgen" took three beside a half-empty "Hell")
    await page.setViewportSize({ width: 360, height: 780 }); await sleep(200);
    const codes = await ev(() => [...document.querySelectorAll("#set-ui-lang option")].map((o) => o.value).filter((v) => v !== "auto"));
    const head = [];
    for (const code of codes) {
      await page.selectOption("#set-ui-lang", code);
      await page.waitForFunction((c) => document.documentElement.lang === c && !I18N_WAS && document.querySelector("#set-h2").textContent === t("top.settings"), code, { timeout: 8000 }).catch(() => {});
      await sleep(150);
      head.push(await ev((c) => {
        const h = document.querySelector("#set-h2"), R = (e) => e.getBoundingClientRect(), hr = R(h);
        const clear = ["#set-save", "#set-close"].every((s) => { const b = R(document.querySelector(s)); return b.left >= hr.right - 1 || b.top >= hr.bottom - 1; });
        const lines = [...document.querySelectorAll("#set-theme button")].map((b) => { const r = document.createRange(); r.selectNodeContents(b);
          return new Set([...r.getClientRects()].filter((x) => x.width > 0).map((x) => Math.round(x.top))).size; });
        return { c, lang: document.documentElement.lang, whole: h.scrollWidth <= h.clientWidth + 1, clear, lines, close: R(document.querySelector("#set-close")).height };
      }, code));
    }
    const badHead = head.filter((x) => x.lang !== x.c || !x.whole || !x.clear || x.lines.some((n) => n > 1) || x.close < 43.5);
    check(codes.length === 15 && !badHead.length, `360 px, all ${codes.length} page languages: the title whole and clear of Save / Close (44 px), each light / dark choice on one line ${J(badHead)}`);
    await ctx.close();
    check(errors.length === 0, "no page error " + J(errors.slice(0, 5)));
  } catch (e) {
    fails.push("exception: " + (e.stack || e.message).split("\n").slice(0, 3).join(" | ") + (errors.length ? " — page errors: " + J(errors.slice(0, 3)) : ""));
    log("FAIL: exception", e.stack || e.message);
  } finally {
    await browser.close().catch(() => {});
    if (local) local.kill();
  }
  for (const f of fails) log("  failed:", f);
  log(`${pass} / ${pass + fails.length} passed${skips.length ? `, ${skips.length} skipped` : ""}`);
  process.exit(fails.length ? 1 : 0);
})();

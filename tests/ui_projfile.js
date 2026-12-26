// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the project file (.willtoon) on your own PC (web/projfile.js; docs/CONTRACT.md §2.9): the real server
// (tests/e2e/stand_in_server.py --project-file: the stand-in worker and translator model; no model, no graphics card), a
// project made through the page, saved from its ⋯ menu, dropped where pages are added, and saved again: the same bytes.
// Then: a renamed file, a comic archive that only has the ending, a project file and a picture dropped together, cut off /
// damaged / newer / empty files, a name with every kind of letter, saving refused while the project runs, phone sizes, the
// switch off. What the file holds is checked in tests/test_projfile.py.
// Usage: node tests/ui_projfile.js [chromium|firefox|webkit]      (Playwright from ~/node_modules; TRANSAPP_PYTHON = a
// Python with the app's packages; UI_PROJFILE_SHOTS=<folder> saves screenshots)
const fs = require("fs");
const os = require("os");
const net = require("net");
const path = require("path");
const crypto = require("crypto");
const { spawn, spawnSync } = require("child_process");
const playwright = require(path.join(process.env.HOME, "node_modules", "playwright"));
const REPO = path.join(__dirname, "..");
const KIND = process.argv[2] || "chromium", SHOTS = process.env.UI_PROJFILE_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const J = (o) => JSON.stringify(o);
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");
const freePort = () => new Promise((ok) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
function appPython() {
  const cands = [process.env.TRANSAPP_PYTHON, path.join(REPO, ".venv", "bin", "python"), "python3.13", "python3.12", "python3.11", "python3"].filter(Boolean);
  return cands.find((c) => spawnSync(c, ["-c", "import tomllib, aiohttp, PIL"], { stdio: "ignore" }).status === 0) || null;
}
// this run's data folder: removed when the run passes
const base = process.env.TRANSAPP_TEST_TMP || os.tmpdir();
fs.mkdirSync(base, { recursive: true });
const DATA = fs.mkdtempSync(path.join(base, "ui_projfile_"));
process.on("exit", (code) => { if (code === 0 && process.env.TRANSAPP_KEEP_TMP !== "1") { try { fs.rmSync(DATA, { recursive: true, force: true, maxRetries: 5 }); } catch (e) { /* left */ } } });

(async () => {
  const { makePage, crc32 } = await import(path.join(REPO, "tests", "e2e", "png.mjs"));
  const py = appPython();
  if (!py) { log("SKIP: no Python 3.11+ with aiohttp and Pillow (set TRANSAPP_PYTHON)"); return; }
  const port = await freePort(), BASE = `http://127.0.0.1:${port}`;
  // (the form asks for these two before it starts anything; the stand-in worker reads neither)
  for (const f of ["koharu-layout-highres/model.safetensors", "lama/anime-manga-big-lama.pt"]) {
    fs.mkdirSync(path.dirname(path.join(DATA, "models", f)), { recursive: true });
    fs.writeFileSync(path.join(DATA, "models", f), "");
  }
  const local = spawn(py, [path.join(REPO, "tests", "e2e", "stand_in_server.py"), "--data", DATA, "--port", String(port), "--delay", "0.3", "--project-file"],
    { cwd: REPO, stdio: ["ignore", "pipe", "pipe"] });
  let err = ""; local.stdout.on("data", () => {}); local.stderr.on("data", (d) => { err += d; });
  const browser = await playwright[KIND].launch();
  const errors = [];
  let page = null;
  const shot = async (n) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `own_${KIND}_${n}.png`) }); };
  try {
    for (let k = 0; k < 150; k++) { try { const r = await fetch(BASE + "/api/info"); if (r.ok) break; } catch (e) { /* not up yet */ } await sleep(200); }
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 950 }, locale: "en-US", acceptDownloads: true });
    page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (d) => d.accept().catch(() => {}));
    const ev = (f, a) => page.evaluate(f, a);
    const until = (f, a, ms = 30000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
    const say = (k, o) => ev(([a, b]) => t("pf." + a, b), [k, o]);
    const toasts = () => ev(() => document.querySelector("#toast").innerText.replace(/\s+/g, " "));
    const wipe = () => ev(() => { document.querySelector("#toast").innerHTML = ""; });
    const jobs = () => ev(async () => (await api("/api/projects")).jobs.length);
    const form = async () => { if (!(await page.isVisible("#mg-go"))) await page.click('header a[href="#manga"]'); };
    const put = (files) => page.setInputFiles("#mg-file", files.map(([name, buffer, mimeType]) => ({ name, buffer, mimeType: mimeType || "application/octet-stream" })));
    // files where pages are added -> the id of the project that opened, "" = none
    const open = async (files) => {
      await form(); await wipe();
      const before = await ev(() => MG.job?.id || "");
      await put(files);
      await until(() => PF.opening, null, 1500); await until(() => !PF.opening);
      await sleep(100);
      const now = await ev(() => MG.job?.id || "");
      return now !== before ? now : "";
    };
    const save = async () => {
      await wipe();
      const got = page.waitForEvent("download", { timeout: 20000 }).catch(() => null);
      await page.click("#rd-more"); await page.click("#mg-save-file");
      const d = await got; await until(() => !PF.saving);
      if (!d) throw new Error("nothing was saved: " + await toasts());
      return { name: d.suggestedFilename(), data: fs.readFileSync(await d.path()) };
    };
    await page.goto(BASE + "/");
    await page.waitForFunction(() => typeof MG !== "undefined" && MG.ready && !!APP.info, null, { timeout: 20000 });
    check(await ev(() => pfOn() && document.querySelector("#mg-save-file").hidden), "the switch is on; without an open project there is nothing to save");
    // ---- where pages are added: the words speak of the file, in every kind of language, and fit
    const place = () => ev(() => { const d = document.querySelector("#mg-drop"); d.scrollIntoView({ block: "center" }); const q = d.getBoundingClientRect();
      return { seen: q.width > 0 && q.top >= 0 && q.bottom <= innerHeight && q.left >= 0 && q.right <= innerWidth + 0.5, is: d.textContent, on: t("pf.drop"), off: t("form.drop"), cut: d.scrollWidth > d.clientWidth + 1 || d.scrollHeight > d.clientHeight + 1 }; });
    for (const l of ["ko", "de", "ja", "en"]) {
      await ev((c) => setUiLang(c), l);
      await until((c) => uiLang() === c && !I18N_WAS && document.querySelector("#mg-drop").textContent === t("pf.drop") && (c === "en" || t("pf.drop") !== I18N.en["pf.drop"]), l, 8000);
      for (const [w, h] of [[320, 568], [1400, 950]]) {
        await page.setViewportSize({ width: w, height: h }); await sleep(120);
        if (!(await page.isVisible("#mg-drop"))) { await page.click('a[href="#manga"]:visible'); await sleep(200); }
        const p = await place();
        check(p.seen && p.is === p.on && p.on !== p.off && p.is.includes(".willtoon") && !p.cut, `where pages are added (${l}, ${w} px): "${p.is.slice(-70)}"`);
        await shot(`drop_${l}_${w}`);
      }
    }

    // ---- a project made through the page; while it runs it cannot be saved
    const PIC = [1, 2, 3].map((n) => makePage(400, 560, [236, 232, 220], n));
    await put([["a.png", PIC[0], "image/png"], ["b.png", PIC[1], "image/png"]]);
    await until(() => MG.files.length === 2, null, 5000);
    await page.click("#mg-go");
    await until(() => MG.job && mgJobActive(MG.job));
    const run = await ev(() => { const b = document.querySelector("#mg-save-file"); return { hidden: b.hidden, off: b.disabled, title: b.title }; });
    check(!run.hidden && run.off && run.title === await say("running"), `while the project runs the item is there, off, and says why (${J(run)})`);
    await until(() => MG.job.state === "done");
    const id = await ev(() => MG.job.id);
    await ev(async (i) => { await postJSON(`/api/projects/${i}/rename`, { title: "가나다 / 話 🐈: a <b> name" }); await mgLoad(); await mgOpen(i, MG.job?.id === i); }, id);
    await ev(async (i) => { const p = MG.job.pages[0], u = p.units[0]; await postJSON(`/api/projects/${i}/edit`, { page: p.name, units: [{ id: u.id, tr: "made-up line" }] }); await mgOpen(i, MG.job?.id === i); }, id);
    await until(() => MG.job.state === "done" && MG.job.pages[0].units[0].tr === "made-up line");

    // ---- saved, dropped, saved again
    const one = await save();
    check(one.name.endsWith(".willtoon") && !/[\\/:*?"<>|]/.test(one.name) && one.name.includes("가나다"), `saved from the ⋯ menu as ${one.name} (${one.data.length} bytes)`);
    check(one.data.subarray(30, 43).toString() === "manifest.json", "the file begins with its list");
    const n0 = await jobs();
    const second = await open([[one.name, one.data]]);
    const words = await toasts();
    check(!!second && second !== id && await jobs() === n0 + 1 && words.includes(await say("opened")), `dropped where pages are added, it opens at once as a new project (${words})`);
    const same = await ev(() => ({ title: MG.job.title, state: MG.job.state, pages: MG.job.pages.length, tr: MG.job.pages[0].units[0].tr, form: MG.files.length }));
    check(same.title === "가나다 / 話 🐈: a <b> name" && same.state === "done" && same.pages === 2 && same.tr === "made-up line" && same.form === 0, `its name, pages and lines are there, the form is left as it was (${J(same)})`);
    check(await until(() => { const im = document.querySelector("#mg-stage img"); return im && im.complete && im.naturalWidth > 10; }, null, 8000), "its pages show");
    await shot("opened");
    const two = await save();
    check(sha(two.data) === sha(one.data), "saved again: the same bytes");
    // 🖌 a save while the signs are still being improved says so, as a download does (web/signs_later.js)
    const plain = await toasts(), still = await ev(() => t("prog.signs").replace(/\s+/g, " "));
    await ev(() => { window.realLater = window.signsLater; window.signsLater = { works: (j) => !!j && j.id === MG.job.id }; });
    await save();
    const told = await toasts();
    await ev(() => { window.signsLater = window.realLater; });
    check(!plain.includes(still) && told.split(still).length === 2, `saved while its signs are still being improved: said once; else nothing (${told})`);
    const steps = await ev(async () => (await api(`/api/projects/${MG.job.id}/history/${MG.job.pages[0].name}`)));
    check(steps.steps.length === 1 && steps.cursor === 1, `the undo step came along (${J({ n: steps.steps.length, cursor: steps.cursor })})`);
    await ev(() => edOpen({ quiet: true }));
    if (!(await until(() => edOn() && HI.st?.can_undo, null, 8000))) throw new Error("Edit mode or its ↶ is not there: " + await ev(() => JSON.stringify([edOn(), HI.st, OV.open])));
    const line = (want) => until(([i, w]) => MG.job.id === i && MG.job.state === "done" && !HI.busy && (MG.job.pages[0].units[0].tr === "made-up line") === w, [second, want], 10000);
    await page.keyboard.press("Control+z");
    check(await line(false), "↶ in the opened project takes the last change back");
    await page.keyboard.press("Control+y");
    check(await line(true), "↷ brings it again");
    await ev(() => edClose({ force: true }));

    // ---- other names, other company
    const n1 = await jobs();
    check(!!await open([["renamed.zip", one.data, "application/zip"]]) && await jobs() === n1 + 1, "renamed to .zip: known by what it holds");
    check(!!await open([["pages.willtoon", one.data], ["c.png", PIC[2], "image/png"]]) && await jobs() === n1 + 2 && await ev(() => MG.files.length === 1), "a project file and a picture together: the project opens, the picture waits in the form");
    await ev(() => { MG.files = []; mgRenderFiles(); });

    // ---- refused, each with its sentence, and nothing stays
    const zipOf = (name, body) => {   // one stored entry
      const n = Buffer.from(name), h = Buffer.alloc(30), c = Buffer.alloc(46), e = Buffer.alloc(22), crc = crc32(body) >>> 0;
      h.writeUInt32LE(0x04034b50, 0); h.writeUInt16LE(20, 4); h.writeUInt32LE(crc, 14); h.writeUInt32LE(body.length, 18); h.writeUInt32LE(body.length, 22); h.writeUInt16LE(n.length, 26);
      c.writeUInt32LE(0x02014b50, 0); c.writeUInt16LE(20, 4); c.writeUInt16LE(20, 6); c.writeUInt32LE(crc, 16); c.writeUInt32LE(body.length, 20); c.writeUInt32LE(body.length, 24); c.writeUInt16LE(n.length, 28);
      e.writeUInt32LE(0x06054b50, 0); e.writeUInt16LE(1, 8); e.writeUInt16LE(1, 10); e.writeUInt32LE(46 + n.length, 12); e.writeUInt32LE(30 + n.length + body.length, 16);
      return Buffer.concat([h, n, body, c, n, e]);
    };
    const flip = Buffer.from(one.data); flip[flip.length >> 1] ^= 1;
    const newer = zipOf("manifest.json", Buffer.from(J({ willtoon: "project", format: 2, app: "9.0.0", src: "ja", dst: "ko", strip: false, pages: ["001"], files: [] })));
    const n2 = await jobs(), projects = () => fs.readdirSync(path.join(DATA, "data"), { recursive: true }).filter((f) => /opening-/.test(String(f)));
    const no = async (what, name, data, words2) => {
      const got = await open([[name, data]]), said = await toasts();
      check(!got && await jobs() === n2 && words2.every((w) => said.includes(w)), `refused: ${what} (${said})`);
    };
    await no("cut off", "cut.willtoon", one.data.subarray(0, one.data.length * 2 / 3 | 0), ["cut.willtoon was not opened"]);
    await no("one byte changed", "byte.willtoon", flip, ["byte.willtoon was not opened"]);
    await no("a newer format", "newer.willtoon", newer, ["newer.willtoon was not opened", "newer"]);
    await no("empty", "empty.willtoon", Buffer.alloc(0), [await say("badKind", { name: "empty.willtoon" })]);
    await no("a comic archive with the file's ending", "comic.willtoon", zipOf("001.png", PIC[0]), [await say("badKind", { name: "comic.willtoon" })]);
    await no("a picture's bytes with the file's ending", "picture.willtoon", PIC[0], [await say("badKind", { name: "picture.willtoon" })]);
    check(!projects().length, "no half-opened project is left on the disk");
    await form(); await put([["comic.cbz", zipOf("001.png", PIC[0])]]);
    check(await until(() => MG.files.length === 1, null, 5000) && await jobs() === n2, "a comic archive still goes to the form as before");
    await ev(() => { MG.files = []; mgRenderFiles(); });

    // ---- the server away while saving
    await ev((i) => mgOpen(i, MG.job?.id === i), id); await wipe();
    await ctx.route("**/download?*", (r) => r.abort());
    await page.click("#rd-more"); await page.click("#mg-save-file"); await until(() => !PF.saving);
    const own = async (what) => { const s = await toasts(); check(s.includes("The project was not saved") && s.includes(await ev(() => t("toast.netFail"))) && !/fetch|network/i.test(s), `${what}: said so in the page's words (${s})`); };
    await own("the connection lost while saving");
    await ctx.unroute("**/download?*"); await wipe();
    await ev(() => { const f = window.fetch; window.__fetch = f; window.fetch = (u, o) => (String(u).includes("/download?") ? Promise.resolve(new Response(new ReadableStream({ start: (c) => c.error(new TypeError("network error")) }))) : f(u, o)); });
    await page.click("#rd-more"); await page.click("#mg-save-file"); await until(() => !PF.saving);
    await own("... and in the middle of the file");
    await ev(() => { window.fetch = window.__fetch; }); await wipe();

    // ---- a change typed but not applied is in no file of the project yet: said, with its page, instead of a file without it
    {
      let files = 0; const seen = () => { files++; }; page.on("download", seen);
      const box = page.locator("#mg-units textarea[data-tr]").first();
      await ev(() => { if (!ED.open) edOpen({ quiet: true }); }); await until(() => ED.open);
      const was = await box.inputValue(); await box.fill("typed, not applied"); await wipe();
      await ev(() => document.querySelector("#mg-save-file").click()); await sleep(1500); await until(() => !PF.saving);
      const said = await toasts(), want = await ev(() => mkT("app.unsaved", { pages: String(MG.page + 1) }).replace(/\s+/g, " "));
      check(!files && said.includes(want) && await box.inputValue() === "typed, not applied", `changes not applied: nothing is saved without them, the page is named, the text stays (${files} files, "${said}")`);
      await box.fill(was); await until(() => !MG.dirty.size, null, 5000); await wipe();
      await ev(() => document.querySelector("#mg-save-file").click()); for (let i = 0; i < 100 && !files; i++) await sleep(100);
      check(files === 1, `... typed back: it is saved (${files} files, "${await toasts()}")`);
      page.off("download", seen); await until(() => !PF.saving); await ev(() => edClose({ force: true })); await until(() => !ED.open); await wipe();
    }

    // ---- phone sizes
    for (const [w, h] of [[320, 568], [390, 844], [844, 390]]) {
      await page.setViewportSize({ width: w, height: h }); await sleep(200);
      // (the button in sight first, as for a person: the menu closes when its button is off the screen)
      await ev(() => { const b = document.querySelector("#rd-more"); if (document.querySelector("#rd-menu").hidden) { b.scrollIntoView({ block: "center" }); b.click(); } }); await sleep(200);
      const box = await ev(() => { const b = document.querySelector("#mg-save-file"); b.scrollIntoView({ block: "nearest" }); const q = b.getBoundingClientRect();
        return { in: q.width > 0 && q.left >= 0 && q.right <= innerWidth + 0.5 && q.top >= 0 && q.bottom <= innerHeight + 0.5, h: Math.round(q.height), cut: b.scrollWidth > b.clientWidth + 1 }; });
      check(box.in && !box.cut && box.h >= 36, `the menu item at ${w} x ${h}: whole, not cut, easy to tap (${J(box)})`);
      await shot(`menu_${w}x${h}`);
      await page.keyboard.press("Escape");
    }
    await page.setViewportSize({ width: 1400, height: 950 });

    // ---- the switch off: nothing of it shows, the file is an unknown file as before
    await ev(() => { APP.info.exports = APP.info.exports.filter((x) => x !== "project"); mgRenderHead(); });
    check(await ev(() => document.querySelector("#mg-save-file").hidden && !pfTake([new File([new Uint8Array(4)], "x.willtoon")])), "the switch off: no menu item, no opening");
    await ev(() => pfPlaces());
    const was = await place();
    check(was.is === was.off && !was.is.includes(".willtoon"), "... and today's words where pages are added");
    check(!errors.length, "no page error" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  } catch (e) {
    fails.push("crashed: " + (e && e.stack || e));
    log("CRASH", e && e.stack || e, err.slice(-1500));
    if (page) await shot("crash").catch(() => {});
  } finally {
    await browser.close().catch(() => {});
    local.kill();
  }
  log(`${pass}/${pass + fails.length} passed`);
  for (const f of fails) log("  failed:", f);
  process.exit(fails.length ? 1 : 0);
})();

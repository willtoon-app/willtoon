// SPDX-License-Identifier: AGPL-3.0-only
// The page against a running server with real projects (made by tests/e2e/run_project.py). No stubs. CPU only: it reads,
// clicks and takes screenshots; it starts no translation.
// Usage: node tests/e2e/ui_live.js <base url, e.g. http://127.0.0.1:8190> <screenshot folder> [project id …]
const fs = require("fs");
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const [base, shots, ...ids] = process.argv.slice(2);
if (!base || !shots) { console.log("usage: node ui_live.js <base url> <screenshot folder> [project id …]"); process.exit(2); }
fs.mkdirSync(shots, { recursive: true });
let pass = 0; const fails = [];
const check = (ok, msg) => { if (ok) { pass++; console.log("ok:", msg); } else { fails.push(msg); console.log("FAIL:", msg); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1500, height: 950 } });
  const errors = []; page.on("pageerror", (e) => errors.push(e.message));
  const bad = []; page.on("response", (r) => { if (r.status() >= 400) bad.push(r.status() + " " + r.url().replace(base, "")); });
  page.on("dialog", (d) => d.dismiss());
  const ev = (f, a) => page.evaluate(f, a);
  try {
    await page.goto(base + "/");
    await page.waitForFunction(() => typeof MG !== "undefined" && typeof APP !== "undefined" && APP.info, null, { timeout: 20000 });
    const info = await ev(() => APP.info);
    check(Object.keys(info.langs).join() === "ja,ko,en" && info.pairs.length === 6, "info: three languages, six pairs");
    console.log("   installed:", JSON.stringify(info.installed));
    console.log("   default fonts:", Object.entries(info.langs).map(([c, l]) => c + "=" + l.target.default_font).join(" "), "| faces:", (info.faces || []).length);
    const faceCss = await ev(() => document.getElementById("app-fonts")?.textContent || "");
    check((info.faces || []).length === 0 || faceCss.split("@font-face").length - 1 === info.faces.length, "one @font-face rule per shipped font");
    await page.waitForFunction(() => document.querySelectorAll("#mg-jobs li[data-id]").length > 0, null, { timeout: 15000 }).catch(() => {});
    const list = await ev(() => [...document.querySelectorAll("#mg-jobs li[data-id]")].map((li) => li.dataset.id));
    check(list.length > 0, `the project list shows ${list.length} project(s)`);
    for (const id of (ids.length ? ids : list.slice(0, 3))) {
      if (!list.includes(id)) { check(false, "project in the list: " + id); continue; }
      await page.click(`#mg-jobs li[data-id="${id}"]`);
      await page.waitForFunction((i) => MG.job && MG.job.id === i && document.querySelector("#mg-stage img"), id, { timeout: 20000 });
      await page.waitForFunction(() => [...document.querySelectorAll("#mg-stage img")].every((im) => im.complete && im.naturalWidth > 0), null, { timeout: 30000 }).catch(() => {});
      const st = await ev(() => ({ pair: MG.job.options.src + "→" + MG.job.options.dst, state: MG.job.state, pages: MG.job.pages.length, rtl: MG.rtl,
        imgs: [...document.querySelectorAll("#mg-stage img")].map((im) => im.naturalWidth), units: document.querySelectorAll("#mg-units .mg-unit").length,
        font: MG.job.options.font, dir: document.querySelector("#mg-dir")?.textContent || "" }));
      console.log("  ", id, JSON.stringify(st));
      check(st.state === "done" && st.imgs.length >= 1 && st.imgs.every((w) => w > 10), `${st.pair}: the viewer shows the page pictures`);
      check(st.units > 0, `${st.pair}: the line list has ${st.units} line(s) for the first page`);
      const srcRtl = info.langs[st.pair.split("→")[0]].source.page_rtl;
      check(st.rtl === srcRtl, `${st.pair}: opens ${srcRtl ? "right to left" : "left to right"} (the source language's direction)`);
      // the first line's translation box is previewed in a font of the target language
      const ta = await ev(() => { const t = document.querySelector("#mg-units textarea[data-tr]"); return t ? { ff: getComputedStyle(t).fontFamily, v: t.value.slice(0, 30) } : null; });
      console.log("   first line:", JSON.stringify(ta));
      await page.screenshot({ path: path.join(shots, id + "_viewer.png") });
      // next page, then the reader
      await ev(() => document.querySelector("#mg-next")?.click()); await sleep(600);
      const openReader = await ev(() => { const b = document.querySelector("#mg-read"); if (b) { b.click(); return true; } return false; });
      if (openReader) {
        await sleep(1200);
        const rd = await ev(() => { const r = document.querySelector("#mg-reader"); return r ? { shown: !r.hidden, imgs: [...r.querySelectorAll("img")].filter((im) => im.naturalWidth > 10).length } : null; });
        check(rd && rd.shown && rd.imgs > 0, `${st.pair}: 📖 Reader opens with pictures (${JSON.stringify(rd)})`);
        await page.screenshot({ path: path.join(shots, id + "_reader.png") });
        await page.keyboard.press("Escape"); await sleep(300);
      } else check(false, "reader button found");
    }
    await ev(() => { document.querySelector("#btn-settings")?.click(); }); await sleep(400);
    check(await ev(() => !document.querySelector("#settings").hidden), "⚙ Settings opens");
    await page.screenshot({ path: path.join(shots, "settings.png") });
    check(errors.length === 0, "no script errors" + (errors.length ? ": " + errors.join(" | ") : ""));
    check(bad.length === 0, "no failed requests" + (bad.length ? ": " + bad.slice(0, 5).join(" | ") : ""));
  } catch (e) {
    check(false, "ran to the end: " + e.message);
    try { await page.screenshot({ path: path.join(shots, "failure.png") }); } catch (e2) { /* ignore */ }
  }
  await browser.close();
  console.log(`RESULT: ${pass} passed, ${fails.length} failed`);
  process.exit(fails.length ? 1 : 0);
})();

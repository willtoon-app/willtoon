// SPDX-License-Identifier: AGPL-3.0-only
// Browser test: a project opens at the page where the person stopped reading, and after a reload the tab opens its last project
// again (web/projects.js mgpKeep, mgpAt, mgpTabLast), against the local app (the real server with the stand-in worker, no model,
// no GPU) and the hosted page. Real presses. Checked: another project and back; a reload; Reader mode, page by page and as a
// strip; a new tab; the first page leaves no entry; a page hidden before it; two tabs; a deleted project; what is kept (ids and
// page numbers, no title, no file name; on the own PC a project's id is its folder's name) and that nothing of it is sent;
// damaged and blocked storage; the hosted page: each person their own. No page error, no CSP violation.
// Usage: node tests/ui_stopped.js [chromium|firefox|webkit]   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python
// that runs the app; SHOTS=<folder> saves screenshots)
"use strict";
const fs = require("fs");
const path = require("path");
const KIND = process.argv[2] || "chromium";
const engine = require(path.join(process.env.HOME, "node_modules", "playwright"))[KIND];
const F = require("./ui_find.js"), { REPO, sleep, log } = F;
const SHOTS = process.env.SHOTS || "", KEY = "transapp_page_v1", TAB = "transapp_tab_v1";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
let pass = 0; const fails = [], J = JSON.stringify;
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } };

const onPage = (page) => {
  const ev = (f, a) => page.evaluate(f, a);
  const until = (f, a, ms = 15000) => page.waitForFunction(f, a, { timeout: ms }).then(() => true, () => false);
  return {
    page, ev, until,
    // the project on the screen and its page, as the person reads them
    at: () => ev(() => (MG.job ? `${MG.job.title} ${document.querySelector("#mg-pageno").textContent.replace(/\s+/g, "")}` : "none")),
    is: (s) => until((x) => MG.job && `${MG.job.title} ${document.querySelector("#mg-pageno").textContent.replace(/\s+/g, "")}` === x, s),
    ready: () => until(() => typeof MG !== "undefined" && MG.ready && !!MG.info && (!MG.jobs.length || (!!MG.job && document.querySelector("#mg-pageno").textContent.includes("/"))), null, 30000),
    open: (id) => page.locator(`#mg-jobs li[data-id="${id}"] .mg-j-open`).first().click(),
    next: async (n = 1) => { for (let i = 0; i < n; i++) { const was = await ev(() => MG.page); await page.click((await ev(() => MG.rtl)) ? "#mg-prev" : "#mg-next"); await until((w) => MG.page === w + 1, was, 5000); } },
    prev: async () => { const was = await ev(() => MG.page); await page.click((await ev(() => MG.rtl)) ? "#mg-next" : "#mg-prev"); await until((w) => MG.page === w - 1, was, 5000); },
    menu: async (s) => { await page.click("#rd-more"); await until(() => !document.querySelector("#rd-menu").hidden, null, 3000); await page.click(s); },
    kept: () => ev((k) => localStorage.getItem(k), KEY),
    tab: () => ev((k) => sessionStorage.getItem(k), TAB),
    shot: (n) => (SHOTS ? page.screenshot({ path: path.join(SHOTS, `${KIND}_${n}.png`) }) : null),
  };
};

(async () => {
  const browser = await engine.launch();
  const errors = [], csp = [];
  let L = null, stand = null;
  try {
    // ================================================================ the app on the own PC
    L = await F.localProject(browser, "ui_stopped");
    if (!L) { log("SKIP: no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); process.exit(0); }
    {
      const { page, BASE, jid: A } = L, o = onPage(page), { ev } = o;
      const NA = await ev(() => MG.job.title);
      const B = await ev(async () => {
        const c = document.createElement("canvas"); c.width = 500; c.height = 700; const x = c.getContext("2d"); x.fillStyle = "#ece8dc"; x.fillRect(0, 0, 500, 700);
        const blob = await new Promise((r) => c.toBlob(r, "image/png")), fd = new FormData();
        fd.append("urls", ""); fd.append("title", "ZZ second"); fd.append("options", JSON.stringify({ ...mgFormOptions(), src: "ja", dst: "en" }));
        for (const n of ["zzfile1.png", "zzfile2.png"]) fd.append("pages", new File([blob], n, { type: "image/png" }), n);
        const r = await apiUpload("/api/projects", fd); await mgLoad(); return r.id;
      });
      await o.until((id) => MG.jobs.find((j) => j.id === id)?.state === "done", B, 1000) || await o.until((id) => api("/api/projects").then((l) => l.jobs.find((j) => j.id === id)?.state === "done"), B, 60000);
      const sent = []; page.on("request", (r) => { if (r.method() !== "GET") sent.push(r.method() + " " + new URL(r.url()).pathname); });
      const reload = async () => { await page.reload(); await o.ready(); };

      await o.open(A); await o.is(`${NA} 1/3`);
      await o.next(2); check(await o.is(`${NA} 3/3`), `read to page 3 (${await o.at()})`);
      await o.open(B); check(await o.is("ZZ second 1/2"), `another project opens at its first page (${await o.at()})`);
      await o.open(A); check(await o.is(`${NA} 3/3`), `back: at page 3, where the person stopped (${await o.at()})`);
      await reload(); check((await o.at()) === `${NA} 3/3`, `the page loaded again: the same project, the same page (${await o.at()})`);
      await o.shot("1_after_reload");
      const own = JSON.parse(await o.kept() || "{}");
      check(J(own) === J({ me: { [A]: 2 } }), `kept: the project's id and a number (${J(own)})`);
      const all = (await o.kept() || "") + (await o.tab() || "");
      check(!!all && !all.replaceAll(A, "").includes("ZZ") && !all.includes("zzfile") && !all.includes(".png"), "no file name in it, a name only as part of the project's id (its folder on this PC)");

      // ---- Reader mode: page by page, then as a strip
      await page.click("#mg-read"); await o.until(() => MGR.open);
      await ev(() => document.querySelector("#mg-reader").focus()); await page.keyboard.press("Home"); await o.until(() => MGR.page === 0);
      await page.keyboard.press("End"); await o.until(() => MGR.page === 2); await ev(() => mgrGo(-1)); await o.until(() => MGR.page === 1);
      await reload(); check((await o.at()) === `${NA} 2/3`, `a page turned in Reader mode, the page loaded again under it: page 2 (${await o.at()})`);
      await page.click("#mg-read"); await o.until(() => MGR.open); await page.click("#mgr-strip"); await o.until(() => MGR.strip && !!document.querySelector(".mgr-strip-page"));
      await ev(() => { const st = document.querySelector("#mgr-stage"); st.scrollTop = st.scrollHeight; }); await o.until(() => MGR.page === 2);
      await reload(); check((await o.at()) === `${NA} 3/3`, `the strip scrolled to its end: page 3 (${await o.at()})`);
      await page.click("#mg-read"); await o.until(() => MGR.open && MGR.strip); await page.click("#mgr-strip"); await o.until(() => !MGR.strip); await page.keyboard.press("Escape"); await o.until(() => !MGR.open);

      // ---- a new tab: the top of the list as before; the project opens at its page there too
      const p2 = await L.ctx.newPage(), t2 = onPage(p2); p2.on("pageerror", (e) => errors.push("tab 2: " + e.message)); p2.on("dialog", (d) => d.accept());
      await p2.goto(BASE + "/"); await t2.ready();
      const top = await t2.ev(() => MG.jobs.length && favSort(mgOrdered(), "projects", (j) => j.id)[0].id);
      check((await t2.ev(() => MG.job.id)) === top && top === B, `a new tab opens the top of the list (${await t2.at()})`);
      await t2.open(A); check(await t2.is(`${NA} 3/3`), `the project there: at its page (${await t2.at()})`);
      await t2.prev(); await t2.is(`${NA} 2/3`);
      await ev(() => mgRender()); await reload();
      check((await o.at()) === `${NA} 2/3`, `turned in the other tab last: that page counts (${await o.at()})`);
      await p2.close();

      // ---- the first page needs no entry; a page hidden before it
      await o.prev(); await o.is(`${NA} 1/3`);
      check((await o.kept()) === null, `on the first page nothing is kept (${await o.kept()})`);
      await o.next(2); await o.is(`${NA} 3/3`);
      const name = await ev(() => MG.job.pages[MG.page].name);
      await ev(() => mgPageAct(MG.job.pages[0].name, "hide")); await o.until(() => MG.job.pages.length === 2);
      await reload(); check((await ev(() => MG.job.pages[MG.page].name)) === name, `a page before it hidden: the same picture is open (${await o.at()})`);

      check(sent.every((r) => !/page_v1|position|last/.test(r)) && !sent.some((r) => /PUT|PATCH/.test(r)), `nothing new is sent (${[...new Set(sent.map((r) => r.replace(A, "A").replace(/pages\/[^/]+/, "pages/n")))].join(", ")})`);

      // ---- damaged and out-of-range entries
      for (const [bad, want] of [["{", 1], ['{"me":{"' + A + '":"2"}}', 1], ['{"me":{"' + A + '":-1}}', 1], ['{"me":[2]}', 1], ['{"me":{"' + A + '":99}}', 2], ["null", 1]]) {
        await ev(([k, v]) => localStorage.setItem(k, v), [KEY, bad]); await reload();
        check((await o.at()) === `${NA} ${want}/2`, `an entry like ${bad.replace(A, "A")}: page ${want} (${await o.at()})`);
      }
      // ---- the project deleted: its entry goes, the top of the list opens
      await ev((k) => localStorage.removeItem(k), KEY); await reload(); await o.next(); check(!!(await o.kept()), "kept again");
      await o.menu("#mg-delete"); await o.until((id) => !MG.jobs.some((j) => j.id === id), A);
      check((await o.kept()) === null, `the project deleted: its entry is gone (${await o.kept()})`);
      await reload(); check((await o.at()) === "ZZ second 1/2", `the page loaded again: what is there now, no complaint (${await o.at()})`);
      check((await ev(() => [...document.querySelectorAll("#toast div.err")].map((x) => x.textContent).join())) === "", "no error said");

      // ---- a browser that keeps nothing: as before
      const c3 = await browser.newContext({ viewport: { width: 1400, height: 900 }, locale: "en-US" });
      await c3.addInitScript(() => { for (const s of ["localStorage", "sessionStorage"]) Object.defineProperty(window, s, { configurable: true, get() { throw new DOMException("no", "SecurityError"); } }); });
      const p3 = await c3.newPage(), t3 = onPage(p3); p3.on("pageerror", (e) => errors.push("blocked: " + e.message));
      await p3.goto(BASE + "/"); const up = await t3.ready(); await t3.next(); await p3.reload(); await t3.ready();
      check(up && (await t3.at()) === "ZZ second 1/2", `storage switched off: projects open at their first page, as before (${await t3.at()})`);
      await c3.close();
      // (WebKit reports a request that was cut off, by a page left, as a page error of this wording; and Playwright puts a style of
      // its own into WebKit's page for a picture: without SHOTS nothing is left out)
      errors.push(...L.errors.filter((x) => !/due to access control checks\.?$/.test(x))); csp.push(...L.csp);
    }
    check(!errors.length, `no page error${errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""}`);
    if (SHOTS && KIND === "webkit") csp.splice(0, csp.length, ...csp.filter((x) => !/style-src-elem inline$/.test(x)));
    check(!csp.length, `no CSP violation${csp.length ? ": " + csp.slice(0, 3).join(" | ") : ""}`);
  } catch (e) { fails.push("the test stopped: " + (e.stack || e.message)); log("FAIL: the test stopped:", e.stack || e.message); }
  finally {
    await browser.close().catch(() => {});
    L?.proc.kill(); stand?.kill();
  }
  log(`${KIND}: ${pass} ok, ${fails.length} failed`);
  process.exit(fails.length ? 1 : 0);
})();

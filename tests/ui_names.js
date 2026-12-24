// SPDX-License-Identifier: AGPL-3.0-only
// Browser test of the proper nouns in the Find bar (web/find.js: the list of the project's proper nouns behind the bar's
// ⋯, how each is written; a proper noun's card when the typed text is one), under the site's Content-Security-Policy
// (web/_headers). The local app: the real server (tests/e2e/stand_in_server.py: the stand-in worker and translator
// model, no model, no GPU) with the made-up project of tests/ui_find.js (three pages).
// Proves: the dot and the count to check on the Find button, its tip, the empty bar's link and ⋯'s "Proper nouns · 3";
// the list's order (to check first, then by first page) and its chips; ↑ ↓ / Enter / Esc on the rows; Change with the
// live count ("Save and update 3 lines"), "Also replace these spellings", off while a touched page has unsaved edits;
// the body of POST …/edits and one undo step per page; the lines that print a proper noun but write it another way
// (Show the lines, Translate again); Not a proper noun and Use again; + Proper noun; the project at work (saved for the
// pages to come), then the banner and Update them; the page language; a phone and 320 px; Esc; the Tab order through
// the list; the card: first under the bar, Change spelling everywhere. Screenshots: UI_NAMES_SHOTS=<folder>.
// Usage: node tests/ui_names.js   (Playwright from ~/node_modules; TRANSAPP_PYTHON = the Python that runs the app;
// UI_NAMES_LOCAL=1 leaves the hosted part out)
const fs = require("fs");
const path = require("path");
const { chromium } = require(path.join(process.env.HOME, "node_modules", "playwright"));
const { localProject, sleep, log } = require("./ui_find.js");

let pass = 0; const fails = [], skips = [];
const check = (ok, msg) => { if (ok) { pass++; log("ok:", msg); } else { fails.push(msg); log("FAIL:", msg); } };
const skip = (msg) => { skips.push(msg); log("SKIP:", msg); };
const SHOTS = process.env.UI_NAMES_SHOTS || "";
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const TARO = "タロウ", HANAKO = "ハナコ", SORA = "空";

(async () => {
  const browser = await chromium.launch();
  let L = null;
  const errors = [], csp = [];
  try {
    L = await localProject(browser, "ui_names");
    if (!L) { skip("no Python 3.11+ with aiohttp and Pillow found (set TRANSAPP_PYTHON)"); }
    else {
      const { page, ev, posts, dialogs } = L;
      const edits = [];   // the bodies of POST …/edit (a line translated again)
      page.on("request", (r) => { if (r.method() === "POST" && /\/api\/projects\/[^/]+\/edit$/.test(r.url())) { try { edits.push(JSON.parse(r.postData())); } catch (e) { edits.push(null); } } });
      const shot = async (name) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, name + ".png") }); };
      const row = (src) => `#fd-names .nm-row[data-src="${src}"]`;
      // the list of proper nouns: Find, then ⋯ → Proper nouns (the bar opened first when it is closed)
      const openList = async () => {
        if (await ev(() => FD.open && FD.tab === "names")) return;
        if (!(await ev(() => FD.open))) await page.click("#fd-open");
        await page.click("#fd-more"); await page.click("#fd-names-sw"); await sleep(150);
      };
      // (chip: ⋯'s line for the list, "Proper nouns · 3"; dot and label: the Find button's, with the proper nouns to check)
      const state = () => ev(() => { const b = document.querySelector("#fd-open"), q = (s) => document.querySelector("#fd-names " + s);
        return { open: FD.open, tab: FD.tab, chip: document.querySelector("#fd-names-sw .fd-mt")?.textContent.trim() ?? null, dot: !!b.querySelector(".fd-dot") && !b.querySelector(".fd-dot").hidden, label: b.getAttribute("aria-label"),
          rows: [...document.querySelectorAll("#fd-names .nm-row")].map((r) => ({ src: r.dataset.src, tr: r.querySelector(".nm-tr")?.textContent ?? null, use: r.querySelector(".nm-use")?.textContent ?? null,
            by: r.querySelector(".nm-by")?.textContent ?? null, look: r.classList.contains("look"), chips: [...r.querySelectorAll(".nm-chip")].map((c) => c.textContent) })),
          msg: [...document.querySelectorAll("#fd-names .nm-msg p")].map((p) => p.textContent), save: q(".nm-save")?.textContent ?? null, saveOff: !!q(".nm-save")?.disabled,
          why: q(".nm-why") && !q(".nm-why").hidden ? q(".nm-why").textContent : "", banner: q(".nm-banner span")?.textContent || "", offs: q(".nm-offs summary")?.textContent || "" }; });
      // the answer of a save is on the tab and the save's round has ended (its reread of the project included: FD.nm.toMsg
      // stands while the answer may still take the keyboard)
      const said = (re) => page.waitForFunction((src) => !FD.busy && !FD.nm.toMsg && [...document.querySelectorAll("#fd-names .nm-msg p")].some((p) => new RegExp(src).test(p.textContent)), re.source, { timeout: 30000 });
      const steps = () => ev(async () => Promise.all(MG.job.pages.map(async (p) => { const h = await api(`/api/projects/${encodeURIComponent(MG.job.id)}/history/${encodeURIComponent(p.name)}`); const st = h.steps.filter((x) => !x.undone).pop(); return `${st.what}:${st.n}:${st.who}`; })));
      // ---- three names: one of the reader's (its lines write it another way), two of the translator's (one in Han
      //      characters only: it can be read in more than one way)
      await ev(async ([taro, hanako, sora]) => {
        const p = `/api/projects/${encodeURIComponent(MG.job.id)}/edits`;
        await postJSON(p, { what: "names", names: { set: { [taro]: "Tarou", [hanako]: "Hanako", [sora]: "Sora" } } });
        await postJSON(p, { what: "names", names: { set: { [hanako]: "", [sora]: "" } } });
        await mgLoad(); await mgOpen(MG.job.id, true);
      }, [TARO, HANAKO, SORA]);
      await page.waitForFunction(() => /2 proper nouns to check/.test(document.querySelector("#fd-open").getAttribute("aria-label") || ""), null, { timeout: 10000 });
      await sleep(200);
      const base = posts.length;
      // ---- the Find button's dot (✎ Edit mode's rail); the empty bar's link and ⋯'s line
      await page.click("#rd-edit"); await sleep(300);
      let s = await state();
      const title = await ev(() => document.querySelector("#fd-open").title);
      check(s.dot && s.label === "Find, 2 proper nouns to check" && title.endsWith(" · 2 proper nouns to check"),
        `✎ Edit mode's rail: a dot on Find, the proper nouns to check said to a screen reader and in its title (${JSON.stringify({ dot: s.dot, label: s.label })})`);
      await page.click("#fd-open"); await sleep(200);
      const empty = await ev(() => ({ todo: document.querySelector("#fd-todo")?.textContent.trim(), first: document.querySelector("#fd-find").firstElementChild?.id, tab: FD.tab }));
      check(empty.todo === "2 proper nouns to check ›" && empty.tab === "find", `Find opens the bar; nothing typed: "2 proper nouns to check ›" under it (${JSON.stringify(empty)})`);
      await page.click("#fd-more"); await sleep(100);
      s = await state();
      const mi = await ev(() => { const m = document.querySelector("#fd-names-sw"); return { label: m.getAttribute("aria-label"), dot: !m.querySelector(".fd-dot").hidden, more: !document.querySelector("#fd-more .fd-dot").hidden, add: document.querySelector("#fd-name-add .fd-mt").textContent }; });
      check(s.chip === "Proper nouns · 3" && mi.label === "Proper nouns · 3, 2 proper nouns to check" && mi.dot && mi.more && mi.add === "Proper noun",
        `⋯: a dot on it, "Proper nouns · 3" with its dot, "+ Proper noun" (${JSON.stringify({ chip: s.chip, ...mi })})`);
      await page.click("#fd-names-sw"); await sleep(200);
      check(await ev((src) => FD.open && FD.tab === "names" && !document.querySelector("#fd-names").hidden && document.querySelector("#fd-find").hidden && document.activeElement?.dataset?.src === src && !FD.menu
        && document.querySelector("#fd-open").getAttribute("aria-expanded") === "true" && document.querySelector("#fd-names-sw").getAttribute("aria-pressed") === "true"
        && document.querySelector("#fd-names .nm-title").textContent === "Proper nouns in this project", TARO),
        "⋯ → Proper nouns: the list under the bar, named, the first row focused");
      // the way back to the results, and the empty bar's link to the list
      await page.click("#fd-names-back"); await sleep(150);
      const toRes = await ev(() => ({ tab: FD.tab, focus: document.activeElement?.id, pressed: document.querySelector("#fd-names-sw").getAttribute("aria-pressed") }));
      await page.click("#fd-todo"); await sleep(150);
      check(toRes.tab === "find" && toRes.focus === "fd-q" && toRes.pressed === "false" && await ev((src) => FD.tab === "names" && document.activeElement?.dataset?.src === src, TARO),
        `"Back to the results" (the focus in the field), and "2 proper nouns to check ›" opens the list (${JSON.stringify(toRes)})`);
      // ---- the list
      s = await state();
      const [r1, r2, r3] = s.rows;
      check(s.rows.length === 3 && s.rows.map((r) => r.src).join() === [TARO, SORA, HANAKO].join()
        && r1.tr === "Tarou" && r1.use === "4 lines · 3 pages" && r1.by === "You" && r1.look && r1.chips.join("|") === "written differently in 3 lines"
        && r2.tr === "Sora" && r2.use === "1 line · 1 page" && r2.by === "Translator" && r2.look && r2.chips.join("|") === "written differently in 1 line|can be read in more than one way"
        && r3.tr === "Hanako" && r3.use === "2 lines · 2 pages" && r3.by === "Translator" && !r3.look && !r3.chips.length,
        `the list: to check first, then by first page; as printed, written as, used, set by, the check chips (${JSON.stringify(s.rows)})`);
      check(await ev(() => { const c = [...document.querySelectorAll("#fd-names .nm-cols span")].map((x) => x.textContent).join("|"), f = getComputedStyle(document.querySelector("#fd-names .nm-tr")).fontFamily;
        return c === "As printed (Japanese)|Written as (English)|Used|Set by" && !!f && !document.querySelector("#fd-names .nm-offs") && !document.querySelector("#fd-names .nm-banner"); }), "the heads name the two languages; no banner, no \"Not proper nouns\" yet");
      const lay = await ev(() => { const lefts = (sel) => [...document.querySelectorAll(sel)].map((x) => Math.round(x.getBoundingClientRect().left));
        const r = document.querySelector("#fd-names .nm-row"), c = r.querySelector(".nm-chips").getBoundingClientRect(), a = r.querySelector(".nm-acts").getBoundingClientRect();
        return { trs: lefts("#fd-names .nm-row .nm-tr"), uses: lefts("#fd-names .nm-row .nm-use"), heads: lefts("#fd-names .nm-cols span"), line: a.top < c.bottom && a.bottom > c.top && a.left >= c.right }; });
      check(new Set(lay.trs).size === 1 && new Set(lay.uses).size === 1 && Math.abs(lay.heads[1] - lay.trs[0]) <= 1 && Math.abs(lay.heads[2] - lay.uses[0]) <= 1 && lay.line,
        `the columns in line in every row and under their heads; a row's chip and its two actions on one line (${JSON.stringify(lay)})`);
      await shot("names_desk_light"); await ev(() => themeSet("dark")); await sleep(200); await shot("names_desk_dark"); await ev(() => themeSet("light"));
      // ---- Tab through the list from the focused row: each stop is the next element the page offers to the keyboard
      //      (in the list's order: one row only, the roving one; every row's two actions; + Proper noun), Shift + Tab walks back
      await page.focus(row(TARO));
      const tabbable = () => ev(() => {
        const sel = 'a[href], button, input, select, textarea, summary, [tabindex]';
        // (every kind inside the bar: "#fd " + sel would scope only the first one, and the page's buttons after the bar
        // would count as its stops)
        const all = [...document.querySelector("#fd").querySelectorAll(sel)].filter((el) => !el.disabled && el.tabIndex >= 0 && el.getClientRects().length && getComputedStyle(el).visibility !== "hidden" && !el.closest("[hidden], [inert]"));
        const name = (el) => (el.id ? "#" + el.id : "." + [...el.classList].join(".")) + (el.closest(".nm-row") ? "@" + el.closest(".nm-row").dataset.src : "");
        return { list: all.map(name), at: all.indexOf(document.activeElement), now: name(document.activeElement) };
      });
      const t0 = await tabbable(), fwd = [], back = [];
      const here = () => ev(() => { const el = document.activeElement; return (el.id ? "#" + el.id : "." + [...el.classList].join(".")) + (el.closest(".nm-row") ? "@" + el.closest(".nm-row").dataset.src : "") + (el.closest("#fd") ? "" : " (out of the bar)"); });
      const ahead = t0.list.slice(t0.at + 1);
      for (let k = 0; k < ahead.length; k++) { await page.keyboard.press("Tab"); fwd.push(await here()); }
      for (let k = 0; k < ahead.length; k++) { await page.keyboard.press("Shift+Tab"); back.push(await here()); }
      const rowStops = fwd.filter((x) => /^\.nm-row/.test(x)).length;
      check(t0.at >= 0 && ahead.length >= 7 && JSON.stringify(fwd) === JSON.stringify(ahead) && JSON.stringify(back) === JSON.stringify([...ahead.slice(0, -1).reverse(), t0.now]) && rowStops === 0
        && ahead.filter((x) => x.startsWith(".ghost.sm.nm-edit@")).length === 3 && ahead.filter((x) => x.startsWith(".link.nm-off@")).length === 3 && ahead.at(-1) === "#nm-add-sw",
        `Tab from the first row: no other row is a stop (one roving row), each row's Change and Not a proper noun in order, + Proper noun last; Shift + Tab the same way back (${JSON.stringify(fwd)})`);
      await page.focus(row(TARO));
      // ---- the keyboard on the rows
      await page.keyboard.press("ArrowDown");
      const down = await ev(() => document.activeElement?.dataset?.src);
      await page.keyboard.press("Enter"); await sleep(100);
      const ent = await ev(() => ({ cls: document.activeElement.className, v: document.activeElement.value, edit: FD.nm.edit }));
      await page.keyboard.press("Escape"); await sleep(100);
      check(down === SORA && ent.cls === "nm-in-tr" && ent.v === "Sora" && ent.edit === SORA && await ev((src) => FD.open && FD.nm.edit === null && document.activeElement?.dataset?.src === src, SORA),
        `↓ = the next row, Enter = change it (the field focused, its reading in it), Esc = out of the field, the bar stays (${JSON.stringify(ent)})`);
      // ---- Change, with the live count
      await page.click(row(TARO) + " .nm-edit"); await sleep(100);
      s = await state();
      const c0 = { save: s.save, off: s.saveOff };
      await page.fill(row(TARO) + " .nm-in-tr", "Jiro"); s = await state();
      const c1 = { save: s.save, off: s.saveOff };
      await page.fill(row(TARO) + " .nm-in-also", "Taro"); s = await state();
      check(c0.save === "Save" && c0.off && c1.save === "Save" && !c1.off && s.save === "Save and update 3 lines" && !s.saveOff && !s.why,
        `Change: nothing typed = Save off; a new reading the lines do not hold = Save; with "Also replace these spellings: Taro" = "${s.save}"`);
      await shot("names_desk_edit");
      // a line typed and not applied yet: the change takes it as it reads now; the typed reading stays in its field
      await ev(() => { const ta = document.querySelector('#mg-units textarea[data-tr="1"]'); ta.value += " (typed)"; ta.dispatchEvent(new Event("input", { bubbles: true })); });
      await sleep(200); s = await state();
      const dirty = { why: s.why, off: s.saveOff, v: await ev((sel) => document.querySelector(sel)?.value, row(TARO) + " .nm-in-tr") };
      await ev(() => { MG.dirty.clear(); return mgOpen(MG.job.id, true); }); await sleep(300); s = await state();
      check(!dirty.why && !dirty.off && dirty.v === "Jiro" && s.save === "Save and update 3 lines" && !s.saveOff && !s.why,
        `a touched page with changes not applied yet: Save stays on (${JSON.stringify(dirty)})`);
      // the answer takes the keyboard wherever it is drawn first: here the project's event draws it while the save's own
      // reread of the list is held back (as under load), and a place the keyboard moves to meanwhile is kept
      let release = null; const held = new Promise((r) => { release = r; });
      const LIST = /\/api\/projects\/[^/?]+(\?[^/]*)?$/, hold = (route) => held.then(() => route.fallback()).catch(() => { /* handled after the unroute */ });   // (the project read again)
      await page.route(LIST, hold);
      await page.focus(row(TARO) + " .nm-in-also");
      await ev(() => { window.__nmMoves = []; window.__nmRec = (e) => { const el = e.target; window.__nmMoves.push(el.classList.contains("nm-msg") ? "msg" : el.classList.contains("nm-row") ? "row" : el.id || el.className); };
        document.addEventListener("focusin", window.__nmRec); });
      await page.keyboard.press("Control+Enter");
      await page.waitForFunction(() => !FD.busy && FD.nm.msg && FD.nm.edit === null, null, { timeout: 30000 });   // answered; the reread waits
      await ev(() => mgOnEvent("project", { id: MG.job.id, state: MG.job.state }));   // (the server's own event may come before or after the answer)
      await page.waitForFunction(() => [...document.querySelectorAll("#fd-names .nm-msg p")].some((p) => / is now /.test(p.textContent)) && kpLines().pages[0].units[0].tr === "Jiro is here.", null, { timeout: 30000 });
      s = await state();
      const gap = await ev(() => { document.removeEventListener("focusin", window.__nmRec); return { msg: !!document.activeElement?.classList.contains("nm-msg"), edit: FD.nm.edit, moves: window.__nmMoves.filter((m) => m !== "nm-in-also") }; });
      await page.focus(row(SORA));   // the keyboard moves on before the reread ends
      release();
      await page.waitForFunction(() => !FD.nm.toMsg && !FD.busy, null, { timeout: 30000 });
      await page.unroute(LIST, hold);
      const kept = await ev(() => ({ src: document.activeElement?.dataset?.src ?? null, cls: document.activeElement?.className ?? "" }));
      check(gap.msg && gap.edit === null && gap.moves.length > 0 && gap.moves.every((m) => m === "msg") && kept.src === SORA && kept.cls.includes("nm-row"),
        `the answer drawn first by the project's event (the save's reread held back): the keyboard goes from the field straight to the message (each redraw keeps it there), no row between; a row the keyboard moves to before the reread ends keeps it (${JSON.stringify({ gap, kept })})`);
      const b1 = posts[posts.length - 1], names1 = await ev(() => MG.job.pages.map((p) => p.name));
      const lines1 = await ev(() => kpLines().pages.map((p) => p.units.map((u) => u.tr).join(" / ")));
      check(posts.length === base + 1 && JSON.stringify(b1) === JSON.stringify({ what: "names", names: { set: { [TARO]: "Jiro" } } }) && await ev(() => MG.job.pages[0].units[0].tr === "Taro is here." && MG.dirty.size === 3),
        `Ctrl + Enter saves the reading alone: POST …/edits ${JSON.stringify(b1)}; the lines are changes not applied yet, on 3 pages`);
      check(s.msg[0] === `“${TARO}” is now “Jiro”: 3 lines updated on 3 pages.` && s.msg[1] === "Not applied yet." && s.msg.length === 2 && lines1[0].startsWith("Jiro is here.") && lines1[1] === "Jiro, wait. JIRO! / The sky is blue. / taro sign" && lines1[2].startsWith("Hanako and Jiro went home.")
        && gap.msg,
        `then "${s.msg[0]}", the lines changed (the capitals kept, the kept line left), the message focused`);
      const applyAll = async () => { await page.click("#mg-apply"); await page.waitForFunction(() => !MG.applyRun && !MG.dirty.size && MG.job.state === "done", null, { timeout: 60000 }).catch(() => {}); await sleep(400); };
      await applyAll(); const bA = posts[posts.length - 1]; s = await state();
      check(posts.length === base + 2 && bA.what === "edit" && !bA.names && bA.pages.map((p) => p.page).join() === names1.join() && bA.pages[1].units.length === 1 && bA.pages[1].units[0].tr === "Jiro, wait. JIRO!" && bA.pages[1].units[0].was === "Taro, wait. TARO!"
        && await ev(() => MG.job.pages[0].units[0].tr === "Jiro is here.") && s.msg.length === 1, `💾 Apply saves the lines of the 3 pages in one request; the message no longer says that they are not applied (${JSON.stringify(s.msg)})`);
      const rT = s.rows.find((r) => r.src === TARO), hist1 = await steps();
      check(rT.tr === "Jiro" && !rT.look && !rT.chips.length && s.rows[0].src === SORA && s.chip === "Proper nouns · 3" && s.label === "Find, 1 proper noun to check" && hist1.join() === "edit:1:user,edit:1:user,edit:1:user",
        `the row follows (no chip left), one proper noun still to check; one undo step per page (${hist1.join()})`);
      // ---- lines that print the name but write it another way
      await page.click(row(SORA) + " .nm-edit"); await page.fill(row(SORA) + " .nm-in-tr", "Sola"); s = await state();
      const u0 = s.save;
      await page.focus(row(SORA) + " .nm-in-tr"); await page.keyboard.press("Enter");
      await said(/is now/); await page.waitForFunction((src) => MG.job.glossary?.[src] === "Sola", SORA, { timeout: 30000 }); await sleep(200);
      s = await state();
      const b2 = posts[posts.length - 1], rS = s.rows.find((r) => r.src === SORA);
      const btns = await ev(() => ({ show: document.querySelector("#nm-show")?.textContent, again: document.querySelector("#nm-again")?.textContent }));
      check(u0 === "Save" && posts.length === base + 3 && JSON.stringify(b2) === JSON.stringify({ what: "names", names: { set: { [SORA]: "Sola" } } }) && s.msg[0] === `“${SORA}” is now “Sola”.`
        && s.msg[1] === "1 line prints this proper noun but writes it another way." && btns.show === "Show the lines" && btns.again === "Translate this 1 line again"
        && rS.by === "You" && rS.chips.join("|") === "written differently in 1 line",
        `Enter saves a reading no line holds: no pages in the call, "${s.msg[1]}" with its two buttons; the row is yours now (${JSON.stringify({ msg: s.msg, btns, rS })})`);
      await page.click("#nm-show");
      await page.waitForFunction((src) => FD.tab === "find" && !FD.timer && FD.q === src && FD.res?.total === 1, SORA, { timeout: 8000 });
      const shown = await ev((src) => { const c = document.querySelector("#fd-card");
        return { ok: FD.src && document.querySelector("#fd-q").value === src && document.querySelector("#fd-status").textContent === "1 hit · 1 page" && document.querySelectorAll("#fd-results .fd-src mark").length === 1 && document.activeElement.id === "fd-q"
          && document.querySelector("#fd-names").hidden && document.querySelector("#fd-names-sw").getAttribute("aria-pressed") === "false",
          card: !c.hidden && c.querySelector(".fd-cardin")?.dataset.src === src && document.querySelector("#fd-find").firstElementChild === c, cardTr: c.querySelector(".nm-tr")?.textContent }; }, SORA);
      check(shown.ok && shown.card && shown.cardTr === "Sola", `Show the lines: the results under the bar, the proper noun looked for in the original, its card first (${JSON.stringify(shown)})`);
      await page.click("#fd-more"); await page.click("#fd-names-sw"); await sleep(150);
      check(await ev(() => FD.tab === "names" && document.querySelector("#fd-names .nm-title").textContent === FIND_I18N.en["names.title"] && !!document.querySelector("#fd-names #nm-again")), "⋯ → Proper nouns: the list again, its message kept");
      const nd = dialogs.length;
      await page.click("#nm-again");
      await said(/translated again/);
      await page.waitForFunction(() => MG.job.state === "done" && !mgJobActive(MG.job) && MG.job.pages.every((p) => p.done), null, { timeout: 60000 }); await sleep(300);
      const e1 = edits[edits.length - 1];
      check(dialogs.length === nd + 1 && dialogs[nd] === "Translate 1 line on 1 page again with the translator?" && e1 && e1.page === names1[1] && JSON.stringify(e1.units) === JSON.stringify([{ id: 2, retranslate: true }]),
        `Translate this 1 line again: asked once, then the line's own call POST …/edit {page, units: [{id, retranslate}]} (${JSON.stringify(e1)})`);
      // ---- Not a proper noun, Use again
      await page.click(row(HANAKO) + " .nm-off");
      await said(/off the list/); await page.waitForFunction((src) => !(src in (MG.job.glossary || {})), HANAKO, { timeout: 30000 }); await sleep(200);
      s = await state();
      const b3 = posts[posts.length - 1];
      check(JSON.stringify(b3) === JSON.stringify({ what: "names", names: { set: { [HANAKO]: null } } }) && s.msg[0] === `“${HANAKO}” is off the list.` && !s.rows.some((r) => r.src === HANAKO) && s.offs === "Not proper nouns (1)" && s.chip === "Proper nouns · 2"
        && await ev(() => MG.job.pages[0].units[1].tr === "Where is Hanako?"), `Not a proper noun: {set: {name: null}}, off the list into "${s.offs}", no line changed`);
      await page.click("#fd-names .nm-offs summary"); await page.click("#fd-names .nm-restore");
      await said(/can be a proper noun again/); await page.waitForFunction(() => FD.nm.add && document.activeElement?.id === "nm-add-tr", null, { timeout: 30000 });
      s = await state();
      const b4 = posts[posts.length - 1];
      const add0 = await ev(() => ({ src: document.querySelector("#nm-add-src").value, use: document.querySelector("#fd-names .nm-add-use").textContent, open: document.querySelector("#nm-add-sw").getAttribute("aria-expanded"), shown: !document.querySelector("#nm-add-form").hidden }));
      check(JSON.stringify(b4) === JSON.stringify({ what: "names", names: { set: { [HANAKO]: "" } } }) && !s.offs && add0.src === HANAKO && add0.use === "2 lines · 2 pages" && add0.open === "true" && add0.shown && s.saveOff && !s.why,
        `Use again: {set: {name: ""}}, then + Proper noun open with the name in it and the lines that print it counted (${JSON.stringify(add0)})`);
      // ---- + Proper noun
      await page.fill("#nm-add-tr", "Hanako"); s = await state();
      const a1 = { save: s.save, off: s.saveOff };
      await page.keyboard.press("Enter");
      await said(/is now/); await page.waitForFunction((src) => MG.job.glossary?.[src] === "Hanako", HANAKO, { timeout: 30000 }); await sleep(200);
      s = await state();
      const b5 = posts[posts.length - 1], rH = s.rows.find((r) => r.src === HANAKO);
      check(a1.save === "Save" && !a1.off && JSON.stringify(b5) === JSON.stringify({ what: "names", names: { set: { [HANAKO]: "Hanako" } } }) && s.msg[0] === `“${HANAKO}” is now “Hanako”.` && rH && rH.by === "You" && rH.use === "2 lines · 2 pages"
        && await ev(() => !FD.nm.add && document.querySelector("#nm-add-form").hidden), `+ Proper noun: Enter saves {set: {name: reading}}; its row is there, set by You (${JSON.stringify(rH)})`);
      await page.click("#nm-add-sw");
      const a2 = await ev(() => document.activeElement.id);
      await page.keyboard.type("おやすみ"); s = await state();
      const a3 = { use: await ev(() => document.querySelector("#fd-names .nm-add-use").textContent), off: s.saveOff, why: s.why };
      await page.keyboard.press("Escape"); await sleep(100);
      check(a2 === "nm-add-src" && a3.use === "1 line · 1 page" && a3.off && !a3.why && await ev(() => FD.open && !FD.nm.add && document.querySelector("#nm-add-form").hidden && document.activeElement.id === "nm-add-sw"),
        `+ Proper noun by keyboard: the focus in "as printed", the count as typed, Save off without a reading, Esc closes the form only (${JSON.stringify(a3)})`);
      // ---- the project at work: saved for the pages to come
      await ev(() => { MG.job.state = "translating"; MG.job.progress = { step: 1, of: 3 }; mgRenderHead(); }); await sleep(200);
      await page.click(row(TARO) + " .nm-edit"); await page.fill(row(TARO) + " .nm-in-tr", "Saburo"); s = await state();
      const w0 = s.save;
      await page.keyboard.press("Enter");
      await said(/Saved\. Pages translated from now on/); await page.waitForFunction((src) => MG.job.glossary?.[src] === "Saburo", TARO, { timeout: 30000 }); await sleep(200);
      s = await state();
      const b6 = posts[posts.length - 1];
      check(w0 === "Save" && JSON.stringify(b6) === JSON.stringify({ what: "names", names: { set: { [TARO]: "Saburo" } } }) && s.msg[0] === "Saved. Pages translated from now on use it; earlier pages can be updated when the project is done."
        && await ev(() => MG.job.pages[0].units[0].tr === "Jiro is here.") && !s.banner, `at work: Save sends the name alone (no line changed now) and says "${(s.msg[0] || "").slice(0, 44)}…"`);
      // the run has ended: the server kept what was changed meanwhile (names.later); here it is put in by hand
      await ev((src) => { MG.job.names.later = [{ src, from: "Jiro", to: "Saburo", by: "user", t: 0 }]; fdNames(); }, TARO);
      s = await state();
      const ban = { text: s.banner, btn: await ev(() => document.querySelector("#nm-later-do")?.textContent) };
      await page.click("#nm-later-do");
      await said(/updated on/); await page.waitForFunction(() => MG.job.pages[0].units[0].tr === "Saburo is here.", null, { timeout: 30000 }); await sleep(200);
      s = await state();
      const b7 = posts[posts.length - 1];
      check(ban.text === "Changed while translating: 3 earlier lines still have the old spelling." && ban.btn === "Update them" && b7.what === "names" && JSON.stringify(b7.names) === JSON.stringify({ done: [TARO] }) && b7.pages.length === 3
        && s.msg[0] === "3 lines updated on 3 pages." && !s.banner && await ev(() => MG.job.pages[1].units[0].tr === "Saburo, wait. SABURO!"),
        `when the run has ended: "${ban.text}" with Update them = one call {names: {done}, pages} (${s.msg[0]})`);
      // ---- the message of the last change in a new page language (English -> Japanese -> Spanish, a pack); a refusal that
      //      carries the server's own sentence: the page's words around it change, the server's words stay as they came
      const nmLang = async (l) => {
        await ev((x) => setUiLang(x), l);
        await page.waitForFunction((x) => uiLang() === x && (["en", "ja", "ko"].includes(x) || Object.hasOwn(I18N_PACKS, x)) && FD.built === x, l, { timeout: 15000 });
        await sleep(200);
      };
      const nmSaid = async (want, arg) => { const out = []; for (const l of ["ja", "es"]) { await nmLang(l); out.push({ l, got: (await state()).msg[0], want: await ev(want, arg) }); } await nmLang("en"); return out; };
      const m0 = (await state()).msg[0];
      const said1 = await nmSaid(() => fdT("names.updated", { lines: fdTn("n.lines", 3), pages: fdTn("n.pages", 3) }));
      const m1 = (await state()).msg[0];
      check(m0 === "3 lines updated on 3 pages." && said1.every((x) => x.got === x.want && x.got !== m0) && m1 === m0,
        `a new page language: the list's message says itself again in it (${said1.map((x) => `${x.l}: "${x.got}"`).join(", ")}), and in English again "${m1}"`);
      const WORDS = "made-up server words: store 7 is busy";
      await page.route(/\/api\/projects\/[^/]+\/edits$/, (r) => r.fulfill({ status: 400, contentType: "application/json", body: JSON.stringify({ error: WORDS }) }), { times: 1 });
      await ev((src) => nmSend({ set: { [src]: "Sola" } }, [], () => ({ text: () => "" })), SORA);
      await said(/made-up server words/);
      const f0 = (await state()).msg[0], fWant = await ev((w) => fdT("names.failed", { msg: w }), WORDS);
      const said2 = await nmSaid((w) => fdT("names.failed", { msg: w }), WORDS);
      const f1 = (await state()).msg[0];
      check(f0 === fWant && f0.includes(WORDS) && said2.every((x) => x.got === x.want && x.got.includes(WORDS) && x.got !== f0) && f1 === f0,
        `a refusal with the server's own sentence: the page's words around it in the new language, the server's words exactly as sent (${said2.map((x) => `${x.l}: "${x.got}"`).join(", ")})`);
      // the list folded by a press on the page before the answer came: said over the page
      await page.route(/\/api\/projects\/[^/]+\/edits$/, async (r) => { await sleep(700); await r.fulfill({ status: 400, contentType: "application/json", body: JSON.stringify({ error: WORDS }) }); }, { times: 1 });
      await ev((src) => { document.querySelector("#toast").innerHTML = ""; nmSend({ set: { [src]: "Sola" } }, [], () => ({ text: () => "" })); }, SORA);
      await ev(() => document.querySelector("#ed-page").dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })));
      const over = await page.waitForFunction((w) => (document.querySelector("#toast")?.textContent.includes(w) ? { text: document.querySelector("#toast .err")?.textContent || "", fold: FD.fold } : false), WORDS, { timeout: 8000 }).then((h) => h.jsonValue(), () => null);
      check(over && over.fold && over.text === fWant, `the list folded: a name's refusal is said over the page (${JSON.stringify(over)})`);
      await page.waitForFunction(() => !FD.busy && !FD.nm.toMsg, null, { timeout: 15000 }); await ev(() => { document.querySelector("#toast").innerHTML = ""; fdFold(false); });
      // ---- another page language; a phone; Esc
      await page.selectOption("#ui-lang", "ja"); await sleep(300);
      check(await ev(() => FD.open && FD.tab === "names" && document.querySelector("#fd-names .nm-edit").textContent === FIND_I18N.ja["names.edit"] && document.querySelector("#nm-add-sw").textContent === FIND_I18N.ja["names.add"]
        && document.querySelector("#fd-names-sw .fd-mt").textContent === FIND_I18N.ja["names.openN"].replace("{n}", "3")
        && document.querySelector("#fd-names .nm-title").textContent === FIND_I18N.ja["names.title"] && document.querySelector("#fd").getAttribute("aria-label") === FIND_I18N.ja["find.title"]),
        "a new page language: the list drawn again in it, still open, named in it; ⋯'s line too");
      await shot("names_desk_ja");
      await page.selectOption("#ui-lang", "en"); await sleep(300);
      await page.setViewportSize({ width: 390, height: 800 }); await sleep(400);
      // (the list drops down under the bar and ends above the tab bar at the bottom of a phone's window)
      const ph = await ev(() => { const r = document.querySelector("#fd").getBoundingClientRect(), d = document.querySelector("#fd-drop").getBoundingClientRect(), nav = document.querySelector(".topnav")?.getBoundingClientRect();
        const row = document.querySelector("#fd-names .nm-row"), a = row.querySelector(".nm-src").getBoundingClientRect(), b = row.querySelector(".nm-tr").getBoundingClientRect(), e = row.querySelector(".nm-edit").getBoundingClientRect();
        return { under: d.top >= r.bottom - 1 && r.top >= 0, above: !nav || d.bottom <= nav.top + 1, inert: document.querySelector("main").inert || document.querySelector("#legal-foot").inert, cols: getComputedStyle(document.querySelector("#fd-names .nm-cols")).display,
          beside: a.right <= b.left + 1, tap: Math.round(e.height), wide: document.querySelector("#fd").scrollWidth <= innerWidth + 1 && document.documentElement.scrollWidth <= innerWidth }; });
      check(ph.under && ph.above && !ph.inert && ph.cols === "none" && ph.beside && ph.tap >= 40 && ph.wide,
        `a phone: the list under the bar, above the tab bar, the page not shut off (a find bar, no dialog); the proper noun and its reading side by side, buttons a finger can hit (${JSON.stringify(ph)})`);
      await shot("names_phone_light"); await ev(() => themeSet("dark")); await sleep(200); await shot("names_phone_dark"); await ev(() => themeSet("light"));
      await page.click(row(TARO) + " .nm-edit"); await sleep(150); await shot("names_phone_edit");
      await page.keyboard.press("Escape"); await page.keyboard.press("Escape"); await sleep(200);
      check(await ev(() => !FD.open && document.querySelector("#fd").hidden && document.activeElement?.id === "fd-open"), "Esc leaves the field, a second Esc closes the bar (the focus back on Find)");
      await page.setViewportSize({ width: 320, height: 640 }); await sleep(300);
      await openList();
      check(await ev(() => FD.open && FD.tab === "names" && document.querySelector("#fd").scrollWidth <= innerWidth + 1 && document.documentElement.scrollWidth <= innerWidth), "320 px: the list fits");
      await page.keyboard.press("Escape");
      check(await ev(() => !FD.open && document.activeElement?.id === "fd-open"), "Esc closes the bar; the focus is back on the Find button");
      await page.setViewportSize({ width: 1400, height: 900 }); await sleep(200);
      // ---- the card: the typed text is a proper noun (here its reading): first under the bar; Change spelling everywhere
      await page.click("#fd-open"); await page.click('#fd-in button[data-in="tr"]');   // (Show the lines left the bar on the original)
      await page.fill("#fd-q", "Saburo");
      await page.waitForFunction(() => !FD.timer && FD.q === "Saburo" && !FD.src && FD.res && !document.querySelector("#fd-card").hidden, null, { timeout: 8000 });
      const card = await ev(() => { const c = document.querySelector("#fd-card"), st = document.querySelector("#fd-status");
        return { first: document.querySelector("#fd-find").firstElementChild === c && c.getBoundingClientRect().bottom <= st.getBoundingClientRect().top + 1, tag: c.querySelector(".fd-ctag")?.textContent,
          src: c.querySelector(".nm-src")?.textContent, tr: c.querySelector(".nm-tr")?.textContent, use: c.querySelector(".nm-use")?.textContent,
          btns: [...c.querySelectorAll(".fd-cacts button")].map((b) => b.textContent), hits: FD.res.total }; });
      check(card.first && card.tag === "Proper noun" && card.src === TARO && card.tr === "Saburo" && card.use === "4 lines · 3 pages" && card.btns[0] === "Change spelling everywhere" && card.btns.at(-1) === "Not a proper noun" && card.hits >= 3,
        `"Saburo" typed: the proper noun's card first (as printed → written as, where it is used), then the hits (${JSON.stringify(card)})`);
      await shot("names_card_desk");
      const nc = posts.length;
      await page.click("#fd-card .nm-edit");
      const cf = await ev(() => ({ focus: document.activeElement?.classList.contains("nm-in-tr") && !!document.activeElement.closest("#fd-card"), v: document.activeElement?.value }));
      await page.keyboard.press("Escape");
      check(cf.focus && cf.v === "Saburo" && await ev(() => FD.open && !document.querySelector("#fd-card .nm-form") && document.activeElement?.classList.contains("nm-edit")),
        `Change spelling everywhere: the field in the card with the reading in it; Esc leaves it, the bar stays (${JSON.stringify(cf)})`);
      await page.click("#fd-card .nm-edit"); await page.fill("#fd-card .nm-in-tr", "Goro");
      const cs = await ev(() => document.querySelector("#fd-card .nm-save")?.textContent);
      await page.keyboard.press("Enter");
      await page.waitForFunction(() => !FD.busy && !FD.nm.toMsg && /is now/.test(document.querySelector("#fd-card .nm-msg")?.textContent || "") && kpLines().pages[0].units[0].tr === "Goro is here.", null, { timeout: 30000 });
      const cb = posts[posts.length - 1], cm = await ev(() => document.querySelector("#fd-card .nm-msg p")?.textContent);
      check(cs === "Save and update 3 lines" && posts.length === nc + 1 && JSON.stringify(cb) === JSON.stringify({ what: "names", names: { set: { [TARO]: "Goro" } } })
        && cm === `“${TARO}” is now “Goro”: 3 lines updated on 3 pages.` && await ev(() => kpLines().pages[1].units[0].tr === "Goro, wait. GORO!"),
        `the card's Save ("${cs}"): one call {names: {set}}, every line follows as a change not applied yet, the card says "${cm}"`);
      await applyAll();
      check(await ev(() => MG.job.pages[1].units[0].tr === "Goro, wait. GORO!" && !MG.dirty.size), "... and 💾 Apply saves them");
      await page.keyboard.press("Escape"); await sleep(100);
      // ---- a proper noun typed decomposed (NFD, as some systems copy text): checked and sent in one form, its NFC (made up: 15
      //      Hangul syllables with final consonants = 45 code points in NFD, 15 in NFC; a reading of 25 accented letters =
      //      50 code points in NFD); the server counts what it gets, so it takes the name
      const NFC_SRC = "각낙닥락막박삭악작착칵탁팍학각", NFC_TR = "é".repeat(25);
      await openList();
      await page.click("#nm-add-sw");
      await page.fill("#nm-add-src", NFC_SRC.normalize("NFD")); await page.fill("#nm-add-tr", NFC_TR.normalize("NFD")); s = await state();
      const n0 = { off: s.saveOff, why: s.why, typed: await ev(() => [[...document.querySelector("#nm-add-src").value].length, [...document.querySelector("#nm-add-tr").value].length]) };
      await page.keyboard.press("Enter");
      await page.waitForFunction((src) => !FD.busy && !!MG.job.glossary?.[src], NFC_SRC, { timeout: 30000 }).catch(() => {}); await sleep(200);
      const b8 = posts[posts.length - 1], set8 = b8?.names?.set || {};
      check(!n0.off && !n0.why && n0.typed.join() === "45,50" && JSON.stringify(Object.keys(set8)) === JSON.stringify([NFC_SRC]) && set8[NFC_SRC] === NFC_TR
        && await ev(([src, tr]) => MG.job.glossary?.[src] === tr, [NFC_SRC, NFC_TR]),
        `+ Proper noun typed decomposed (45 and 50 code points; 15 and 25 as NFC): Save on, the NFC form sent, the server keeps it (${JSON.stringify({ ...n0, sent: Object.keys(set8).map((k) => [[...k].length, [...(set8[k] || "")].length]) })})`);
      // … and a proper noun over 40 is not cut short by the field: it stays as typed, Save off with the reason
      await page.click("#nm-add-sw"); await page.fill("#nm-add-src", "Made-up"); await page.fill("#nm-add-tr", "x".repeat(41)); s = await state();
      const bad = await ev(() => fdW("names.bad"));
      check(s.saveOff && s.why === bad && await ev(() => document.querySelector("#nm-add-tr").value.length === 41),
        `+ Proper noun, a reading of 41 letters: kept as typed (not cut by the field), Save off with "${s.why}"`);
      await page.keyboard.press("Escape"); await page.keyboard.press("Escape"); await sleep(100);
      errors.push(...L.errors); csp.push(...L.csp);
      await L.ctx.close();
    }
    check(csp.length === 0, "the site's Content-Security-Policy reported no violation" + (csp.length ? ": " + [...new Set(csp)].slice(0, 5).join(" | ") : ""));
    check(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  } catch (e) {
    check(false, "exception: " + e.message.split("\n")[0]); log("EXCEPTION", e.stack);
    log("page errors:", [...errors, ...(L?.errors || [])].slice(0, 5).join(" | "), "| CSP:", [...new Set([...csp, ...(L?.csp || [])])].slice(0, 5).join(" | "));
  } finally {
    await browser.close();
    if (L?.proc) L.proc.kill("SIGTERM");
    skips.forEach((x) => log("  skipped:", x));
    log(`RESULT: ${pass} passed, ${fails.length} failed, ${skips.length} skipped`); fails.forEach((f) => log("  failed:", f));
    process.exit(fails.length ? 1 : 0);
  }
})();

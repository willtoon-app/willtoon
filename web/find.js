// SPDX-License-Identifier: AGPL-3.0-only
// 🔍 Find and replace over the open project, with 📛 the proper nouns folded in: ONE slim bar at the top of the project
// (under its head, as a browser's or an editor's Find), opened by the Find button of the project's bar (#fd-open) or
// Ctrl / ⌘ + F (projects.js calls window.findKey). The results drop down right under the bar; a click on one (or Enter)
// folds them away, opens its page, outlines and flashes the spot and marks its row in the lines. A typed proper noun
// shows its card first; the whole list of proper nouns is behind the bar's ⋯. The page works without this file (the
// button stays hidden).
// - The search runs in this tab on the project detail the page already holds (MG.job): the shared engine
//   web/mcp/find_core.mjs (the same file the agent tools use). No request is made; a server never gets a pattern. A
//   pattern (regular expression) runs in web/find_worker.mjs, ended after 3 s.
// - A change is the finished new text of each line: POST /api/projects/{id}/edits {what, pages, names} on a server
//   that has it (GET /api/info features.edits; docs/CONTRACT.md §5), where the server changes a line only while it still
//   reads `was`, makes one undo step per page and letters the pages again. The online service with features.edits: the
//   same body inside ONE sealed edit task (cloud.js cloudTask, fields {edits, what, names?}). Without features.edits:
//   only the hits on the open page, through that page's own edit; the Proper nouns list can be read, not changed.
// - Names: the project's glossary with the layer a person set (job.names: set / off / later). A change of a reading =
//   the name stored + the lines whose original prints it and that hold the old reading (find_core namePlan).
// Hooked to the project screen without a call from it: whenever projects.js draws the project's head (#mg-state) this
// file looks at MG.job again. Words: web/find_i18n.js (fdT, fdTn); the bar's help web/i18n.js help.find.
"use strict";
const FD_CORE_URL = "/static/mcp/find_core.mjs", FD_WORKER_URL = "/static/find_worker.mjs", FD_LIMIT_MS = 3000;
const FD_DRAWN = 20;        // result groups past this many start folded and are drawn when opened
const FD_SENT_WAIT = 60000; // a sealed task the service shows no sign of after this long is taken as lost
// (tab "find" = the results under the bar, "names" = the list of proper nouns there; fold = the results folded away, the
// bar alone; menu = the ⋯ menu open)
const FD = { core: null, open: false, tab: "find", built: "", job: null, jid: "", rows: null, todo: 0, opener: null, fold: false, menu: false, lit: null, litT: 0, roomOn: false, roomT: 0,
  q: "", rep: "", mc: false, ww: false, re: false, src: false, where: "", more: false, showRep: false,
  res: null, plan: null, err: "", seq: 0, timer: 0, worker: null, cur: -1, groups: [], planMap: new Map(), skipMap: new Map(),
  off: new Set(), folded: new Map(), ctx: new Set(), busy: false, after: null, sent: null, sentT: 0, gate: "", gateT: 0,
  nm: { edit: null, tr: "", also: "", add: false, addSrc: "", addTr: "", msg: null, toMsg: null, at: "list" } };   // (toMsg: nmSend;
// at: where the proper noun's form and the answer of its change are, "card" = the card under the bar, "list" = the list)
// (FD.err, FD.after.text / .note and FD.nm.msg.text / .sent are recipes, web/i18n.js tWords: a new page language words them again)
const fdW = (k, v) => (typeof fdT === "function" ? fdT(k, v) : k);
const fdWn = (k, n, v) => (typeof fdTn === "function" ? fdTn(k, n, v) : k);
const fdMac = () => /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
const fdKeyName = () => (fdMac() ? "⌘F" : "Ctrl + F");
const fdMulti = () => !!APP.info?.features?.edits;   // the server takes a change of many pages and of the proper-noun list
// is the project at work? On your own PC one that only waits behind another takes a change, as Apply does (lines.js lnRunWhy)
const fdActive = () => !!MG.job && (typeof mgJobActive === "function" ? mgJobActive(MG.job) : false) && (inCloud() || MG.job.state !== "queued");
// ✎ Edit mode: 💾 Apply takes the changes of all pages together (web/collect.js), so Find reads the lines as they stand there,
// changes not applied yet included, and Replace and a proper noun's new reading become changes there: nothing is sent
const fdKeeps = () => typeof ED !== "undefined" && ED.open && typeof kpOn === "function" && kpOn() && fdMulti();
const fdJob = () => (fdKeeps() ? kpLines() : MG.job);
const fdPageNo = (name) => { const i = MG.job ? MG.job.pages.findIndex((p) => p.name === name) : -1; return i < 0 ? String(name) : String(i + 1); };
const fdIco = (name) => `<svg class="ico" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const fdMotion = () => (matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");

// ---------------------------------------------------------------- the Find button of the project's bar
function fdNameRows() {
  if (FD.rows) return FD.rows;
  let rows = [];
  try { rows = FD.core && MG.job ? FD.core.nameRows(MG.job) : []; } catch (e) { rows = []; }
  const order = new Map((MG.job?.pages || []).map((p, i) => [p.name, i]));
  const look = (r) => r.check.includes("differs") || r.check.includes("reading");
  // to check first, then by the first page that prints the name (a name no page prints: last)
  rows = rows.map((r, i) => ({ ...r, look: look(r), at: r.first == null ? 1e9 : order.get(r.first) ?? 1e9, i }))
    .sort((a, b) => Number(b.look) - Number(a.look) || a.at - b.at || a.i - b.i);
  FD.todo = rows.filter((r) => r.look).length;
  return (FD.rows = rows);
}
function fdButtons() {
  const b = $("#fd-open"); if (!b) return;
  const j = MG.job, has = !!j && !!FD.core;
  b.hidden = !has;
  if (!has) return;
  // a project that does not open with this key (the online service), or without pages yet: nothing to look through
  b.disabled = !!j.lock || !j.pages.length;
  btnText(b, fdW("find.open"));
  fdNameRows();
  // proper nouns to check: a dot on the button (and on the bar's ⋯, where their list is)
  const dot = FD.todo ? fdWn("names.dot", FD.todo) : "";
  b.title = fdW("find.openTitle", { key: fdKeyName() }) + (dot ? " · " + dot : "");
  if (dot) b.setAttribute("aria-label", fdW("find.open") + ", " + dot); else b.removeAttribute("aria-label");
  let d = b.querySelector(".fd-dot");
  if (!d && FD.todo) { d = document.createElement("span"); d.className = "fd-dot"; d.setAttribute("aria-hidden", "true"); b.append(d); }
  if (d) d.hidden = !FD.todo;
  b.setAttribute("aria-keyshortcuts", fdMac() ? "Meta+F" : "Control+F");
  b.setAttribute("aria-expanded", String(FD.open));
  fdMenuMarks();
}

// ---------------------------------------------------------------- the project was drawn again (or another one opened)
// another project, or none: the hits, what a replace did and the proper nouns' forms of the last one are gone
function fdForget() {
  clearInterval(FD.sentT);
  Object.assign(FD, { res: null, plan: null, lines: null, err: "", cur: -1, groups: [], after: null, sent: null, sentT: 0, busy: false });
  FD.off.clear(); FD.folded.clear(); FD.ctx.clear();
  FD.nm = { edit: null, tr: "", also: "", add: false, addSrc: "", addTr: "", msg: null, toMsg: null, at: "list" };
}
/** The session ended (web/projects.js mgWipe): also the words looked for and the bar itself (hidden, it still holds the
 * hits' lines and the proper nouns); it is built anew when it is opened again. */
function fdWipe() {
  fdClose(false); fdForget();
  clearTimeout(FD.timer); FD.seq++; FD.worker?.();
  $("#fd")?.replaceChildren();
  Object.assign(FD, { built: "", job: null, jid: "", rows: null, todo: 0, opener: null, tab: "find", q: "", rep: "", where: "",
    more: false, showRep: false, timer: 0, planMap: new Map(), skipMap: new Map() });
}
function fdSync() {
  const j = MG.job || null, changed = j !== FD.job, other = (j?.id || "") !== FD.jid;
  FD.job = j; FD.jid = j?.id || "";
  if (changed) FD.rows = null;
  if (other) fdForget();
  fdButtons();
  if (!j || $("#mg-viewer")?.hidden || $(".mg-wrap")?.classList.contains("nc-on")) { if (FD.open) fdClose(false); return; }
  fdSentSettle();
  if (FD.lit && FD.lit.page !== mgCur()?.name) fdUnflash();   // another page: the outline of a hit goes
  if (!FD.open) return;
  if (FD.built !== fdLangNow()) fdBuild();
  if (changed) { if (FD.tab === "find") fdRun(); else fdNames(); FD.gate = fdGateSig(); }
  else fdGate();
  fdStatus();
}
const fdLangNow = () => (typeof uiLang === "function" ? uiLang() : "en");
// what decides which hits can be replaced now: the project at work, the pages with unsaved edits, the open page
const fdGateSig = () => [fdActive(), [...MG.dirty].join(","), MG.page, fdMulti(), FD.busy, !!FD.sent, fdKeeps()].join("|");
function fdGate() {
  const sig = fdGateSig();
  if (sig === FD.gate || !FD.open) return;
  FD.gate = sig;
  const keeps = fdKeeps(), again = keeps || FD.keeps; FD.keeps = keeps;   // (Edit mode opened, closed or changed: other lines to read)
  if (FD.tab !== "find") fdNames(); else if (again && FD.q) fdRun(); else fdDraw();
}
function fdGateSoon() { if (FD.open && !FD.gateT) FD.gateT = setTimeout(() => { FD.gateT = 0; fdGate(); }, 0); }

// ---------------------------------------------------------------- open, close; the results or the proper nouns under the bar
function fdSelText() {   // the text selected in the lines table or the line card, for the Find field
  const a = document.activeElement;
  let s = "";
  if (a && /^(TEXTAREA|INPUT)$/.test(a.tagName) && a.closest("#mg-units, #rd-card") && typeof a.selectionStart === "number") s = a.value.slice(a.selectionStart, a.selectionEnd);
  else { const sel = getSelection(); if (sel && !sel.isCollapsed && $$("#mg-units, #rd-card").some((el) => el.contains(sel.anchorNode))) s = String(sel); }
  s = s.trim();
  return s && !/[\r\n]/.test(s) && [...s].length <= 200 ? s : "";
}
// the bar's place: under ✎ Edit mode's tool row while that window is open (web/reader.js), else right under the project's
// head, across the project (index.html keeps an empty #fd for it)
function fdPlace() {
  const fd = $("#fd"), head = window.edOn?.() ? $("#ed-tools") : $("#mg-viewer .mg-head");
  if (fd && head && head.nextElementSibling !== fd) head.after(fd);
}
/** Open the bar: tab "find" (the results under it) or "names" (the list of proper nouns there). */
function fdOpen(tab) {
  const btn = $("#fd-open");
  // (Find is a tool of ✎ Edit mode: Ctrl + F on the project screen opens that window first)
  if (MG.job && FD.core && btn && !btn.hidden && !btn.disabled && !window.edOn?.() && !window.edOpen?.({ keepFocus: true })) return false;
  if (!MG.job || !FD.core || !btn || btn.hidden || btn.disabled || (typeof MGR !== "undefined" && MGR.open) || OV.open || mgHiddenBehind()) return false;
  const sel = tab === "names" ? "" : fdSelText();
  if (!FD.open) {
    FD.opener = document.activeElement && document.activeElement !== document.body ? document.activeElement : btn;
    FD.open = true;
    fdPlace();
    $("#fd").hidden = false; document.body.classList.add("fd-on");
  }
  if (FD.built !== fdLangNow()) fdBuild();
  if (sel) { FD.q = sel; $("#fd-q").value = sel; FD.after = null; }
  FD.fold = false;
  fdTab(tab, true);
  fdPin(); fdBarH(); fdRoomWatch();
  return true;
}
function fdClose(back = true) {
  if (!FD.open) return;
  FD.open = false;
  fdMenu(false);
  $("#fd").hidden = true; document.body.classList.remove("fd-on");
  fdUnflash();
  fdButtons();
  const o = FD.opener; FD.opener = null;
  if (back) { if (o && document.contains(o) && o.getClientRects().length) o.focus(); else $("#fd-open")?.focus(); }
}
function fdTab(tab, focus) {
  FD.tab = tab === "names" ? "names" : "find";
  const f = FD.tab === "find";
  $("#fd-find").hidden = !f; $("#fd-names").hidden = f;
  if (!f) FD.fold = false;
  fdFold(FD.fold);
  fdButtons();
  FD.gate = fdGateSig();
  if (f) { fdRun(); if (focus) { const q = $("#fd-q"); q.focus(); q.select(); } }
  else { fdNames(); if (focus) ($("#fd-names .nm-row") || $("#nm-add-sw") || $("#fd-names-back"))?.focus(); }
}
/** The results folded away (the bar alone: the page in view) or shown under the bar. */
function fdFold(on) {
  FD.fold = !!on;
  const d = $("#fd-drop"), sw = $("#fd-list-sw"); if (!d || !sw) return;
  d.hidden = FD.fold;
  sw.setAttribute("aria-expanded", String(!FD.fold));
  const k = FD.fold ? "find.listShow" : "find.listHide";
  sw.setAttribute("aria-label", fdW(k)); sw.title = fdW(k);
}
// the bar's height, for what scrolls into view under it (find.css: a hit's outline, scroll-margin)
function fdBarH() {
  const fd = $("#fd"); if (!fd || fd.hidden) return;
  document.documentElement.style.setProperty("--fd-bar-h", Math.ceil(fd.getBoundingClientRect().height) + "px");
  fdRoom();
}
// what drops down under the bar ends above the window's bottom (a phone: above its tab bar, the page's scroll padding)
// wherever the bar is: stuck at the top or still in its place under the project's head (find.css .fd-drop --fd-room;
// set on the drop alone, so a scroll restyles nothing else)
function fdRoom() {
  const fd = $("#fd"), d = $("#fd-drop"); if (!fd || !d || fd.hidden) return;
  // (✎ Edit mode: the drop lies over the page and the card, down to the window's bottom; reader.css caps it at 60 %)
  const pad = window.edOn?.() ? 0 : parseFloat(getComputedStyle(document.documentElement).scrollPaddingBottom) || 0;
  // (never under 160 px where the page can scroll the bar up; Edit mode's window can't, so there it is what is left: a phone held sideways)
  d.style.setProperty("--fd-room", Math.max(window.edOn?.() ? 72 : 160, Math.floor(innerHeight - pad - fd.getBoundingClientRect().bottom - 20)) + "px");
}
// little room under the bar (it sits low in the window: a phone, a window made smaller with the bar open): the window
// scrolls so the bar goes to the top, where it stays (sticky), as a phone browser's own find bar
function fdPin() {
  const fd = $("#fd"); if (!fd || fd.hidden || window.edOn?.()) return;   // (✎ Edit mode: a fixed window, no page scroll)
  const pad = parseFloat(getComputedStyle(document.documentElement).scrollPaddingBottom) || 0;
  const r = fd.getBoundingClientRect(), top = parseFloat(getComputedStyle(fd).top) || 0;
  if (innerHeight - pad - r.bottom - 20 < 240 && r.top > top + 1) scrollTo({ top: scrollY + r.top - top, behavior: "auto" });
}
function fdRoomWatch() {
  if (FD.roomOn) return;
  FD.roomOn = true;
  const f = () => { if (FD.open && !FD.roomT) FD.roomT = requestAnimationFrame(() => { FD.roomT = 0; fdRoom(); }); };
  addEventListener("scroll", f, { passive: true }); addEventListener("resize", f);
}
// Ctrl / ⌘ + F on an open project (projects.js): true = taken; with the Find field focused already the browser's own find
window.findKey = () => (FD.open && FD.tab === "find" && document.activeElement === $("#fd-q") ? false : fdOpen("find"));
window.findOpen = fdOpen;

// ---------------------------------------------------------------- the ⋯ menu: Pattern, Only lines whose original holds, the proper nouns
function fdMenu(on, focus) {
  FD.menu = !!on;
  const m = $("#fd-menu"), b = $("#fd-more"); if (!m || !b) return;
  m.hidden = !FD.menu; b.setAttribute("aria-expanded", String(FD.menu));
  if (FD.menu) { fdMenuMarks(); if (focus) fdMenuItems()[0]?.focus(); }
}
const fdMenuItems = () => $$("#fd-menu .fd-mi").filter((x) => !x.disabled && x.getClientRects().length);
function fdMenuMarks() {
  const sw = $("#fd-names-sw"); if (!sw) return;
  const rows = fdNameRows(), w = rows.length ? fdW("names.openN", { n: rows.length }) : fdW("names.open");
  const dot = FD.todo ? fdWn("names.dot", FD.todo) : "";
  sw.querySelector(".fd-mt").textContent = w;
  sw.setAttribute("aria-label", w + (dot ? ", " + dot : ""));
  sw.setAttribute("aria-pressed", String(FD.tab === "names"));
  for (const d of [sw.querySelector(".fd-dot"), $("#fd-more .fd-dot")]) if (d) d.hidden = !FD.todo;
  $("#fd-more").setAttribute("aria-label", fdW("find.more") + (dot ? ", " + dot : ""));
  $("#fd-name-add").hidden = !nmCanChange();
}

// ---------------------------------------------------------------- the bar (drawn once per page language)
// row 1: field · "3 of 12" · ↑ ↓ · Aa ab · Translation / Original · Replace ▾ · ⋯ · ≡ (the results) · ✕
// row 2 (Replace ▾): Replace with · Replace · Replace all; row 3 (⋯ Only lines whose original holds): that field.
// Under the bar, over the page: the results (the count, what a replace did, a proper noun's card, the hits by page),
// or the list of proper nouns.
function fdBuild() {
  const box = $("#fd"); if (!box) return;
  FD.built = fdLangNow();
  const W = (k, v) => esc(fdW(k, v)), mod = fdMac() ? "⌘" : "Ctrl";
  const tog = (id, text, k, key) => `<button type="button" class="fd-tog" id="${id}" aria-pressed="false" aria-label="${W(k)}" title="${esc(fdW(id === "fd-ww" ? "find.wordTitle" : k) + ` (Alt + ${key})`)}" aria-keyshortcuts="Alt+${key}">${text}</button>`;
  const dots = `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg>`;
  // (the results' switch: a list, not an arrow beside ↑ ↓; "+ Proper noun" in the menu without a second "+")
  const list = `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01"/></svg>`;
  // (only the lines whose original holds a word: a funnel, not a second list sign)
  const funnel = `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16l-6 7.5V19l-4-2v-4.5z"/></svg>`;
  const add = fdW("names.add").replace(/^\+\s*/, "");
  box.setAttribute("role", "search"); box.removeAttribute("aria-labelledby"); box.setAttribute("aria-label", fdW("find.title"));
  box.innerHTML = `<div class="fd-row1">`
    + `<span class="fd-field">${fdIco("search")}<input type="text" id="fd-q" maxlength="200" autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="search" placeholder="${W("find.ph")}" aria-label="${W("find.ph")}" aria-describedby="fd-pos fd-status" aria-controls="fd-drop">`
    + `<span class="fd-pos" id="fd-pos" role="status"></span></span>`
    + `<span class="fd-nav"><button type="button" class="ghost sm" id="fd-prev" aria-label="${W("find.prev")}" title="${W("find.prev")} (Shift + Enter)">${fdIco("chev-left")}</button>`
    + `<button type="button" class="ghost sm" id="fd-next" aria-label="${W("find.next")}" title="${W("find.next")} (Enter)">${fdIco("chev-right")}</button></span>`
    + `<span class="fd-togs">${tog("fd-mc", "Aa", "find.case", "C")}${tog("fd-ww", "ab", "find.word", "W")}</span>`
    + `<div class="seg sm" id="fd-in" role="group" aria-label="${W("find.in")}"><button type="button" data-in="tr" title="${W("find.inTr")}">${W("find.colTr")}</button><button type="button" data-in="src" title="${W("find.inSrc")}">${W("find.colSrc")}</button></div>`
    + `<button type="button" class="ghost sm fd-repsw" id="fd-rep-sw" aria-expanded="false" aria-controls="fd-rep-row" title="${W("find.showReplace")} (${mod} + Shift + H)"><span>${W("find.replaceOne")}</span>${fdIco("chev-down")}</button>`
    + `<span class="fd-mwrap"><button type="button" class="ghost sm fd-more" id="fd-more" aria-expanded="false" aria-controls="fd-menu" title="${W("find.more")}">${dots}<span class="fd-dot" hidden aria-hidden="true"></span></button>`
    + `<div class="fd-menu" id="fd-menu" hidden>`
    // (on a phone Replace ▾ has no room in the bar: it is the menu's first line there; find.css shows one of the two)
    + `<button type="button" class="fd-mi" id="fd-rep-mi" aria-expanded="false" aria-controls="fd-rep-row"><span class="fd-mk" aria-hidden="true">⇄</span><span class="fd-mt">${W("find.replaceOne")}</span></button>`
    + `<button type="button" class="fd-mi" id="fd-re" aria-pressed="false" title="${W("find.regex")} (Alt + R)" aria-keyshortcuts="Alt+R"><span class="fd-mk" aria-hidden="true">.*</span><span class="fd-mt">${W("find.regex")}</span></button>`
    + `<button type="button" class="fd-mi" id="fd-where-sw" aria-pressed="false" aria-controls="fd-more-box"><span class="fd-mk" aria-hidden="true">${funnel}</span><span class="fd-mt">${W("find.where")}…</span></button>`
    + `<button type="button" class="fd-mi" id="fd-names-sw" aria-pressed="false" aria-controls="fd-names"><span class="fd-mk" aria-hidden="true">${fdIco("tag")}</span><span class="fd-mt"></span><span class="fd-dot" hidden aria-hidden="true"></span></button>`
    + `<button type="button" class="fd-mi" id="fd-name-add"><span class="fd-mk" aria-hidden="true">+</span><span class="fd-mt">${esc(add)}</span></button></div></span>`
    + `<button type="button" class="ghost sm fd-listsw" id="fd-list-sw" aria-expanded="true" aria-controls="fd-drop">${list}</button>`
    + `<button type="button" class="ghost sm fd-x" id="fd-close" aria-label="${W("find.close")}" title="${W("find.close")} (Esc)">${fdIco("close")}</button></div>`
    + `<div class="fd-row2" id="fd-rep-row" hidden><input type="text" id="fd-rep" maxlength="500" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="${W("find.replacePh")}" aria-label="${W("find.replacePh")}" aria-describedby="fd-rep-note">`
    + `<button type="button" class="ghost sm" id="fd-rep-one" title="${W("find.replaceOne")} (Enter)">${W("find.replaceOne")}</button>`
    + `<button type="button" class="primary sm" id="fd-rep-all" title="(${mod} + Enter)"></button></div>`
    + `<p class="fd-note" id="fd-rep-note" hidden></p>`
    + `<div class="fd-row2 fd-more-box" id="fd-more-box" hidden><label for="fd-where">${W("find.where")}</label><input type="text" id="fd-where" maxlength="200" autocomplete="off" spellcheck="false" placeholder="${W("find.wherePh")}"></div>`
    + `<div class="fd-drop" id="fd-drop">`
    // (a proper noun's card first, above the count and the hits)
    + `<div class="fd-find" id="fd-find"><div class="fd-card" id="fd-card" hidden></div><p class="fd-status" id="fd-status" role="status"></p><div class="fd-empty" id="fd-empty" hidden></div>`
    + `<div class="fd-after" id="fd-after" role="status" hidden></div><div class="fd-results" id="fd-results"></div></div>`
    + `<div class="fd-names" id="fd-names" hidden></div></div>`;
  $("#fd-q").value = FD.q; $("#fd-rep").value = FD.rep; $("#fd-where").value = FD.where;
  fdFormMarks(); fdFold(FD.fold); fdMenuMarks(); fdMenu(FD.menu);   // (drawn again in a new language: the ⋯ menu as it was)
  // ---- the bar
  $("#fd-close").onclick = () => fdClose(true);
  // what is typed: the results come back under the bar (from the list of proper nouns too)
  const again = (ms) => {
    FD.after = null; FD.cur = -1; fdUnflash();
    if (FD.nm.msg && FD.nm.at === "card") FD.nm.msg = null;
    if (FD.tab !== "find") { FD.tab = "find"; $("#fd-find").hidden = false; $("#fd-names").hidden = true; fdMenuMarks(); }
    if (FD.fold) fdFold(false);
    fdRunSoon(ms);
  };
  $("#fd-q").oninput = () => { FD.q = $("#fd-q").value; FD.off.clear(); again(200); };
  $("#fd-where").oninput = () => { FD.where = $("#fd-where").value; again(200); };
  $("#fd-rep").oninput = () => { FD.rep = $("#fd-rep").value; fdRunSoon(200); };
  for (const [id, k] of [["#fd-mc", "mc"], ["#fd-ww", "ww"], ["#fd-re", "re"]]) $(id).onclick = () => { FD[k] = !FD[k]; fdFormMarks(); again(0); };
  $$("#fd-in button").forEach((b) => { b.onclick = () => { FD.src = b.dataset.in === "src"; fdFormMarks(); again(0); }; });
  $("#fd-rep-sw").onclick = () => fdRepShow(!FD.showRep, true);
  $("#fd-rep-mi").onclick = () => { fdMenu(false); fdRepShow(!FD.showRep, true); };
  // a click in the field brings the results back (a phone has no other room for them)
  $("#fd-q").addEventListener("pointerdown", () => { if (FD.fold && FD.tab === "find") { fdFold(false); fdDraw(); } });
  $("#fd-prev").onclick = () => fdStep(-1); $("#fd-next").onclick = () => fdStep(1);
  $("#fd-rep-one").onclick = () => fdReplace("hit");
  $("#fd-rep-all").onclick = () => fdReplace("all");
  $("#fd-list-sw").onclick = () => { fdFold(!FD.fold); if (!FD.fold) { if (FD.tab === "find") fdDraw(); else fdNames(); } };
  // ---- the ⋯ menu (a switch stays open in it to show its state; the rest close it)
  $("#fd-more").onclick = () => fdMenu(!FD.menu, true);
  $("#fd-where-sw").onclick = () => {
    FD.more = !FD.more; fdMenu(false); fdFormMarks(); fdBarH();
    if (FD.more) $("#fd-where").focus();
    else { $("#fd-q").focus(); if (FD.where.trim()) again(0); }
  };
  $("#fd-names-sw").onclick = () => { fdMenu(false); fdTab(FD.tab === "names" ? "find" : "names", true); };
  $("#fd-name-add").onclick = () => {
    fdMenu(false); Object.assign(FD.nm, { edit: null, add: true, addSrc: "", addTr: "", at: "list" });
    fdTab("names", false); $("#nm-add-src")?.focus(); nmSee();
  };
  $("#fd-q").onkeydown = (e) => {
    if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); if (FD.timer) fdRun().then(() => fdStep(e.shiftKey ? -1 : 1)); else fdStep(e.shiftKey ? -1 : 1); }
    else if (e.key === "ArrowDown") {
      if (FD.fold) { fdFold(false); fdDraw(); }
      const r = $("#fd-results .fd-go"); if (r) { e.preventDefault(); r.focus(); }
    }
  };
  $("#fd-rep").onkeydown = (e) => {
    if (e.key !== "Enter" || e.isComposing) return;
    e.preventDefault();
    if (e.ctrlKey || e.metaKey) fdReplace("all"); else fdReplace("hit");
  };
  // ---- under the bar: the results
  const res = $("#fd-results");
  res.addEventListener("click", (e) => {
    const g = e.target.closest("[data-g]"), grp = g ? FD.groups[+g.dataset.g] : null; if (!grp) return;
    const row = e.target.closest(".fd-hit"), line = row ? Number(row.dataset.line) : null;
    if (e.target.closest(".fd-gfold")) { FD.folded.set(grp.page, !fdFolded(grp, +g.dataset.g)); fdDraw(); }
    else if (e.target.closest(".fd-ctx-sw")) { if (FD.ctx.has(grp.page)) FD.ctx.delete(grp.page); else FD.ctx.add(grp.page); fdDraw(); }
    else if (e.target.closest(".fd-rep-page")) fdReplace("page", grp);
    else if (e.target.closest(".fd-rep1")) fdReplace("line", grp, line);
    else if (e.target.closest(".fd-go")) { FD.cur = FD.res.hits.findIndex((h) => h.page === grp.page && h.line === line); fdDraw(); fdJump(grp.page, line, "row"); }
  });
  res.addEventListener("change", (e) => {
    const tick = e.target.closest(".fd-tick"); if (!tick) return;
    const row = tick.closest(".fd-hit"), grp = FD.groups[+row.dataset.g], k = grp.page + "|" + row.dataset.line;
    if (tick.checked) FD.off.delete(k); else FD.off.add(k);
    fdCounts();
  });
  res.addEventListener("keydown", (e) => {
    if ((e.key !== "ArrowDown" && e.key !== "ArrowUp") || !e.target.closest(".fd-go")) return;
    const all = $$("#fd-results .fd-go"), to = all[all.indexOf(e.target.closest(".fd-go")) + (e.key === "ArrowDown" ? 1 : -1)];
    e.preventDefault();
    if (to) to.focus(); else if (e.key === "ArrowUp") $("#fd-q").focus();
  });
  $("#fd-empty").addEventListener("click", (e) => { if (e.target.closest("#fd-todo")) fdTab("names", true); });
  // ---- the bar's own keys: Esc closes the ⋯ menu, an open name form, then the bar; ↑ ↓ in the menu; Alt + C / W / R
  // the three switches, Ctrl / ⌘ + Shift + H the Replace row
  box.onkeydown = (e) => {
    if (e.key === "Escape") {
      if (e.defaultPrevented) return;
      e.preventDefault(); e.stopPropagation();
      if (FD.menu) { fdMenu(false); $("#fd-more").focus(); return; }
      if ((FD.nm.edit != null || FD.nm.add) && e.target.closest(".nm-form")) { nmEditEnd(true); return; }
      fdClose(true); return;
    }
    if (FD.menu && e.target.closest("#fd-menu, #fd-more") && ["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) {
      e.preventDefault();
      const all = fdMenuItems(), i = all.indexOf(document.activeElement), n = all.length;
      const to = e.key === "Home" ? 0 : e.key === "End" ? n - 1 : i < 0 ? 0 : (i + (e.key === "ArrowDown" ? 1 : -1) + n) % n;
      all[to]?.focus(); return;
    }
    if (FD.tab !== "find") return;
    if (e.altKey && !e.ctrlKey && !e.metaKey && ["KeyC", "KeyW", "KeyR"].includes(e.code)) {
      e.preventDefault(); $({ KeyC: "#fd-mc", KeyW: "#fd-ww", KeyR: "#fd-re" }[e.code]).click();
    } else if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.code === "KeyH") { e.preventDefault(); fdRepShow(true, true); }
  };
  fdNamesWire();
  fdTab(FD.tab, false);
}
function fdFormMarks() {
  if (!$("#fd-q")) return;
  for (const [id, on] of [["#fd-mc", FD.mc], ["#fd-ww", FD.ww], ["#fd-re", FD.re], ["#fd-where-sw", FD.more]]) { $(id).setAttribute("aria-pressed", String(on)); $(id).classList.toggle("on", on); }
  $$("#fd-in button").forEach((b) => { const on = (b.dataset.in === "src") === FD.src; b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); });
  $("#fd-more-box").hidden = !FD.more;
  $("#fd-more").classList.toggle("on", FD.re || FD.more);   // a switch of the menu is on: the ⋯ shows it
  for (const b of [$("#fd-rep-sw"), $("#fd-rep-mi")]) { b.setAttribute("aria-expanded", String(FD.showRep)); b.classList.toggle("on", FD.showRep); }
  $("#fd-rep-row").hidden = !FD.showRep;
}
function fdRepShow(on, focus) {
  FD.showRep = !!on; fdFormMarks(); fdRun(); fdBarH();
  if (FD.showRep && FD.fold) fdFold(false);   // Replace works on the listed hits: the list comes back
  if (focus) (FD.showRep && !fdRepOff() ? $("#fd-rep") : $("#fd-q")).focus();
}

// ---------------------------------------------------------------- the search
const fdQuery = () => ({ query: FD.q, in: FD.src ? "source" : "translation", match_case: FD.mc, whole_word: FD.ww, regex: FD.re,
  ...(FD.more && FD.where.trim() ? { source_contains: FD.where } : {}) });   // (only while its field is shown under the bar)
// the project as the search needs it (what goes to the worker: no pictures' data, nothing that cannot be copied)
const fdLite = (j) => ({ options: { src: j.options?.src, dst: j.options?.dst }, pages: j.pages.map((p) => ({ name: p.name,
  units: (p.units || []).map((u) => ({ id: u.id, src: u.src, tr: u.tr, keep: !!u.keep, pending: !!u.pending, sent: !!u.sent })) })) });
/** One call of the engine with a pattern, in the search worker, ended after FD_LIMIT_MS (code slow_pattern). */
function fdWorker(op, args) {
  return new Promise((ok, bad) => {
    let w = null, timer = 0, over = false;
    const err = (code, message) => Object.assign(new Error(message || code), { code });
    const end = (fn, v) => { if (over) return; over = true; clearTimeout(timer); try { w?.terminate(); } catch (e) { /* gone */ } if (FD.worker === stop) FD.worker = null; fn(v); };
    const stop = () => end(bad, err("stale"));
    try { w = new Worker(FD_WORKER_URL, { type: "module" }); } catch (e) { bad(err("no_worker")); return; }
    FD.worker?.(); FD.worker = stop;   // a newer search ends the one before
    timer = setTimeout(() => end(bad, err("slow_pattern")), FD_LIMIT_MS);
    w.onmessage = (e) => { const m = e.data; if (!m || m.id !== 1) return; if (m.ok) end(ok, m.r); else end(bad, err(String(m.code || ""), String(m.message || ""))); };
    w.onerror = (e) => { e.preventDefault?.(); end(bad, err("no_worker")); };
    w.postMessage({ id: 1, op, args });
  });
}
const fdCall = (op, args) => (FD.re ? fdWorker(op, [fdLite(args[0]), ...args.slice(1)]) : Promise.resolve().then(() => FD.core[op](...args)));
function fdRunSoon(ms) { clearTimeout(FD.timer); FD.timer = setTimeout(() => { FD.timer = 0; fdRun(); }, ms); }
async function fdRun() {
  clearTimeout(FD.timer); FD.timer = 0;
  const seq = ++FD.seq, j = MG.job && fdJob();
  if (!j || !FD.core || !FD.open) return;
  FD.err = "";
  if (!FD.q) { FD.res = null; FD.plan = null; fdIndex(); fdDraw(); return; }
  const q = fdQuery();
  try {
    FD.core.compile(q);   // a pattern that does not compile says so at once
    const res = await fdCall("findInProject", [j, q]);
    const plan = FD.showRep && !FD.src && res.total ? await fdCall("replacePlan", [j, q, FD.rep]) : null;
    if (seq !== FD.seq) return;
    FD.res = res; FD.plan = plan; FD.lines = j;   // (the lines the hits are counted in)
  } catch (e) {
    if (seq !== FD.seq || e.code === "stale") return;
    FD.res = null; FD.plan = null;
    const msg = e.message;
    FD.err = e.code === "slow_pattern" ? () => fdW("find.slowPattern") : e.code === "no_worker" ? () => fdW("find.noWorker") : () => fdW("find.badPattern", { msg });
  }
  if (FD.res && FD.cur >= FD.res.hits.length) FD.cur = -1;
  fdIndex(); fdDraw();
}
// the hits by page and line; the plan's new text and hit count per line; why a line of the plan is left out
function fdIndex() {
  FD.groups = []; FD.planMap = new Map(); FD.skipMap = new Map();
  const j = MG.job; if (!j || !FD.res) return;
  const at = new Map(j.pages.map((p, i) => [p.name, i]));
  let g = null;
  FD.res.hits.forEach((h, i) => {
    if (!g || g.page !== h.page) FD.groups.push(g = { page: h.page, pi: at.get(h.page) ?? -1, lines: [], n: 0 });
    let l = g.lines[g.lines.length - 1];
    if (!l || l.line !== h.line) g.lines.push(l = { line: h.line, state: h.state, hits: [] });
    l.hits.push({ ...h, i }); g.n++;
  });
  if (!FD.plan) return;
  let k = 0;
  for (const pg of FD.plan.pages) for (const u of pg.units) FD.planMap.set(pg.page + "|" + u.id, { ...u, n: FD.plan.per?.[k++] || 1 });
  for (const s of FD.plan.skipped) FD.skipMap.set(s.page + "|" + s.line, s.why);
}
const FD_WHY = { kept: "find.kept", waiting: "find.waiting", would_empty: "find.wouldEmpty", too_long: "find.tooLong", unchanged: "find.unchanged",
  same: "find.unchanged", changed: "find.changedMeanwhile", page_waiting: "find.pageWaiting" };
const fdWhy = (why) => fdW(FD_WHY[why] || "find.unchanged");
/** Why no Replace is offered at all right now ("" = it is offered). */
function fdRepOff() {
  if (FD.src) return fdW("find.srcOnly");
  if (fdActive() || FD.busy) return fdW("find.busy");
  if (FD.sent) return fdW("find.sent");
  return "";
}
/** Why this hit line cannot be replaced now ("" = it can). */
function fdLineOff(g, l) {
  if (l.state === "kept") return fdW("find.kept");
  if (l.state === "waiting") return fdW("find.waiting");
  // (before the plan's own reasons: the plan is made from the saved lines, not from what is typed on that page)
  if (MG.dirty.has(g.pi) && !fdKeeps()) return fdW("find.unsaved");
  const k = g.page + "|" + l.line;
  if (FD.skipMap.has(k)) return fdWhy(FD.skipMap.get(k));
  if (!FD.planMap.has(k)) return fdW("find.unchanged");
  if (!fdMulti() && g.pi !== MG.page) return fdW("find.cloudOpen");
  return "";
}
const fdReplacing = () => FD.showRep && !!FD.plan && !fdRepOff();
const fdFolded = (g, gi) => (FD.folded.has(g.page) ? FD.folded.get(g.page) : gi >= FD_DRAWN);
// the ticked lines of a group that can be replaced now -> [{line, unit, n}]
function fdTicked(g) {
  if (!fdReplacing()) return [];
  return g.lines.filter((l) => !fdLineOff(g, l) && !FD.off.has(g.page + "|" + l.line)).map((l) => ({ line: l.line, ...FD.planMap.get(g.page + "|" + l.line) }));
}

// ---------------------------------------------------------------- the results, drawn
function fdMark(text, hits, cur, old) {   // the searched text with its hits marked
  let out = "", at = 0;
  for (const h of hits) {
    out += esc(text.slice(at, h.start)) + `<mark class="${old ? "fd-old" : ""}${h.i === cur ? " cur" : ""}">${esc(text.slice(h.start, h.end))}</mark>`;
    at = h.end;
  }
  return out + esc(text.slice(at));
}
function fdGroupBody(g, gi) {
  const j = FD.lines || MG.job, p = j.pages[g.pi]; if (!p) return "";
  const sl = esc(j.options?.src || ""), dl = esc(j.options?.dst || ""), rep = fdReplacing();
  const byId = new Map(g.lines.map((l) => [l.line, l])), units = p.units || [], show = new Set();
  units.forEach((u, i) => { if (byId.has(u.id)) { show.add(i - 1); show.add(i); show.add(i + 1); } });
  let h = "";
  units.forEach((u, i) => {
    if (!show.has(i)) return;
    const l = byId.get(u.id);
    if (!l) {   // a neighbour line: dimmed, only to read
      h += `<div class="fd-row fd-ctx"><span class="fd-n">${u.id}</span><span class="fd-src" lang="${sl}">${esc(u.src || "")}</span><span class="fd-tr" lang="${dl}">${esc(u.tr || "")}</span></div>`;
      return;
    }
    const off = rep ? fdLineOff(g, l) : "", pl = rep && !off ? FD.planMap.get(g.page + "|" + u.id) : null;
    const cur = FD.cur >= 0 && l.hits.some((x) => x.i === FD.cur);
    const src = FD.src ? fdMark(u.src || "", l.hits, FD.cur, false) : esc(u.src || "");
    const tr = FD.src ? esc(u.tr || "") : fdMark(u.tr || "", l.hits, FD.cur, !!pl) + (pl ? `<span class="fd-new">→ ${esc(pl.tr)}</span>` : "");
    // under the translation: the line's state as a chip (kept, waiting), or in words why it has no tick box
    const chip = l.state === "kept" ? `<span class="fd-chip" title="${esc(fdW("find.kept"))}">${esc(fdW("find.chipKept"))}</span>`
      : l.state === "waiting" ? `<span class="fd-chip" title="${esc(fdW("find.waiting"))}">${esc(fdW("find.chipWaiting"))}</span>` : "";
    const why = rep && off && !chip ? `<span class="fd-why">${esc(off)}</span>` : "";
    const tick = !rep ? "" : off ? `<span class="fd-notick" title="${esc(off)}">${why ? "" : `<span class="fd-sr">${esc(off)}</span>`}</span>`
      : `<input type="checkbox" class="fd-tick"${FD.off.has(g.page + "|" + u.id) ? "" : " checked"} aria-label="${esc(fdW("find.tick", { n: u.id }))}" title="${esc(fdW("find.tick", { n: u.id }))}">`;
    // a row: [tick box] [line number, original, translation: one button that goes to the line] [its own Replace]
    h += `<div class="fd-row fd-hit${cur ? " cur" : ""}${rep ? " fd-rep" : ""}" data-g="${gi}" data-line="${u.id}">${tick}`
      + `<button type="button" class="fd-go" title="${esc(fdW("find.go"))}"><span class="fd-n">${u.id}</span><span class="fd-src" lang="${sl}">${src}</span>`
      + `<span class="fd-trc"><span class="fd-tr" lang="${dl}">${tr}</span>${chip}${why}</span></button>`
      + (rep ? `<span class="fd-side">${off ? "" : `<button type="button" class="ghost sm fd-rep1">${esc(fdW("find.replaceOne"))}</button>`}</span>` : "") + `</div>`;
  });
  return h;
}
function fdDraw() {
  const box = $("#fd-results"); if (!box || !FD.open) return;
  const j = MG.job, a = document.activeElement;
  // a redraw keeps the keyboard's place in the results (the row's button, its tick box or its Replace)
  const row = a && box.contains(a) ? a.closest(".fd-hit, .fd-ghead") : null;
  const keep = row ? { g: (row.closest("[data-g]") || row).dataset.g, line: row.dataset.line, cls: ["fd-go", "fd-tick", "fd-rep1", "fd-gfold", "fd-rep-page"].find((c) => a.classList.contains(c)) } : null;
  let h = "";
  if (j && FD.res && FD.groups.length) {
    h = `<div class="fd-cols" aria-hidden="true"><span></span><span>${esc(fdW("find.colSrc"))}</span><span>${esc(fdW("find.colTr"))}</span></div>`;
    FD.groups.forEach((g, gi) => {
      const fold = fdFolded(g, gi), n = fdTicked(g).reduce((s, x) => s + x.n, 0);
      h += `<section class="fd-group${FD.ctx.has(g.page) ? " ctx-open" : ""}" data-g="${gi}"><div class="fd-ghead" data-g="${gi}">`
        + `<button type="button" class="fd-gfold" aria-expanded="${!fold}" aria-controls="fd-gb-${gi}">${fdIco(fold ? "chev-right" : "chev-down")}<span>${esc(fdW("find.page", { n: fdPageNo(g.page) }))} · ${esc(fdWn("find.pageHits", g.n))}</span></button>`
        + (fdReplacing() && !fold ? `<button type="button" class="ghost sm fd-rep-page"${n ? "" : " disabled"}>${esc(fdW("find.replacePage", { n }))}</button>` : "")
        + `</div><div class="fd-gbody" id="fd-gb-${gi}"${fold ? " hidden" : ""}>`
        + (fold ? "" : `<button type="button" class="link fd-ctx-sw" aria-expanded="${FD.ctx.has(g.page)}">${esc(fdW("find.neighbours"))}</button>` + fdGroupBody(g, gi)) + `</div></section>`;
    });
  }
  box.innerHTML = h;
  // with Replace open every row ends in a column for its own Replace: one width for all rows (the widest), so that the
  // translations stay in line with each other and with the heads above them
  box.classList.toggle("rep", fdReplacing());
  box.style.removeProperty("--fd-side");
  let sw = 0; for (const s of box.querySelectorAll(".fd-side")) sw = Math.max(sw, Math.ceil(s.getBoundingClientRect().width));
  if (sw) box.style.setProperty("--fd-side", sw + "px");
  if (keep) {
    const g = box.querySelector(`.fd-group[data-g="${keep.g}"]`);
    const el = g && keep.cls ? (keep.line != null ? g.querySelector(`.fd-hit[data-line="${keep.line}"] .${keep.cls}`) : g.querySelector("." + keep.cls)) : null;
    (el && !el.disabled ? el : g?.querySelector(".fd-go, .fd-gfold") || $("#fd-q")).focus({ preventScroll: true });
  }
  fdCardDraw(); fdEmptyDraw();
  fdStatus();
}
// nothing typed yet: the proper nouns to check, as a way to their list
function fdEmptyDraw() {
  const em = $("#fd-empty"); if (!em) return;
  const show = !FD.q && !!FD.todo;
  em.hidden = !show;
  const h = show ? `<button type="button" class="link fd-todo" id="fd-todo">${fdIco("tag")}<span>${esc(fdWn("names.dot", FD.todo))}</span> ›</button>` : "";
  if (em.innerHTML !== h) em.innerHTML = h;
}
// the Replace buttons' numbers after a tick changed (no redraw)
function fdCounts() {
  $$("#fd-results .fd-group").forEach((el) => {
    const g = FD.groups[+el.dataset.g], b = el.querySelector(".fd-rep-page"); if (!g || !b) return;
    const n = fdTicked(g).reduce((s, x) => s + x.n, 0);
    b.textContent = fdW("find.replacePage", { n }); b.disabled = !n;
  });
  fdStatus();
}
// the count line, the Replace row's state, what the last replace did
function fdStatus() {
  const st = $("#fd-status"); if (!st || !FD.open) return;
  const q = $("#fd-q"), res = FD.res;
  q.setAttribute("aria-invalid", String(!!FD.err));
  let s;
  if (FD.err) s = tWords(FD.err);
  else if (!FD.q) s = fdW("find.empty");
  else if (!res) s = "";
  else if (!res.total) s = fdW("find.none", { q: FD.q }) + " " + fdW("find.noneHint");
  else s = fdW("find.count", { hits: fdWn("find.pageHits", res.total), pages: fdWn("n.pages", res.pages) }) + (res.truncated ? " · " + fdW("find.countMore", { n: res.hits.length }) : "");
  st.classList.toggle("err", !!FD.err);
  if (st.textContent !== s) st.textContent = s;
  $("#fd-prev").disabled = $("#fd-next").disabled = !res?.hits.length;
  // in the field's end: "3 of 12" (the hit shown), the number of hits before one is shown, "No hits"
  const pos = $("#fd-pos"), n0 = res ? res.hits.length + (res.truncated ? "+" : "") : "";
  const ps = !FD.q || FD.err || !res ? "" : !res.total ? fdW("find.posNone") : FD.cur >= 0 ? fdW("find.pos", { i: FD.cur + 1, n: n0 }) : fdWn("find.pageHits", res.total);
  if (pos.textContent !== ps) pos.textContent = ps;
  pos.classList.toggle("none", !!res && !res.total && !!FD.q);
  // the Replace row
  const off = fdRepOff(), all = $("#fd-rep-all"), note = $("#fd-rep-note");
  let n = 0, pages = 0, why = FD.showRep ? off : "";
  if (FD.showRep && !off) for (const g of FD.groups) { const t = fdTicked(g); if (t.length) { pages++; n += t.reduce((x, y) => x + y.n, 0); } }
  // more hits than listed: Replace all acts on every hit unless a tick was taken out (the plan holds them all)
  if (FD.showRep && !off && res?.truncated && FD.plan && !FD.off.size && fdMulti()) { n = FD.plan.hits; pages = FD.plan.pages.length; }
  if (FD.showRep && !off && !fdMulti()) why = fdW("find.cloudOpen");
  all.textContent = fdW("find.replaceAll", { n });
  all.disabled = !!off || !n || !fdMulti();
  $("#fd-rep-one").disabled = !!off || !FD.plan || !res?.hits.length;
  $("#fd-rep").disabled = !!off && !FD.busy && FD.src;
  if (FD.busy) why = MG.job?.state === "lettering" ? prWord(MG.job, { stage: true }) : fdW("find.working");
  note.hidden = !why; if (note.textContent !== why) note.textContent = why;
  fdAfterDraw();
}
function fdAfterDraw() {
  const box = $("#fd-after"), a = FD.after; if (!box) return;
  box.hidden = !a;
  if (!a) { box.innerHTML = ""; return; }
  const had = box.contains(document.activeElement);
  let h = `<p class="${a.fail ? "err" : ""}">${esc(tWords(a.text))}</p>`;
  const note = a.note ? tWords(a.note) : "";
  if (note) h += `<p>${esc(note)}</p>`;
  if (a.skipped?.length) h += `<details class="fd-skips"><summary>${esc(fdWn("find.skipped", a.skipped.length))}</summary><ul>`
    + a.skipped.slice(0, 200).map((s) => `<li>${esc(fdW("find.skippedLine", { page: fdPageNo(s.page), line: s.line, why: fdWhy(s.why) }))}</li>`).join("") + `</ul></details>`;
  // Undo all: the local app, while the answer's steps are the pages' newest ones (until the next change or search)
  if ((a.steps?.length && !inCloud()) || (a.put && fdKeeps() && kpPutOpen(a.put).length)) h += `<button type="button" class="ghost sm" id="fd-undo-all"${fdActive() || FD.busy ? " disabled" : ""}>${fdIco("undo")}<span>${esc(fdW("find.undoAll"))}</span></button>`;
  box.innerHTML = h;
  const u = $("#fd-undo-all"); if (u) { u.onclick = fdUndoAll; if (had) u.focus({ preventScroll: true }); }
}

// ---------------------------------------------------------------- next / previous hit, going to a line
function fdStep(d) {
  const hits = FD.res?.hits || []; if (!hits.length) return;
  FD.cur = FD.cur < 0 ? (d > 0 ? 0 : hits.length - 1) : (FD.cur + d + hits.length) % hits.length;
  const h = hits[FD.cur];
  FD.folded.set(h.page, false);
  fdDraw();
  $("#fd-results .fd-hit.cur")?.scrollIntoView({ block: "nearest" });
  fdJump(h.page, h.line, "step");
}
/** Show a hit's line: its page (asking as a page turn does when the open one has unsaved edits), its row in the lines
 *  table marked, its place on the page outlined and flashing. The results fold away under the bar so that the page is in
 *  view (≡ or typing brings them back). how "row": a click or Enter on a result (the keyboard goes to the line's row);
 *  "step": next / previous from the bar (the keyboard stays there). */
function fdJump(page, line, how) {
  const j = MG.job, i = j ? j.pages.findIndex((p) => p.name === page) : -1;
  if (i < 0) return false;
  // (✎ Edit mode with changes not applied: the question first; the hit is gone to once it is answered)
  if (i !== MG.page) { mgGo(i - MG.page, () => { if (MG.page === i) fdJump(page, line, how); }); if (MG.page !== i) return false; }
  fdFold(true);
  const row = $(`#mg-units .mg-unit[data-u="${Number(line)}"]`);
  if (row) {
    $$("#mg-units .mg-unit").forEach((r) => { r.classList.toggle("sel", r === row); if (how === "row") r.setAttribute("tabindex", r === row ? "0" : "-1"); });
    if (how === "row") row.focus({ preventScroll: true });   // (as lines.js lnFocusRow, without scrolling away from the page)
  }
  fdFlash(line);
  if (window.edOn?.()) window.edPick?.(Number(line), { open: true });   // (✎ Edit mode: its box chosen, the row and the box in sight)
  return true;
}
// the outline of a hit on the page: flashes three times, stays a few seconds, fades (another hit, another page or the
// bar closed: it goes at once)
const FD_LIT_MS = 6000;
function fdUnflash() {
  clearTimeout(FD.litT); FD.litT = 0; FD.lit = null;
  $$("#mg-stage .fd-flash").forEach((e) => e.remove());
}
function fdFlash(line) {
  const p = mgCur(), u = p?.units?.find((x) => x.id === Number(line));
  fdUnflash();
  if (!u || !p.w || !p.h) return;
  FD.lit = { page: p.name, line: Number(line) };
  const ok = (b) => Array.isArray(b) && b.length === 4 && b.every((v) => Number.isFinite(Number(v)));
  // on the translated page the place of the new letters (the line's own text box, else where it was lettered)
  // (a box moved here and not applied yet: where it stands now)
  const mv = window.frApplyFields?.()?.units?.[String(u.id)];
  const boxOf = (tr) => (tr && ok(mv) ? mv : tr && ok(u.box) ? u.box : tr && ok(u.area) ? u.area : u.bbox).map(Number);
  let first = null;
  for (const wrap of $$("#mg-stage .mg-imgwrap")) {
    const tr = !!wrap.closest(".mg-tr");
    if ($$("#mg-stage .mg-imgwrap").length > 1 && tr === FD.src) continue;   // side by side: on the searched side only
    const [x0, y0, x1, y1] = boxOf(tr), el = document.createElement("div");
    el.className = "fd-flash"; el.setAttribute("aria-hidden", "true");
    el.style.cssText = `left:${x0 / p.w * 100}%;top:${y0 / p.h * 100}%;width:${(x1 - x0) / p.w * 100}%;height:${(y1 - y0) / p.h * 100}%`;
    wrap.append(el); first = first || el;
  }
  if (!first) { FD.lit = null; return; }
  FD.litT = setTimeout(() => {
    $$("#mg-stage .fd-flash").forEach((e) => e.classList.add("out"));
    FD.litT = setTimeout(fdUnflash, 700);
  }, FD_LIT_MS);
  // into sight between the bar and the window's bottom (a phone: above its tab bar), the window scrolled by hand as the
  // reader does; only once the page just turned to has its pictures (until then they take no room: the place measured
  // would be wrong), at most 3 s, and only if no other hit was gone to meanwhile
  const lit = FD.lit, wait = $$("#mg-stage img").filter((i) => !i.complete)
    .map((i) => new Promise((ok) => { i.addEventListener("load", ok, { once: true }); i.addEventListener("error", ok, { once: true }); }));
  Promise.race([Promise.all(wait), new Promise((ok) => setTimeout(ok, 3000))]).then(() => requestAnimationFrame(() => {
    if (FD.lit !== lit || !first.isConnected || window.edOn?.()) return;   // (✎ Edit mode: edPick brought it into sight)
    const r = first.getBoundingClientRect(), top = ($("#fd")?.getBoundingClientRect().bottom || 0) + 16;
    const bot = innerHeight - (parseFloat(getComputedStyle(document.documentElement).scrollPaddingBottom) || 0) - 24;
    if (r.top < top || r.bottom > bot) scrollTo({ top: Math.max(0, scrollY + r.top - top - Math.max(0, (bot - top - r.height) / 2)), behavior: fdMotion() });
  }));
}

// ---------------------------------------------------------------- a change, sent
/** what "replace" | "names"; pages [{page, units: [{id, tr, was}]}]; names {set?, done?} | null.
 *  -> {pages: [{page, lines, step}], lines, skipped, lettering} (the local app's answer; the online service: sent). */
async function fdSend(what, pages, names) {
  const id = MG.job.id, path = `/api/projects/${encodeURIComponent(id)}`;
  if (fdMulti()) {
    if (!inCloud()) return postJSON(path + "/edits", { what, ...(pages.length ? { pages } : {}), ...(names ? { names } : {}) });
    // the online service: one sealed task; its outcome comes with the next detail (a higher rev, or the project's code)
    const s = { job: id, rev: Number(MG.job.rev || 0), upd: Number(MG.job.updated || 0), at: Date.now(), seen: false };
    await cloudTask(id, "edit", { edits: pages, what, ...(names ? { names } : {}) });
    FD.sent = s;
    clearInterval(FD.sentT); FD.sentT = setInterval(() => { if (FD.sent) mgRefresh(); else { clearInterval(FD.sentT); FD.sentT = 0; } }, 2000);
    return { sent: true, pages: pages.map((p) => ({ page: p.page, lines: p.units.length, step: null })), lines: pages.reduce((n, p) => n + p.units.length, 0), skipped: [], lettering: "queued" };
  }
  // without the multi-page edit: one page, through its own edit (the lines' new text only)
  if (pages.length !== 1 || names) { const k = "find.cloudOpen", e = new Error(fdW(k)); e.say = () => fdW(k); throw e; }
  const body = { page: pages[0].page, units: pages[0].units.map((u) => ({ id: u.id, tr: u.tr })) };
  if (inCloud()) { const j = MG.job, p = j.pages.find((x) => x.name === body.page); await cloudTask(id, "edit", body); if (p) mgSentAdd(j, p, body); }
  else await postJSON(path + "/edit", body);
  return { sent: inCloud(), pages: [{ page: body.page, lines: body.units.length, step: null }], lines: body.units.length, skipped: [], lettering: inCloud() ? "queued" : "done" };
}
// the sealed task of fdSend, settled by the project read again (as lines.js mgSentSync does for a page's edit).
// status.json after the task: done = rev up; refused on a finished project = still done, the
// refusal's error_code and note_code "edit_failed"; refused on a project that is not finished = as it was (its own earlier
// codes, a new `updated`); lines written but their lettering stopped = failed, note_code "edit_partial", rev up (the lines
// stay changed; ▶ Continue letters the pages)
function fdSentSettle() {
  const s = FD.sent, j = MG.job; if (!s || !j || j.id !== s.job) return;
  if (mgActive(j.state)) { s.seen = true; return; }
  const up = Number(j.rev || 0) > s.rev, fresh = s.seen || Number(j.updated || 0) > s.upd;
  const failed = !!j.error_code && j.note_code === "edit_failed", partial = up && j.note_code === "edit_partial";
  const fail = (text) => {
    FD.sent = null;
    if (FD.after) FD.after = { text, fail: true }; if (FD.nm.msg) FD.nm.msg = { text, fail: true };
    toast(text, true, 9000);
  };
  if (partial) fail(() => fdW("find.sentPartial"));
  else if (!failed && up) { FD.sent = null; if (FD.after) FD.after.note = () => fdW("find.sentDone"); if (FD.nm.msg?.sent) FD.nm.msg.sent = () => fdW("find.sentDone"); }
  // the code is the edit's own only with "edit_failed" (a project kept as it was shows its earlier code); none came: no_news
  else if (fresh) { const code = j.error_code; fail(failed ? () => fdW("find.sentFail", { code }) : () => fdW("find.sentRefused")); }
  else if (Date.now() - s.at > FD_SENT_WAIT) fail(() => fdW("find.sentFail", { code: "no_news" }));
  else return;
  if (FD.open) { if (FD.tab === "names") fdNames(); FD.gate = ""; }
}
// (called inside a recipe: our own words for the refusal are worded again; a server's sentence stays as it came)
const fdErrText = (e) => (e.say ? tWords(e.say) : inCloud() && typeof cryptText === "function" ? cryptText(e) : e.message);
/** What a change came to, over the page while its place in the list is out of sight (the list folded, the bar closed). */
function fdTold(m) { if (m && (FD.fold || !FD.open)) toast(m.text, !!m.fail, m.fail ? 9000 : 6000); }
/** Replace: kind "all" (every ticked hit), "page" (a group's), "line" (one row's), "hit" (the current hit, then the next). */
async function fdReplace(kind, g, line) {
  if (!MG.job || !FD.showRep || !FD.plan || fdRepOff() || FD.busy) return;
  // an Apply is on its way: the replace is taken once its lines are saved, from the lines as they are then (as Undo waits)
  if (MG.applyRun && typeof ED !== "undefined" && ED.open) {
    const page = g?.page;
    edAfterApply(async () => { await fdRun(); const now = page && FD.groups.find((x) => x.page === page); if (!page || now) return fdReplace(kind, now, line); });
    return;
  }
  const j = MG.job, keeps = fdKeeps(), per = new Map();   // "page|line" -> its hits, for the count
  let pages = [], skipped = [];
  const add = (page, units) => { if (units.length) pages.push({ page, units: units.map((u) => { per.set(page + "|" + u.id, u.n || 1); return { id: u.id, tr: u.tr, was: u.was }; }) }); };
  if (kind === "hit") {
    if (FD.cur < 0) { fdStep(1); return; }
    const h = FD.res.hits[FD.cur], grp = FD.groups.find((x) => x.page === h.page), l = grp?.lines.find((x) => x.line === h.line);
    if (!l || fdLineOff(grp, l)) { fdStep(1); return; }
    let one;
    try { one = await fdCall("replacePlan", [FD.lines || j, fdQuery(), FD.rep, [{ page: h.page, line: h.line, start: h.start }]]); }
    catch (e) { toast(tLater(fdW, "find.failed", { msg: e.message }), true); return; }
    for (const pg of one.pages) add(pg.page, pg.units.map((u) => ({ ...u, n: 1 })));
    if (!pages.length) { fdStep(1); return; }
  } else if (kind === "line") {
    const l = g.lines.find((x) => x.line === line); if (!l || fdLineOff(g, l)) return;
    add(g.page, [FD.planMap.get(g.page + "|" + line)]);
  } else {
    const whole = kind === "all" && FD.res.truncated && !FD.off.size && fdMulti();   // more hits than listed: the whole plan
    if (whole) for (const pg of FD.plan.pages) { if (keeps || !MG.dirty.has(j.pages.findIndex((p) => p.name === pg.page))) add(pg.page, pg.units.map((u) => FD.planMap.get(pg.page + "|" + u.id))); }
    else for (const grp of kind === "page" ? [g] : FD.groups) add(grp.page, fdTicked(grp).map((x) => FD.planMap.get(grp.page + "|" + x.line)));
    const inScope = (s) => kind === "all" || s.page === g.page;
    skipped = FD.plan.skipped.filter((s) => s.why !== "unchanged" && inScope(s));
  }
  if (!pages.length) return;
  const hits = [...per.values()].reduce((a, b) => a + b, 0);
  if (keeps) {
    if (MG.job !== j || !fdKeeps()) return;   // (another project, or Edit mode closed, while the plan was made)
    const at = kind === "hit" ? FD.cur : -1, did = kpPut(pages);
    FD.after = { text: did.lines ? () => fdW("find.done", { n: hits, pages: fdWn("n.pages", did.pages) }) : () => fdW("find.doneNone"),
      note: () => (kpPutOpen(did.put).length ? fdW("find.notYet") : ""), skipped, steps: [], put: did.put };
    FD.off.clear(); if (kind !== "hit" || !did.lines) fdTold(FD.after);   // (one hit replaced: the page shows it)
    await fdRun(); FD.gate = fdGateSig();
    if (kind === "hit" && FD.res?.hits.length) { FD.cur = Math.min(at, FD.res.hits.length) - 1; fdStep(1); }
    return;
  }
  if (pages.length > 1 && !confirm(fdW("find.confirmAll", { hits: fdWn("find.pageHits", hits), pages: fdWn("n.pages", pages.length) }))) return;
  const id = j.id, next = kind === "hit" ? FD.cur : -1;
  let shown = false;   // (one hit replaced: the page shows it, and the next hit is gone to)
  FD.busy = true; FD.after = null; fdStatus(); fdDraw();
  try {
    const r = await fdSend("replace", pages, null);
    const left = new Set((r.skipped || []).map((s) => s.page + "|" + s.line));
    const done = [...per].filter(([k]) => !left.has(k)).reduce((a, [, n]) => a + n, 0), np = (r.pages || []).length;
    FD.after = { text: r.sent ? () => fdW("find.sent") : done ? () => fdW("find.done", { n: done, pages: fdWn("n.pages", np) }) : () => fdW("find.doneNone"),
      note: !r.sent && r.lettering === "queued" ? () => fdW("find.queued") : "", skipped: [...skipped, ...(r.skipped || [])],
      steps: (r.pages || []).filter((p) => p.step).map((p) => ({ page: p.page, step: p.step })) };
    FD.off.clear(); shown = kind === "hit" && !r.sent && done > 0;
  } catch (e) {
    if (!e.stale) FD.after = { text: () => fdW("find.failed", { msg: fdErrText(e) }), fail: true };
  } finally { FD.busy = false; }
  if (MG.job?.id !== id) return;
  if (!shown) fdTold(FD.after);
  // the project read again: the lines table, the pictures, and this search over the new lines
  await mgLoad(); await mgOpen(id, true);
  window.histRefresh?.();
  if (!FD.open) return;
  await fdRun();   // (the read above started one too: the newer one counts)
  FD.gate = fdGateSig();
  if (kind === "hit" && FD.res?.hits.length) { FD.cur = Math.min(next, FD.res.hits.length) - 1; fdStep(1); }
}
async function fdUndoAll() {
  const a = FD.after, j = MG.job;
  if (a?.put && j && !FD.busy && fdKeeps()) {   // (not applied yet: the lines read as before the Replace; one changed by hand since stays)
    const did = kpPut(kpPutOpen(a.put).map(({ page, units }) => ({ page, units: units.map((u) => ({ id: u.id, tr: u.was, was: u.tr })) })));
    FD.after = { text: () => fdW("find.undone", { pages: fdWn("n.pages", did.pages) }) }; fdTold(FD.after);
    await fdRun(); FD.gate = fdGateSig();
    return;
  }
  if (!a?.steps?.length || !j || FD.busy || fdActive()) return;
  const id = j.id, steps = a.steps;
  let ok = 0, bad = 0;
  FD.busy = true; a.steps = []; fdStatus();
  for (const s of steps) {
    try { await postJSON(`/api/projects/${encodeURIComponent(id)}/history/${encodeURIComponent(s.page)}/undo`, { step: s.step }); ok++; }
    catch (e) { bad++; }   // (the page moved on since: its newest step is another one; it is left as it is)
  }
  FD.busy = false;
  FD.after = { text: bad ? () => fdW("find.undoSome", { pages: fdWn("n.pages", ok), q: bad }) : () => fdW("find.undone", { pages: fdWn("n.pages", ok) }) };
  if (MG.job?.id !== id) return;
  fdTold(FD.after);
  await mgLoad(); await mgOpen(id, true);
  window.histRefresh?.();
  if (FD.open) { await fdRun(); FD.gate = fdGateSig(); }
}

// ---------------------------------------------------------------- 📛 the proper nouns: their change, shared by their card and their list
const nmCanChange = () => fdMulti();
const nmSplit = (s) => String(s || "").split(/[,、，]/).map((x) => x.trim()).filter(Boolean);
// (the core's rule, the server's: 1 … 40 characters on one line, no control character; without the core nothing is sent)
const nmBadName = (s) => !FD.core || FD.core.badName(String(s ?? ""));
// what is typed, in the form nmBadName checks and the server counts (NFC, trimmed: find_core nameForm). A row's source is
// sent as the list has it (it names that entry)
const nmForm = (s) => (FD.core ? FD.core.nameForm(String(s ?? "")) : String(s ?? "").trim());
// the name fields' own cap (UTF-16 units): never below what a name nmBadName passes can take as typed (written decomposed,
// a Hangul syllable is 3 units; a character outside the BMP is 2), so a paste is never cut short; the rule is nmBadName's
const NM_INPUT_MAX = 160;
const nmLater = () => (Array.isArray(MG.job?.names?.later) ? MG.job.names.later.filter((it) => it && typeof it.src === "string") : []);
const nmOff = () => (Array.isArray(MG.job?.names?.off) ? MG.job.names.off.filter((s) => typeof s === "string") : []);
/** The line changes of several name changes at once, one after the other on a copy of the lines (a line that holds two
 *  of the names is changed once, from its text now to its last text). items: [{src, from: [..], to}] -> {pages, lines} */
function nmPlanMany(items) {
  const j = MG.job, work = fdLite(j), first = new Map();
  for (const it of items) {
    if (!it.from.length) continue;
    let plan; try { plan = FD.core.namePlan(work, it.src, it.from, it.to); } catch (e) { continue; }
    for (const pg of plan.pages) {
      const wp = work.pages.find((p) => p.name === pg.page);
      for (const u of pg.units) { const k = pg.page + "|" + u.id; if (!first.has(k)) first.set(k, u.was); wp.units.find((x) => x.id === u.id).tr = u.tr; }
    }
  }
  const pages = [];
  for (const p of work.pages) {
    const units = p.units.filter((u) => first.has(p.name + "|" + u.id) && first.get(p.name + "|" + u.id) !== u.tr).map((u) => ({ id: u.id, tr: u.tr, was: first.get(p.name + "|" + u.id) }));
    if (units.length) pages.push({ page: p.name, units });
  }
  return { pages, lines: pages.reduce((n, p) => n + p.units.length, 0) };
}
// what saving the open editor (a row's, or + Proper noun) would do: {to, plan, lines, why (cannot be saved: the reason, or "-")}
function nmDraft() {
  const j = MG.job, add = FD.nm.add, src = add ? nmForm(FD.nm.addSrc) : FD.nm.edit, to = nmForm(add ? FD.nm.addTr : FD.nm.tr);
  const row = add ? null : fdNameRows().find((r) => r.source === src), old = row ? row.reading : "";
  const out = { src, to, old, plan: null, lines: 0, why: "" };
  if (!String(src || "").trim() || !to) { out.why = "-"; return out; }   // (a field still empty: nothing to save yet, nothing to say)
  if (nmBadName(src) || nmBadName(to)) { out.why = fdW("names.bad"); return out; }
  const also = add ? [] : nmSplit(FD.nm.also);
  if (!add && to === old && !also.length && row?.by !== "model") { out.why = "-"; return out; }   // (saving a model's reading as it is makes it yours)
  if (fdActive()) return out;   // at work: the name is stored for the pages to come, no line is changed now
  const from = [old, ...also, ...nmLater().filter((it) => it.src === src).map((it) => it.from)].filter((f) => f && f !== to);
  try { out.plan = FD.core.namePlan(fdJob(), src, from, to); } catch (e) { out.why = fdW("names.bad"); return out; }
  out.lines = out.plan.lines;
  if (!fdKeeps() && out.plan.pages.some((pg) => MG.dirty.has(j.pages.findIndex((p) => p.name === pg.page)))) out.why = fdW("find.unsaved");
  return out;
}
// a proper noun is changed in its card under the bar (tab "find") or in the list (tab "names"): the box shown, drawn again
const nmBox = () => $(FD.tab === "names" ? "#fd-names" : "#fd-card");
const nmRedraw = () => (FD.tab === "names" ? fdNames() : fdCardDraw());
function nmEditStart(src) {
  const row = fdNameRows().find((r) => r.source === src); if (!row || !nmCanChange()) return;
  Object.assign(FD.nm, { edit: src, tr: row.reading, also: "", add: false, at: FD.tab === "names" ? "list" : "card" });
  nmRedraw();
  const f = nmBox()?.querySelector(".nm-in-tr"); if (f) { f.focus(); f.select(); }
  nmSee();
}
/** A form just opened, its buttons too, into sight: the list or the card scrolls as far as that needs, no further. */
function nmSee() { nmBox()?.querySelector(".nm-form:not([hidden]) .nm-form-btns")?.scrollIntoView({ block: "nearest" }); }
function nmEditEnd(focus) {
  const src = FD.nm.edit, add = FD.nm.add;
  Object.assign(FD.nm, { edit: null, tr: "", also: "", add: false, addSrc: "", addTr: "" });
  nmRedraw();
  if (!focus) return;
  if (FD.tab === "find") ($("#fd-card .nm-edit") || $("#fd-q"))?.focus();
  else (add ? $("#nm-add-sw") : $$("#fd-names .nm-row").find((r) => r.dataset.src === src) || $("#fd-names-back"))?.focus();
}
function nmFormSync() {   // the open editor's button and note follow what is typed
  const box = nmBox(), b = box?.querySelector(".nm-save"), note = box?.querySelector(".nm-why"); if (!b) return;
  const d = nmDraft();
  b.textContent = d.lines ? fdWn("names.save", d.lines) : fdW("names.saveNone");
  b.disabled = !!d.why || FD.busy;
  const why = d.why && d.why !== "-" ? d.why : "";
  if (note) { note.hidden = !why; note.textContent = why; }
  const use = box.querySelector(".nm-add-use");
  if (use) {   // + Proper noun: how many lines print what is typed
    const s = nmForm(FD.nm.addSrc); let n = 0, p = 0;
    if (s && !nmBadName(s)) for (const pg of MG.job.pages) { let any = false; for (const u of pg.units || []) if (FD.core.sourcePrints(u.src, s)) { n++; any = true; } if (any) p++; }
    use.textContent = s ? fdW("names.use", { lines: fdWn("n.lines", n), pages: fdWn("n.pages", p) }) : "";
  }
}
async function nmSend(names, pages, say, put = null) {   // (put: ✎ Edit mode, the lines' new texts: changes there once the name is saved)
  const id = MG.job.id;
  FD.busy = true; nmFormSync();
  try {
    const r = await fdSend("names", pages, names);
    FD.nm.msg = say(put && MG.job?.id === id ? { ...r, ...kpPut(put) } : r);
    if (r.sent && !put) FD.nm.msg.sent = () => fdW("find.sent");
    Object.assign(FD.nm, { edit: null, tr: "", also: "", add: false, addSrc: "", addTr: "" });
  } catch (e) {
    if (!e.stale) FD.nm.msg = { text: () => fdW("names.failed", { msg: fdErrText(e) }), fail: true };
  } finally { FD.busy = false; }
  if (MG.job?.id !== id) return;
  fdTold(FD.nm.msg);
  // the answer takes the keyboard where it is drawn first: the project's event (the cloud's poll) can draw it before the
  // reread below ends; a place the keyboard moves to after the answer stays (fdNames)
  FD.nm.toMsg = document.activeElement || document.body;
  try {
    // (changes not applied yet: read again without drawing the open page anew, as while somebody types)
    if (put) await mgRefresh(); else { await mgLoad(); await mgOpen(id, true); }
    window.histRefresh?.();
    if (FD.open) nmRedraw();
  } finally { FD.nm.toMsg = null; }
}
async function nmSave() {
  if (MG.applyRun && !FD.busy && typeof ED !== "undefined" && ED.open) { edAfterApply(nmSave); return; }   // (as fdReplace)
  const d = nmDraft(); if (d.why || FD.busy || !nmCanChange()) return;
  const active = fdActive(), later = !active && nmLater().some((it) => it.src === d.src);
  const names = { set: { [d.src]: d.to }, ...(later ? { done: [d.src] } : {}) };
  const un = d.plan?.unmatched || [], put = !active && fdKeeps() ? d.plan?.pages || [] : null;
  await nmSend(names, put ? [] : d.plan?.pages || [], (r) => ({
    text: active ? () => fdW("names.running") : r.lines ? () => fdW("names.saved", { src: d.src, tr: d.to, lines: fdWn("n.lines", r.lines), pages: fdWn("n.pages", put ? r.pages : (r.pages || []).length) })
      : () => fdW("names.savedNone", { src: d.src, tr: d.to }),
    ...(r.put?.length ? { note: () => (kpPutOpen(r.put).length ? fdW("find.notYet") : "") } : {}),
    src: d.src, unmatched: active ? [] : un }), put);
}
async function nmSet(src, value, key) {   // null = not a name; "" = may be a name again
  if (FD.busy || !nmCanChange()) return;
  await nmSend({ set: { [src]: value } }, [], () => ({ text: () => fdW(key, { src }) }));
  if (value === "" && FD.open && FD.tab === "names") { Object.assign(FD.nm, { add: true, addSrc: src, addTr: "" }); fdNames(); $("#nm-add-tr")?.focus(); nmSee(); }
}
async function nmLaterDo() {
  const items = nmLater(); if (!items.length || FD.busy || fdActive() || !nmCanChange()) return;
  const plan = nmPlanMany(items.map((it) => ({ src: it.src, from: [it.from].filter(Boolean), to: it.to })));
  if (plan.pages.some((pg) => MG.dirty.has(MG.job.pages.findIndex((p) => p.name === pg.page)))) { FD.nm.msg = { text: () => fdW("find.unsaved"), fail: true }; nmRedraw(); return; }
  await nmSend({ done: [...new Set(items.map((it) => it.src))] }, plan.pages,
    (r) => ({ text: () => fdW("names.updated", { lines: fdWn("n.lines", r.lines || 0), pages: fdWn("n.pages", (r.pages || []).length) }) }));
}
// the lines that print a name but write it another way: translated again by the model, page by page (as the line's own button)
async function nmAgain() {
  const m = FD.nm.msg, j = MG.job; if (!m?.unmatched?.length || FD.busy || fdActive()) return;
  const by = new Map();
  for (const u of m.unmatched) { if (!by.has(u.page)) by.set(u.page, []); by.get(u.page).push({ id: u.line, retranslate: true }); }
  if (inCloud() && by.size > 1) return;
  if (!confirm(fdW("names.againAsk", { lines: fdWn("n.lines", m.unmatched.length), pages: fdWn("n.pages", by.size) }))) return;
  const id = j.id;
  FD.busy = true;
  try {
    for (const [page, units] of by) {
      const body = { page, units };
      if (inCloud()) { await cloudTask(id, "edit", body); const p = j.pages.find((x) => x.name === page); if (p) mgSentAdd(j, p, body); }
      else await postJSON(`/api/projects/${encodeURIComponent(id)}/edit`, body);
    }
    FD.nm.msg = { text: () => fdW("names.againSent") };
  } catch (e) { if (!e.stale) FD.nm.msg = { text: () => fdW("names.failed", { msg: fdErrText(e) }), fail: true }; }
  finally { FD.busy = false; }
  if (MG.job?.id !== id) return;
  fdTold(FD.nm.msg);
  await mgLoad(); await mgOpen(id, true);
  if (FD.open) nmRedraw();
}
// what a change of a proper noun did (with the lines that print it but write it another way)
function nmMsgHtml(m, active) {
  const un = m.unmatched || [], pagesOf = new Set(un.map((u) => u.page)).size;
  return `<div class="nm-msg${m.fail ? " err" : ""}" role="status" tabindex="-1"><p>${esc(tWords(m.text))}</p>` + [m.sent, m.note].map((x) => (x ? tWords(x) : "")).filter(Boolean).map((x) => `<p>${esc(x)}</p>`).join("")
    + (un.length ? `<p>${esc(fdWn("names.unmatched", un.length))}</p><div class="nm-msg-btns"><button type="button" class="ghost sm" id="nm-show">${esc(fdW("names.show"))}</button>`
      + (!active && !(inCloud() && pagesOf > 1) ? `<button type="button" class="ghost sm" id="nm-again">${esc(fdWn("names.again", un.length))}</button>` : "") + `</div>` : "") + `</div>`;
}
// the form that changes how a proper noun is written (in its card or its row of the list)
function nmFormHtml(r, dl) {
  const W = (k, v) => esc(fdW(k, v));
  return `<div class="nm-form"><input type="text" class="nm-in-tr" maxlength="${NM_INPUT_MAX}" autocomplete="off" spellcheck="false" lang="${dl}" aria-label="${W("names.reading", { src: r.source })}" value="${esc(FD.nm.tr)}">`
    + `<label class="nm-also"><span>${W("names.also")}</span><input type="text" class="nm-in-also" maxlength="200" autocomplete="off" spellcheck="false" lang="${dl}" placeholder="${W("names.alsoPh")}" value="${esc(FD.nm.also)}"></label>`
    + `<p class="fd-note nm-why" hidden></p><div class="nm-form-btns"><button type="button" class="primary sm nm-save"></button><button type="button" class="ghost sm nm-cancel">${W("names.cancel")}</button></div></div>`;
}
// a redraw of the card or the list keeps the keyboard's place (the open field with its caret, a button; the message);
// a save's answer takes it while the keyboard is still where the save left it (nmSend), whichever redraw draws it first
function nmKeep(box) {
  const a = document.activeElement, inBox = a && box.contains(a);
  return { toMsg: !!FD.nm.toMsg && (a === FD.nm.toMsg || !a || a === document.body),
    keep: inBox ? { cls: ["nm-in-tr", "nm-in-also", "nm-save", "nm-cancel", "nm-edit", "nm-off", "nm-lines", "nm-msg"].find((c) => a.classList.contains(c)), id: a.id, src: a.closest(".nm-row")?.dataset.src, s: a.selectionStart, e: a.selectionEnd } : null };
}
function nmKeepDo(box, k, rowOf) {
  const msg = box.querySelector(".nm-msg");
  if (k.toMsg && msg) { msg.focus(); return; }
  const keep = k.keep; if (!keep) return;
  const row = rowOf ? rowOf(keep) : null;
  const el = (keep.id && document.getElementById(keep.id)) || (keep.cls === "nm-msg" && msg) || ((row || box) && keep.cls && (row || box).querySelector("." + keep.cls)) || row;
  if (el && !el.disabled) { el.focus({ preventScroll: true }); if (typeof keep.s === "number" && el.setSelectionRange) { try { el.setSelectionRange(keep.s, keep.e); } catch (e) { /* not a text field */ } } }
}

// ---------------------------------------------------------------- 📛 a proper noun's card: the typed text is one
/** The proper noun the typed text is, as printed in the original or as written in the translation (not a pattern). */
function fdCardRow() {
  if (!FD.q || FD.re) return null;
  const q = nmForm(FD.q).toLowerCase();
  return fdNameRows().find((r) => nmForm(r.source).toLowerCase() === q || nmForm(r.reading).toLowerCase() === q) || null;
}
function fdCardDraw() {
  const box = $("#fd-card"); if (!box || !FD.open || !MG.job) return;
  const r = FD.tab === "find" ? fdCardRow() : null, m = FD.nm.at === "card" ? FD.nm.msg : null;
  if (!r && !m) { box.hidden = true; if (box.innerHTML) box.innerHTML = ""; return; }
  const j = MG.job, W = (k, v) => esc(fdW(k, v)), can = nmCanChange(), active = fdActive();
  const sl = esc(j.options?.src || ""), dl = esc(j.options?.dst || "");
  const font = esc(mgFontStyle(j.options?.font || targetOf(mgDst()).default_font));
  const k = nmKeep(box);
  let h = m ? nmMsgHtml(m, active) : "";
  if (r) {
    const src = esc(r.source), editing = FD.nm.edit === r.source && FD.nm.at === "card";
    const looks = r.check.filter((c) => c === "differs" || c === "reading").map((c) => (c === "differs" ? esc(fdWn("names.check.differs", r.differs)) : W("names.check.reading")));
    h += `<div class="fd-cardin${r.look ? " look" : ""}" data-src="${src}">`
      + `<div class="fd-ctop"><span class="fd-ctag">${fdIco("tag")}<span>${W("names.card")}</span></span>`
      + `<span class="nm-use">${esc(fdW("names.use", { lines: fdWn("n.lines", r.lines), pages: fdWn("n.pages", r.pages) }))}</span></div>`
      + `<div class="fd-cname"><span class="nm-src" lang="${sl}">${src}</span><span class="fd-carrow" aria-hidden="true">→</span><span class="nm-tr" lang="${dl}" data-css="${font}">${esc(r.reading)}</span></div>`
      + (looks.length ? `<p class="fd-clook">${looks.join(" · ")}</p>` : "");
    if (editing) h += nmFormHtml(r, dl);
    else if (can || (r.differs && !FD.src)) {
      h += `<div class="fd-cacts">` + (can ? `<button type="button" class="primary sm nm-edit">${W("names.changeAll")}</button>` : "")
        + (r.differs && !FD.src ? `<button type="button" class="ghost sm nm-lines">${W("names.show")}</button>` : "")
        + (can ? `<button type="button" class="link nm-off" title="${W("names.removeTitle")}">${W("names.remove")}</button>` : "") + `</div>`;
    }
    h += `</div>`;
  }
  box.innerHTML = h; box.hidden = false;
  if (typeof cssApply === "function") cssApply(box);
  nmFormSync();
  nmKeepDo(box, k, null);
}

// ---------------------------------------------------------------- 📛 the list of proper nouns (⋯ under the bar)
function fdNames() {
  const box = $("#fd-names"); if (!box || !FD.open || !MG.job) return;
  const j = MG.job, W = (k, v) => esc(fdW(k, v)), rows = fdNameRows(), can = nmCanChange(), active = fdActive();
  const sl = esc(j.options?.src || ""), dl = esc(j.options?.dst || ""), SL = langName(mgSrc()), DL = langName(mgDst());
  const font = esc(mgFontStyle(j.options?.font || targetOf(mgDst()).default_font));
  const k = nmKeep(box);
  let h = `<div class="nm-head"><b class="nm-title">${W("names.title")}</b><button type="button" class="ghost sm" id="fd-names-back">${fdIco("chev-left")}<span>${W("names.back")}</span></button></div>`
    + `<p class="nm-intro">${W("names.intro", { dst: DL })}</p>`;
  if (FD.nm.msg && FD.nm.at !== "card") h += nmMsgHtml(FD.nm.msg, active);
  // readings changed while the project was at work: the earlier pages, by one click when it is done
  if (can && !active && nmLater().length) {
    const n = nmPlanMany(nmLater().map((it) => ({ src: it.src, from: [it.from].filter(Boolean), to: it.to }))).lines;
    if (n) h += `<div class="nm-banner" role="status"><span>${esc(fdWn("names.later", n))}</span><button type="button" class="primary sm" id="nm-later-do">${W("names.laterDo")}</button></div>`;
  }
  if (!rows.length) h += `<p class="hint nm-empty">${W("names.empty")}</p>`;
  else {
    h += `<div class="nm-cols" aria-hidden="true"><span>${W("names.colSrc", { src: SL })}</span><span>${W("names.colTr", { dst: DL })}</span><span>${W("names.colUse")}</span><span>${W("names.colBy")}</span></div><ul class="nm-list">`;
    rows.forEach((r, i) => {
      const src = esc(r.source), by = { user: "names.byUser", agent: "names.byAgent" }[r.by] || "names.byModel";
      const chips = r.check.map((c) => (c === "differs" ? `<span class="nm-chip look">${esc(fdWn("names.check.differs", r.differs))}</span>`
        : c === "reading" ? `<span class="nm-chip look">${W("names.check.reading")}</span>` : `<span class="nm-chip quiet">ℹ ${W("names.check." + c)}</span>`)).join("");
      if (FD.nm.edit === r.source && FD.nm.at !== "card") {
        h += `<li class="nm-row editing" data-src="${src}"><span class="nm-src" lang="${sl}">${src}</span>${nmFormHtml(r, dl)}</li>`;
        return;
      }
      h += `<li class="nm-row${r.look ? " look" : ""}" data-src="${src}" tabindex="${i ? "-1" : "0"}"><span class="nm-src" lang="${sl}">${src}</span>`
        + `<span class="nm-tr" lang="${dl}" data-css="${font}">${esc(r.reading)}</span>`
        + `<span class="nm-use">${esc(fdW("names.use", { lines: fdWn("n.lines", r.lines), pages: fdWn("n.pages", r.pages) }))}</span>`
        + `<span class="nm-by by-${esc(r.by)}">${W(by)}</span>`
        // under them, on one line where it fits: the check chips, and at the right end the row's two actions
        + (chips || can ? `<span class="nm-foot">${chips ? `<span class="nm-chips">${chips}</span>` : ""}`
          + (can ? `<span class="nm-acts"><button type="button" class="ghost sm nm-edit" aria-label="${W("names.editOf", { src: r.source })}">${W("names.edit")}</button>`
            + `<button type="button" class="link nm-off" title="${W("names.removeTitle")}">${W("names.remove")}</button></span>` : "") + `</span>` : "") + `</li>`;
    });
    h += `</ul>`;
  }
  if (can) {
    h += `<div class="nm-add"><button type="button" class="ghost sm" id="nm-add-sw" aria-expanded="${FD.nm.add}" aria-controls="nm-add-form">${W("names.add")}</button>`
      + `<div class="nm-form" id="nm-add-form"${FD.nm.add ? "" : " hidden"}><input type="text" id="nm-add-src" maxlength="${NM_INPUT_MAX}" autocomplete="off" spellcheck="false" lang="${sl}" placeholder="${W("names.addSrcPh")}" aria-label="${W("names.addSrcPh")}" value="${esc(FD.nm.addSrc)}">`
      + `<input type="text" id="nm-add-tr" class="nm-in-tr" maxlength="${NM_INPUT_MAX}" autocomplete="off" spellcheck="false" lang="${dl}" placeholder="${W("names.addTrPh")}" aria-label="${W("names.addTrPh")}" value="${esc(FD.nm.addTr)}">`
      + `<span class="hint nm-add-use"></span><p class="fd-note nm-why" hidden></p>`
      + `<div class="nm-form-btns"><button type="button" class="primary sm nm-save"></button><button type="button" class="ghost sm nm-cancel">${W("names.cancel")}</button></div></div></div>`;
  }
  const off = nmOff();
  if (off.length) h += `<details class="nm-offs"><summary>${W("names.offHead", { n: off.length })}</summary><ul>`
    + off.map((s) => `<li data-src="${esc(s)}"><span lang="${sl}">${esc(s)}</span>${can ? `<button type="button" class="ghost sm nm-restore">${W("names.restore")}</button>` : ""}</li>`).join("") + `</ul></details>`;
  box.innerHTML = h;
  if (typeof cssApply === "function") cssApply(box);
  // the last column ("Set by") as wide as its widest badge or its head, in every row: the columns stay in line
  box.style.removeProperty("--nm-by");
  let bw = 0; for (const el of box.querySelectorAll(".nm-by, .nm-cols > span:last-child")) bw = Math.max(bw, Math.ceil(el.getBoundingClientRect().width));
  if (bw) box.style.setProperty("--nm-by", bw + "px");
  nmFormSync();
  nmKeepDo(box, k, (keep) => (keep.src != null ? $$("#fd-names .nm-row").find((r) => r.dataset.src === keep.src) : null));
}
// the card and the list share their buttons and fields
function fdNamesWire() {
  const srcOf = (el) => el.closest("[data-src]")?.dataset.src;
  // the lines that print a proper noun, under the bar: the noun looked for in the original
  const lines = (src) => {
    Object.assign(FD, { q: src || "", src: true, re: false, ww: false, more: false, where: "", after: null, cur: -1 });
    $("#fd-q").value = FD.q; $("#fd-where").value = ""; fdFormMarks(); fdBarH(); fdTab("find", true);
  };
  for (const box of [$("#fd-names"), $("#fd-card")]) {
    const at = box.id === "fd-card" ? "card" : "list";
    box.addEventListener("click", (e) => {
      const on = (s) => e.target.closest(s);
      if (on(".nm-edit, .nm-off, .nm-restore, #nm-add-sw, #nm-later-do")) FD.nm.at = at;   // (its answer is shown here)
      if (on(".nm-edit")) nmEditStart(srcOf(e.target));
      else if (on(".nm-off")) nmSet(srcOf(e.target), null, "names.removed");
      else if (on(".nm-restore")) nmSet(srcOf(e.target), "", "names.restored");
      else if (on(".nm-cancel")) nmEditEnd(true);
      else if (on(".nm-save")) nmSave();
      else if (on("#nm-add-sw")) { const open = !FD.nm.add; Object.assign(FD.nm, { edit: null, add: open, addSrc: "", addTr: "" }); fdNames(); (open ? $("#nm-add-src") : $("#nm-add-sw"))?.focus(); if (open) nmSee(); }
      else if (on("#nm-later-do")) nmLaterDo();
      else if (on("#nm-again")) nmAgain();
      else if (on("#nm-show")) lines(FD.nm.msg?.src);
      else if (on(".nm-lines")) lines(srcOf(e.target));
      else if (on("#fd-names-back")) fdTab("find", true);
    });
    box.addEventListener("input", (e) => {
      const el = e.target;
      if (el.id === "nm-add-src") FD.nm.addSrc = el.value; else if (el.id === "nm-add-tr") FD.nm.addTr = el.value;
      else if (el.classList.contains("nm-in-tr")) FD.nm.tr = el.value; else if (el.classList.contains("nm-in-also")) FD.nm.also = el.value;
      nmFormSync();
    });
    box.addEventListener("keydown", (e) => {
      const row = e.target.closest?.(".nm-row");
      if (e.target.matches?.(".nm-form input[type=text]") && e.key === "Enter" && !e.isComposing) { e.preventDefault(); nmSave(); return; }   // (also with Ctrl / ⌘)
      if (!row || e.target !== row) return;
      const rows = $$("#fd-names .nm-row"), i = rows.indexOf(row), to = { ArrowDown: rows[i + 1], ArrowUp: rows[i - 1], Home: rows[0], End: rows[rows.length - 1] };
      if (e.key === "Enter") { e.preventDefault(); nmEditStart(row.dataset.src); }
      else if (e.key in to) { e.preventDefault(); if (to[e.key]) { rows.forEach((r) => { if (!r.classList.contains("editing")) r.tabIndex = r === to[e.key] ? 0 : -1; }); to[e.key].focus(); } }
    });
  }
}

// ---------------------------------------------------------------- start
function fdStart() {
  const b = $("#fd-open"), st = $("#mg-state"); if (!b || !st || !$("#fd")) return;
  b.onclick = () => (FD.open ? fdClose(true) : fdOpen("find"));
  // the project's head is drawn again at every read of the project, every event and every page turn: the button, the
  // open bar's search and its states follow
  new MutationObserver(fdSync).observe(st, { childList: true });
  const wrap = $(".mg-wrap"), v = $("#mg-viewer");
  if (wrap) new MutationObserver(() => { if (FD.open && wrap.classList.contains("nc-on")) fdClose(false); }).observe(wrap, { attributes: true, attributeFilter: ["class"] });
  if (v) new MutationObserver(fdSync).observe(v, { attributes: true, attributeFilter: ["hidden"] });
  // unsaved edits come and go without a redraw of the head: the tick boxes follow
  ["add", "delete", "clear"].forEach((m) => { const f = MG.dirty[m].bind(MG.dirty); MG.dirty[m] = (...a) => { const r = f(...a); fdGateSoon(); return r; }; });
  // the Library tab: the bar closes
  $$('header a[href="#mg-lib"], header a[href="#manga"]').forEach((a) => a.addEventListener("click", () => { if (FD.open) fdClose(false); }));
  // a press outside the ⋯ menu closes it; a press on the project outside the bar folds the results away (as a browser's find);
  // not one on 💾 Apply: it sends what the bar changed, and the list stays for the next one
  document.addEventListener("pointerdown", (e) => {
    if (!FD.open || !(e.target instanceof Element)) return;
    if (FD.menu && !e.target.closest("#fd-menu, #fd-more")) fdMenu(false);
    if (!FD.fold && e.target.closest("#mg-viewer") && !e.target.closest("#fd, #mg-apply")) fdFold(true);
  }, true);
  addEventListener("resize", () => { if (FD.open) { fdPin(); fdBarH(); } });
  // (a line typed in ✎ Edit mode: the hits are looked for in it as it reads now)
  document.addEventListener("input", (e) => { if (FD.open && FD.tab === "find" && FD.q && e.target.matches?.("#mg-units textarea, #rd-card textarea") && fdKeeps()) fdRunSoon(400); });
  import(FD_CORE_URL).then((m) => { FD.core = m; FD.rows = null; fdSync(); }, () => { /* without the engine the button stays hidden */ });
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fdStart); else fdStart();

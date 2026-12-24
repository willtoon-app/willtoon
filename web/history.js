// SPDX-License-Identifier: AGPL-3.0-only
// 🕘 The page's undo / redo history: one per page for every saved change of it, whoever made it (the user in the page, an
// AI agent through the agent tools, the translator model when it translates or reads a page or lines again). ↶ Undo,
// ↷ Redo and 🕘 (a drawer at the right edge, a sheet from the bottom on a phone: the page's steps as a timeline, who made
// each one as a chip, ↶ ↷ at its foot, why the steps cannot move when they cannot) beside 💾 Apply; the keys Ctrl+Z, Ctrl+Shift+Z and Ctrl+Y (⌘ on a Mac)
// while a page is open, but not while a text field has the focus (there the browser's own undo of the typing works) and
// not in the 📖 reader; a toast after each step. The 🎨 editor (web/draw.js) undoes its unsaved strokes first and comes
// here when none are left (histDo).
// The history comes from a source, read at every call: window.historySource = {get(project, page), undo(project, page),
// redo(project, page)}, each a promise of {page, cursor, steps: [{id, who, what, n?, t, undone}] (the oldest first),
// can_undo, can_redo, locked} (undo / redo: the state after the step, + queued when the page went into the queue). A
// refusal is an Error whose .code is "history_locked" (.locked = the reason), "no_undo" or "no_redo". This file sets the
// local app's routes (GET /api/projects/{id}/history/{page}, POST …/undo, …/redo) unless another file set its own first;
// the online service shows no history until its own source is set.
// Hooked into projects.js by: mgRender -> histRender(), mgWipe -> histWipe(). Words: web/i18n.js hist.*, code.*.
"use strict";
const HIST_WHO = { user: "hist.who.user", agent: "hist.who.agent", model: "hist.who.model" };
// (replace = find and replace over the project, names = a name change: one step per page, n = the lines changed on it;
// hide / show = "Hide this page" and "Show again": undoing a hide shows the page again; letter = only lines' lettering
// changed: 🤖 the agent's own lettering (letter_lines) or "Use this app's lettering", n = the lines)
const HIST_WHAT = ["edit", "frames", "line", "retranslate", "reread", "draw", "draw_clear", "replace", "names", "hide", "show", "letter"];
const HIST_LOCKS = ["running", "waiting", "no_base", "project"];
const HIST_CODES = ["history_locked", "no_undo", "no_redo"];
// st: what the source said about the open page {cursor, steps (null = not asked yet), can_undo, can_redo, locked};
// key: "project|page" of the page shown; sig: what st was taken from; none: the server has no history for it
const HI = { st: null, key: "", cid: "", page: "", sig: "", hsig: "", none: false, busy: false, pop: false, asking: 0, wired: false, lang: "", run: null, next: [] };

// ---------------------------------------------------------------- the local app's source
const histPath = (cid, page) => `/api/projects/${encodeURIComponent(cid)}/history/${encodeURIComponent(page)}`;
/** a refusal of the routes as .code (+ .locked): the body's code, or its error when that is one of the codes */
function histErr(e) {
  const b = e && e.body && typeof e.body === "object" ? e.body : {};
  const code = typeof b.code === "string" ? b.code : HIST_CODES.includes(b.error) ? b.error : "";
  if (code && !e.code) e.code = code;
  if (typeof b.locked === "string" && e.locked == null) e.locked = b.locked;
  return e;
}
const histCall = (f) => async (cid, page) => { try { return await f(cid, page); } catch (e) { throw histErr(e); } };
const histLocalSource = {
  get: histCall((cid, page) => api(histPath(cid, page))),
  undo: histCall((cid, page) => postJSON(histPath(cid, page) + "/undo", {})),
  redo: histCall((cid, page) => postJSON(histPath(cid, page) + "/redo", {})),
};
if (!window.historySource) window.historySource = histLocalSource;
const histSrc = () => window.historySource || histLocalSource;
// the online service keeps its history elsewhere (the GPU job the text steps, the tab the drawing steps): until a file sets
// its own source, the local routes do not exist there and nothing is shown
const histOk = () => !inCloud() || (!!window.historySource && window.historySource !== histLocalSource);

// ---------------------------------------------------------------- the answers, checked (they go into markup and titles)
function histNorm(r) {
  if (!r || typeof r !== "object") return null;
  const steps = Array.isArray(r.steps) ? r.steps.filter((s) => s && typeof s === "object").map((s) => ({
    id: String(s.id ?? ""), who: String(s.who ?? "user"), what: String(s.what ?? ""),
    n: s.n != null && Number.isFinite(Number(s.n)) ? Math.max(0, Math.round(Number(s.n))) : null,
    t: Number(s.t) || 0, undone: !!s.undone })) : null;
  const cursor = Number.isInteger(Number(r.cursor)) && r.cursor !== null && r.cursor !== "" ? Number(r.cursor) : null;
  const locked = typeof r.locked === "string" ? r.locked : r.locked ? "running" : "";
  // pending: what the translator model did not finish on the page (↶ calls it off); cancelled: an undo that did that (no
  // step moved)
  const word = (v) => (typeof v === "string" && /^[a-z_]{1,20}$/.test(v) ? v : "");
  return { cursor, steps, can_undo: !!r.can_undo, can_redo: !!r.can_redo, locked, queued: Number(r.queued) || 0,
    pending: word(r.pending), cancelled: word(r.cancelled) };
}
// the project detail's per-page summary {undo, redo, locked, n}: enough for the buttons, not for the list
const histFromDetail = (h) => ({ ...histNorm({ can_undo: h.undo, can_redo: h.redo, locked: h.locked, pending: h.pending }), steps: null });

// ---------------------------------------------------------------- words
const histWho = (s) => (HIST_WHO[s?.who] ? t(HIST_WHO[s.who]) : String(s?.who || ""));
function histWhat(s) {
  const w = s?.what;
  if (!HIST_WHAT.includes(w)) return t("hist.what.other");
  if (s.n != null && tHas(`hist.what.${w}N`)) return t(s.n === 1 ? `hist.what.${w}1` : `hist.what.${w}N`, { n: s.n });
  return t("hist.what." + w);
}
const histLockText = (why) => t(HIST_LOCKS.includes(why) ? "hist.lock." + why : "hist.lock.other");
const histLockTitle = (why) => t("hist.lockedTitle", { why: histLockText(why) });
const histMac = () => /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
const histKeys = (dir) => (dir === "undo" ? (histMac() ? "⌘Z" : "Ctrl+Z") : (histMac() ? "⌘⇧Z · ⌘Y" : "Ctrl+Shift+Z · Ctrl+Y"));
const histAgo = (ts) => (ts > 0 ? t("now.ago", { took: fmtTook(Math.max(0, Date.now() / 1000 - ts)) }) : "");
function histErrText(e) {
  if (e.code === "history_locked") return e.locked ? histLockTitle(e.locked) : t("code.history_locked");
  if (HIST_CODES.includes(e.code)) return t("code." + e.code);
  return inCloud() && typeof cryptText === "function" ? cryptText(e) : e.message;
}

// ---------------------------------------------------------------- the open page's state
/** Is a step of the open page on its way here, one that takes another press meanwhile? Then the project is at that very step:
 * "running" is no lock, ↶ ↷ stay as they are, and the step's own answer brings the new state. */
const histOwn = () => !!HI.st && HI.busy && HI.run?.key === HI.key && !HI.run.alone;
async function histFetch() {
  const { key, cid, page } = HI, n = ++HI.asking;
  if (!key) return;
  try {
    const r = histNorm(await histSrc().get(cid, page));
    if (n !== HI.asking || key !== HI.key) return;
    HI.st = r?.locked === "running" && histOwn() ? { ...r, locked: "", can_undo: HI.st.can_undo, can_redo: HI.st.can_redo } : r;
  } catch (e) {
    if (n !== HI.asking || key !== HI.key || e.stale) return;
    histErr(e);
    // no such route (a server without the history) or no such page: no buttons; anything else: shown off until the next try
    if (e.status === 404 && !HIST_CODES.includes(e.code)) HI.none = true;
    else HI.st = { cursor: null, steps: null, can_undo: false, can_redo: false, locked: "", failed: true };
  }
  histRender();
  if (HI.pop) histPopRender();
}
/** After every drawing of the viewer (projects.js mgRender): the buttons follow the page shown. */
function histRender() {
  histWire();
  const ctl = $("#hi-ctl"); if (!ctl) return;
  const p = typeof mgCur === "function" ? mgCur() : null, key = MG.job && p ? MG.job.id + "|" + p.name : "";
  if (key !== HI.key) {
    Object.assign(HI, { key, cid: MG.job?.id || "", page: p?.name || "", st: null, sig: "", hsig: "", none: false });
    histPopClose(false);
  }
  ctl.hidden = !key || !histOk() || HI.none;
  if (ctl.hidden) { window.drHistBar?.(); return; }
  // a new summary of the page in the detail (the local app) is enough for the buttons; anything else that changed the page
  // (a new picture, the project's state), any other source, or the open list: the source is asked. (A summary that did not
  // change is not taken again: a step made since, e.g. a drawing saved, is newer than it.)
  const hsig = JSON.stringify(p.hist ?? null), sig = [key, p.v, MG.job.state, (MG.job.redo || []).length].join("|");
  const local = p.hist && typeof p.hist === "object" && histSrc() === histLocalSource;
  if (local && hsig !== HI.hsig) {
    HI.hsig = hsig; HI.sig = sig;
    if (HI.pop) histFetch(); else if (!histOwn()) HI.st = histFromDetail(p.hist);
  } else if (sig !== HI.sig) { HI.sig = sig; histFetch(); }
  histPaint();
}
function histPaint() {
  const u = $("#hi-undo"), r = $("#hi-redo"), l = $("#hi-list-btn"); if (!u) return;
  const st = HI.st, lock = st?.locked || "";
  btnText(u, t("hist.undo")); btnText(r, t("hist.redo"));
  // (while a step is on its way they look at rest and can be pressed all the same: that press is the next step, histDo. An
  // undo on its way leaves something to redo, a redo something to undo: both take a press then, in the order pressed)
  const own = !histDraws() && !HI.run?.alone, way = HI.busy ? [HI.run, ...HI.next].filter((w) => w && w.key === HI.key).map((w) => w.dir) : [];
  u.disabled = (HI.busy && !own) || !st || !!lock || !(st.can_undo || way.includes("redo"));
  r.disabled = (HI.busy && !own) || !st || !!lock || !(st.can_redo || way.includes("undo"));
  for (const b of [u, r]) b.classList.toggle("hi-on", HI.busy && !b.disabled);
  u.title = lock ? histLockTitle(lock) : st?.can_undo ? (st.pending ? t("hist.cancelTitle") + " · " : "") + t("hist.undoTitle", { keys: histKeys("undo") }) : t("hist.noUndo");
  r.title = lock ? histLockTitle(lock) : st?.can_redo ? t("hist.redoTitle", { keys: histKeys("redo") }) : t("hist.noRedo");
  l.title = t("hist.listTitle"); l.setAttribute("aria-label", t("hist.listTitle"));
  l.setAttribute("aria-expanded", HI.pop ? "true" : "false");
  l.classList.toggle("on", HI.pop);
  if (HI.pop && HI.lang !== uiLang()) histPopRender(); else histPopButtons();
  window.drHistBar?.();   // the 🎨 editor's ↶ ↷ follow
}

// ---------------------------------------------------------------- 🕘 the drawer: the page's steps as a timeline (newest on top)
const HIST_ICON_X = '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>';
const HIST_ICON_LOCK = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>';
function histPopRender() {
  const box = $("#hi-pop"); if (!box || !HI.pop) return;
  HI.lang = uiLang();
  // the focus stays on the drawer's button it was on (the drawer is drawn again after each step)
  const st = HI.st, had = box.contains(document.activeElement) ? document.activeElement.id : "";
  let h = `<div class="hi-pop-head"><b id="hi-pop-title">${esc(t("hist.head"))}</b>`
    + `<button type="button" class="ghost sm" id="hi-pop-close" aria-label="${esc(t("hist.close"))}" title="${esc(t("hist.close"))}">${HIST_ICON_X}</button></div>`
    + `<div class="hi-pop-body">`;
  if (st?.locked) h += `<div class="hi-lock" role="status">${HIST_ICON_LOCK}<span>${esc(histLockTitle(st.locked))}</span></div>`;
  if (!st || !st.steps) h += `<div class="hint">${esc(t(st?.failed ? "hist.loadFail" : "hist.loading"))}</div>`;
  else {
    const row = (s) => `<li class="hi-step${s.undone ? " undone" : ""}">`
      + `<span class="hi-who${HIST_WHO[s.who] ? " hi-" + s.who : ""}">${esc(histWho(s))}</span>`
      + `<span class="hi-what">${esc(histWhat(s))}</span>`
      + `<span class="hi-ago">${esc(histAgo(s.t))}${s.undone ? ` · ${esc(t("hist.undoneTag"))}` : ""}</span></li>`;
    h += `<ol class="hi-list" aria-labelledby="hi-pop-title">${st.steps.slice().reverse().map(row).join("")}`
      + `<li class="hi-step hi-base"><span class="hi-what">${esc(t("hist.base"))}</span></li></ol>`;
    if (!st.steps.length) h += `<div class="hint">${esc(t("hist.empty"))}</div>`;
  }
  // ↶ ↷ in the drawer too: the same steps as the buttons beside Apply
  h += `</div><div class="hi-pop-foot"><button type="button" class="ghost sm" id="hi-pop-undo"></button>`
    + `<button type="button" class="ghost sm" id="hi-pop-redo"></button></div>`;
  box.innerHTML = h;
  $("#hi-pop-close").onclick = () => histPopClose(true);
  $("#hi-pop-undo").onclick = () => histDo("undo");
  $("#hi-pop-redo").onclick = () => histDo("redo");
  histPopButtons();
  if (had && $("#" + had) && !$("#" + had).disabled) $("#" + had).focus();
  else if (had) $("#hi-pop-close").focus();
}
/** The drawer's ↶ ↷: as the buttons beside Apply (enabled, titles). */
function histPopButtons() {
  const u = $("#hi-undo"), r = $("#hi-redo"), pu = $("#hi-pop-undo"), pr = $("#hi-pop-redo");
  if (!u || !pu || !pr) return;
  for (const [a, b] of [[u, pu], [r, pr]]) { btnText(b, a.textContent); b.disabled = a.disabled; b.title = a.title; b.classList.toggle("hi-on", a.classList.contains("hi-on")); }
}
function histPopOpen() {
  if (!HI.key || HI.pop) return;
  HI.pop = true; $("#hi-pop").hidden = false;
  histPopRender(); histPaint();
  $("#hi-pop-close")?.focus();   // the focus goes into the drawer (Esc or ✕ brings it back to 🕘)
  histFetch();   // the list: always as the source has it now
}
function histPopClose(back) {
  if (!HI.pop) return;
  HI.pop = false;
  const box = $("#hi-pop"); if (box) { box.hidden = true; box.replaceChildren(); }
  histPaint();
  if (back) $("#hi-list-btn")?.focus();
}

// ---------------------------------------------------------------- one step back or forward
/** dir "undo" | "redo" on the open page; true when the step was made. Unsaved edits of the page (lines, frames, drawing)
 * would be thrown away by the page drawn again: asked first, as a page turn does. Pressed again while a step is on its way: one
 * more step, made when that one is over (histNext). */
async function histDo(dir) {
  const p = mgCur();
  if (!MG.job || !p || !histOk() || HI.none) return false;
  if (HI.busy) return histDraws() || HI.run?.alone ? false : new Promise((ok) => { HI.next.push({ dir, ok, key: MG.job.id + "|" + p.name }); histPaint(); });
  // an Apply is on its way: its lines are no unsaved edits, they are being saved. The step is taken once they are (web/
  // reader.js edAfterApply: it says so meanwhile, the last wish counts, and nothing follows an Apply that failed)
  if (MG.applyRun) return typeof ED !== "undefined" && ED.open ? edAfterApply(() => histDo(dir)) : false;
  const st = HI.st;
  if (st?.locked) { toast(tLater(histLockTitle, st.locked), true); return false; }
  if (st && !(dir === "undo" ? st.can_undo : st.can_redo)) { toast(tLater(t, "code.no_" + dir), true); return false; }
  if (MG.dirty.has(MG.page) && !confirm(t("hist.dirtyAsk"))) return false;
  const cid = MG.job.id, page = p.name;
  // what is typed or moved from now on, while the step is on its way, stays over the page as it comes back (as during an
  // Apply); what was unsaved before goes, as asked
  const strokes = typeof drDirty === "function" && drDirty(), run = HI.run = { dir, key: cid + "|" + page, alone: histAlone(st, dir) };
  const late = typeof mgLateEdits === "function" ? mgLateEdits(run, window.frApplyFields?.() || null) : null;
  let made = false;
  HI.busy = true; histPaint();
  try {
    const r = histNorm(await histSrc()[dir](cid, page));
    // (a question about this page asked before now knows it as it was during the step, "running": an answer to it that comes
    // after this one is no news any more)
    if (r && HI.key === run.key) HI.asking++;
    if (MG.job?.id !== cid) return true;
    made = true;
    // the restored lines and picture: the page read again and drawn, as after 💾 Apply
    if (strokes || !late) MG.dirty.delete(MG.job.pages.findIndex((x) => x.name === page));
    await mgOpen(cid, true, late);
    if (late && !run.drawn) late()?.();   // (not drawn: its read failed, or a newer one drew the page)
    if (r && HI.key === cid + "|" + page) { HI.st = r; histPaint(); if (HI.pop) histPopRender(); }
    window.drHistChanged?.(cid, page);
    if (r?.queued) { await mgLoad(); toast(tLater(t, "hist.queued"), false, 7000); }
    // the step just undone is the first of the undone ones; the step just redone is the newest applied one (an undo that
    // called the model's unfinished work off moved no step: said so, no step named)
    if (r?.cancelled) { toast(tLater(t, "hist.cancelled")); return true; }
    const s = r?.steps && r.cursor != null ? r.steps[dir === "undo" ? r.cursor : r.cursor - 1] : null;
    toast(() => (s ? t(dir === "undo" ? "hist.undone" : "hist.redone", { who: histWho(s), what: histWhat(s) }) : t(dir === "undo" ? "hist.undoneShort" : "hist.redoneShort")));
    return true;
  } catch (e) {
    if (e.stale) return false;
    histErr(e);
    toast(tLater(histErrText, e), true);
    if (e.code === "history_locked" && HI.st) HI.st = { ...HI.st, locked: e.locked || "running" };
    HI.sig = ""; histFetch();
    return false;
  } finally { HI.busy = false; if (HI.run === run) HI.run = null; histPaint(); histNext(made); }
}
/** 🎨 Draw is open: its ↶ ↷ take the unsaved strokes first and load the drawing again after a step, one at a time. */
const histDraws = () => typeof DR !== "undefined" && !!DR.open;
/** The online service: a text step is a task of its own, and until it is done the project takes no other. So nothing is kept
 * behind it, and ↶ ↷ go off at the press; behind a drawing step, which needs no task, a press is kept. */
const histAlone = (st, dir) => inCloud() && (!!st?.pending || !/^draw/.test(st?.steps?.[dir === "undo" ? st.cursor - 1 : st.cursor]?.what || ""));
/** The steps asked for while the last one was on its way: the next one is made now, on the page it was pressed on. One that
 * cannot be made is passed over, as a press on it alone would be (none is left that way, or its page was left). None is made
 * after a step that failed or was not taken (the question before it answered No), over an Apply sent since, or under 🎨 Draw
 * opened since; none stays behind for a later press. */
function histNext(made) {
  const p = mgCur(), key = MG.job && p ? MG.job.id + "|" + p.name : "", st = HI.st;
  const go = made && !MG.applyRun && !histDraws() && !!key && key === HI.key && !!st && !st.locked;
  for (let w; (w = HI.next.shift());) {
    if (!go || w.key !== key || !(w.dir === "undo" ? st.can_undo : st.can_redo)) { w.ok(false); continue; }
    const end = (ok) => { w.ok(ok); if (!ok && !HI.busy) histNext(false); };
    histDo(w.dir).then(end, () => end(false));
    return;
  }
}
// a field where the browser's own undo belongs (the typing in a line, a name, a link)
const histTyping = (el) => !!el && (el.isContentEditable || el.tagName === "TEXTAREA" || el.tagName === "SELECT"
  || (el.tagName === "INPUT" && !/^(checkbox|radio|button|submit|reset|range|color|file|image)$/i.test(el.type || "")));
function histKey(e) {
  if (e.defaultPrevented || e.altKey || !(e.ctrlKey || e.metaKey)) return;
  const k = String(e.key || "").toLowerCase();
  if (k !== "z" && k !== "y") return;
  // not behind the reader, ⚙, the agent's box, the "Add a project" screen or the 🎨 editor (which has its own: web/draw.js)
  if ($("#manga")?.hidden || (typeof MGR !== "undefined" && MGR.open) || OV.open || (typeof mgHiddenBehind === "function" && mgHiddenBehind())) return;
  if (histTyping(document.activeElement)) return;
  if (!MG.job || !mgCur() || $("#hi-ctl")?.hidden) return;
  e.preventDefault();
  if (e.repeat && HI.busy) return;   // (a key held down goes on step by step, it does not pile them up)
  histDo(k === "y" || e.shiftKey ? "redo" : "undo");
}
function histWire() {
  if (HI.wired || !$("#hi-ctl")) return;
  HI.wired = true;
  $("#hi-undo").onclick = () => histDo("undo");
  $("#hi-redo").onclick = () => histDo("redo");
  $("#hi-list-btn").onclick = () => (HI.pop ? histPopClose(false) : histPopOpen());
  document.addEventListener("keydown", histKey);
  document.addEventListener("keydown", (e) => {
    if (HI.pop && e.key === "Escape" && !OV.open && !(typeof MGR !== "undefined" && MGR.open)) { e.preventDefault(); histPopClose(true); }
  });
  document.addEventListener("click", (e) => { if (HI.pop && !e.target.closest?.("#hi-ctl")) histPopClose(false); });
}
/** The page forgets the open project (projects.js mgWipe): nothing of it stays. */
function histWipe() {
  histPopClose(false);
  for (const x of HI.next.splice(0)) x.ok(false);
  Object.assign(HI, { st: null, key: "", cid: "", page: "", sig: "", hsig: "", none: false, busy: false, asking: HI.asking + 1 });
  const c = $("#hi-ctl"); if (c) c.hidden = true;
}
/** For the 🎨 editor: the open page's history as known ({can_undo, can_redo, locked} or null), and a fresh look after a
 * drawing was saved or removed (the server made a step of it). */
window.histState = (cid, page) => (histOk() && !HI.none && HI.key === cid + "|" + page ? HI.st : null);
window.histRefresh = () => { if (HI.key) { HI.sig = ""; histFetch(); } };
window.histRender = histRender;
window.histWipe = histWipe;
window.histDo = histDo;

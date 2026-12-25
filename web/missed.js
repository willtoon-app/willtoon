// SPDX-License-Identifier: AGPL-3.0-only
// Missed text (PLAN §C): the "+ Text box" button in the edit bar, the card that reads / translates a box and adds it as a
// line, and the spots the leftover check found: one line in the project's head ("{n} spots may still be in <language> ·
// Show the first"), the spot outlined on the picture, and its card (what was read and what it looks like, Fix it, Not a
// miss, "1 of N ‹ ›" through every spot of the project).
//
// Contract it builds against (PLAN §A, §B): a page carries `left: <count>`; GET /api/projects/{id}/pages/{page}/left
// answers {rev, left: [{box, text, score}]}; POST …/pages/{page}/addbox takes {box, src?, tr?, kind?} and answers
// {unit, queued}. Until slices 1 and 2 land, the routes answer 404 and the page works as it does today: the card's Add
// still posts, the flags simply never appear.
// The hosted service (inCloud()) has neither route: everything of this feature shows only while GET /api/info names
// features.addbox (the Worker's ADD_TEXT_BOX switch, on once the GPU job knows the sealed task); without it there is no
// "+ Text box", no spot and no head line (a dead end is never shown). With it, Add is an edit task sealed to the GPU
// job (cloud.js cloudTask: {page, addbox: {box, src?, tr?, kind?}}, as 💾 Apply's edit; no preview there: a blank field is
// read / translated on Add), shown as sent until a newer detail has it (lines.js mgSentSync), and the flags come from the
// sealed detail's `left_list` of each lettered page (the GPU job's leftover check), never from a request.
// "Not a miss" is kept in the project's marked-lines set (web/marks.js mkDo, op left_ok -> the page's `ok` boxes;
// transapp/marks.py on your own PC, the set sealed in this browser on the hosted service, web/marks_cloud.js): a spot
// whose box overlaps one of them is not shown or counted again, on any device; the service learns nothing new.
// Uses the page's globals: $, $$, api, postJSON, toast, esc, t, mgCur, MG, inCloud, cloudTask, mgSentAdd, MG_SENT
// (app.js / projects.js / cloud.js / lines.js).
"use strict";
const MS_ICO = '<svg class="ico" aria-hidden="true"><use href="#i-missed"/></svg>';   // a dashed box: the feature's mark
const MS = {
  box: null,          // {x0,y0,x1,y1} in the page's pixels, the box being added / fixed
  adding: false,      // a drag is in progress on the page
  drag: null,         // {x0,y0} where the drag began (page pixels)
  finger: null,       // the pointer that draws it (a second finger is not part of it)
  at: null,           // the open card's page: {job, page} (its box belongs there)
  away: [],           // the cards of pages that are not shown: {card, box, flag, cur, at} (msCardTurn)
  edit: null,         // the dragged rectangle while the finger is down
  left: new Map(),    // page name -> {rev, left: [...]} the leftover check's answer, as last read
  asking: new Set(),  // page names asked for and not answered yet
  failed: new Set(),  // page names whose answer failed (a broken file, a server error)
  noRoute: new Set(), // page names whose server has no leftover check at all (404): no badge is invented for them
  flag: null,         // the leftover spot the fix card was opened for
  cur: null,          // the spot shown: {page, box, f, t (when Show / a step chose it: the outline flashes MS_PULSE_MS)}
  job: null,          // the project the answers in `left` belong to (another one opened: they are forgotten)
  wait: null,         // the timer that asks for the checks still to come (msWait)
  waited: 0,          // how often it asked since the last answer came in
  failRev: new Map(), // page name -> the version whose answer failed (not asked again on every render)
};
const MS_PULSE_MS = 1500;   // how long a spot's outline flashes when it is shown (then it stays, steady, while it is chosen)
/** Is the feature there? Always on your own PC; on the hosted service only with features.addbox (see the head). */
const msCloud = () => typeof inCloud === "function" && inCloud();
const msOn = () => !msCloud() || !!(typeof APP !== "undefined" && APP.info?.features?.addbox);

// ---------------------------------------------------------------- the edit bar: the button, the hint
/** "+ Text box", the first of ✎ Edit mode's tools: it is an edit action. */
function msControls() {
  const head = $("#mg-viewer .mg-edit-head"); if (!head) return;
  if (!msOn()) {   // the hosted service without the feature: nothing of it is drawn
    $("#ms-ctl")?.remove(); $("#ms-hint")?.remove(); $("#ms-head")?.remove(); $("#ms-chip")?.remove(); $("#ms-flags")?.remove();
    MS.adding = false; MS.drag = null; msAddingClass();
    return;
  }
  let c = $("#ms-ctl");
  if (!c) { c = document.createElement("span"); c.id = "ms-ctl"; c.className = "ms-ctl"; }
  if (c.parentElement !== head) head.insertBefore(c, $("#dr-ctl"));   // (Draw stands after it: web/draw.js)
  const p = mgCur();
  c.innerHTML = `<button type="button" class="ghost sm" id="ms-add" title="${esc(ms("box.addTitle"))}"${p && p.w ? "" : " disabled"}>${esc(ms("box.add"))}</button>`;
  $("#ms-add").setAttribute("aria-pressed", String(MS.adding));
  $("#ms-add").onclick = () => (MS.adding ? msEndAdd() : msBeginAdd());
  let hint = $("#ms-hint");
  if (!hint) { hint = document.createElement("div"); hint.id = "ms-hint"; hint.className = "ms-hint"; head.after(hint); }
  hint.hidden = !MS.adding;
  // (a finger has no Esc key: the button, pressed again, ends it there)
  hint.textContent = window.matchMedia?.("(hover: none) and (pointer: coarse)").matches ? ms("box.hintTouch") : MS.drag ? ms("box.hintDrag") : ms("box.hint");
  msAddingClass();
  if (MS.adding) document.querySelectorAll("#mg-stage .mg-imgwrap").forEach(msWireWrap);   // (the page was drawn again meanwhile)
}
/** While a box is being added the page's picture is for drawing: a finger's drag is the box, not a scroll (missed.css). */
function msAddingClass() {
  const st = $("#mg-stage"), was = !!st?.classList.contains("ms-adding");
  st?.classList.toggle("ms-adding", MS.adding);
  if (st && was !== MS.adding && typeof edBarDraw === "function") edBarDraw();   // (the chosen line's bar lies over the page: away while a box is drawn there)
  if (MS.adding) return;
  document.querySelectorAll('#mg-stage .mg-imgwrap[role="application"]').forEach((w) => {
    const had = document.activeElement === w;
    for (const a of ["role", "aria-label", "tabindex"]) w.removeAttribute(a);
    if (had) msCardCloseFocus();
  });
}
/** ✎ Edit mode is open: a box is added nowhere else. */
const msHere = () => typeof window.edOn !== "function" || window.edOn();
/** ✎ Edit mode closed: no box is being drawn any more, the page is only read (and scrolls under a finger again). A card with
 * nothing typed goes; one with words typed into it waits with them until Edit mode opens again. */
function msLeave() {
  if (MS.adding) msEndAdd();
  const c = $("#ms-card:not(.ms-spot)");
  if (c && !msTyped(c) && !c.dataset.sent) { MS.box = null; MS.flag = null; msCardClose(); }
  MS.away = MS.away.filter((a) => msTyped(a.card) || a.card.dataset.sent);
}
/** Words typed into a card by hand (not only what was read for it), not sent yet. */
const msTyped = (c = $("#ms-card")) => !!c?.dataset.typed && !c.dataset.sent && [...c.querySelectorAll("textarea")].some((x) => x.value.trim());
/** Is this card still there: open, or away with its page? (An answer for it comes in either way.) */
const msLive = (card) => $("#ms-card") === card || MS.away.some((a) => a.card === card);
/** + Text box pressed again (or Esc): no box, nothing asked. */
function msEndAdd() { MS.adding = false; MS.drag = null; MS.wrap = null; MS.finger = null; msRectClear(); msControls(); }

// ---------------------------------------------------------------- the drag: a rectangle on the page
/** + Text box pressed: the next drag on the page makes the box. The drag is caught on
 * the picture's wrapper in the capture phase, before the boxes on it (web/frames.js) see it. */
function msBeginAdd() {
  const p = mgCur(); if (!p?.w || !msOn()) return;
  if (typeof MGR !== "undefined" && MGR.open) return;   // the reader is open over the page
  if (msTyped() && !confirm(t("confirm.leave"))) return;   // (as Esc: the open card's typed words are not lost to one press)
  MS.adding = true; MS.box = null; MS.flag = null; MS.drag = null; MS.cur = null;
  if (typeof tipWatch === "function") tipWatch();   // (a tip over the page leaves: a box may begin there)
  msCardClose(); msFlagsDraw();
  // a phone: the chosen line's card leaves too, the whole page is free to draw on (what was typed in it stands in its row)
  if (typeof rdCardClose === "function" && $("#rd-card") && !$("#rd-card").hidden) { rdCardClose(false); if (window.edOn?.()) edPick(null); }
  msControls();
  const wraps = [...document.querySelectorAll("#mg-stage .mg-imgwrap")];
  wraps.forEach((w) => msWireWrap(w));
  msWireEsc();
  // the first picture that is on screen takes the focus, so Tab reaches the page's drag area and a keyboard user can see
  const first = wraps.find((w) => w.getClientRects().length);
  if (first) { first.tabIndex = 0; first.setAttribute("role", "application"); first.setAttribute("aria-label", ms("box.hint")); first.focus({ preventScroll: true }); }
}

function msWireWrap(w) {
  if (w._ms) return;
  w._ms = true;
  w.addEventListener("pointerdown", msDown, true);
  w.addEventListener("pointermove", msMove, true);
  w.addEventListener("pointerup", msUp, true);
  w.addEventListener("pointercancel", msGone, true);
}

/** Page pixels of a pointer event: the picture's drawn size is its natural size scaled, and the page's own `w`/`h` are
 * the coordinates the contract (and the lines) use, so a point maps by the picture's ratio, not by the screen's. */
function msPoint(w, e) {
  const p = mgCur(), img = w.querySelector("img"); if (!p?.w || !img) return null;
  const r = img.getBoundingClientRect();
  if (!r.width || !r.height) return null;
  const x = ((e.clientX - r.left) / r.width) * p.w, y = ((e.clientY - r.top) / r.height) * p.h;
  return [Math.max(0, Math.min(p.w, x)), Math.max(0, Math.min(p.h, y))];
}
function msDown(e) {
  if (!MS.adding) return;
  const p = mgCur(), w = e.currentTarget, pt = msPoint(w, e);
  if (!p?.w || !pt) return;
  if (e.button != null && e.button > 0) return;   // a right / middle click is not a drag
  e.preventDefault(); e.stopPropagation();
  // (another one is down already; not when the page was drawn again under it, its end is never heard then)
  const two = MS.drag && MS.finger != null && e.pointerId !== MS.finger && MS.wrap?.isConnected, finger = e.pointerType === "touch";
  if (two && MS.how !== "touch") return;   // (the hand on the glass: the pen's box goes on)
  // a second finger is no box, and ends the first one's: the next drag draws it; a pen ends the hand's and draws its own
  if (finger && (two || (e.isTrusted && !e.isPrimary))) { MS.drag = null; MS.wrap = null; MS.finger = null; msRectClear(); return; }
  if (two) msRectClear();   // (side by side the hand's dashed box may stand in the other picture)
  MS.drag = pt; MS.wrap = w; MS.finger = e.pointerId ?? null; MS.how = e.pointerType; MS.from = { x: e.clientX, y: e.clientY, t: e.timeStamp };
  try { w.setPointerCapture?.(e.pointerId); } catch (err) { /* not an active pointer (a synthetic drag): the drag works without the capture */ }
  msRect(pt, pt, p);
}
const msOther = (e) => MS.finger != null && e.pointerId != null && e.pointerId !== MS.finger;
/** The browser took the pointer away (a scroll, a call, the window lost it): that is no box, and nothing is read or
 * added. The next drag draws it. */
function msGone(e) {
  if (!MS.adding || !MS.drag || msOther(e)) return;
  MS.drag = null; MS.wrap = null; MS.finger = null; msRectClear();
}
function msMove(e) {
  if (!MS.adding || !MS.drag || msOther(e)) return;
  const p = mgCur(), pt = msPoint(e.currentTarget, e); if (!p?.w || !pt) return;
  e.preventDefault(); e.stopPropagation();
  msRect(MS.drag, pt, p);
}
function msUp(e) {
  if (!MS.adding || !MS.drag || msOther(e)) return;
  const p = mgCur(), pt = msPoint(e.currentTarget, e); if (!p?.w || !pt) return;
  e.preventDefault(); e.stopPropagation();
  const [ax, ay] = MS.drag, [bx, by] = pt;
  const box = [Math.round(Math.min(ax, bx)), Math.round(Math.min(ay, by)), Math.round(Math.max(ax, bx)), Math.round(Math.max(ay, by))];
  MS.drag = null; MS.wrap = null; MS.finger = null;
  msRectClear();
  // a finger's swipe is no box (too small on the screen, or quick and nearly straight up or down): the tool stays taken, nothing is said
  if (e.pointerType === "touch") {
    const z = window.visualViewport?.scale || 1, dx = Math.abs(e.clientX - MS.from.x) * z, dy = Math.abs(e.clientY - MS.from.y) * z;
    if (dx < 12 || dy < 12 || (dy > dx * 4 && e.timeStamp - MS.from.t < 250) || box[2] - box[0] < 8 || box[3] - box[1] < 8) return;
  }
  // the contract's floor (PLAN §B): four finite numbers inside the page, x0<x1, y0<y1, at least 8x8 px
  if (box[2] - box[0] < 8 || box[3] - box[1] < 8) { MS.adding = false; msControls(); toast(tLater(ms, "card.needBox"), true); return; }
  MS.adding = false; msControls();
  MS.box = box; MS.flag = null;
  msCardOpen("add");
}

/** The rectangle being dragged, drawn over the picture (the CSSOM: the CSP allows no style="…"). */
function msRect(a, b, p) {
  let el = $("#ms-rect");
  if (!el) { el = document.createElement("div"); el.id = "ms-rect"; el.className = "ms-rect"; (MS.wrap || $("#mg-stage")).appendChild(el); }
  const box = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
  el.style.left = (box[0] / p.w) * 100 + "%"; el.style.top = (box[1] / p.h) * 100 + "%";
  el.style.width = ((box[2] - box[0]) / p.w) * 100 + "%"; el.style.height = ((box[3] - box[1]) / p.h) * 100 + "%";
}
function msRectClear() { $("#ms-rect")?.remove(); }
/** The box its open card is for, on the page (nothing of it is lettered yet); not over another page. */
function msBoxDraw() {
  const p = mgCur(), b = MS.box, on = b && $("#ms-card:not(.ms-spot)") && msCardPage() === p && !MS.adding && msHere();
  if (!on) { if (!MS.drag) msRectClear(); return; }
  const w = document.querySelector("#mg-stage .mg-tr .mg-imgwrap") || document.querySelector("#mg-stage .mg-imgwrap");
  if (!w || !p.w) return;
  if ($("#ms-rect")?.parentElement !== w) msRectClear();
  MS.wrap = w; msRect([b[0], b[1]], [b[2], b[3]], p); MS.wrap = null;
}
/** The open card's page in the project as it is now; null: another project is open, or the page is gone. */
function msCardPage() {
  const a = MS.at;
  return a && MG.job?.id === a.job ? (MG.job.pages || []).find((q) => q.name === a.page) || null : null;
}

/** Esc anywhere while adding or with the card open: change nothing (PLAN §C). Esc in the Find bar goes to the bar first. */
function msWireEsc() {
  if (msWireEsc._on) return;
  msWireEsc._on = true;
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.defaultPrevented) return;   // (a window over the card, its price, took this one: web/app.js)
    if (!msHere() || (!MS.adding && !$("#ms-card"))) return;
    if (e.target?.closest?.("#fd")) return;   // (Esc in the Find bar is the bar's own: it closes the bar; the next Esc the card)
    e.preventDefault(); e.stopPropagation();
    if ($("#ms-card") && e.target?.closest?.(".ms-undo")) { msCardRefocus(); return; }   // (Esc on Undo: back to the card)
    const inCard = !!$("#ms-card")?.contains(document.activeElement);
    // (text typed into the card by hand is not lost to one key: asked first; Cancel and ✕ say what they do)
    if (msTyped() && !confirm(t("confirm.leave"))) return;
    MS.adding = false; MS.drag = null; MS.finger = null; MS.box = null; MS.flag = null; MS.cur = null;
    msRectClear(); msCardClose(); msControls(); msFlagsDraw();
    if (inCard) msCardCloseFocus();   // (as the card's ✕: the focus goes to "+ Text box", not to the page body)
    msCardTurn();
  }, true);
}

// ---------------------------------------------------------------- the card
/** The card for a box: "Original" (read from the picture, editable), "Translation" (written for you, editable), the sound
 * effect toggle, Add / Cancel. `mode` is "add" (a dragged box) or "fix" (a leftover flag). PLAN §C. */
/** Edit mode on a desk: the card stands under the lines in their column. Its buttons and its note stay in sight there, between
 * the list's head and the marked lines' bar; where the column is too low for all of the card, it begins under the head, and
 * the note stands on top of it (missed.css). `opened`: the card has just come here; else the note changed or the window did:
 * then only while the keyboard is in the card (a pressed button that takes no focus counts), and a field being typed in stays. */
function msCardSee(opened) {
  const c = $("#ms-card"), a = document.activeElement; if (!c || !c.getClientRects().length) return;
  if (opened !== true && a !== document.body && !c.contains(a)) return;
  const col = c.closest("#ed-lines"), note = $("#ms-note"), text = a?.tagName === "TEXTAREA" && c.contains(a);
  const foot = (col && $("#ed-foot")?.offsetHeight) || 0, head = col?.querySelector(".ln-dhead")?.offsetHeight || 0;
  const whole = !col ? c.scrollHeight <= c.clientHeight + 1 : c.offsetHeight + foot + head + 16 <= col.clientHeight;
  for (const e of [c, note, a]) if (e && c.contains(e)) e.style.scrollMargin = `${head + 8}px 0 ${foot + (col ? 8 : 4)}px`;
  if (whole) { if (col) c.scrollIntoView({ block: "nearest" }); }
  else if (opened === true) { if (col) c.scrollIntoView({ block: "start" }); else c.scrollTop = 0; }
  else if (text) a.scrollIntoView({ block: "nearest" });
  else if (note?.textContent) note.scrollIntoView({ block: "nearest" });
  if (col) c._at = msCardAt(c, col);
}
/** The card stays in sight in the lines' column when the column gets another size (a view, the window) or the list above it does
 * (a line added): then it comes into sight again, wherever the keyboard is. Scrolled away by hand, it stays away; and while
 * somebody is at a line (its field or a button in the list, its box on the page), that line stays where it is: choosing it
 * opens its controls, and the card pulled back then would push it out of sight. */
const msCardAt = (c, col) => [col.clientWidth, col.clientHeight, c.offsetTop].join();
function msCardKeep(e) {
  const c = $("#ms-card:not(.ms-spot)"), col = c?.closest("#ed-lines"), a = document.activeElement; if (!col || !c.getClientRects().length) return;
  const at = msCardAt(c, col);
  if (e?.type === "scroll") {
    if (c._at !== at) return;   // (the new size's own scroll: that comes in a moment)
    const r = c.getBoundingClientRect(), b = col.getBoundingClientRect(), top = b.top + (col.querySelector(".ln-dhead")?.offsetHeight || 0), end = b.bottom - ($("#ed-foot")?.offsetHeight || 0);
    c._away = Math.min(r.bottom, end) - Math.max(r.top, top) < Math.min(r.height, end - top) / 2;
  } else if (c._at !== at) {
    c._at = at; if (c._away || (!c.contains(a) && a?.closest("#mg-units, #rd-card, #mg-stage .mg-box"))) return;
    msCardSee(!(a?.tagName === "TEXTAREA" && c.contains(a)));
  }
}
/** Where the card stands now (web/reader.js edLayout asks after every change of the window): in the lines column while that is
 * open; a spot's card, and every card while the column is folded or on a phone, over the page. The words typed in it, the
 * keyboard's place and the box stay. */
function msCardHome() {
  const c = $("#ms-card"), root = document.documentElement.classList; if (!c || c.classList.contains("ms-spot")) return;
  const over = root.contains("ed-on") && (c.dataset.over === "1" || root.contains("ed-phone") || $("#ed")?.classList.contains("ed-folded"));
  const to = over ? msCardHost() : document.querySelector("#mg-viewer .mg-edit") || document.body;
  if (c.parentElement === to) return;
  const a = document.activeElement, mine = c.contains(a), sel = mine && a.tagName === "TEXTAREA" ? [a.selectionStart, a.selectionEnd] : null;
  to.appendChild(c);
  if (mine && root.contains("ed-on")) { a.focus({ preventScroll: true }); if (sel) a.setSelectionRange(...sel); }
  msCardSee(true); msBoxSee();
}
window.msCardHome = msCardHome; window.msCardSee = msCardSee;
/** A card stays with its page: while another page (or project) is shown it is away, with its words and its box, and it is back
 * when its page is shown again in ✎ Edit mode. A spot's card goes by itself (msSpotSync). */
function msCardTurn() {
  const c = $("#ms-card:not(.ms-spot)"), here = (at) => !!at && MG.job?.id === at.job && mgCur()?.name === at.page;
  // (a page or a project deleted meanwhile takes its card with it; a hidden page keeps it: shown again, the card is back)
  const there = ({ job, page }) => (MG.job?.id === job ? !MG.job.pages?.length || [...MG.job.pages, ...(MG.job.pages_hidden || [])].some((q) => q.name === page) : MG.jobs.some((j) => j.id === job));
  if (c && !here(MS.at)) {
    const cur = MS.cur?.page === MS.at?.page ? MS.cur : null, top = window.edCardBack?.(c);
    if (MS.at) MS.away.push({ card: c, box: MS.box, flag: MS.flag, cur, at: MS.at });
    c.remove(); MS.box = null; MS.flag = null; MS.at = null; if (cur) MS.cur = null;
    msRectClear(); window.edCard?.(false, top);
    if (typeof edBarDraw === "function") edBarDraw();
  }
  MS.away = MS.away.filter((x) => there(x.at));
  if ($("#ms-card") || !msHere()) return;
  const a = MS.away.filter((x) => here(x.at)).pop(); if (!a) return;
  if (MS.adding) msEndAdd();
  MS.away.splice(MS.away.indexOf(a), 1);
  MS.box = a.box; MS.flag = a.flag; MS.at = a.at; MS.cur = MS.cur || a.cur;
  if (a.card.dataset.over !== "1") window.edCard?.(true);
  msCardHost().appendChild(a.card); msCardHome(); msCardWhy(true);
  if (typeof edBarDraw === "function") edBarDraw();
  msCardSee(true); msBoxSee();
}
/** While a run has the project, Add would be refused: it is greyed, with the reason that stands beside 💾 Apply (the project's
 * state, and what to wait for). It lights up by itself when the run has ended, and a box that could not be read meanwhile is
 * read then. web/lines.js lnApplySet calls this whenever the project's state is drawn; `back`: the card has just come back
 * with its page (the run may have come and gone meanwhile). */
function msCardWhy(back = false) {
  const card = $("#ms-card:not(.ms-spot)"), w = $("#ms-why"), go = $("#ms-add-go"); if (!card || !w || !go) return;
  const run = typeof lnRunWhy === "function" ? lnRunWhy() : "", why = card.dataset.sent ? "" : run, was = !w.hidden;
  go.disabled = !!card.dataset.sent || !!why;
  // (what Add says: the card may have been away meanwhile)
  const said = go.textContent, mode = card.dataset.mode; go.textContent = ms(mode === "fix" ? "card.fix" : "card.add");
  if (go.textContent !== said) msCardSee();
  w.hidden = !why; w.textContent = why && `${mgStatusLine(MG.job, true)} · ${why}`;
  if (why) go.setAttribute("aria-describedby", "ms-why"); else go.removeAttribute("aria-describedby");
  if (why && card.dataset.refused) { delete card.dataset.refused; $("#ms-note").textContent = ""; }   // (the same, in the server's words)
  if (why && !was) msCardSee();
  if (!run && (was || back) && card.dataset.wait && !card.dataset.sent) msCardPrefill(card.dataset.mode);
}
window.msCardWhy = msCardWhy;
/** The box of the open card, on the page and in sight there (its page may have been made smaller for the card). */
function msBoxSee() { msBoxDraw(); const r = $("#ms-rect"); if (r && !MS.drag) window.edSee?.(r); }
function msCardOpen(mode) {
  const p = mgCur(), box = MS.box; if (!p || !box) return;
  msCardClose();
  MS.at = { job: MG.job.id, page: p.name };
  const card = document.createElement("div");
  card.id = "ms-card"; card.className = "ms-card"; card.setAttribute("role", "dialog");
  card.setAttribute("aria-modal", "false"); card.setAttribute("aria-labelledby", "ms-card-head");
  card.setAttribute("aria-describedby", "ms-card-box"); card.dataset.head = ms("card.head"); card.dataset.mode = mode;
  card.innerHTML = `<div class="ms-card-head"><b id="ms-card-head">${esc(ms(mode === "fix" ? "card.headFix" : "card.headAdd"))}</b>
      <button type="button" class="ghost sm ms-x" id="ms-cancel-x" title="${esc(ms("card.cancelTitle"))}" aria-label="${esc(ms("card.cancelTitle"))}">✕</button></div>
    <div class="ms-card-box" id="ms-card-box">${esc(ms("card.box", { x0: box[0], y0: box[1], x1: box[2], y1: box[3] }))}</div>
    <label class="ms-f"><span>${esc(ms("card.src"))}</span>
      <textarea id="ms-src" rows="2" maxlength="2000" title="${esc(ms("card.srcTitle"))}" placeholder="${esc(ms("card.srcPlace"))}"></textarea></label>
    <label class="ms-f"><span>${esc(ms("card.tr"))}</span>
      <textarea id="ms-tr" rows="2" maxlength="2000" title="${esc(ms("card.trTitle"))}" placeholder="${esc(ms("card.trPlace"))}"></textarea></label>
    <label class="inline ms-sfx" title="${esc(ms("card.sfxTitle"))}"><input type="checkbox" id="ms-sfx"> ${esc(ms("card.sfx"))}</label>
    <div class="ms-card-btns">
      <button type="button" class="primary sm" id="ms-add-go" title="${esc(ms(mode === "fix" ? "card.fixTitle" : "card.addTitle"))}">${esc(ms(mode === "fix" ? "card.fix" : "card.add"))}</button>
      <button type="button" class="ghost sm" id="ms-cancel">${esc(ms("card.cancel"))}</button></div>
    <div class="ms-card-note" id="ms-note" role="status" aria-live="polite"></div><div class="ms-card-note" id="ms-why" hidden></div>`;
  // the sheet goes over the page on a phone and beside it on a desk, so it is never off screen (web/missed.css); the fix
  // of a spot that is shown goes where the spot's card was, beside the page; so does every card on a phone in ✎ Edit mode
  // (docked at the window's bottom, reader.css; the lines there are a sheet moved off screen while it is closed)
  // On a desk the lines column opens for it (web/reader.js edCard) and goes back to how it was with it (msCardClose)
  if (mode === "fix" && MS.cur) card.dataset.over = "1"; else window.edCard?.(true);
  msCardHost().appendChild(card); msCardHome();
  $("#ms-cancel").onclick = msCardCancel;
  $("#ms-cancel-x").onclick = msCardCancel;
  $("#ms-add-go").onclick = msCardAdd;
  card.addEventListener("input", (e) => { if (e.target.tagName === "TEXTAREA") { card.dataset.typed = "1"; msCardHint(card); } });
  card.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && e.target.tagName !== "BUTTON" && e.target.tagName !== "TEXTAREA") { e.preventDefault(); msCardAdd(); }
  });
  // Tab stays in the card while it is open (a modal-ish sheet over the page; Esc leaves it)
  card.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    const f = [...card.querySelectorAll("textarea, input, button")].filter((x) => !x.disabled && x.getClientRects().length);
    if (!f.length) return;
    const i = f.indexOf(document.activeElement);
    if (e.shiftKey && (i <= 0)) { e.preventDefault(); f[f.length - 1].focus(); }
    else if (!e.shiftKey && (i === f.length - 1 || i === -1)) { e.preventDefault(); f[0].focus(); }
  });
  // a leftover flag's own text is already read: show it, and ask for the translation of that text (§C: "one click to fix")
  if (mode === "fix" && MS.flag) {
    $("#ms-src").value = MS.flag.text || "";
    $("#ms-sfx").checked = /^(sfx|sound)$/i.test(MS.flag.kind || "");
  }
  $("#ms-src").focus({ preventScroll: true });
  new MutationObserver(() => msCardSee()).observe($("#ms-note"), { childList: true });
  if (typeof edBarDraw === "function") edBarDraw();   // (a phone: the page's arrows leave the card, web/reader.js edArrows)
  msCardPrefill(mode); msCardWhy();
  msCardSee(true); msBoxSee();
}

/** The box is looked at (`"look": true`, a server with features.addbox_look: which letters are there to erase) and read, both at
 * once: neither waits for the other. The look is the longest part of adding a box, so it is made while the person reads the
 * card and types, and Add finds it done.
 *
 * The preview: the contract's `"dry": true` on addbox (PLAN §B, "Preview"): it changes neither the page nor its lines nor the
 * history. Two steps: the reading alone (`"only": "src"`) is shown as soon as it is there, then the translation of what was
 * read. It reads the page as it came, whatever the look finds: letters erased already still stand there. Nothing read and
 * nothing to erase: the card says so. Words read where letters stand that the look did not find: the server looks once more,
 * and Add says it when nothing could be erased. A person who types both never waits for a model to load.
 *
 * What is typed wins, always: an answer goes only into a field that is still empty, and a translation only beside the very
 * original it was made from. The fields can be used meanwhile, and Add sends whatever is in them.
 *   an error — said in the card, and the fields still take the user's own text (the feature never traps anyone behind a
 *              server that cannot read: they type it themselves and Add sends it).
 * A 404 means a server without the route (slices 1-2 not landed): the card says nothing and Add still works, because
 * empty fields on a real addbox make the server do the same work. */
async function msCardPrefill(mode) {
  const p = msCardPage(), box = MS.box, srcEl = $("#ms-src"), trEl = $("#ms-tr"), note = $("#ms-note");
  if (!p || !box || !srcEl || !trEl || !note) return;
  const card = $("#ms-card"), sfx = $("#ms-sfx"), jid = MG.job.id;   // (the box's own project: another may be open when its translation is asked for)
  for (const k of ["wait", "refused", "added", "letters", "hint"]) delete card.dataset[k];
  const ask = (more) => api(`/api/projects/${encodeURIComponent(jid)}/pages/${encodeURIComponent(p.name)}/addbox`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ box, ...more, ...(sfx.checked ? { kind: "sfx" } : {}) }) });
  // (a run has the project: nothing can be read on your own PC until it has ended, msCardWhy)
  if (!msCloud() && typeof lnRunWhy === "function" && lnRunWhy()) { note.textContent = ""; card.dataset.wait = "1"; return; }
  if (!msCloud() && typeof APP !== "undefined" && APP.info?.features?.addbox_look) {
    const look = () => { ask({ look: true }).catch(() => {}); };   // (its answer is the server's: Add takes it from there)
    sfx.onchange = look; look();   // (a sound effect is looked at another way: a project that keeps them as drawn erases nothing)
  }
  if (mode === "fix" && MS.flag?.text) { note.textContent = ""; return; }   // the check's own text is already there
  const src = () => srcEl.value.trim(), tr = () => trEl.value.trim();
  // the hosted service has no preview (a task's answer comes back only as the sealed project, and a preview writes
  // nothing): the card says that Add reads and translates what is left blank, and asks nothing
  if (msCloud() || tr() || src() && src() !== card.dataset.read) { msCardHint(card, true); return; }
  note.textContent = ms("card.reading");
  card.classList.add("ms-busy");
  // (is there nothing more to say: the card was closed, or Add was pressed meanwhile; the card says that now, a failure too)
  const past = () => !msLive(card) || card.dataset.added === "1";
  try {
    if (!src()) {
      const got = await ask({ dry: true, only: "src" }), read = String(got?.src || "").trim();
      if (past()) return;
      if (!src() && read) srcEl.value = card.dataset.read = read;
      if (!read && !src() && !tr()) {
        if (got?.letters === false) card.dataset.letters = "no";
        note.textContent = ms(got?.letters === false ? "card.noLetters" : "card.readFailed");
        return;
      }
      // (a server that knows no single reading has translated it as well)
      if (got?.tr && src() === read && !tr()) trEl.value = got.tr;
      if (tr() || src() !== read) { msCardHint(card, true); return; }
    }
    const of = src(), got = await ask({ dry: true, src: of });
    if (past()) return;
    if (got?.tr && !tr() && src() === of) trEl.value = got.tr;
    if (tr() || src() !== of) msCardHint(card, true); else note.textContent = ms("card.readFailed");
  } catch (e) {
    if (past()) return;
    // 409: a run took the project meanwhile, or the page waits for its new lines. Add would be refused as well: the server's
    // reason is said, and the box is read when the run has ended
    if (e?.status === 409) { card.dataset.refused = card.dataset.wait = "1"; note.textContent = e.message; msCardWhy(); return; }
    // 404: no such route yet (the server reads it on Add instead). Anything else: said, and the user can type.
    if (e?.status === 404) msCardHint(card, true); else note.textContent = ms("card.readFailed");
  } finally {
    card.classList.remove("ms-busy");
  }
}
/** The card says what Add does with a field that is left empty, as long as there is something for it to do: a translation that is
 * typed is taken as it is. `on`: from now on (typing in the card asks again, msCardOpen). */
function msCardHint(card, on = false) {
  if (on) card.dataset.hint = "1";
  if (card.dataset.hint) card.querySelector("#ms-note").textContent = card.querySelector("#ms-tr").value.trim() ? "" : ms("card.willRead");
}

/** Add: POST …/addbox with what the card holds (PLAN §B). One history step on the page; the page is lettered again when
 * the server says it queued one. */
async function msCardAdd() {
  const p = msCardPage(), box = MS.box, srcEl = $("#ms-src"), trEl = $("#ms-tr");
  if (!p || !box || !srcEl || !trEl) return;
  const src = srcEl.value.trim(), tr = trEl.value.trim();
  const note = $("#ms-note");
  // The final fields go as they are: the preview (dry) filled them, the user may have typed over them, and whatever is in
  // them now is what the user accepted. An empty field is still not an error — the contract reads / translates only what is
  // missing (PLAN §B), so a server whose preview was refused still gets the box and does the work on Add.
  if (src.length > 2000 || tr.length > 2000) { note.textContent = ms("card.tooLong", { n: 2000 }); return; }
  const go = $("#ms-add-go"); if (go.disabled) return;
  const card = $("#ms-card"), jid = MG.job.id;
  card.dataset.added = card.dataset.sent = "1"; delete card.dataset.refused; delete card.dataset.hint; note.textContent = ms("card.busy"); msCardWhy();
  if (msCloud()) return msCardAddCloud(p, box, src, tr, note);
  const had = new Set((p.units || []).map((u) => u.id));   // (✎ Edit mode marks the new line: reader.js edAdded)
  try {
    const r = await postJSON(`/api/projects/${encodeURIComponent(MG.job.id)}/pages/${encodeURIComponent(p.name)}/addbox`,
      { box, ...(src ? { src } : {}), ...(tr ? { tr } : {}), ...($("#ms-sfx")?.checked ? { kind: "sfx" } : {}) });
    const told = card.dataset.letters === "no";   // (the card said already that there were no letters)
    msCardSent(card);
    if (MG.job?.id !== jid) return;   // (another project is open by now)
    msLeftCovered(p.name, box);
    const edit = !!window.edOn?.() && mgCur()?.name === p.name;
    // (its page is not shown any more, or ✎ Edit mode is closed: said here, not by the note on the page)
    if (!edit || r?.queued) toast(r?.queued ? tLater(tNow, "toast.queuedOne", { n: 1 }) : typeof rdW === "function" && r?.unit != null ? () => rdW("added", { n: r.unit }) : tLater(ms, "card.addedLeft"), false, 6000);
    // the page's own list and picture follow: the new line is a normal unit, so the lettering / the lines are as usual
    await mgOpen(MG.job.id, true);
    if (edit) window.edAdded?.(had);
    if (r?.letters === false && !told) toast(tLater(ms, "card.noLetters"), false, 8000);
    // (its check is still to come: the other spots stay until the answer is in)
    if (!MG.job?.pages?.some((q) => q.name === p.name && q.left_pending)) msLeftForget(p.name);
  } catch (e) {
    delete card.dataset.sent; if (e?.status === 409) card.dataset.refused = "1";
    // 409 busy / history_locked / stale have the app's own words already (api() builds them); a 404 is a server without
    // the route yet (slice 2 not landed) and says so plainly; anything else is the server's own sentence
    msCardSay(card, note, e?.status === 404 ? ms("card.noRoute")
      : inCloud() && typeof cryptText === "function" ? cryptText(e) : (e.message || ms("card.addFailed")));
  }
}
/** An Add was answered: its own card goes (closed by hand already, or another box's card open by now: that one stays). */
function msCardSent(card) {
  MS.away = MS.away.filter((a) => a.card !== card);
  if ($("#ms-card") !== card) return;
  msCardClose(); MS.box = null; MS.flag = null; MS.cur = null; msControls();
}
/** What went wrong with an Add: in its card, and as a toast when that card is not in sight (gone, or away with its page). */
function msCardSay(card, note, text) { note.textContent = text; if ($("#ms-card") === card) msCardWhy(); else toast(text, true); }

async function msCardAddCloud(p, box, src, tr, note) {
  const fields = { page: p.name, addbox: { box, ...(src ? { src } : {}), ...(tr ? { tr } : {}), ...($("#ms-sfx")?.checked ? { kind: "sfx" } : {}) } };
  const card = $("#ms-card"), job = MG.job;
  try {
    await cloudTask(job.id, "edit", fields);
  } catch (e) {
    delete card.dataset.sent; msCardWhy();
    if (!e.stale) msCardSay(card, note, typeof cryptText === "function" ? cryptText(e) : (e.message || ms("card.addFailed")));
    return;
  }
  mgSentAdd(job, p, fields);   // shown as sent until the GPU job lettered it (mgSentSync)
  msCardSent(card);
  if (MG.job?.id !== job.id) return;   // (another project is open by now)
  toast(tLater(ms, "card.sent"), false, 6000);
  try { await mgOpen(MG.job.id, true); await mgLoad(); mgOpen(MG.job.id, true); } catch (e) { /* the poll follows the task */ }
}

/** A sent box is a line now (lines.js mgSentSync): no letters were found in it, so nothing was erased under it. It is said once,
 * as on your own PC. */
function msArrived(j, s) {
  const u = (j.pages?.find((p) => p.name === s.page)?.units || []).find((x) => x.hand && x.no_letters && !s.had.includes(x.id));
  if (u) toast(tLater(ms, "card.noLetters"), false, 8000);
}

/** The words of a sent box that did not come back (lines.js mgSentSync): `code` = the project's error code of the failed
 * edit, "no_news" when nothing came of it in time, "" when it was refused before anything changed. */
function msBackText(page, code) {
  return code === "addbox_text" ? ms("box.backText", { page }) : ms("box.back", { page, code: code || "unchanged" });
}
window.msBackText = msBackText;

/** The boxes sent from this page and not lettered yet (MG_SENT entries with `addbox`): dashed boxes where they go. */
function msSentDraw() {
  const p = mgCur(), layer = $("#ms-sent");
  const sent = p && MG.job && typeof MG_SENT !== "undefined"
    ? [...MG_SENT.values()].filter((s) => s.job === MG.job.id && s.page === p.name && s.body?.addbox) : [];
  if (!sent.length) { layer?.remove(); return; }
  let l = layer;
  const wrap = document.querySelector("#mg-stage .mg-tr .mg-imgwrap") || document.querySelector("#mg-stage .mg-imgwrap") || $("#mg-stage");
  if (!l || l.parentElement !== wrap) { l?.remove(); l = document.createElement("div"); l.id = "ms-sent"; l.className = "ms-flags"; wrap?.appendChild(l); }
  l.innerHTML = sent.map(() => `<div class="ms-sent" role="img" aria-label="${esc(ms("card.busy"))}" title="${esc(ms("card.busy"))}"></div>`).join("");
  l.querySelectorAll(".ms-sent").forEach((el, i) => {
    const b = sent[i].body.addbox.box;
    el.style.left = (b[0] / p.w) * 100 + "%"; el.style.top = (b[1] / p.h) * 100 + "%";
    el.style.width = ((b[2] - b[0]) / p.w) * 100 + "%"; el.style.height = ((b[3] - b[1]) / p.h) * 100 + "%";
  });
}

function msCardCancel() { MS.box = null; MS.flag = null; MS.cur = null; msCardClose(); msFlagsDraw(); msCardCloseFocus(); msCardTurn(); }
function msCardClose() {
  const c = $("#ms-card"), line = !!c && !!document.activeElement?.matches?.("#mg-units textarea"), top = c && !line ? window.edCardBack?.(c) : null;
  // (somebody types in a line meanwhile, its Add was on its way: the list stays where it is, and open)
  if (line && ED.card && !edPhone() && !edSizes(MG.view, rdFitNow()).col) ED.lhand = "open";
  c?.remove(); MS.at = null; msRectClear();
  window.edCard?.(false, top);
  if (c && typeof edBarDraw === "function") edBarDraw();
}
/** Esc / Cancel: the keyboard goes back to the button it came from (a card that vanishes leaves it nowhere). */
function msCardCloseFocus() { const b = $("#ms-add"); if (b && b.getClientRects().length) b.focus({ preventScroll: true }); }

// ---------------------------------------------------------------- the leftover spots
/** The project's source language by name ("may still be in Japanese"), in the page's language. */
const msSrcName = () => (typeof langName === "function" && typeof mgSrc === "function" ? langName(mgSrc()) : "");
const msReduced = () => !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
/** A spot's box as four whole page pixels, x0 < x1, y0 < y1; null for anything else. */
function msBoxOf(f) {
  const b = Array.isArray(f?.box) ? f.box.map(Number) : null;
  return b && b.length === 4 && b.every(Number.isFinite) && b[0] < b[2] && b[1] < b[3] ? b : null;
}
function msIou(a, b) {
  const w = Math.min(a[2], b[2]) - Math.max(a[0], b[0]), h = Math.min(a[3], b[3]) - Math.max(a[1], b[1]);
  if (w <= 0 || h <= 0) return 0;
  const inter = w * h;
  return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter);
}
const msSameBox = (a, b) => !!a && !!b && a.every((v, i) => v === b[i]);
/** Can "Not a miss" be kept? Only in the open project's marked-lines set (web/marks.js MK), once it is loaded; a server
 * without marked lines (MK.off) has nowhere to keep it, and the button is not shown. */
const msOkStore = () => typeof MK !== "undefined" && typeof mkDo === "function" && !!MG.job && MK.id === MG.job.id && !!MK.set && MK.off !== MK.id;
/** The page's "Not a miss" boxes (the set's `ok`, transapp/marks.py). */
function msOkBoxes(page) {
  if (typeof MK === "undefined" || !MG.job || MK.id !== MG.job.id) return [];
  const ok = MK.set?.pages?.[page]?.ok;
  return Array.isArray(ok) ? ok.filter((b) => Array.isArray(b) && b.length === 4) : [];
}
/** A page's spots: the check's pieces with a box, less the ones called "Not a miss" (IoU >= 0.5 with a kept box, so a
 * page lettered again keeps them away too). A page whose answer is missing, failed or has no route has none. */
function msPageSpots(p) {
  const rec = p && MS.left.get(p.name);
  if (!rec || MS.noRoute.has(p.name) || MS.failed.has(p.name)) return [];
  const ok = msOkBoxes(p.name);
  return rec.left.filter((f) => { const b = msBoxOf(f); return b && !ok.some((k) => msIou(b, k.map(Number)) >= 0.5); });
}
/** Every spot of the project, page after page in the project's order, top to bottom on a page: [{p, i, f}]. */
function msSpots() {
  const pages = Array.isArray(MG.job?.pages) ? MG.job.pages : [];
  const out = [];
  pages.forEach((p, i) => { for (const f of msPageSpots(p)) out.push({ p, i, f }); });
  return out;
}
const msSpotAt = (spots, c) => (c ? spots.findIndex((s) => s.p.name === c.page && msSameBox(msBoxOf(s.f), c.box)) : -1);

/** The head line: "{n} spots may still be in <language> · Show the first", under the project's state; nothing when there
 * is no spot. It replaces the page badge and the ⋯ count of before (one place, one wording). */
function msHeadRender() {
  const anchor = $("#mg-state");
  let el = $("#ms-head");
  const n = MG.job && msOn() ? msSpots().length : 0;
  if (!n || !anchor) { el?.remove(); return; }
  if (!el || el.previousElementSibling !== anchor) {
    el?.remove();
    el = document.createElement("div"); el.id = "ms-head"; el.className = "ms-head"; anchor.after(el);
  }
  const lang = msSrcName(), sig = JSON.stringify([n, lang, msLang()]);
  if (el.dataset.sig === sig) return;   // (redrawn only when it changed: a keyboard user's focus on Show stays)
  el.dataset.sig = sig;
  el.innerHTML = `${MS_ICO}<span class="ms-head-n">${esc(msn("left.head", n, { lang }))}</span><span class="ms-dot" aria-hidden="true">·</span>`
    + `<button type="button" class="link ms-show" id="ms-show" title="${esc(ms("left.showTitle"))}">${esc(ms("left.show"))}</button>`;
  $("#ms-show").onclick = () => msShow(0);
}

/** The page's chip beside its page number: "{n} spots on this page · Show" ("{n} spots · Show" on a phone, missed.css),
 * so the project page itself says it has spots (✎ Edit mode lists them among the lines). Show = the page's first
 * spot (msShow). The same count as the head's (msPageSpots), so the two never disagree; nothing when the page has none. */
function msChipRender() {
  const turn = $("#mg-viewer .mg-bar .rd-turn"), p = mgCur();
  let el = $("#ms-chip");
  const n = p && MG.job && msOn() ? msPageSpots(p).length : 0;
  if (!n || !turn) { el?.remove(); return; }
  if (!el || el.previousElementSibling !== turn) {
    el?.remove();
    el = document.createElement("span"); el.id = "ms-chip"; el.className = "ms-chip"; turn.after(el);
  }
  const sig = JSON.stringify([p.name, n, msLang()]);
  if (el.dataset.sig === sig) return;   // (redrawn only when it changed: a keyboard user's focus on Show stays)
  el.dataset.sig = sig;
  el.innerHTML = `${MS_ICO}<span class="ms-chip-long">${esc(msn("left.page", n))}</span>`
    + `<span class="ms-chip-short">${esc(msn("left.pageShort", n))}</span><span class="ms-dot" aria-hidden="true">·</span>`
    + `<button type="button" class="link ms-show" id="ms-chip-show" title="${esc(ms("left.pageShowTitle"))}">${esc(ms("left.pageShow"))}</button>`;
  $("#ms-chip-show").onclick = () => {
    const q = mgCur(), k = q ? msSpots().findIndex((s) => s.p.name === q.name) : -1;
    if (k >= 0) msShow(k);
  };
}

/** The spots of the open page over the picture (the translated one, where the letters still stand), in ✎ Edit mode: each a
 * button that shows its card. The spot shown flashes for MS_PULSE_MS (a steady thick outline with reduced motion), then
 * keeps a steady outline while it is chosen. */
function msFlagsDraw() {
  const p = mgCur(), layer = $("#ms-flags");
  const list = p && msOn() && MG.boxes ? msPageSpots(p) : [];   // only in ✎ Edit mode (reader.js rdEditSet): an edit affordance
  const wrap = document.querySelector("#mg-stage .mg-tr .mg-imgwrap") || document.querySelector("#mg-stage .mg-imgwrap");
  if (!list.length || !wrap || !p.w || !p.h) { layer?.remove(); return; }
  let l = layer;
  if (!l || l.parentElement !== wrap) { l?.remove(); l = document.createElement("div"); l.id = "ms-flags"; l.className = "ms-flags"; wrap.appendChild(l); }
  const cur = MS.cur && MS.cur.page === p.name ? MS.cur : null, lang = msSrcName();
  const sig = JSON.stringify([p.name, p.w, p.h, list.map((f) => [msBoxOf(f), f.text]), cur && cur.box, cur && cur.t, lang, msLang()]);
  if (l.dataset.sig === sig) return;   // (unchanged: a flash under way is not started again)
  l.dataset.sig = sig;
  l.innerHTML = list.map((f, i) => {
    const label = ms("spot.title", { lang, text: String(f.text || "").trim() || ms("spot.noText") });
    return `<button type="button" class="ms-flag" data-ms-flag="${i}" title="${esc(label)}" aria-label="${esc(label)}"></button>`;
  }).join("");
  l.querySelectorAll("[data-ms-flag]").forEach((el) => {
    const b = msBoxOf(list[+el.dataset.msFlag]);
    el.style.left = (b[0] / p.w) * 100 + "%"; el.style.top = (b[1] / p.h) * 100 + "%";
    el.style.width = ((b[2] - b[0]) / p.w) * 100 + "%"; el.style.height = ((b[3] - b[1]) / p.h) * 100 + "%";
    if (cur && msSameBox(cur.box, b)) {
      el.classList.add("ms-cur"); el.setAttribute("aria-current", "true");
      const age = Date.now() - cur.t;
      // the flash goes on from where it was when the layer is drawn again (a render in the middle of it)
      if (age < MS_PULSE_MS && !msReduced()) { el.classList.add("ms-pulse"); el.style.animationDelay = `-${Math.max(0, age)}ms`; }
    }
    el.onclick = () => { const k = msSpotAt(msSpots(), { page: p.name, box: b }); if (k >= 0) msShow(k); };
  });
}

/** Show spot k of the project (Show the first, a spot's click, ‹ ›): open its page in ✎ Edit mode, scroll the spot into view,
 * flash its outline and open its card. A page with unsaved changes asks first (projects.js mgGo); kept = nothing moves. */
function msShow(k) {
  const spots = msSpots();
  if (!spots.length) { msSpotEnd(); return; }
  const s = spots[Math.max(0, Math.min(spots.length - 1, k))];
  if (MG.page !== s.i) {
    // (the page's question first: once it is answered and the page is turned, this spot, if it is still there)
    const at = { page: s.p.name, box: msBoxOf(s.f) };
    mgGo(s.i - MG.page, () => { const n = msSpotAt(msSpots(), at); if (n >= 0) msShow(n); });
    if (MG.page !== s.i) return;
  }
  if (MS.adding) msEndAdd();
  MS.cur = { page: s.p.name, box: msBoxOf(s.f), f: s.f, t: Date.now() };
  if (!MG.boxes && typeof rdEditSet === "function") rdEditSet(true);   // Edit turns on by itself
  if (typeof mgToViewer === "function") mgToViewer();
  msLeftPaint();
  msSpotCard();
  msScrollTo();
}
window.msShow = msShow;
/** The spot shown, into view (centred, on a phone in what its card leaves free); once its picture is there, as its place is a
 * share of the picture's size. */
function msScrollTo() {
  const go = () => {
    const f = $("#ms-flags .ms-flag.ms-cur"); if (!f) return;
    msSpotAside(f);
    if (document.documentElement.classList.contains("ed-phone")) { window.edSee?.(f); return; }
    f.scrollIntoView({ block: "center", inline: "nearest", behavior: msReduced() ? "auto" : "smooth" });
  };
  const img = $("#ms-flags")?.parentElement?.querySelector("img");
  if (img && !img.complete) img.addEventListener("load", () => requestAnimationFrame(go), { once: true });
  else requestAnimationFrame(go);
}
/** On a desk a spot's card stands over the page area's right side; where its own spot comes to lie under it there (`f`: its
 * outline, before the page is scrolled to it), it stands at the left. */
function msSpotAside(f) {
  const c = $("#ms-card.ms-spot"), pa = $("#ed-page"), root = document.documentElement.classList; if (!c || !pa) return;
  c.style.left = c.style.right = "";
  if (!f || !root.contains("ed-on") || root.contains("ed-phone")) return;
  const r = f.getBoundingClientRect(), a = pa.getBoundingClientRect(), b = c.getBoundingClientRect();
  const to = Math.max(0, Math.min(pa.scrollHeight - pa.clientHeight, pa.scrollTop + (r.top + r.bottom - a.top - a.bottom) / 2)), dy = pa.scrollTop - to;
  const left = a.left + 12, under = (x) => r.left < x + b.width && r.right > x && r.top + dy < b.bottom && r.bottom + dy > b.top;
  if (under(b.left) && !under(left)) { c.style.left = left + "px"; c.style.right = "auto"; }
}
/** No spot left: the card and the outline go. */
function msSpotEnd() { MS.cur = null; if ($("#ms-card.ms-spot")) msCardClose(); msLeftPaint(); }
/** Where a spot's card goes: beside the page (as the line card, #rd-card), a sheet over the page on a phone (missed.css). */
const msCardHost = () => $("#rd-body") || document.querySelector("#mg-viewer .mg-edit") || document.body;

/** The spot's card: what was read and what it looks like, Fix it (today's fix: read, translate and letter it as a text
 * box; on the hosted service the box rule asks its price first, as for + Text box), Not a miss, and "1 of N ‹ ›". */
function msSpotCard() {
  const c = MS.cur, spots = msSpots(), k = msSpotAt(spots, c);
  if (k < 0) { msSpotEnd(); return; }
  msCardClose();
  if (typeof rdCardClose === "function" && !$("#rd-card")?.hidden) rdCardClose(false);   // one card beside the page
  const lang = msSrcName(), text = String(c.f.text || "").trim(), src = typeof mgSrc === "function" ? mgSrc() : "";
  const kind = ["sfx", "bubble", "text"].includes(c.f.kind) ? c.f.kind : "";
  const card = document.createElement("div");
  card.id = "ms-card"; card.className = "ms-card ms-spot"; card.setAttribute("role", "dialog");
  card.setAttribute("aria-modal", "false"); card.setAttribute("aria-labelledby", "ms-card-head");
  card.innerHTML = `<div class="ms-card-head"><b id="ms-card-head" tabindex="-1">${esc(ms("spot.head", { lang }))}</b>
      <button type="button" class="ghost sm ms-x" id="ms-cancel-x" title="${esc(ms("card.cancelTitle"))}" aria-label="${esc(ms("card.cancelTitle"))}">✕</button></div>
    <div class="ms-found"${text && /^[a-z]{2,3}$/.test(src) ? ` lang="${esc(src)}"` : ""}>${esc(text || ms("spot.noText"))}</div>
    ${kind ? `<div class="ms-kind">${esc(ms("spot.kind." + kind))}</div>` : ""}
    <div class="ms-card-btns">
      <button type="button" class="primary sm" id="ms-fix" title="${esc(ms("spot.fixTitle"))}">${esc(ms("spot.fix"))}</button>
      ${msOkStore() ? `<button type="button" class="ghost sm" id="ms-ok" title="${esc(ms("spot.okTitle"))}">${esc(ms("spot.ok"))}</button>` : ""}</div>
    <div class="ms-step">
      <button type="button" class="ghost sm ms-ic" id="ms-prev" title="${esc(ms("spot.prev"))}" aria-label="${esc(ms("spot.prev"))}">‹</button>
      <span id="ms-of" aria-live="polite"></span>
      <button type="button" class="ghost sm ms-ic" id="ms-next" title="${esc(ms("spot.next"))}" aria-label="${esc(ms("spot.next"))}">›</button></div>
    <div class="ms-card-note" id="ms-note" role="status" aria-live="polite"></div>`;
  msCardHost().appendChild(card);
  msTrapTab(card);
  $("#ms-cancel-x").onclick = msCardCancel;
  $("#ms-fix").onclick = () => { MS.box = c.box.slice(); MS.flag = c.f; msCardOpen("fix"); };
  if ($("#ms-ok")) $("#ms-ok").onclick = msNotAMiss;
  $("#ms-prev").onclick = () => msShow(msSpotAt(msSpots(), MS.cur) - 1);
  $("#ms-next").onclick = () => msShow(msSpotAt(msSpots(), MS.cur) + 1);
  msSpotSync();
  $("#ms-card-head").focus({ preventScroll: true });
}
/** The open spot card follows the spots: its "i of N" and ‹ ›; it closes when its spot is gone (fixed, "Not a miss" on
 * another device), when its page is no longer shown, or when Edit is turned off. */
function msSpotSync() {
  const card = $("#ms-card.ms-spot");
  if (!card) return;
  const spots = msSpots(), k = msSpotAt(spots, MS.cur);
  if (k < 0 || !MG.boxes || mgCur()?.name !== MS.cur.page) { MS.cur = null; card.remove(); msFlagsDraw(); return; }
  $("#ms-of").textContent = ms("spot.of", { i: k + 1, n: spots.length });
  $("#ms-prev").disabled = k === 0;
  $("#ms-next").disabled = k === spots.length - 1;
}
/** Not a miss: the spot's box goes into the project's marked-lines set (op left_ok), so it is not shown or counted again,
 * on any device; the next spot is shown. A write that failed is said by the marked lines (a toast) and the spot stays. */
async function msNotAMiss() {
  const c = MS.cur, btn = $("#ms-ok");
  if (!c || !btn || btn.disabled || !msOkStore()) return;
  const k = msSpotAt(msSpots(), c);
  btn.disabled = true;
  await mkDo([{ op: "left_ok", page: c.page, box: c.box }]);
  if (msSpotAt(msSpots(), c) >= 0) { if (btn.isConnected) btn.disabled = false; return; }
  msUndoToast(c);
  const rest = msSpots();
  if (!rest.length) { msSpotEnd(); msCardCloseFocus(); return; }
  msShow(Math.min(Math.max(0, k), rest.length - 1));
}
/** "Not counted again." with Undo (a mis-tap is taken back): the toast stays MS_UNDO_MS, longer while the pointer or the
 * focus is on it. Undo takes the box out of the marked-lines set again (op left_ok_undo) and shows the spot. */
const MS_UNDO_MS = 8000;
function msUndoToast(c) {
  const box = $("#toast"); if (!box) { toast(tLater(ms, "spot.okDone"), false, 4000); return; }
  let q = box.querySelector("#toast-say");
  if (!q) { q = document.createElement("section"); q.id = "toast-say"; q.setAttribute("role", "status"); q.setAttribute("aria-live", "polite"); box.prepend(q); }
  box.querySelector(".ms-undo")?.remove();   // (one at a time: the last "Not a miss" is the one Undo takes back)
  const d = document.createElement("div");
  d.className = "ms-undo";
  d.innerHTML = `<span>${esc(ms("spot.okDone"))}</span><button type="button" class="ms-undo-btn" title="${esc(ms("spot.okUndoTitle"))}">${esc(ms("spot.okUndo"))}</button>`;
  q.appendChild(d);
  let timer = 0, held = false;
  const later = (t) => { clearTimeout(timer); timer = setTimeout(() => { if (!held) d.remove(); }, t); };
  const hold = (on) => { held = on; if (!on) later(3000); };
  d.addEventListener("pointerenter", () => hold(true)); d.addEventListener("pointerleave", () => hold(false));
  d.addEventListener("focusin", () => hold(true)); d.addEventListener("focusout", () => hold(false));
  later(MS_UNDO_MS);
  const b = d.querySelector("button"), jid = MG.job?.id;
  b.addEventListener("keydown", (e) => {   // (Undo is the last stop of an open card's Tab cycle, msTrapTab)
    const card = $("#ms-card"); if (e.key !== "Tab" || !card) return;
    const f = msTabStops(card); if (!f.length) return;
    e.preventDefault(); (e.shiftKey ? f[f.length - 1] : f[0]).focus();
  });
  b.onclick = async () => {
    if (MG.job?.id !== jid) { clearTimeout(timer); d.remove(); return; }   // (another project is open now: nothing to take back here)
    if (b.disabled || !msOkStore()) return;
    b.disabled = true;
    await mkDo([{ op: "left_ok_undo", page: c.page, box: c.box }]);
    const k = msSpotAt(msSpots(), c);
    if (k < 0) { b.disabled = false; return; }   // (the write failed: the marked lines said so; Undo stays)
    clearTimeout(timer); d.remove();
    toast(tLater(ms, "spot.okBack"), false, 3000);
    msShow(k);
  };
}
/** A card's controls in Tab order (enabled, shown). */
function msTabStops(card) {
  return [...card.querySelectorAll("textarea, input, button")].filter((x) => !x.disabled && x.getClientRects().length);
}
/** The toast's Undo after "Not a miss", while it is there and can be pressed (msUndoToast). */
function msUndoStop() {
  const u = $("#toast .ms-undo .ms-undo-btn");
  return u && !u.disabled && u.getClientRects().length ? u : null;
}
/** Focus back into the open card: its head when it takes focus (a spot's card), else its first control. */
function msCardRefocus() {
  const card = $("#ms-card"); if (!card) return;
  (card.querySelector("#ms-card-head[tabindex]") || msTabStops(card)[0])?.focus({ preventScroll: true });
}
/** Tab stays in a card while it is open (a modal-ish sheet over the page; Esc leaves it). The toast's Undo, while it is
 * there, is the cycle's last stop, so a keyboard can take a "Not a miss" back while the next spot's card is open; Tab,
 * Shift+Tab and Esc on it come back to the card (msUndoToast, msWireEsc). */
function msTrapTab(card) {
  card.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    const f = msTabStops(card);
    if (!f.length) return;
    const i = f.indexOf(document.activeElement), u = msUndoStop();
    if (e.shiftKey && (i <= 0)) { e.preventDefault(); (u || f[f.length - 1]).focus(); }
    else if (!e.shiftKey && (i === f.length - 1 || i === -1)) { e.preventDefault(); (i === -1 || !u ? f[0] : u).focus(); }
  });
}
/** The head line, the spots on the page and the open spot card, as the answers and the marked-lines set now stand. */
function msLeftPaint() {
  try { msHeadRender(); msChipRender(); msFlagsDraw(); msSpotSync(); window.edSpots?.(); } catch (e) { /* the viewer is not drawn yet */ }
}

/** The page's leftover boxes: asked once per page and page version, kept in MS.left. A 404 is a server without the check
 * yet (slices 1 and 2 not landed) and is remembered quietly; any other failure is not asked again for that version. */
async function msLoadLeft(p = mgCur()) {
  if (!p || !MG.job || MS.asking.has(p.name)) return;
  const rec = MS.left.get(p.name);
  const rev = Number(p.left_rev ?? p.v ?? 0);
  if (p.left_pending) return;   // its check is still to come (msWait): the spots from before stay until then
  if (msCloud()) {
    // the hosted service: the GPU job's answer is in the sealed detail (`left_list`, at most 30 pieces a page; a piece
    // whose text was too long carries none, and its card then reads the box), so there is no request and nothing new
    // for the Worker to see. No list (a GPU job without it, the feature off): no spot, as no route. A Japanese page's list
    // without `left_v` 3 is of the days when the check named our own letters (transapp/leftover.py misread): none of it.
    const old = MG.job.options?.src === "ja" && !(Number(p.left_v) >= 3);
    const list = msOn() && !old && Array.isArray(p.left_list) ? p.left_list : null;
    MS.left.set(p.name, { rev, left: list || [] });
    if (list) MS.noRoute.delete(p.name); else MS.noRoute.add(p.name);
    MS.failed.delete(p.name);
    return;
  }
  if (rec && rec.rev === rev) return;
  if (!(Number(p.left) > 0) && !MS.left.has(p.name)) return;
  if (MS.failed.has(p.name) && MS.failRev.get(p.name) === rev) return;   // (failed for this version: not asked on every render)
  MS.asking.add(p.name);
  const job = MG.job.id;
  try {
    const r = await api(`/api/projects/${encodeURIComponent(job)}/pages/${encodeURIComponent(p.name)}/left`);
    if (MG.job?.id !== job) return;
    MS.left.set(p.name, { rev, left: Array.isArray(r?.left) ? r.left : [] });
    MS.failed.delete(p.name); MS.failRev.delete(p.name);
  } catch (e) {
    if (MG.job?.id !== job) return;
    // A 404 with the contract's own code is a real answer: this page is not in the project (no_page) or the project is
    // gone (no_project) — a page that is being shown is neither, so in practice this means the server has no such route
    // yet (slices 1-2 not landed). Anything else — a 500, a broken body — is "could not check", kept apart from "no
    // route": both are shown as nothing rather than as a false count, but only a no-route server is remembered as such.
    if (e?.status === 404) { MS.noRoute.add(p.name); MS.left.set(p.name, { rev, left: [] }); }
    else { MS.failed.add(p.name); MS.failRev.set(p.name, rev); }
  } finally { MS.asking.delete(p.name); }
  msLeftPaint();
}
/** Every page's answer that can hold a spot (the head line counts the whole project, ‹ › walks it): the pages with
 * `left > 0` on your own PC, every page's sealed list on the hosted service. Another project opened: forget the last. */
function msLoadAll() {
  const id = MG.job?.id ?? null;
  if (MS.job !== id) { MS.job = id; msLeftForget(); MS.failed.clear(); MS.failRev.clear(); MS.cur = null; }
  if (!MG.job || !msOn()) return;
  for (const p of MG.job.pages || []) if (msCloud() || Number(p.left) > 0 || MS.left.has(p.name)) msLoadLeft(p);
  msWait();
}
/** On your own PC an Apply, ↶ ↷ and + Text box answer before the page's check has run (the detail's `left_pending`). While a
 * page of the open project waits for it, its answer is asked for: the shown page first, one page at a time, every 2 s for a
 * minute, then every 10 s (a check waits for a translation's work on the graphics card). Only the spots are drawn again, so
 * an open line, a selection and unsaved edits stay as they are. */
const MS_WAIT_MS = 2000, MS_WAIT_LONG_MS = 10000;
function msWait() {
  const next = () => {
    const cur = mgCur();
    return cur?.left_pending ? cur : (MG.job?.pages || []).find((p) => p.left_pending);
  };
  if (MS.wait || msCloud() || !msOn() || !next()) return;
  MS.wait = setTimeout(async () => {
    const p = document.hidden ? null : next(), job = MG.job?.id;
    if (p) {
      MS.waited++;
      try {
        const r = await api(`/api/projects/${encodeURIComponent(job)}/pages/${encodeURIComponent(p.name)}/left`);
        // (another project, or a page lettered again meanwhile: a new detail, whose own page says what it waits for)
        if (MG.job?.id === job && MG.job.pages.includes(p) && !r?.pending) {
          const left = Array.isArray(r?.left) ? r.left : [];
          p.left_pending = false; p.left_rev = Number(r?.rev) || 0; p.left = left.length;
          MS.left.set(p.name, { rev: p.left_rev, left });
          MS.failed.delete(p.name); MS.failRev.delete(p.name); MS.waited = 0;
          msLeftPaint();
        }
      } catch (e) {
        if (e?.status === 404 && MG.job?.id === job) p.left_pending = false;   // the page or the project is gone
      }
    }
    MS.wait = null; msWait();
  }, MS.waited < 30 ? MS_WAIT_MS : MS_WAIT_LONG_MS);
}
/** A text box was just added here: the spots under it go at once (they are dealt with), before the page's new check. */
function msLeftCovered(name, box) {
  const rec = MS.left.get(name), a = msBoxOf({ box }); if (!rec || !a) return;
  const over = (b) => Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
  rec.left = rec.left.filter((f) => { const b = msBoxOf(f); return !b || over(b) < 0.5 * (b[2] - b[0]) * (b[3] - b[1]); });
}
function msWipe() {
  msCardClose(); ["#ms-head", "#ms-sent", "#ms-chip", "#ms-flags"].forEach((s) => $(s)?.remove());
  msLeftForget(); MS.failed.clear(); MS.failRev.clear();
  Object.assign(MS, { box: null, flag: null, cur: null, drag: null, finger: null, at: null, away: [], adding: false, job: null });
  msAddingClass();
}
/** The page changed (a line moved, an edit landed): ask again when the page is shown. */
function msLeftForget(name) { if (name) { MS.left.delete(name); MS.noRoute.delete(name); } else { MS.left.clear(); MS.noRoute.clear(); } }

// ---------------------------------------------------------------- wiring into the page's own drawing
/** Called from the page's render passes: the button and the head line follow the open project, and the spots follow
 * the page. Everything here is idempotent (it is called on every render). */
function msSync() {
  msCardTurn();
  msControls();
  msLoadAll();
  msLeftPaint();
  msSentDraw();
  msBoxDraw();
}
window.msSync = msSync;
window.msLeftPaint = msLeftPaint;   // the marked-lines set changed (web/marks.js mkPaint): a spot may be "Not a miss" now
window.msState = MS;   // the feature's own state, for the tests and the page's console (MS is a top-level const)
/** ✎ Edit mode opened or closed (web/reader.js rdEditSet calls this beside frEdit and drEdit): the button and the spots follow. */
window.msEdit = () => { try { if (!msHere()) msLeave(); msCardHome(); msSync(); } catch (e) { /* the edit bar may not be drawn yet */ } };

// the page draws itself often; the feature joins the same passes rather than a timer of its own
document.addEventListener("DOMContentLoaded", () => {
  msWireEsc();
  // (the window made low, a screen keyboard: once Edit mode has its new sizes)
  const sized = () => requestAnimationFrame(() => { if ($("#ms-card:not(.ms-spot)") && msHere()) { msCardSee(); msBoxSee(); } else msSpotAside($("#ms-flags .ms-flag.ms-cur")); });
  addEventListener("resize", sized); window.visualViewport?.addEventListener("resize", sized);
  const col = $("#ed-lines"), ro = typeof ResizeObserver === "function" ? new ResizeObserver(() => msCardKeep()) : null;
  if (col) { for (const el of [col, $("#mg-viewer .mg-edit")]) if (el) ro?.observe(el); col.addEventListener("scroll", msCardKeep, { passive: true }); }
  // (the window closed or loaded again: the browser asks first, as it does for typed lines, web/projects.js)
  addEventListener("beforeunload", (e) => { if (msTyped() || MS.away.some((a) => msTyped(a.card))) { e.preventDefault(); e.returnValue = ""; } });
  // mgRender draws the viewer; hook it once it exists (app.js / projects.js are classic scripts, so the function is global)
  const hook = () => {
    if (typeof mgRender !== "function") return false;
    if (mgRender._ms) return true;
    const orig = mgRender;
    const wrapped = function (...a) { const r = orig.apply(this, a); try { msSync(); } catch (e) { /* the page is drawn; this feature must not break it */ } return r; };
    wrapped._ms = true;
    window.mgRender = wrapped;
    return true;
  };
  if (!hook()) {
    // projects.js may still be loading: try again on the first renders it makes
    let n = 0; const iv = setInterval(() => { if (hook() || ++n > 200) clearInterval(iv); }, 25);
  }
  if (typeof mgRender === "function") { try { msSync(); } catch (e) { /* not ready */ } }
});

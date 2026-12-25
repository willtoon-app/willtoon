// SPDX-License-Identifier: AGPL-3.0-only
// ▭ The text boxes in a page's line editor (docs/CONTRACT.md §2, §5): the rectangle a line is lettered in, moved and
// resized by hand over the page picture. Hooked into projects.js by three calls: mgRender -> frRender(), mgApply ->
// frApplyFields(), mgWipe -> frWipe(). Without this file the page works as before.
// Coordinates are page pixels (the picture's own pixels, as the server stores them: docs/CONTRACT.md §5 edit `box`):
// a pointer move of d screen pixels is d × page width / the drawn picture's width, measured on the picture at
// the moment the drag starts, so the zoom, the view (side by side / one page), a strip's tall pieces and the reading
// direction change nothing. Frames are placed with percentages through the CSSOM (el.style, which the site's
// Content-Security-Policy allows; never style="…" in HTML). Words: web/frames_i18n.js (ft).
// Unsaved frames are unsaved edits of the page (MG.dirty): they ride on 💾 Apply in the one `edit` call, locally and in
// the cloud (cloud.js cloudTask seals the same body).
// Moving a text in ✎ Edit mode (web/reader.js edOpen -> frEdit): the boxes of the translated page are then the lines'
// text boxes themselves (frAdopt): the same element stays the line's button (a click chooses its line), a press that
// moves 6 screen px or more drags it. The unsaved moves count on 💾 Apply's badge (web/reader.js edCount). Outside Edit
// mode no text box shows (the project screen only reads). A moved or resized text takes its letters along at once and
// leaves the erased page behind (frShow), so the page never shows a box in one place and its letters in another.
"use strict";
const FR_MIN = 12;   // spec §2: each side at least 12 px
const FR_DRAG = 6;   // a press that moves this many screen px is a drag; less is a click
// on: the text boxes (on while ✎ Edit mode is open); ed: this page's unsaved frame edits {key "job|page", units Map
// id -> box | null (= automatic), at Map id -> the letter size it was moved at (a box that was only moved: it grows and
// shrinks with its letters; none = its sides were set by hand)}; sel: the chosen box "u:<id>"; drag: the pointer at work; undo: what Esc puts back;
// noClick / noAt: when and where a drag ended (the click the browser sends after it is not a choice)
const FR = { on: false, ed: null, sel: null, drag: null, undo: null, wired: false, noClick: 0, noAt: null };
const FR_HANDLES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];
// ✎ Edit mode open: the translated page's own boxes are the text boxes
const frLive = () => !!(MG.boxes && FR.on);

const frKey = () => (MG.job && mgCur() ? MG.job.id + "|" + mgCur().name : "");
function frEd(create) {
  const k = frKey();
  if (FR.ed && FR.ed.key !== k) FR.ed = null;
  if (!FR.ed && create && k) FR.ed = { key: k, units: new Map(), at: new Map() };
  return FR.ed;
}
/** A box as spec §2 wants it: integers, x0 < x1, y0 < y1, inside the page, each side at least 12 px. */
function frClamp(b, w, h) {
  let [x0, y0, x1, y1] = (b || []).map(Number);
  if (![x0, y0, x1, y1].every(Number.isFinite)) return null;
  if (x0 > x1) [x0, x1] = [x1, x0];
  if (y0 > y1) [y0, y1] = [y1, y0];
  x0 = Math.max(0, Math.min(w - FR_MIN, Math.round(x0))); y0 = Math.max(0, Math.min(h - FR_MIN, Math.round(y0)));
  x1 = Math.min(w, Math.max(x0 + FR_MIN, Math.round(x1))); y1 = Math.min(h, Math.max(y0 + FR_MIN, Math.round(y1)));
  return [x0, y0, x1, y1];
}
/** b moved (handle "move") or resized by one of the eight handles by (dx, dy) page pixels, kept inside the page. */
function frShift(b, hd, dx, dy, w, h) {
  let [x0, y0, x1, y1] = b;
  if (hd === "move") {
    dx = Math.max(-x0, Math.min(w - x1, dx)); dy = Math.max(-y0, Math.min(h - y1, dy));
    return [x0 + dx, y0 + dy, x1 + dx, y1 + dy].map(Math.round);
  }
  if (hd.includes("w")) x0 = Math.max(0, Math.min(x1 - FR_MIN, x0 + dx));
  if (hd.includes("e")) x1 = Math.min(w, Math.max(x0 + FR_MIN, x1 + dx));
  if (hd.includes("n")) y0 = Math.max(0, Math.min(y1 - FR_MIN, y0 + dy));
  if (hd.includes("s")) y1 = Math.min(h, Math.max(y0 + FR_MIN, y1 + dy));
  return [x0, y0, x1, y1].map(Math.round);
}
const frSame = (a, b) => !!a && !!b && a.length === 4 && b.length === 4 && a.every((v, i) => v === b[i]);

// ---------------------------------------------------------------- what is drawn
function frKept(u) {   // the line list's tick (unsaved too), else the line's state
  const kp = document.querySelector(`#mg-units input[data-keep="${u.id}"]`);
  return kp ? kp.checked : !!u.keep;
}
/** A line's frame now: {b, hand}. A hand frame (unsaved or stored), else `area` (where the letters were set at the last
 * lettering), else the old letters' place (`bbox`: a server without `area` yet); with a letter size changed and not applied
 * a frame goes along with its letters (frGrows). */
function frUnitBox(u, p) {
  const e = FR.ed?.units, mine = !!e && e.has(u.id);
  const hand = mine ? e.get(u.id) : u.box || null, set = mine ? hand : frOwn(u) || frRides(u) ? null : hand;
  return { b: frGrown(frClamp(set || u.area || hand || u.bbox, p.w, p.h), frGrows(u, p, !!set, mine), p), hand: !!hand };
}
/** A stored frame that was only moved (`px`: the letter size it keeps, transapp/jobs.py): it stands close round its letters,
 * so it goes along with their size, like one that is moved here and not applied yet. */
const frRides = (u) => !!u.box && Number(u.px) > 0 && !u.sent && !frOwn(u);
/** Is the line's frame changed here? */
const frTouched = (id) => !!frEd(false)?.units.has(id);
/** Is any frame of the open page changed here? */
const frAny = () => !!frEd(false)?.units.size;
/** A box made larger or smaller about its middle, on the page. */
function frGrown(b, k, p) {
  if (!b || Math.abs(k - 1) < .001) return b;
  const w = Math.min(p.w, (b[2] - b[0]) * k), h = Math.min(p.h, (b[3] - b[1]) * k);
  const x = Math.max(0, Math.min(p.w - w, (b[0] + b[2] - w) / 2)), y = Math.max(0, Math.min(p.h - h, (b[1] + b[3] - h) / 2));
  return frClamp([x, y, x + w, y + h], p.w, p.h);
}
/** A line's letter size, × the automatic one: [the one its letters on the page have, the one asked for now]. (`lit`: the
 * size before an edit that is being lettered, web/lines.js.) A number still being typed (the 1 of 120) is no size yet: the
 * one before it stays; `sent`: as 💾 Apply takes it. */
function frAsk(u, p, sent = false) {
  const one = (s) => Number(s) || 1, was = one("lit" in u ? u.lit : u.scale), f = document.querySelector(`#mg-units input[data-scale="${u.id}"]`);
  if (!f || f.value === f.defaultValue || typeof lnOf !== "function" || !lnOf(p)) return [was, one(u.scale)];
  const at = document.activeElement;   // (the row's field, or the one of a phone's line card)
  if (!sent && at?.matches?.(`input[data-scale="${u.id}"]`) && String(lnPct(at.value)) !== at.value.trim()) return [was, FR_SHOW.key === frKey() ? FR_SHOW.ask.get(u.id) ?? was : was];
  if (!lnOwnFont(u) && lnSizeSame(lnDrawn(p)(u), lnScaleOf(f))) return [was, was];
  return [was, frOwnStays(u, p) ? lnSizeFit(u, lnScaleOf(f), p) : lnScaleOf(f)];
}
/** Does the line keep a lettering of its own by numbers (the agent's) with what is changed here? Its letters take any size
 * asked for (lines.js lnSizeFit); this app's stop where their room ends. */
const frOwnStays = (u, p) => !!lnOwnFont(u) && u.fit?.mode === "agent" && !!u.area && (!!u.sent || lnOwnStays(u, lnEditUnits(p, null).find((c) => c.id === u.id) || {}));
/** How much larger a line's frame is shown than it is kept: one that this app or the agent set, and one that was only moved,
 * go along with their letters; a frame whose sides were set by hand stays as it is, its letters change in it. */
function frGrows(u, p, set, mine) {
  const [was, now] = frAsk(u, p);
  if (mine && set) return FR.ed.at.has(u.id) ? now / FR.ed.at.get(u.id) : 1;
  if (set || now === was) return 1;
  return frRides(u) || frOwnStays(u, p) ? now / was : (FR_SHOW.key === frKey() && FR_SHOW.by.get(u.id)) || 1;
}
/** A line with a lettering of its own (the agent's) stands where that put it (`area`): the box the line may keep beside it
 * is this app's letterer's, so it is no move. */
const frOwn = (u) => !u.sent && u.lettering === "agent" && u.fit?.mode === "agent" && !!u.area;
function frBoxOf(k, p) { const u = p.units.find((x) => String(x.id) === k.slice(2)); return u ? frUnitBox(u, p).b : null; }
function frPlace(el, b, p) {
  el.style.left = (b[0] / p.w) * 100 + "%"; el.style.top = (b[1] / p.h) * 100 + "%";
  el.style.width = ((b[2] - b[0]) / p.w) * 100 + "%"; el.style.height = ((b[3] - b[1]) / p.h) * 100 + "%";
  el.classList.toggle("at-top", b[1] / p.h < 0.06);   // (no room above it for its ↺: frames.css)
}
/** Where the line numbers stand in ✎ Edit mode: outside their boxes, which fit the letters closely. Of the places round a
 * box (its top left corner, its left, above, its right, below; the chosen one's left first: its bar floats above it) each
 * number takes the first that stays on the page and covers no other line's box and no number placed before it, else the
 * one that covers least. Measured on the page as it is shown, for the original and the translation alike. */
function frNums() {
  if (!FR.on) return;
  // (a side needs twice its bar's length for the bar: shorter, it has its corners only, so that the handles of a small box
  // neither touch each other nor hide its letters: frames.css thin-w, thin-h)
  const hd = matchMedia("(pointer: coarse)").matches ? 18 : 10, bar = hd === 18 ? 64 : 48;
  document.querySelectorAll("#mg-stage .mg-imgwrap").forEach((wrap) => {
    const W = wrap.clientWidth, H = wrap.clientHeight, L = [...wrap.querySelectorAll(":scope > .mg-box")]; if (!W || !H || !L.length) return;
    const R = L.map((el) => [el.offsetLeft, el.offsetTop, el.offsetWidth, el.offsetHeight]), put = [], at = [];
    const over = (a, b) => Math.max(0, Math.min(a[0] + a[2], b[0] + b[2]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[1] + a[3], b[1] + b[3]) - Math.max(a[1], b[1]));
    L.forEach((el, i) => {
      const s = el.querySelector(":scope > span"); if (!s) return;
      const [x, y, w, h] = R[i], n = s.offsetWidth, m = s.offsetHeight, sel = el.classList.contains("mv") && el.classList.contains("sel"), g = sel ? hd + 3 : 3;
      const corner = [x - n + (sel ? 2 - hd : 2), y - m + (sel ? 2 - hd : 2)], left = [x - n - g, y], above = [x, y - m - g], right = [x + w + g, y], below = [x, y + h + g];
      let best = null, low = Infinity;
      for (const c of sel ? [left, right, below, corner, above] : [corner, left, above, right, below]) {
        const r = [c[0], c[1], n, m], out = n * m - over(r, [0, 0, W, H]);
        const cost = out * 4 + put.reduce((a, q) => a + over(r, q) * 2, 0) + R.reduce((a, q, j) => a + (j === i ? 0 : over(r, q)), 0);
        if (cost < low - 0.5) { low = cost; best = r; }
      }
      put.push(best); at.push([s, best[0] - x - el.clientLeft, best[1] - y - el.clientTop]);
      if (el.classList.contains("mv")) { el.classList.toggle("thin-w", w < bar); el.classList.toggle("thin-h", h < bar); }
    });
    at.forEach(([s, l, t]) => { s.style.left = Math.round(l) + "px"; s.style.top = Math.round(t) + "px"; });
  });
}
// (before the next paint: every class and size of this change is in place by then)
let frNumsRaf = 0;
const frNumsSoon = () => { if (!frNumsRaf) frNumsRaf = requestAnimationFrame(() => { frNumsRaf = 0; frNums(); }); };
function frPlaceAll(k, b) {
  const p = mgCur();
  document.querySelectorAll(`#mg-stage .fr-box[data-k="${k}"]`).forEach((el) => frPlace(el, b, p));
  const m = FR_SHOW.now.get(k); if (!m) return;
  frLay({ ...m, to: b, held: FR.drag?.k === k ? FR.drag.hd : m.held }, p);
}
const frHandlesHtml = () => FR_HANDLES.map((h) => `<i class="fr-h" data-h="${h}"></i>`).join("");
function frWire(el) {
  el.addEventListener("pointerdown", frDown);
  el.addEventListener("pointermove", frMove);
  el.addEventListener("pointerup", frUp);
  el.addEventListener("pointercancel", frUp);
  el.addEventListener("keydown", frKeydown);
  el.addEventListener("click", (e) => {
    const a = e.target.closest("[data-fr-auto]"); if (a) { e.stopPropagation(); frAuto(+a.dataset.frAuto); }
  });
}
/** ✎ Edit mode: the boxes of the translated page become the lines' text boxes (the hand box, else where the letters were
 * set). The element stays the line's button (web/reader.js: its name, a click or Enter opens the line); it gets the
 * frame's look, handles and drag. A kept line, a page without a size, or Edit mode closed: the box as web/lines.js drew it. */
function frAdopt(p) {
  document.querySelectorAll("#mg-stage .mg-tr .mg-box[data-u]").forEach((el) => {
    const u = p?.units?.find((x) => String(x.id) === el.dataset.u);
    const fb = u && frLive() && p.w && p.h && !frKept(u) ? frUnitBox(u, p) : null;
    if (!fb?.b) {
      if (!el.classList.contains("mv")) return;
      el.classList.remove("fr-box", "fr-u", "mv", "hand", "sel", "sent", "wait");
      delete el.dataset.k; el.removeAttribute("title");
      el.querySelectorAll(".fr-h, .fr-auto").forEach((x) => x.remove());
      if (u && p.w && p.h && Array.isArray(u.bbox)) frPlace(el, u.bbox.map(Number), p);
      return;
    }
    const k = `u:${u.id}`;
    el.removeAttribute("data-css");   // (the page's data-css pass would put the box back at the old letters' place)
    el.classList.add("fr-box", "fr-u", "mv");
    el.classList.toggle("hand", fb.hand); el.classList.toggle("sel", FR.sel === k); el.classList.toggle("sent", !!u.sent);
    el.dataset.k = k;
    el.title = ft(u.sent ? "move.sent" : "move.box", { n: u.id });
    el.classList.toggle("wait", !u.sent && (!!FR.ed?.units.has(u.id) || FR_SHOW.ask.has(u.id)));   // (not on the page yet: 💾 Apply letters it here)
    frPlace(el, fb.b, p);
    if (!el.querySelector(".fr-h")) el.insertAdjacentHTML("beforeend", frHandlesHtml());
    const auto = el.querySelector(".fr-auto");
    if (fb.hand && !auto) el.insertAdjacentHTML("beforeend", `<button type="button" class="fr-auto" data-fr-auto="${Number(u.id)}" title="${esc(ft("box.autoTitle", { n: u.id }))}" aria-label="${esc(ft("box.autoTitle", { n: u.id }))}">↺</button>`);
    else if (!fb.hand && auto) auto.remove();
    if (!el._fr) { el._fr = true; frWire(el); }
  });
}
/** A picture in ✎ Edit mode: a click beside its boxes chooses none; the picture is not dragged away by the mouse. */
function frWrapWire(wrap) {
  if (wrap._fr) return;
  wrap._fr = true;
  wrap.addEventListener("click", (e) => {
    if (!FR.on || e.target.tagName !== "IMG") return;
    if (FR.sel) frSelect(null);
  }, true);
  wrap.addEventListener("dragstart", (e) => { if (FR.on) e.preventDefault(); });
}
/** ✎ Edit mode: the text boxes are the translated page's own boxes (frAdopt), with what was moved shown at once (frShow). */
function frDraw() {
  const p = mgCur();
  frShow();   // (first: a frame goes along with its letters)
  frAdopt(p);
  frNumsSoon();
  if (FR.on && p?.w && p.h) document.querySelectorAll("#mg-stage .mg-imgwrap").forEach(frWrapWire);
  frDecor();
}

// ---------------------------------------------------------------- the line list
/** The line list follows: the chosen frame's line is marked; a line with a hand frame gets "↺ automatic frame". */
function frDecor() {
  const p = mgCur(); if (!p) return;
  document.querySelectorAll("#mg-units .mg-unit").forEach((el) => {
    const u = p.units.find((x) => String(x.id) === el.dataset.u); if (!u) return;
    el.classList.toggle("fr-sel", FR.sel === `u:${u.id}` && FR.on);
    const tools = el.querySelector(".mg-u-tools"); if (!tools) return;
    let b = tools.querySelector("[data-fr-line-auto]");
    const hand = frUnitBox(u, p).hand && !frKept(u);
    if (hand && !b) {
      b = document.createElement("button"); b.type = "button"; b.className = "ghost sm"; b.dataset.frLineAuto = String(u.id);
      b.onclick = () => frAuto(u.id);
      tools.appendChild(b);
    } else if (!hand && b) { b.remove(); b = null; }
    if (b) { b.textContent = ft("line.auto"); b.title = ft("line.autoTitle"); }
  });
}
function frSelect(k) {
  if (k !== FR.sel) FR.full = "";
  FR.sel = k; FR.selAt = k ? frKey() : "";   // (its page: the next page's box of the same number is another line)
  document.querySelectorAll("#mg-stage .fr-box").forEach((el) => el.classList.toggle("sel", el.dataset.k === k));
  frNumsSoon();
  frDecor();
}

// ---------------------------------------------------------------- changes (all unsaved until 💾 Apply)
// (a box put back where it stood, by Esc or by hand, is no change: nothing to apply then, as for a line typed back, lines.js)
function frDirty() {
  if (typeof lnDirtySet === "function") { lnSizeHold(); lnDirtySet(MG.applyRun); return; }
  MG.dirty.add(MG.page);
  const a = $("#mg-apply"); if (a && !MG.applyRun) a.disabled = false;
}
// the state of one frame's edit, for Esc
function frSnap(k) {
  const e = frEd(true), id = +k.slice(2);
  return { k, has: e.units.has(id), v: e.units.get(id), at: e.at.get(id) };
}
function frRestore(s) {
  const e = frEd(true), id = +s.k.slice(2);
  if (s.has) e.units.set(id, s.v); else e.units.delete(id);
  if (s.has && s.at) e.at.set(id, s.at); else e.at.delete(id);
}
/** Frame k gets box b (page pixels); `before` = the edit state Esc puts back. */
function frSet(k, b, before) {
  const p = mgCur(), e = frEd(true), id = +k.slice(2), u = p.units.find((x) => x.id === id);
  b = frClamp(b, p.w, p.h); if (!b) return;
  // only moved: its sides are still the letters' own (or were set by hand before, and stay so); else they are set by hand now
  const was = u && frUnitBox(u, p).b, moved = !!was && b[2] - b[0] === was[2] - was[0] && b[3] - b[1] === was[3] - was[1];
  const free = moved && (e.units.get(id) ? e.at.has(id) : e.units.has(id) || !u.box || frOwn(u) || frRides(u));
  e.units.delete(id); e.at.delete(id);
  if (!u || !(frSame(b, frUnitBox(u, p).b) || frSame(b, frClamp(u.box || u.area || u.bbox, p.w, p.h)))) { e.units.set(id, b); if (free) e.at.set(id, frAsk(u, p)[1]); }
  FR.undo = before;
  frDirty(); frDraw();
}
function frAuto(id) {   // ↺ a line's frame: back to automatic
  const p = mgCur(), u = p?.units.find((x) => x.id === id); if (!u) return;
  const e = frEd(true), before = frSnap(`u:${id}`);
  if (u.box) e.units.set(id, null); else e.units.delete(id);
  e.at.delete(id);
  FR.undo = before; frDirty(); frDraw();
}

// ---------------------------------------------------------------- pointer (mouse, touch, pen) and keys
function frDown(e) {
  if (e.pointerType === "mouse" && e.button !== 0) return;
  if (e.target.closest("button")) return;   // ↺ on a frame: its click
  const fb = e.target.closest(".fr-box"); if (!fb) return;
  // a finger moves only the text that is chosen already (a tap chooses it): on any other one it scrolls the page, which
  // the boxes cover for a good part, and no text moves without being meant (frames.css: the same rule for the browser)
  if ((e.pointerType === "touch" || e.pointerType === "pen") && FR.sel !== fb.dataset.k) return;
  const ref = fb.parentElement;   // the picture's own wrap: 0 … 100 % of it = the page
  e.preventDefault();   // (no text selection, no picture drag)
  const k = fb.dataset.k, p = mgCur(), r = ref.getBoundingClientRect(), b0 = frBoxOf(k, p);
  if (!b0 || !r.width || !r.height) return;
  if (FR.sel !== k) frSelect(k);
  fb.focus({ preventScroll: true });
  if (fb.classList.contains("sent")) return;   // being lettered: chosen, not moved
  const hd = e.target.closest(".fr-h")?.dataset.h || "move";
  // a move starts once the pointer went FR_DRAG screen px (a press without that is a click); a handle resizes at once
  FR.drag = { k, hd, x: e.clientX, y: e.clientY, sx: p.w / r.width, sy: p.h / r.height, b0, cur: b0, before: frSnap(k), id: e.pointerId, el: fb, live: hd !== "move" };
  try { fb.setPointerCapture(e.pointerId); } catch (err) { /* a pointer the browser already let go */ }
}
// ---- what 💾 Apply will show, at once: the letters ride along with their box, from the drag on until the page comes back
// lettered. at: the address of the page's erased picture (its version too); pic: that picture, state "" | wait | here |
// none; cut: a line's cut-out letters and what lies under them, "id|place" -> {old, now, ink}. key: the page these are of:
// ask: the lines whose letter size on the page is another one than asked for -> that one; by: how much larger this app would
// letter them where it places them itself; now: the lines shown (frLay)
const FR_SHOW = { at: "", pic: null, state: "", cut: new Map(), key: "", ask: new Map(), by: new Map(), now: new Map() };
/** The page's erased picture (the letters gone, the drawing there), asked for with the first text that moves. */
function frErased(p) {
  const at = mgPath("clean", p);
  if (FR_SHOW.at !== at) Object.assign(FR_SHOW, { at, pic: null, state: "", cut: new Map() });
  if (FR_SHOW.state) return FR_SHOW.pic;
  FR_SHOW.state = "wait";
  const none = () => { if (FR_SHOW.at === at) { FR_SHOW.state = "none"; frDraw(); } };
  const got = (url, own = false) => {
    const im = new Image(), over = () => { if (own) URL.revokeObjectURL(url); };
    im.onload = () => { over(); if (FR_SHOW.at === at) { FR_SHOW.pic = im; FR_SHOW.state = "here"; FR_SHOW.cut.clear(); frDraw(); } };
    im.onerror = () => { over(); none(); }; im.src = url;
  };
  // (hosted: opened here and not through cloudPicLoad, which says so when a picture cannot be had; without this one the
  // letters still ride along, on a veil)
  if (inCloud()) cloudOpenFile(at).then((bytes) => got(URL.createObjectURL(new Blob([bytes], { type: cloudObjOf(at).type })), true)).catch(none);
  else if (accessOn()) accessPicLoad(at).then(got, none);
  else got(apiUrl(at));
  return null;
}
/** The texts whose letters stand elsewhere than their box, or have another size than asked for: [{u, from, was, now, held}]
 * (page pixels). from = where the last lettering set them (`area`); a server without `area`: the old letters' place, for a
 * box that was moved just now or is being lettered. held: the handle of the one being dragged (always among them). */
function frMoved(p) {
  const e = FR.ed && FR.ed.key === frKey() ? FR.ed.units : null, d = FR.drag, out = [];
  for (const u of p.units || []) {
    if (frKept(u)) continue;
    const held = d?.live && d.k === `u:${u.id}` ? d.hd : "", [was, now] = frAsk(u, p), sized = now !== was;
    const from = frClamp(u.area || (held || e?.has(u.id) || u.sent || sized ? u.bbox : null), p.w, p.h);
    if (from && (held || sized || !frSame(from, frUnitBox(u, p).b))) out.push({ u, from, was, now, held });
  }
  return out;
}
/** A line's letters cut out of the lettered picture (the pixels in which it differs from the erased one, their edge soft)
 * and, for their old place, the erased picture. A place other lines' letters share stays theirs. Without the erased
 * picture: the whole piece, and a veil over the old place (never the same letters twice). */
function frCut(p, m, img, pic) {
  const key = m.u.id + "|" + m.from.join(), have = FR_SHOW.cut.get(key);
  if (have) return have;
  const sx = img.naturalWidth / p.w, sy = img.naturalHeight / p.h, [x0, y0, x1, y1] = m.from;
  const w = Math.max(1, Math.round((x1 - x0) * sx)), h = Math.max(1, Math.round((y1 - y0) * sy)), f = Math.min(1, Math.sqrt(4e6 / (w * h)));
  const W = Math.max(1, Math.round(w * f)), H = Math.max(1, Math.round(h * f));
  const piece = (im, kx = 1, ky = 1) => {
    const c = document.createElement("canvas"); c.width = W; c.height = H;
    const g = c.getContext("2d", { willReadFrequently: true });
    g.drawImage(im, x0 * sx * kx, y0 * sy * ky, w * kx, h * ky, 0, 0, W, H);
    return [c, g];
  };
  let cut = null;
  try {
    const [now, gn] = piece(img);
    if (!pic) cut = { now, old: null };
    else {
      const [old, go] = piece(pic, pic.naturalWidth / img.naturalWidth, pic.naturalHeight / img.naturalHeight);
      const a = gn.getImageData(0, 0, W, H), b = go.getImageData(0, 0, W, H), A = a.data, B = b.data, mine = (x1 - x0) * (y1 - y0);
      const theirs = (p.units || []).filter((v) => v.id !== m.u.id && !frKept(v)).map((v) => frClamp(v.area, p.w, p.h)).filter(Boolean)
        .map((r) => [Math.max(r[0], x0), Math.max(r[1], y0), Math.min(r[2], x1), Math.min(r[3], y1)])
        .filter((r) => r[2] > r[0] && r[3] > r[1] && (r[2] - r[0]) * (r[3] - r[1]) < mine / 2)
        .map((r) => [((r[0] - x0) / (x1 - x0)) * W, ((r[1] - y0) / (y1 - y0)) * H, ((r[2] - x0) / (x1 - x0)) * W, ((r[3] - y0) / (y1 - y0)) * H]);
      const far = new Uint16Array(W * H);   // how far a pixel is from the erased page (0: not of these letters)
      for (let y = 0, j = 0; y < H; y++) for (let x = 0; x < W; x++, j++) {
        const i = j * 4;
        if (theirs.some((r) => x >= r[0] && x < r[2] && y >= r[1] && y < r[3])) { B[i + 3] = 0; continue; }
        const d = Math.abs(A[i] - B[i]) + Math.abs(A[i + 1] - B[i + 1]) + Math.abs(A[i + 2] - B[i + 2]);
        if (d >= 12) far[j] = d;
      }
      // a letter's edge is half letter, half the ground it stood on: it takes the colour of the strongest pixel beside it
      // and only its share of it, so no rim of the old ground comes along
      const src = A.slice();
      for (let y = 0, j = 0; y < H; y++) for (let x = 0; x < W; x++, j++) {
        const i = j * 4;
        if (!far[j]) { A[i + 3] = 0; continue; }
        if (x && y && x < W - 1 && y < H - 1 && far[j - 1] && far[j + 1] && far[j - W] && far[j + W]) continue;
        let top = j;
        for (let v = Math.max(0, y - 1); v <= Math.min(H - 1, y + 1); v++) for (let h = Math.max(0, x - 1); h <= Math.min(W - 1, x + 1); h++) {
          if (far[v * W + h] > far[top]) top = v * W + h;
        }
        A[i] = src[top * 4]; A[i + 1] = src[top * 4 + 1]; A[i + 2] = src[top * 4 + 2]; A[i + 3] = Math.round((255 * far[j]) / far[top]);
      }
      gn.putImageData(a, 0, 0); go.putImageData(b, 0, 0);
      cut = { now, old, ink: frRows(A, W, H, m.from) };
      now._ink = frInk(A);
    }
  } catch (err) { return null; }   // (a picture whose pixels cannot be read: nothing is shown moved)
  if (pic) FR_SHOW.cut.set(key, cut);
  return cut;
}
/** How light the cut-out letters are (0 … 255); null: they have both, dark and light (an outline of their own), or none. */
function frInk(A) {
  let n = 0, sum = 0, dark = 0, light = 0;
  for (let i = 0; i < A.length; i += 4) {
    if (A[i + 3] < 200) continue;
    const v = frLight(A, i); n++; sum += v; if (v < 100) dark++; else if (v > 155) light++;
  }
  return !n || (dark > n * .15 && light > n * .15) ? null : sum / n;
}
const frLight = (A, i) => A[i] * .299 + A[i + 1] * .587 + A[i + 2] * .114;
/** The cut-out letters' own place in page pixels: {b: their box, rows: [[y, from x, to x]]}; null: there are none. */
function frRows(A, W, H, at) {
  const kx = (at[2] - at[0]) / W, ky = (at[3] - at[1]) / H, rows = [], b = [Infinity, Infinity, -Infinity, -Infinity];
  for (let y = 0; y < H; y += Math.max(1, Math.floor(H / 120))) {
    let l = 0, r = W - 1;
    while (l < W && A[(y * W + l) * 4 + 3] < 100) l++;
    if (l === W) continue;
    while (A[(y * W + r) * 4 + 3] < 100) r--;
    const q = [at[1] + (y + .5) * ky, at[0] + l * kx, at[0] + (r + 1) * kx]; rows.push(q);
    b[0] = Math.min(b[0], q[1]); b[1] = Math.min(b[1], q[0]); b[2] = Math.max(b[2], q[2]); b[3] = Math.max(b[3], q[0]);
  }
  return rows.length ? { b, rows } : null;
}
// ---- another letter size (A− / A+, the row's − / + / ↺, a typed number): what 💾 Apply would make of it, at most
/** The size aimed at for the line at 100 % (0: not known). */
const frAim = (u) => lnFit(u)?.aim || 0;
/** How much larger the letters come out where this app places them itself: as the letterer's own numbers tell it (lines.js
 * lnSizeAt); larger letters that still have room: up to the size asked for, as far as the place takes them as they stand. */
function frAuto1(p, m, cut) {
  const s = lnPx(m.u.fit?.size), n = s && lnSizeAt(m.u, m.now), aim = frAim(m.u); if (n) return n / s;
  if (m.now < m.was) return m.now / m.was;
  return Math.max(1, frRoom(p, m, cut, Math.max(1, s && aim ? Math.round(aim * m.now) / s : m.now / m.was)));
}
const FR_MOST = 40;   // (no letters grow to more times their size than that; it bounds frRoom's steps, whatever a report says)
/** How far (1 … most) a line's letters can grow about their middle where they stand, for a line whose report does not tell it:
 * in a balloon as far as its paper goes (looked at on the erased page), less a margin; elsewhere the old letters' place and a
 * little round it, on its own ground. The letterer sets the words anew and keeps more room than the eye would: the margins
 * are wide, so that no larger letters are shown than 💾 Apply brings (it may bring larger ones). */
function frRoom(p, m, cut, most) {
  const u = m.u, s = lnPx(u.fit?.size) || 12, ink = cut?.ink || { b: m.from.map((v, i) => v + (i < 2 ? s / 4 : -s / 4)), rows: null };
  const bb = u.bbox.map(Number), bub = !!u.bubble, gw = (bb[2] - bb[0]) * .12 + 4, gh = (bb[3] - bb[1]) * .08 + 4;
  const wide = u.fit?.wide ? Math.max(gw, (Math.min((bb[3] - bb[1]) * .9, .45 * p.w) - (bb[2] - bb[0])) / 2) : gw;
  const R = frClamp(bub ? u.balloon || frGrown(m.from, 2, p) : [bb[0] - wide, bb[1] - gh, bb[2] + wide, bb[3] + gh], p.w, p.h);
  const cx = (ink.b[0] + ink.b[2]) / 2, cy = (ink.b[1] + ink.b[3]) / 2, rows = ink.rows || [[ink.b[1], ink.b[0], ink.b[2]], [ink.b[3], ink.b[0], ink.b[2]]];
  const free = frFree(p, u, R, bub, ink.b, bub ? Math.max(.08 * Math.min(R[2] - R[0], R[3] - R[1]), .35 * s) : 0);
  const fits = (k) => rows.every(([y, a, b]) => { const yy = cy + (y - cy) * k, d = .35 * s * k;
    return [yy - d, yy + d].every((v) => free(cx + (a - cx) * k, v) && free(cx + (b - cx) * k, v)); });
  let k = Math.min(most, FR_MOST); while (k > 1 && !fits(k)) k -= .01;
  return Math.max(1, k);
}
/** Which places of the box R may take letters: -> (x, y) => yes or no. */
function frFree(p, u, R, bub, ink, margin) {
  const w = R[2] - R[0], h = R[3] - R[1], inR = (x, y) => x >= R[0] && x <= R[2] && y >= R[1] && y <= R[3], pic = FR_SHOW.pic;
  const rx = Math.max(0, w / 2 - margin), ry = Math.max(0, h / 2 - margin);   // (a margin that takes all of it leaves no place)
  const oval = (x, y) => ((x - R[0] - w / 2) / rx) ** 2 + ((y - R[1] - h / 2) / ry) ** 2 <= 1;
  if (!pic) return bub ? oval : inR;
  const q = Math.max(1, Math.max(w, h) / 120), W = Math.max(2, Math.ceil(w / q)), H = Math.max(2, Math.ceil(h / q)), sx = pic.naturalWidth / p.w, sy = pic.naturalHeight / p.h;
  let A;
  try {
    const c = document.createElement("canvas"); c.width = W; c.height = H;
    const g = c.getContext("2d", { willReadFrequently: true }); g.imageSmoothingQuality = "high";
    g.drawImage(pic, R[0] * sx, R[1] * sy, w * sx, h * sy, 0, 0, W, H); A = g.getImageData(0, 0, W, H).data;
  } catch (err) { return bub ? oval : inR; }   // (a picture whose pixels cannot be read)
  const cx = (x) => Math.max(0, Math.min(W - 1, Math.floor(((x - R[0]) / w) * W))), cy = (y) => Math.max(0, Math.min(H - 1, Math.floor(((y - R[1]) / h) * H)));
  const at = []; for (let y = cy(ink[1]); y <= cy(ink[3]); y++) for (let x = cx(ink[0]); x <= cx(ink[2]); x++) at.push(y * W + x);
  const mid = [0, 1, 2].map((n) => at.map((j) => A[j * 4 + n]).sort((a, b) => a - b)[at.length >> 1]);   // (the ground under the letters)
  const ok = new Uint8Array(W * H), like = (j) => Math.abs(A[j * 4] - mid[0]) + Math.abs(A[j * 4 + 1] - mid[1]) + Math.abs(A[j * 4 + 2] - mid[2]) < 90;
  if (bub) {   // the paper that hangs together with the letters' ground, less the margin
    const todo = at.filter(like); todo.forEach((j) => { ok[j] = 1; });
    while (todo.length) {
      const j = todo.pop(), x = j % W, y = (j - x) / W;
      for (const [i, on] of [[j - 1, x > 0], [j + 1, x < W - 1], [j - W, y > 0], [j + W, y < H - 1]]) if (on && !ok[i] && like(i)) { ok[i] = 1; todo.push(i); }
    }
    const n = Math.max(1, Math.min(W, H, Math.round(margin / q)));   // (by then nothing is left of it)
    for (let pass = 0; pass < n; pass++) {
      const was = ok.slice();
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (was[y * W + x] && (!x || !y || x === W - 1 || y === H - 1 || !was[y * W + x - 1] || !was[y * W + x + 1] || !was[(y - 1) * W + x] || !was[(y + 1) * W + x])) ok[y * W + x] = 0;
    }
  } else {
    const b = u.bbox; for (let j = 0; j < W * H; j++) { const x = R[0] + ((j % W) + .5) * w / W, y = R[1] + (Math.floor(j / W) + .5) * h / H; ok[j] = (x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3]) || like(j) ? 1 : 0; }
  }
  // (not on other lines' letters)
  for (const v of p.units || []) if (v.id !== u.id && !v.bubble && Array.isArray(v.bbox)) for (let y = cy(v.bbox[1] - 4), y1 = cy(v.bbox[3] + 4); y <= y1; y++) for (let x = cx(v.bbox[0] - 4), x1 = cx(v.bbox[2] + 4); x <= x1; x++) {
    if (v.bbox[2] + 4 > R[0] && v.bbox[0] - 4 < R[2] && v.bbox[3] + 4 > R[1] && v.bbox[1] - 4 < R[3]) ok[y * W + x] = 0;
  }
  return (x, y) => inR(x, y) && ok[cy(y) * W + cx(x)] === 1;
}
/** How much larger the letters stand in a frame whose sides were set by hand: as large as they fit it, but no larger than
 * the size aimed at (a frame pulled larger alone brings letters that have that size no larger ones); smaller: × that. */
function frInFrame(m, cut) {
  const u = m.u, f = m.from, W = m.to[2] - m.to[0], H = m.to[3] - m.to[1], s = lnPx(u.fit?.size), box = Math.min(W / (f[2] - f[0]), H / (f[3] - f[1]));
  if (!s) return box;
  if (u.sent && Number(u.px) > 0) return Number(u.px) / s;
  const at = W === f[2] - f[0] && H === f[3] - f[1] ? lnSizeAt(u, m.now) : 0; if (at) return at / s;
  const n = Math.max(1, Number(u.fit?.lines) || 1), v = u.fit?.dir === "v", ink = cut?.ink?.b || f, iw = ink[2] - ink[0], ih = ink[3] - ink[1];
  // (the letterer keeps a little room; a frame no smaller than the letters' place holds them as they are)
  const fit = s * Math.max(W >= f[2] - f[0] && H >= f[3] - f[1] ? 1 : 0, .95 * Math.min(W / (v ? Math.max(iw, n * 1.2 * s) : iw), H / (v ? ih : Math.max(ih, n * 1.18 * s)))), aim = frAim(u);
  if (!aim) return Math.min(fit / s, (box * m.now) / m.was);
  return Math.max(9, m.now < 1 ? Math.min(aim, fit) * m.now : Math.min(aim * m.now, fit)) / s;
}
/** Moved letters over a ground they are hard to read on (black ones from a balloon, now over a dark drawing) get a rim of
 * the other colour, as the lettering will give them an outline there. The ground: the erased page under the box. */
function frRim(el, b, p) {
  const pic = FR_SHOW.pic, ink = el._ink;
  if (!pic || ink == null) return;
  const N = 24, c = frRim.c || (frRim.c = Object.assign(document.createElement("canvas"), { width: N, height: N })), g = c.getContext("2d", { willReadFrequently: true });
  const sx = pic.naturalWidth / p.w, sy = pic.naturalHeight / p.h;
  let near = 0;
  try {
    g.drawImage(pic, b[0] * sx, b[1] * sy, Math.max(1, (b[2] - b[0]) * sx), Math.max(1, (b[3] - b[1]) * sy), 0, 0, N, N);
    const A = g.getImageData(0, 0, N, N).data;
    for (let i = 0; i < A.length; i += 4) if (Math.abs(frLight(A, i) - ink) < 90) near++;
  } catch (err) { return; }   // (a picture whose pixels cannot be read)
  el.classList.toggle("rim-l", near > N * N * .15 && ink < 128);
  el.classList.toggle("rim-d", near > N * N * .15 && ink >= 128);
}
/** A line's cut-out letters laid in their box: they fill it as they filled the one they were set in; in a frame whose sides
 * were set by hand they stand in the middle, at the size they get there. */
function frLay(m, p) {
  const el = m.cut.now; let b = m.to;
  if (m.held ? m.held !== "move" || !m.free : !m.free) {
    const k = frInFrame(m, m.cut), w = (m.from[2] - m.from[0]) * k, h = (m.from[3] - m.from[1]) * k, x = (b[0] + b[2] - w) / 2, y = (b[1] + b[3] - h) / 2;
    b = [x, y, x + w, y + h];
  }
  frPlace(el, b, p); frRim(el, b, p);
}
/** The moved and resized texts on the translated page: their old places as the erased page has them, their letters in their boxes. */
function frShow() {
  const p = mgCur(), wrap = document.querySelector("#mg-stage .mg-tr .mg-imgwrap"), img = wrap?.querySelector(":scope > img");
  let list = frLive() && p?.w && p.h && img ? frMoved(p) : [];
  Object.assign(FR_SHOW, { key: frKey(), ask: new Map(list.filter((m) => m.now !== m.was).map((m) => [m.u.id, m.now])), by: new Map(), now: new Map() });
  let l = wrap?.querySelector(":scope > .mv-show");
  if (!list.length) { l?.remove(); return; }
  if (!img.complete || !img.naturalWidth) {
    if (!img._mv) { img._mv = true; img.addEventListener("load", () => { img._mv = false; if (img.isConnected) frDraw(); }, { once: true }); }
    return;
  }
  const pic = frErased(p);
  if (!l) { l = document.createElement("div"); l.className = "mv-show"; l.setAttribute("aria-hidden", "true"); img.after(l); }
  const olds = [], news = [];
  for (const m of list) {
    const cut = m.cut = frCut(p, m, img, pic), id = m.u.id, k = `u:${id}`, e = FR.ed?.units; if (!cut) continue;
    if (m.now !== m.was) FR_SHOW.by.set(id, frAuto1(p, m, cut));
    m.to = m.held ? FR.drag.cur : frUnitBox(m.u, p).b;
    // (free: the frame is the letters' own, or was only moved; else its sides were set by hand)
    m.free = e?.get(id) ? FR.ed.at.has(id) : !m.u.box || !!e?.has(id) || frOwn(m.u) || frRides(m.u);
    if (!m.held && m.free && frSame(m.from, m.to)) continue;   // (a size at which nothing changes)
    const old = cut.old || document.createElement("i");
    old.className = "mv-old"; cut.now.className = "mv-new"; old.dataset.of = cut.now.dataset.k = k;
    FR_SHOW.now.set(k, m);
    frPlace(old, m.from, p); frLay(m, p);
    olds.push(old); news.push(cut.now);
  }
  l.replaceChildren(...olds, ...news);
}
function frDragEnd(d) {
  try { d.el.releasePointerCapture(d.id); } catch (err) { /* released */ }
  document.querySelectorAll("#mg-stage .fr-box.drag").forEach((x) => x.classList.remove("drag"));
  $("#mg-stage")?.classList.remove("fr-dragging");
}
function frMove(e) {
  const d = FR.drag; if (!d || e.pointerId !== d.id) return;
  const dx = e.clientX - d.x, dy = e.clientY - d.y;
  if (!d.live) {
    if (Math.hypot(dx, dy) < FR_DRAG) return;
    d.live = true;
    document.querySelectorAll(`#mg-stage .fr-box[data-k="${d.k}"]`).forEach((x) => x.classList.add("drag"));
    $("#mg-stage")?.classList.add("fr-dragging");
  }
  const p = mgCur();
  d.cur = frShift(d.b0, d.hd, dx * d.sx, dy * d.sy, p.w, p.h);
  if (!d.shown) { d.shown = true; frShow(); }
  frPlaceAll(d.k, d.cur);
}
function frUp(e) {
  const d = FR.drag; if (!d || e.pointerId !== d.id) return;
  FR.drag = null; frDragEnd(d);
  if (e.type === "pointercancel") { frPlaceAll(d.k, d.b0); frShow(); return; }
  if (!d.live) return;   // a click: the frame is chosen (✎ Edit mode: its line is chosen, web/reader.js)
  if (d.hd === "move" || !frSame(d.cur, d.b0)) { FR.noClick = Date.now(); FR.noAt = [e.clientX, e.clientY]; }   // (the click that follows a drag opens no line)
  if (!frSame(d.cur, d.b0)) { frSet(d.k, d.cur, d.before); frSay(); } else frShow();
}
/** A line's letter size was changed (the bar's A− / A+, its row's − / + / ↺, a typed number): its letters show in it at once.
 * What a move says is said with the first change of the line's size, not at every press. */
function frSized(id) {
  const p = mgCur(), u = p?.units?.find((x) => x.id === id); if (!u || !frLive()) return;
  const told = FR_SHOW.key === frKey() && FR_SHOW.ask.has(id); frDraw();
  if (FR_SHOW.ask.has(id) && !told) frSay();
  else if (!FR_SHOW.ask.size && !FR.ed?.units.size && $("#ed-note-w")?.textContent === frWait()) edNoteHide();   // (the size it had: nothing is left to letter)
}
/** Said after a move, a resize or another letter size: the page itself has it only after 💾 Apply. */
const frWait = () => ft("move.wait", { apply: t("edit.apply") });
function frSay() {
  window.edNote?.(frWait(), null, 8000, typeof edStep === "function" ? edStep() : "");
}
/** A larger size was asked for, and the line's text fills its place: said once for the line, not at every press. */
function frFull(id) {
  const k = frKey() + "|" + id; if (FR.full === k) return;
  FR.full = k; window.edNote?.(ft("size.full"), null, 8000, typeof edStep === "function" ? edStep() : "");
}
function frCancelDrag() {
  const d = FR.drag; if (!d) return false;
  FR.drag = null; frDragEnd(d);
  if (d.live && d.hd === "move") { FR.noClick = Date.now(); FR.noAt = null; }   // (Esc: the button goes up anywhere)
  frPlaceAll(d.k, d.b0); frShow();
  return true;
}
const FR_ARROWS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
function frKeydown(e) {
  const fb = e.target.closest?.(".fr-box"); if (!fb) return;
  const k = fb.dataset.k, p = mgCur(), done = () => { e.preventDefault(); e.stopPropagation(); };
  if (FR_ARROWS[e.key] && !e.ctrlKey && !e.metaKey && !e.altKey) {   // (before the page's ← → page turning)
    done();
    if (FR.drag || fb.classList.contains("sent")) return;
    const b = frBoxOf(k, p); if (!b) return;
    const s = e.shiftKey ? 10 : 1, [ax, ay] = FR_ARROWS[e.key];
    // a run of nudges on one frame is one step for Esc
    const before = FR.undo?.k === k && FR.undo.nudge ? FR.undo : { ...frSnap(k), nudge: true };
    if (FR.sel !== k) frSelect(k);
    frSet(k, frShift(b, "move", ax * s, ay * s, p.w, p.h), before); frSay();
    return;
  }
  if (e.key === "Escape") {
    if (frCancelDrag()) return done();
    if (FR.undo?.k === k) { done(); frRestore(FR.undo); FR.undo = null; frDirty(); frDraw(); }
  }
}

// ---------------------------------------------------------------- the hooks projects.js calls
/** After every drawing of the viewer (projects.js mgRender). The page's unsaved frames live while the page is dirty. */
function frRender() {
  if (!FR.wired) {
    FR.wired = true;
    // Esc while a drag runs, wherever the focus is
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && frCancelDrag()) { e.preventDefault(); e.stopPropagation(); } }, true);
    const units = $("#mg-units");
    // the line list -> the frame: a click or the focus in a line chooses its frame
    const pick = (e) => { const el = e.target.closest?.(".mg-unit"); if (el && FR.on && FR.sel !== `u:${el.dataset.u}`) frSelect(`u:${el.dataset.u}`); };
    units.addEventListener("focusin", pick); units.addEventListener("pointerdown", pick);
    units.addEventListener("change", (e) => { if (e.target.matches?.("input[data-keep]")) frDraw(); });
    // "Move the text" on a line whose text spills (web/lines.js draws the button; in the lines table and in the line card)
    const go = (e) => { const b = e.target.closest?.("[data-move-line]"); if (b) { e.preventDefault(); e.stopPropagation(); frMoveLine(Number(b.dataset.moveLine)); } };
    units.addEventListener("click", go); $("#rd-card-body")?.addEventListener("click", go);
    // the click the browser sends after a drag is not a choice of the line (before web/reader.js opens its card). It
    // comes where the pointer went up; the browser sends none when the frame was drawn again under the pointer, so a
    // click anywhere else (↺ on a frame, another line) right after a drag is a click of its own and is not held back
    $("#mg-stage")?.addEventListener("click", (e) => {
      if (Date.now() - FR.noClick >= 400) return;
      const own = !FR.noAt || Math.hypot(e.clientX - FR.noAt[0], e.clientY - FR.noAt[1]) < 3;
      FR.noClick = 0;
      if (own) { e.stopPropagation(); e.preventDefault(); }
    }, true);
    // (a picture that came in, another page size, a turned phone: the numbers are placed again)
    if (typeof ResizeObserver === "function" && $("#mg-stage")) new ResizeObserver(frNumsSoon).observe($("#mg-stage"));
  }
  if (FR.drag && !FR.drag.el.isConnected) FR.drag = null;   // (the page was drawn again under a drag)
  const clean = !MG.dirty.has(MG.page);
  if (clean || (FR.ed && FR.ed.key !== frKey())) FR.ed = null;
  if (FR.sel && mgCur() && (FR.selAt !== frKey() || !frBoxOf(FR.sel, mgCur()))) FR.sel = null;
  if (FR.undo && !FR.ed) FR.undo = null;
  frDraw();
}
/** The letter size a new hand frame keeps (the edit's `px`, spec edit features §5.1 Rule M), or null: line u had no hand
 * frame and b is the place its letters were set in, moved but not resized, so the letters stay as large as they are
 * (`fit.size`, a whole number 9 … 400). A frame that was a hand frame already, or whose size was changed, sends no `px`:
 * the server keeps the size it has, or fits the letters to the new frame. (One that went along with its letters' size:
 * frApplyFields.) */
function frKeepPx(u, b, p) {
  if (!u || !b || u.box || !p) return null;
  const a = frClamp(u.area || u.bbox, p.w, p.h), n = Math.round(Number(u.fit?.size));
  if (!a || b[2] - b[0] !== a[2] - a[0] || b[3] - b[1] !== a[3] - a[1]) return null;
  return Number.isFinite(n) && n >= 9 && n <= 400 ? n : null;
}
/** For 💾 Apply (lines.js mgApply): this page's unsaved text boxes, or null. units: {id: box | null}; px: {id: size} for
 * the lines whose first frame keeps their letter size. */
function frApplyFields(p = mgCur()) {
  const e = frEd(false), px = {}, units = {};
  for (const u of p?.units || []) {
    const mine = !!e?.units.has(u.id); if (!mine && !frRides(u)) continue;
    const b = mine ? e.units.get(u.id) : frClamp(u.area || u.box, p.w, p.h), n = b && (mine ? e.at.get(u.id) : 1), [was, now] = b ? frAsk(u, p, true) : [1, 1], k = String(u.id);
    if (!mine && now === was) continue;
    // a frame that was only moved goes as large as its letters, with their size; the agent's own lettering is moved by a
    // frame of its old size; one whose sides were set by hand goes as it is
    const own = !!n && frOwnStays(u, p), at = lnPx(u.fit?.size);
    const to = units[k] = n ? frGrown(b, (own ? was : now) / (mine ? n : was), p) : b;
    const size = n && !own && at && (now !== was || (frRides(u) && !frSame([to[2] - to[0], to[3] - to[1], 0, 0], [u.box[2] - u.box[0], u.box[3] - u.box[1], 0, 0])))
      ? Math.max(9, Math.min(400, Math.round((at * now) / was))) : now === was ? frKeepPx(u, to, p) : null;
    if (size) px[k] = size;
  }
  // (a line that is not there, its page is being read again elsewhere: its frame as it was put)
  e?.units.forEach((b, id) => { if (!p?.units?.some((u) => u.id === id)) units[String(id)] = b; });
  return Object.keys(units).length ? { units, px } : null;
}
/** ✎ Edit mode opened or closed (web/reader.js): the text boxes show while it is open, and only then. */
function frEdit(on) {
  FR.on = !!on; FR.full = ""; if (!FR.on) FR.sel = null;
  frDraw();
}
/** The line card opened on a line (web/reader.js rdCardOpen): its text box is the chosen one (handles, arrow keys). */
function frChoose(id) { if (frLive() && FR.sel !== `u:${id}` && mgCur() && frBoxOf(`u:${id}`, mgCur())) frSelect(`u:${id}`); }
/** A line whose text spills (web/lines.js mgSpills): outside its balloon, over another text, on the drawing, or too long. */
const frSpills = (u) => (typeof mgSpills === "function" ? mgSpills(u) : !!u.fit?.overflow);
/** "Move the text" (the lines table, the line card): ✎ Edit mode open, the translated page in view, the line chosen, its
 * text box in sight and under the keyboard (arrow keys move it). */
function frMoveLine(id) {
  const p = mgCur(), u = p?.units?.find((x) => x.id === id); if (!u || !p.done || frKept(u)) return;
  if (typeof edOpen === "function" && !edOpen()) return;   // (it cannot open here: the reader or a dialog is open)
  FR.on = true;
  if (MG.view === "src" && typeof edView === "function") edView("tr");   // (Edit mode's Original is a reference: its texts do not move)
  else frDraw();
  if (typeof edPick === "function") edPick(id, { scroll: false });   // (its row marked in the lines column; a phone: its card)
  if (frBoxOf(`u:${id}`, mgCur())) frSelect(`u:${id}`);
  const el = document.querySelector(`#mg-stage .mg-tr .fr-box[data-k="u:${id}"]`) || document.querySelector(`#mg-stage .fr-box[data-k="u:${id}"]`);
  if (el) { el.scrollIntoView({ block: "center" }); el.focus({ preventScroll: true }); }
}
/** A 💾 Apply whose task failed (projects.js mgBackApply): the frames it sent become this page's unsaved frames again
 * (body = the edit as sent: units [{id, box?}]). The caller marks the page dirty first. */
function frPutBack(body) {
  const e = frEd(true); if (!e) return;
  (body?.units || []).forEach((u) => {
    if (!u || !("box" in u)) return;
    const id = Number(u.id), l = mgCur()?.units?.find((x) => x.id === id), a = l && (!l.box || frOwn(l) || frRides(l)) && l.area, b = u.box;
    // (a stored frame that only went along with its letters' size: it does so again)
    if (a && b && frRides(l) && "scale" in u && frSame(frClamp(b, mgCur().w, mgCur().h), frGrown(frClamp(a, mgCur().w, mgCur().h), (Number(u.scale) || 1) / (Number(l.scale) || 1), mgCur()))) return;
    e.units.set(id, b); e.at.delete(id);
    if (!a || !b) return;
    // (as wide and high as its letters' place in the size it has here, to a rounding, or both by the same share: it was only moved)
    const w = a[2] - a[0], h = a[3] - a[1], k = lnOwnFont(l) ? 1 : (Number(u.scale) || Number(l.scale) || 1) / (Number(l.scale) || 1);
    const as = Math.abs(b[2] - b[0] - w * k) <= 2 && Math.abs(b[3] - b[1] - h * k) <= 2;
    if (as || Math.abs((b[2] - b[0]) / w - (b[3] - b[1]) / h) * Math.max(w, h) <= 3) e.at.set(id, lnOwnFont(l) ? Number(l.scale) || 1 : Number(u.scale) || Number(l.scale) || 1);
  });
}
/** The page forgets the open project (projects.js mgWipe): nothing of it stays. */
function frWipe() {
  frCancelDrag(); Object.assign(FR, { ed: null, sel: null, drag: null, undo: null });
  Object.assign(FR_SHOW, { at: "", pic: null, state: "", cut: new Map(), key: "", ask: new Map(), by: new Map(), now: new Map() });
}
window.frRender = frRender;
window.frApplyFields = frApplyFields;
window.frPutBack = frPutBack;
window.frWipe = frWipe;
window.frEdit = frEdit;
window.frChoose = frChoose;
window.frMoveLine = frMoveLine;
window.frSized = frSized;
window.frFull = frFull;
window.frRides = frRides;
window.frTouched = frTouched;
window.frAny = frAny;

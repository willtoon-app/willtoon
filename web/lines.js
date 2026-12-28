// SPDX-License-Identifier: AGPL-3.0-only
// Comic translation app: the lines panel of the viewer (each line's source, translation, letter size, font, direction,
// keep, edit source, translate again, fault chips, the page's boxes) and 💾 Apply with its sent edits. Loaded after projects.js.

// 💾 Apply in the cloud is a task for the GPU job (it may wait for a free GPU). The edit sent stays on the page, its lines
// and frames marked "being lettered", until a detail with a higher rev shows it; when the task fails (the project's code
// says so, or nothing came of it), the edit goes back into the line list as unsaved edits, with the reason. A finished
// project stays finished when its edit fails (the GPU job writes "done" with error_code and note_code "edit_failed"); a
// project that is not finished keeps its status.json as it was when the edit is refused before any write (a new `updated`).
const MG_SENT_WAIT = 60000;  // a task the service shows no sign of after this long is taken as lost
const MG_BACK_CODES = ["page_waiting"];   // the GPU job's refusals of an edit that the page says in its own words
const mgSentFor = (id) => [...MG_SENT.values()].some((s) => s.job === id);
// (➕ an added text box, web/missed.js: its own entry beside the page's 💾 edit, "job|page|addbox"; nothing of it goes
// back into the line list when it fails, its toast says so: msBackText)
// (was: an edit of several pages, what its lines were: web/collect.js kpMissed; base: the same of any edit: web/kept_cloud.js)
function mgSentAdd(j, p, body, was = null, base = was) {
  const on = (typeof CLOUD_SENT_ON !== "undefined" && CLOUD_SENT_ON.get(body)) || j;
  MG_SENT.set(j.id + "|" + p.name + (body.addbox ? "|addbox" : ""), { job: j.id, page: p.name, body, rev: Number(on.rev || 0), upd: Number(on.updated || 0), at: Date.now(), seen: false,
    ...(body.addbox ? { had: (p.units || []).map((u) => u.id) } : {}), ...(was ? { on: was } : {}), ...(base ? { base } : {}) });
}
// the same value for "nothing chosen" however it is written (the detail's null, the form's "" or 1 for the automatic size)
const mgNorm = (k, v) => (k === "scale" ? (Number(v) && Math.abs(Number(v) - 1) > 0.01 ? Number(v) : null) : k === "keep" ? !!v
  : v === "" || v === undefined ? null : JSON.stringify(v));
// 🔠 A line's letter size is a number field in % (lnEditor): any whole number from 60 to 200, 100 = the automatic size
// (sent as scale 1, which the server saves as no scale); other values are sent as scale = n / 100. − / + and ↑ / ↓ in
// the field step 5; ↺ (shown only off 100) puts 100 back. A value typed out of range is set to the nearest end when it
// is left (or on Enter, which does nothing more: 💾 Apply letters the page), an empty field or one that is not a number
// to 100. A line lettered by numbers of its own (🖌, 🤖) stops where its letters do (lnSizeFit).
const LN_SIZE = { min: 60, max: 200, step: 5 };
/** the percent a field's value stands for */
function lnPct(v) {
  const s = String(v ?? "").trim(), n = Math.round(Number(s));
  return s === "" || !Number.isFinite(n) ? 100 : Math.min(LN_SIZE.max, Math.max(LN_SIZE.min, n));
}
/** a line's scale (× the automatic size; null / 0 / 1 = automatic) as its field shows it */
const lnPctOf = (scale) => (Number(scale) ? lnPct(Number(scale) * 100) : 100);
/** the scale a size field asks for */
const lnScaleOf = (el) => lnPct(el.value) / 100;
/** a size field's ↺ follows its value (in the lines table and in the line card alike) */
function lnSizeShow(f) {
  const r = f?.closest?.(".ln-size")?.querySelector("[data-size-reset]");
  if (r) r.hidden = lnPct(f.value) === 100;
}
/** The scale a line lettered by numbers of its own gets when `want` is asked for: it keeps its shape, so it stops where a
 * length leaves its range or a corner the page (the sums of transapp/line_looks.py sized and letter_write.py _restyle). */
function lnSizeFit(u, want, p) {
  const s = u.look.spec, h = s.letter_height_px, q = s.quad, was = mgNorm("scale", u.scale) || 1, lens = [[h, 400]];
  if (s.outline) lens.push([s.outline.width_px, 40]);
  if (s.shadow) lens.push([Math.abs(s.shadow.dx), 40], [Math.abs(s.shadow.dy), 40]);
  if (q) [p.w, p.h].forEach((most, i) => { const m = q.reduce((n, c) => n + c[i], 0) / 4;
    q.forEach((c) => lens.push(c[i] > m ? [c[i] - m, most - m] : [m - c[i], m])); });
  const by = Math.min(want / was, ...lens.filter(([v]) => v > 0).map(([v, most]) => Math.max(1, most / v)));
  const got = Math.max(by, Math.min(1, 6 / h)) * was;
  return Math.abs(got - want) <= 1e-6 ? want : (want > was ? Math.floor : Math.ceil)(Math.round(got * 1e6) / 1e4) / 100;
}
/** Is a line's lettering by numbers of its own still there after this change of the line (its fields as an edit takes
 * them)? Else this app letters it, at any size (letter_write.py edit_look). */
function lnOwnStays(u, c) {
  const other = (k) => k in c && mgNorm(k, c[k]) !== mgNorm(k, u[k]), a = u.area, b = c.box;
  if (!lnOwnFont(u) || c.look || c.keep || other("tr") || other("dir")) return false;
  return !b || (!!a && Math.abs(b[2] - b[0] - a[2] + a[0]) <= 1 && Math.abs(b[3] - b[1] - a[3] + a[1]) <= 1);
}
// A size that would leave the line's letters as they are on the page is no change: its field keeps the number it has, and
// 💾 Apply has nothing to do. Said by the letterer's own numbers only (the line's `fit`, transapp/worker/typeset.py), never
// by a look at the page.
/** A letter size of a line's report, in px (0: not told). A project file made by hand may hold any number there: one no letters
 * have (5e-324, a million) is brought to the nearest end of 1 … 10,000, so that nothing here counts with it for ever. */
const lnPx = (v) => (Number(v) > 0 ? Math.min(10000, Math.max(1, Number(v))) : 0);
const lnHalf = (x) => { const n = Math.round(x); return Math.abs(x % 1) === .5 && n % 2 ? n - 1 : n; };   // (as the letterer rounds)
/** A line's letters as the letterer reports them: {at: their size, was: at this scale, one: their size at 100 % (0: not
 * told), aim: the size aimed at there (0: not told), flat: it was × the scale itself (a text box, a sound effect), end: the
 * size they get at most, however large they are asked for (0: not told)}, or null. */
function lnFit(u) {
  const f = u.fit, at = lnPx(f?.size), was = Number("lit" in u ? u.lit : u.scale) || 1; if (!at || f.mode === "agent") return null;
  if (mgNorm("scale", f.scale) !== mgNorm("scale", was)) return null;   // (saved, and not lettered with it yet: only the lettering can tell)
  const flat = f.mode === "user" || f.mode === "per-piece", said = lnPx(f.target), aim = lnPx(f.auto || !(flat || was < 1) ? said : said / was);
  // letters smaller than asked for fill their place. (But a balloon's line that came out in its box under the size aimed at
  // may get more of the balloon when it is asked for larger ones)
  const short = at < (flat ? lnHalf(aim * was) : was > 1 ? Math.max(aim + 1, lnHalf(aim * was)) : was < 1 ? said : aim), sure = was > 1 || f.mode !== "fit" || !u.bubble;
  const one = lnPx(f.auto) || (was === 1 || (was < 1 && short && sure) ? at : was > 1 && aim ? (at < aim ? at : f.mode === "loose" && u.bubble ? 0 : Math.round(aim)) : 0);
  return { at, was, flat, aim, one, end: lnPx(f.most) || (!sure ? 0 : f.auto ? (one < aim ? one : 0) : short ? at : 0) };
}
/** The size the letterer gives line u at scale v with nothing else of it changed; 0: only the lettering can tell. */
function lnSizeAt(u, v) {
  const f = lnFit(u); if (!f) return 0;
  if (window.frRides?.(u)) return Math.max(9, Math.round((f.at * v) / f.was));   // (its box goes along, web/frames.js)
  if (v < 1) return f.one && Math.max(9, Math.round(f.one * v));
  if (v === 1 || !f.aim) return v === 1 ? f.one : 0;
  const asked = f.flat ? lnHalf(f.aim * v) : Math.max(f.aim + 1, lnHalf(f.aim * v)), top = v < f.was ? Math.min(asked, f.at) : asked;   // (a smaller percent never gives larger letters)
  return f.end ? Math.min(f.end, top) : v <= f.was ? top : 0;
}
/** The same for a line as its row is now (u: as it was drawn); with another text, font, direction or frame: 0. */
function lnSizeKnown(u, v) {
  const f = !u.sent && !lnOwnFont(u) && lnFit(u), row = f && lnRows().find((r) => r.dataset.u === String(u.id));
  if (!f || (row && lnRowOther(row, u)) || window.frTouched?.(u.id)) return 0;
  return mgNorm("scale", v) === mgNorm("scale", u.scale) ? f.at : lnSizeAt(u, v);
}
/** Is this size no change of the line? */
const lnSizeSame = (u, v) => mgNorm("scale", v) === mgNorm("scale", u.scale) || (!!lnPx(u.fit?.size) && lnSizeKnown(u, v) === lnPx(u.fit.size));
const lnSizeUnit = (f) => { const p = MG.job && mgCur(), u = p?.units.find((x) => String(x.id) === f.dataset.scale); return u && lnDrawn(p)(u); };
/** the percent a line's size field can hold: `n`; the one it has where `n` would change nothing; or where the letters of
 * its own lettering stop */
function lnPctFit(f, n) {
  const p = MG.job && mgCur(), u = lnSizeUnit(f);
  if (u && !lnOwnFont(u) && lnSizeSame(u, lnPct(n) / 100)) return lnPctOf(u.scale);
  if (!u || !lnOwnFont(u) || !lnOwnStays(u, lnEditUnits(p).find((x) => x.id === u.id) || {})) return lnPct(n);
  return lnPct(lnSizeFit(u, lnPct(n) / 100, p) * 100);
}
/** − / + / ↑ / ↓: on by a step; a step at which the letters stay as large as they are is passed over. Larger, and none is
 * left: the text fills its place (web/frames.js frFull says so). */
function lnSizeStep(f, d) {
  const u = lnSizeUnit(f), from = lnPct(f.value), at = (n) => (u ? lnSizeKnown(u, n / 100) : 0), now = at(from);
  let n = lnPct(from + d);
  while (now && at(n) === now && n !== lnPct(n + d)) n = lnPct(n + d);
  if (!now || at(n) !== now) return lnSizeSet(f, n);
  if (d > 0 && from < LN_SIZE.max) window.frFull?.(u.id);
}
/** Another change of a line was taken back, and its own lettering stays after all: its size field stops there again. */
function lnSizeHold() {
  lnRows().forEach((r) => { const f = r.querySelector("input[data-scale]"); if (!f || f === document.activeElement || f.value === f.defaultValue) return;
    const v = String(lnPctFit(f, f.value)); if (f.value !== v) { f.value = v; lnSizeShow(f); } });
}
/** a new size from − / + / ↺ / ↑ / ↓: shown, then told to the row's handlers as a typed value is (input, change) */
function lnSizeSet(f, n) {
  const v = String(lnPctFit(f, n));
  if (f.value !== v) {
    f.value = v;
    for (const k of ["input", "change"]) f.dispatchEvent(new Event(k, { bubbles: true }));
  }
  lnSizeShow(f);
}
(function lnSizeWire() {
  // before every other handler of the page: a value left out of
  // range, empty or not a number is put right, so the row, the card and 💾 Apply all see the same number
  document.addEventListener("change", (e) => {
    const f = e.target; if (!f?.matches?.("input[data-scale]")) return;
    const v = String(lnPctFit(f, f.value)), u = lnPct(f.value) > Number(v) && lnSizeUnit(f); if (f.value !== v) f.value = v;
    lnSizeShow(f);
    if (u && lnSizeKnown(u, LN_SIZE.max / 100) === Number(u.fit?.size)) window.frFull?.(u.id);
  }, true);
  document.addEventListener("input", (e) => { if (e.target?.matches?.("input[data-scale]")) lnSizeShow(e.target); }, true);
  document.addEventListener("click", (e) => {
    const b = e.target.closest?.("[data-size-step], [data-size-reset]"), f = b?.closest(".ln-size")?.querySelector("input[data-scale]");
    if (!f || f.disabled) return;
    if (b.dataset.sizeReset != null) lnSizeSet(f, 100); else lnSizeStep(f, Number(b.dataset.sizeStep));
  });
  document.addEventListener("keydown", (e) => {
    const f = e.target; if (!f?.matches?.("input[data-scale]") || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.key === "ArrowUp" || e.key === "ArrowDown") { e.preventDefault(); lnSizeStep(f, (e.key === "ArrowUp" ? 1 : -1) * LN_SIZE.step); }
  });
  // (a turn of the mouse wheel over the focused field never changes the size: the list scrolls)
  document.addEventListener("wheel", (e) => { if (e.target?.matches?.("input[data-scale]") && e.target === document.activeElement) e.target.blur(); }, { passive: true });
})();
// after each read of the open project (mgOpen, mgRefresh): settle its sent edits, then show the ones still on their way
// (your own PC: only what a page left meanwhile was sent with, settled by the answer itself: web/collect.js kpGone)
function mgSentSync() {
  const j = MG.job; if (!j) return;
  const bad = [...MG_SENT.values()].find((s) => s.job === j.id && s.run?.why); if (bad) kpFailed(bad.run);
  const back = new Map(), left = [], says = [];   // (the pages of one failed edit in one toast; the pages an edit left as they were)
  for (const [k, s] of MG_SENT) {
    if (s.job !== j.id || s.run) continue;
    if (mgActive(j.state)) { s.seen = true; continue; }
    const failed = !!j.error_code && j.note_code === "edit_failed", fresh = s.seen || Number(j.updated || 0) > s.upd;
    if (!failed && Number(j.rev || 0) > s.rev) {   // lettered: the detail has the edit
      MG_SENT.delete(k); if (s.had && typeof msArrived === "function") msArrived(j, s);
      if (kpMissed(j, k, s)) left.push(j.pages.findIndex((p) => p.name === s.page));
      continue;
    }
    if (!fresh && Date.now() - s.at < MG_SENT_WAIT) continue;                       // not taken up yet
    MG_SENT.delete(k);
    if (s.body.addbox && typeof msBackText === "function") {   // an added box: no lines to put back, its own words
      const pg = s.page, code = !fresh ? "no_news" : failed ? j.error_code : "";   // (the page's name in the language of the moment)
      toast(() => msBackText(mgPageName(pg), code), true, 12000);
      continue;
    }
    kpBack(k, s);
    // the code is the edit's own only with "edit_failed": a project that is not finished, kept as it was after a refusal,
    // shows its own earlier codes (named nowhere then); none came in time: no_news. A refusal the page has its own
    // sentence for (the page waits for its 🈂 / 🔎) says what to do first
    // (the toast's words are made when it is worded: the values are kept, not the words)
    const code = j.error_code, first = fresh && failed && MG_BACK_CODES.includes(code) ? "code." + code : "", why = [fresh, failed, code].join("|");
    if (back.has(why)) { back.get(why).push(s.page); continue; }
    const pgs = [s.page]; back.set(why, pgs);
    says.push(() => { const page = pgs.map((x) => mgPageName(x)).join(", ");
      return (first ? t(first) + " " : "") + (!fresh ? t("edit.back", { page, code: "no_news" }) : failed ? t("edit.back", { page, code })
        : t("edit.backRefused", { page })); });
  }
  says.forEach((say) => toast(say, true, 12000));   // (once all its pages are known)
  kpSay(left);
  const pend = [...MG_SENT.values()].filter((s) => s.job === j.id);
  if (!pend.length) return;
  j.pages = j.pages.slice();   // (a copy: the opened detail itself stays as the GPU job wrote it)
  pend.forEach((s) => {
    const i = j.pages.findIndex((p) => p.name === s.page); if (i < 0) return;
    const was = j.pages[i], p = j.pages[i] = { ...was, units: (was.units || []).map((u) => ({ ...u })) };
    if (s.run) Object.assign(s, { was, over: p });
    (s.body.units || []).forEach((e) => {
      const u = p.units.find((x) => x.id === e.id); if (!u) return;
      const keys = ["tr", "keep", "scale", "font", "dir", "src", "box"].filter((x) => x in e);
      if (e.retranslate || keys.some((x) => mgNorm(x, e[x]) !== mgNorm(x, u[x]))) u.sent = true;
      if ("scale" in e && !("lit" in u)) u.lit = u.scale;   // (the size its letters on the page have: web/frames.js)
      if (e.px || "scale" in e || "box" in e) u.px = e.px || null;
      keys.forEach((x) => { u[x] = e[x]; });
      if (e.font && u.look?.spec) u.look = { ...u.look, spec: { ...u.look.spec, font: e.font } };
      if ("look" in e && u.lettering) { u.sent = true; delete u.lettering; }   // 🤖 "Use this app's lettering" on its way
    });
  });
}
// the page being drawn had an edit that failed, or changes kept while other pages were open (web/collect.js): its lines,
// ticks, choices and frames as sent, or as left, unsaved again. What was changed on the page since then wins, field by
// field, and a text box moved since stays where it is
function mgBackApply() {
  const p = mgCur(); if (!p || !MG.job) return;
  const k = MG.job.id + "|" + p.name, s = MG_BACK.get(k); if (!s) return;
  if (kpWaits(p)) { MG.dirty.add(MG.page); return; }   // (the page is being read again: once its lines are there)
  MG_BACK.delete(k);
  const dirty = MG.dirty.has(MG.page), newer = new Set(dirty ? mgUnitsKeep(true).map((x) => x.sel) : []), moved = (dirty && window.frApplyFields?.()?.units) || {};
  const q = (sel) => (newer.has(sel) ? null : $(`#mg-units ${sel}`));
  (s.body.units || []).forEach((u) => {
    const ta = q(`textarea[data-tr="${u.id}"]`); if (ta && "tr" in u) ta.value = u.tr;
    const kp = q(`input[data-keep="${u.id}"]`); if (kp && "keep" in u) { kp.checked = !!u.keep; kp.closest(".mg-unit")?.classList.toggle("skip", kp.checked); }
    const fs = q(`select[data-font="${u.id}"]`); if (fs && "font" in u) lnFontPut(fs, String(u.font ?? ""));
    const dr = q(`select[data-dir="${u.id}"]`); if (dr && "dir" in u) dr.value = String(u.dir ?? "");
    const sc = q(`input[data-scale="${u.id}"]`); if (sc && "scale" in u) { sc.value = String(lnPctOf(u.scale)); lnSizeShow(sc); }
    const sr = q(`textarea[data-src="${u.id}"]`);
    if (sr && "src" in u) { sr.value = u.src; sr.hidden = false; sr.closest(".mg-unit")?.classList.add("src-changed"); }
    const again = q(`[data-line-redo="${u.id}"]`);
    if (again && u.retranslate && !("src" in u)) { again.classList.add("on"); again.textContent = t("unit.redoOn"); }
    const app = q(`[data-app-look="${u.id}"]`);
    if (app && u.look === "app") lnAppLookSet(app, true);
  });
  MG.dirty.add(MG.page);
  window.frPutBack?.({ units: (s.body.units || []).filter((u) => !(String(u.id) in moved)) });
  kpTold(p, s);
  lnDirtySet(!s.kept);
}
// What went wrong with a line at its last lettering (docs/CONTRACT.md §2.4 `faults`): one chip per fault beside the line's
// number, a short label with a one-sentence title; a fault name the page has no words for shows as it is. A line with
// faults (or too long) is marked on the page's box as well, so the lines that need a hand stand out. A quiet fault says
// only that something could not be checked (about three pieces a project): its chip has ℹ instead of ⚠ and it marks
// neither the line nor its box.
const MG_QUIET_FAULTS = ["not_measured"];
const mgFaults = (u) => (Array.isArray(u.fit?.faults) ? u.fit.faults.filter((f) => typeof f === "string" && f) : []);
const mgFlagged = (u) => !!u.fit?.overflow || mgFaults(u).some((f) => !MG_QUIET_FAULTS.includes(f));
// A line whose text spills: outside its balloon, over another text, on the drawing, or too long for its place. Such a
// line gets "Move the text" beside its chips (web/frames.js frMoveLine shows its text box on the page; words: frames_i18n.js).
// 🤖 A line your AI agent lettered itself spills when its letters are cut off ("clipped") or lie over another line's
// letters ("on_letters"): a drag of the same size moves its own lettering (transapp/letter_write.py edit_look).
const MG_SPILL_FAULTS = ["outside", "over", "on_ink", "clipped", "on_letters"];
const mgSpills = (u) => !!u.fit?.overflow || mgFaults(u).some((f) => MG_SPILL_FAULTS.includes(f));
// a row marked as the chosen line: the table's tab stop
function lnRowMark(el) {
  lnRows().forEach((x) => { if (x !== el) { x.classList.remove("sel"); x.removeAttribute("aria-current"); x.setAttribute("tabindex", "-1"); } });
  el.classList.add("sel"); el.setAttribute("aria-current", "true"); el.setAttribute("tabindex", "0");
}
window.lnRowMark = lnRowMark;
function mgMoveBtn(u) {
  if (u.keep || !mgCur()?.done || !mgSpills(u) || typeof ft !== "function" || typeof window.frMoveLine !== "function") return "";
  return ` <button type="button" class="ghost sm mv-go" data-move-line="${esc(String(u.id))}" title="${esc(ft("move.btnTitle"))}" aria-label="${esc(ft("move.btnLine", { n: u.id }))}">${esc(ft("move.btn"))}</button>`;
}
function mgFaultChips(u) {
  return mgFaults(u).map((f) => {
    const known = tHas("fault." + f), more = tHas("fault." + f + "T"), quiet = MG_QUIET_FAULTS.includes(f);
    return ` <span class="${quiet ? "mg-fault quiet" : "mg-warn mg-fault"}" data-fault="${esc(f)}"${more ? ` title="${esc(t("fault." + f + "T"))}"` : ""}>${esc(known ? t("fault." + f) : f)}</span>`;
  }).join("");
}
// 🤖 A line your AI agent lettered itself (the detail's `lettering`, docs/CONTRACT.md §2.3): a 🤖 chip and one
// action, "Use this app's lettering", which 💾 Apply sends as the line's `look: "app"` = this app's letterer chosen for
// the line (on a 🤖 page the line then counts as lettered, and the agent sees your choice; `look: null` would only remove
// the agent's lettering, and the line would wait for the agent again). A lettering made for an earlier text ("stale":
// this app letters the line meanwhile) shows ⚠ with the words of its fault (look_stale) until the page's lettering names
// it itself, with the same action. Apply sends only what was changed, so a plain Apply keeps their lettering; a new text
// or direction, or Keep, drops it (the answer counts those: looks_dropped). A new size or font changes only that in a
// lettering given by numbers (`look.spec`) and drops a drawn one (SVG).
// 🖌 A lettering the translator model planned for a line on the artwork (look.by "model"): its own 🖌 chip
// (not 🤖: no agent of yours made it) and the same action, with its own title (Apply sends look "app": this app's
// lettering, and the line is not planned again). An out-of-date plan is quietly replaced by this app's lettering, so it
// shows no ⚠ and no action.
const lnLook = (u) => (u.look && u.look.by === "model" ? "" : u.lettering === "agent" || u.lettering === "stale" ? u.lettering : "");
const lnModel = (u) => !!(u.look && u.look.by === "model" && u.lettering === "agent");
function lnLookChip(u) {
  if (lnModel(u)) return ` <span class="mg-agent" data-look="model" title="${esc(t("unit.modelLookT"))}">${esc(t("unit.modelLook"))}</span>`;
  const s = lnLook(u); if (!s) return "";
  if (s === "agent") return ` <span class="mg-agent" data-look="agent" title="${esc(t(u.look?.spec ? "unit.agentLookT" : "unit.agentDrawnT"))}">${esc(t("unit.agentLook"))}</span>`;
  if (mgFaults(u).includes("look_stale")) return "";   // (its fault chip says it)
  return ` <span class="mg-warn" data-look="stale" title="${esc(t("fault.look_staleT"))}">⚠ ${esc(t("fault.look_stale"))}</span>`;
}
function lnLookBtn(u) {
  const model = lnModel(u);
  if ((!lnLook(u) && !model) || u.keep) return "";
  return ` <button type="button" class="ghost sm" data-app-look="${esc(String(u.id))}" aria-pressed="false" title="${esc(t(model ? "unit.appLookModelTitle" : "unit.appLookTitle"))}">${esc(t("unit.appLook"))}</button>`;
}
function lnAppLookSet(b, on) {
  b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); b.textContent = t(on ? "unit.appLookOn" : "unit.appLook");
}
function mgBoxes(p) {
  if (!MG.boxes || !p.w) return "";
  return p.units.map((u) => { const [x0, y0, x1, y1] = u.bbox;
    return `<div class="mg-box k-${u.kind}${u.keep ? " keep" : ""}${mgFlagged(u) ? " over" : ""}" data-u="${u.id}" data-css="left:${x0 / p.w * 100}%;top:${y0 / p.h * 100}%;width:${(x1 - x0) / p.w * 100}%;height:${(y1 - y0) / p.h * 100}%"><span>${u.id}</span></div>`; }).join("");
}
// The line editor: one line's controls (kind, chips, keep, source and its correction, size, font, direction, translate
// again), the same markup wherever a line is edited. All values live in the controls (data-* by line id) until 💾 Apply.
function lnEditor(u) {
  const T = (k, v) => esc(t(k, v));   // (the words below go into HTML)
  const A = (k) => esc(lnT(k, { id: u.id }));   // a control's name that says which line it belongs to
  const kind = T(u.kind === "sfx" ? "unit.sfx" : u.bubble ? "unit.bubble" : "unit.caption");
  // 🖼 u.art: text on the artwork that the project's "speech bubbles and narration only" leaves as drawn (jobs.detail)
  const why = t(u.keep && u.art ? "unit.whyArt" : u.keep && u.kind === "sfx" && !MG.job.options.sfx ? "unit.whySfx" : u.keep && u.low ? "unit.whyLow" : "unit.whyKeep");
  const artLeft = u.keep && u.art ? ` <span class="hint mg-art-left" data-art-left="${u.id}" title="${esc(why)}">${T("unit.artLeft")}</span>` : "";
  const sl = mgSrc(), dl = mgDst(), SL = langName(sl), DL = langName(dl), dirs = targetOf(dl).directions || [];
  const px = u.fit?.size || null;   // the letter size the last lettering used
  const chFont = MG.job.options?.font || targetOf(mgDst()).default_font, own = lnOwnFont(u), f0 = lnFontOf(u), lf = f0 === chFont ? "" : f0;
  const known = Object.keys(targetOf(mgDst()).fonts);
  const fonts = `<option value="${own ? esc(chFont) : ""}"${lf ? "" : " selected"}>${T("unit.fontProject", { font: mgFontName(chFont) })}</option>` + [...known, ...(own && !known.includes(own) ? [own] : [])]
    .filter((k) => k !== chFont).map((k) => `<option value="${k}"${lf === k ? " selected" : ""}>${esc(mgFontName(k))}</option>`).join("");
  // 🔠 Letter size [−] [100] % [+] [↺] (LN_SIZE; the letter size the last lettering used is in its hover text)
  const ends = [LN_SIZE.min, LN_SIZE.max].map((n) => (own ? lnPct(lnSizeFit(u, n / 100, mgCur()) * 100) : n));
  const pct = lnPctOf(u.scale), sizeTip = esc((own ? `${t("unit.size")}: ${ends.join("–")} %` : t("unit.sizeTitle")) + (px ? "\n" + t("unit.nowPx", { px }) : ""));
  const size = `<span class="ln-size" title="${sizeTip}"><span class="ln-size-lab">${T("unit.size")}</span><span class="ln-size-ctl">`
    + `<button type="button" class="ghost sm ln-size-b" data-size-step="-${LN_SIZE.step}" aria-label="${T("unit.sizeLess")}" title="${T("unit.sizeLess")}">−</button>`
    + `<input type="number" inputmode="numeric" min="${LN_SIZE.min}" max="${LN_SIZE.max}" step="1" data-scale="${u.id}" value="${pct}" aria-label="${A("aSize")}">`
    + `<span class="ln-size-pc" aria-hidden="true">%</span>`
    + `<button type="button" class="ghost sm ln-size-b" data-size-step="${LN_SIZE.step}" aria-label="${T("unit.sizeMore")}" title="${T("unit.sizeMore")}">+</button>`
    + `<button type="button" class="ghost sm ln-size-b" data-size-reset="${u.id}" aria-label="${T("unit.sizeReset")}" title="${T("unit.sizeReset")}"${pct === 100 ? " hidden" : ""}>↺</button></span></span>`;
  const vh = (d) => t(d === "v" ? "unit.vertical" : "unit.horizontal");
  return {
    head: `<div class="mg-u-head"><b>${u.id}</b> <span>${kind}</span>${artLeft}${u.low ? ` <span class="hint" title="${T(u.bubble ? "unit.whyLow" : "unit.unsureTitle")}">${T("unit.unsure")}</span>` : ""}${u.fit?.overflow ? ` <span class="mg-warn" title="${T("unit.tooLongTitle")}">${T("unit.tooLong")}</span>` : ""}${lnLookChip(u)}${mgFaultChips(u)}${mgMoveBtn(u)}${u.pending ? ` <span class="mg-pend" title="${T("unit.pendingTitle")}">${T("unit.pending")}</span>` : u.sent ? ` <span class="mg-pend mg-sent" title="${inCloud() ? T("unit.sentTitle") : ""}">${T("unit.sent")}</span>` : ""}
        <label class="inline mg-keep" title="${esc(why)}"><input type="checkbox" ${u.keep ? "checked" : ""} data-keep="${u.id}"> ${T("unit.keep")}</label></div>`,
    src: `<div class="mg-u-src" lang="${sl}"><span class="mg-src-text">${esc(u.src || t("unit.nothing"))}</span>${u.src_read != null && u.src_read !== u.src ? ` <span class="hint" title="${T("unit.readHad", { text: u.src_read || t("unit.nothingShort") })}">${T("unit.corrected")}</span>` : ""}
        <button class="link mg-src-edit" data-src-edit="${u.id}" title="${T("unit.srcEditTitle", { src: SL, dst: DL })}">${T("unit.srcEdit")}</button>
      <textarea rows="2" data-src="${u.id}" lang="${sl}" class="mg-src-input" hidden aria-label="${esc(lnT("aSrc", { id: u.id }))}" placeholder="${T("unit.srcPh", { src: SL })}">${esc(u.src || "")}</textarea></div>`,
    tr: `<textarea rows="2" data-tr="${u.id}" lang="${dl}" aria-label="${T("unit.trAria", { id: u.id, lang: DL })}" data-css="${esc(mgFontStyle(lf || chFont))}">${esc(u.tr)}</textarea>`,
    tools: `<div class="mg-u-tools">${size}${pct !== 100 && px ? ` <span class="hint">${T("unit.nowPx", { px })}</span>` : ""}
        <label class="inline" title="${T("unit.fontTitle")}"><select data-font="${u.id}" aria-label="${A("aFont")}">${fonts}</select></label>
        ${dirs.length > 1 ? `<label class="inline" title="${T("unit.dirTitle")}"><select data-dir="${u.id}" aria-label="${A("aDir")}"><option value=""${u.dir ? "" : " selected"}>${u.fit?.dir ? T("unit.dirProjectIs", { dir: vh(u.fit.dir) }) : T("unit.dirProject")}</option><option value="v"${u.dir === "v" ? " selected" : ""}>${T("unit.vertical")}</option><option value="h"${u.dir === "h" ? " selected" : ""}>${T("unit.horizontal")}</option></select></label>` : ""}
        <button class="ghost sm" data-line-redo="${u.id}" title="${T("unit.redoTitle")}">${T("unit.redo")}</button>${lnLookBtn(u)}</div>`,
  };
}
// the words of the table (web/lines_i18n.js); without that file the keys show as they are
const lnT = (k, v) => (typeof lt === "function" ? lt(k, v) : k);
const lnTn = (k, n, v) => (typeof ltn === "function" ? ltn(k, n, v) : k);
// The state chip of a line in the table: being lettered, waiting, needs a look, kept as drawn, changed here, else done.
function lnState(u, row) {
  const keep = row ? !!row.querySelector("input[data-keep]")?.checked : !!u.keep;
  const changed = row ? row.classList.contains("ln-changed") : false;
  return u.sent ? ["work", "stSent"] : u.pending ? ["work", "stWaiting"] : changed ? ["work", "stEdited"]
    : mgFlagged(u) ? ["look", "stCheck"] : keep ? ["look", "stKept"] : ["done", "stDone"];
}
function lnChip(u, row) {
  const [c, k] = lnState(u, row);
  return `<span class="ln-chip ${c}"><span class="ln-dot"></span>${esc(lnT(k))}</span>`;
}
// Whether a row's controls differ from the line as the project has it (the chip says "Changed").
function lnRowChanged(row, u) {
  const sc = row.querySelector("input[data-scale]");
  return lnRowOther(row, u) || (sc && !lnSizeSame(u, lnScaleOf(sc)));
}
/** … other than in its letter size */
function lnRowOther(row, u) {
  const v = (s) => row.querySelector(s);
  const tr = v("textarea[data-tr]"), kp = v("input[data-keep]"), sr = v("textarea[data-src]"), fs = v("select[data-font]"), dr = v("select[data-dir]");
  return (tr && tr.value !== (u.tr || "")) || (kp && kp.checked !== !!u.keep) || (sr && sr.value.trim() !== (u.src || ""))
    || (dr && (dr.value || "") !== (u.dir || "")) || (fs && fs.value !== lnFontOf(u)) || !!v("[data-line-redo].on") || !!v("[data-app-look].on");
}
/** The open page's lines or text boxes hold a change not applied (the drawing, saved on its own, is none of them). */
window.lnFormChanged = () => {
  const p = mgCur(), drawn = p && lnDrawn(p);   // (measured as mgApplySend does: another tab's change is none made here)
  return (lnOf(p) && lnRows().some((r) => { const u = lnUnitOf(r); return !!u && !!lnRowChanged(r, drawn(u)); })) || !!window.frApplyFields?.();
};
// after a change on the page, or one taken back (that is none: nothing to apply, nothing to ask about): is something not
// applied, the drawing too, and is Apply on? (`run`: an Apply or an undo is on its way, so any change counts)
function lnDirtySet(run) {
  if ((run && !run.gone) || window.lnFormChanged() || kpWaits(mgCur()) || (typeof drDirty === "function" && drDirty())) MG.dirty.add(MG.page); else MG.dirty.delete(MG.page);
  const a = $("#mg-apply"); if (!a) return;
  lnApplySet();
}
// the font a line lettered by numbers of its own (🖌 planned, 🤖) stands in, "" for every other line. Its select names that
// one, and the project's font by its key: "" would mean "nothing chosen", and the line would stay as it is
function lnOwnFont(u) {
  return u.lettering === "agent" && u.look?.spec ? u.look.spec.font || u.fit?.font || MG.job.options?.font || targetOf(mgDst()).default_font : "";
}
// the font a line's select starts with: "" = the project's font
function lnFontOf(u) {
  const ch = MG.job.options?.font || targetOf(mgDst()).default_font, own = lnOwnFont(u);
  if (own) return own;
  return u.font && u.font !== ch ? u.font : "";
}
/** A font put back into a line's select. A choice the line has no longer (it got a lettering of its own meanwhile, or lost it:
 * the project's font has another value then) is the project's, never an empty field. */
function lnFontPut(el, v) {
  el.value = v; if (el.selectedIndex < 0) el.selectedIndex = 0;
}
function lnRowSync(row) {
  if (!row) return;
  const u = mgCur()?.units.find((x) => String(x.id) === row.dataset.u); if (!u) return;
  row.classList.toggle("ln-changed", !!lnRowChanged(row, u));
  const c = row.querySelector(".ln-st"); if (c) c.innerHTML = lnChip(u, row);
  lnNextSync();
}
// The drawer's head: its name, how many lines, the changed pages, "next to check". The list is always open, under the page.
function lnHead() {
  const p = MG.job ? mgCur() : null, n = p?.units?.length || 0;
  const ti = $("#ln-title"), cn = $("#ln-count"), ed = $(".mg-edit");
  if (ti) ti.textContent = lnT("title");
  if (cn) cn.textContent = n ? lnTn("count", n) : "";
  if (ed) { ed.setAttribute("role", "region"); ed.setAttribute("aria-labelledby", "ln-title"); }
  lnNextSync();
  lnCount();
  window.whoLinesHead?.();   // ✍ / 🤖 page: "3 of 12 lines filled" (web/who.js)
}
function lnCount() {
  const a = $("#mg-apply"), pg = $("#ln-pages"); if (!a) return;
  const n = MG.dirty.size;
  if (n) { a.dataset.n = String(n); a.title = lnTn("pages", n); a.setAttribute("aria-describedby", "ln-pages"); }
  else { delete a.dataset.n; a.removeAttribute("title"); a.removeAttribute("aria-describedby"); }
  // the same count in words in the drawer's head (a polite live region: read out when it changes)
  if (pg) { const s = n ? lnTn("pages", n) : ""; if (pg.textContent !== s) { pg.textContent = s; window.edHeadFold?.(); } }
}
// the changed-page count follows every change of MG.dirty (lines, frames, drawing, history)
["add", "delete", "clear"].forEach((m) => {
  const f = MG.dirty[m].bind(MG.dirty);
  MG.dirty[m] = (...a) => { const r = f(...a); lnCount(); return r; };
});

// An earlier version kept a place for the lines in this browser (beside the page, a phone's sheet): no longer read
try { localStorage.removeItem("willtoon.lines.place"); } catch (e) { /* (storage off) */ }

// The rows of the table, and the row a key or "next to check" moves to: it gets the focus (and the one tab stop).
const lnRows = () => $$("#mg-units .mg-unit");
const lnUnitOf = (row) => mgCur()?.units.find((x) => String(x.id) === row.dataset.u);
function lnFocusRow(row) {
  if (!row) return;
  lnRows().forEach((r) => r.setAttribute("tabindex", r === row ? "0" : "-1"));
  row.focus();
}
// the lines whose chip says Check (the lettering found something to look at), in table order
function lnCheckRows() { return lnRows().filter((r) => { const u = lnUnitOf(r); return u && lnState(u, r)[1] === "stCheck"; }); }
function lnNextSync() {
  const b = $("#ln-next"); if (!b) return;
  const n = MG.job && mgCur()?.units?.length ? lnCheckRows().length : 0;
  b.textContent = lnT("next", { n }); b.disabled = !n; b.title = n ? "" : lnT("noCheck");
  b.hidden = !(MG.job && mgCur()?.units?.length);
}
function lnNext() {
  const rows = lnRows(), c = lnCheckRows(); if (!c.length) return;
  const at = rows.indexOf(document.activeElement?.closest?.("#mg-units .mg-unit") || $("#mg-units .mg-unit.sel"));
  lnFocusRow(c.find((r) => rows.indexOf(r) > at) || c[0]);
}
// Keys in the table (only while the focus is in it, so they never act elsewhere): on a row ↑ / ↓ (Home / End) move to
// another row and Enter opens its translation; Esc in any of a row's fields goes back to the row, Esc on the row goes back
// to its box on the page.
function lnKey(e) {
  if (e.altKey || e.ctrlKey || e.metaKey) return;
  const row = e.target.closest?.(".mg-unit"); if (!row) return;
  if (e.target === row) {
    const rows = lnRows(), i = rows.indexOf(row);
    const to = { ArrowDown: rows[i + 1], ArrowUp: rows[i - 1], Home: rows[0], End: rows[rows.length - 1] };
    if (e.key === "Enter") { e.preventDefault(); row.querySelector("textarea[data-tr]")?.focus(); return; }
    // Esc on a row (✎ Edit mode, where the page's boxes lead here): back to its box on the page (web/reader.js rdBackTo; a second
    // Esc after the one that left a field). An open marked-lines panel keeps its own Esc (it closes first).
    if (e.key === "Escape" && typeof window.rdBackTo === "function" && MG.boxes && !$("#mk-pop:not([hidden])")) { e.preventDefault(); e.stopPropagation(); window.rdBackTo(Number(row.dataset.u)); return; }
    if (!(e.key in to)) return;
    e.preventDefault(); if (to[e.key]) lnFocusRow(to[e.key]);
  } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); lnFocusRow(row); }
}
// Korean, Japanese, Chinese: while a syllable or word is being composed, its field must stay as it is (a redraw would break
// it) and its keys (Enter and Esc of the candidate list) are the keyboard's, not the page's. comp: the field; later: the
// rows wait to be drawn again until it is done; wait: mgShowNew's next try; draw: the rows are being replaced
const LN = { comp: null, later: false, wait: 0, draw: false };
/** The rows' new HTML. A field that goes while it has the focus reports a change on its way out: that is nobody's edit. */
function lnPut(box, html) { LN.draw = true; try { box.innerHTML = html; } finally { LN.draw = false; } }
document.addEventListener("compositionstart", (e) => { LN.comp = e.target; }, true);
document.addEventListener("compositionend", () => {
  LN.comp = null;
  if (LN.later) setTimeout(() => { if (LN.later && MG.job && mgCur()) { mgRenderUnits(); mgBackApply(); } });   // (after its last input event; the next syllable may have begun)
}, true);
window.addEventListener("keydown", (e) => { if (e.isComposing || (e.keyCode === 229 && (e.key === "Escape" || e.key === "Enter"))) e.stopImmediatePropagation(); }, true);
/** The project was read again while changes are not applied (projects.js mgRefresh): what an agent or another tab did on the
 * open page meanwhile shows at once, what was changed here stays over it (projects.js mgUnitsTyped). Never in the middle of
 * a drag, a new box, a drawing, an Apply or an undo: a moment later then. */
function mgShowNew() {
  clearTimeout(LN.wait);
  const p = MG.job && mgCur(), d = MG.drawn;
  if (!p || !d || d.job !== MG.job.id || d.page !== p.name || MGR.open) return;
  const back = MG_BACK.has(MG.job.id + "|" + p.name) && !kpWaits(p);   // (a failed edit that waits to come back into its lines)
  if (!back && d.p.v === p.v && !!d.p.done === !!p.done && JSON.stringify(d.units) === JSON.stringify(p.units)) return;
  // only the picture is another one (its signs got better letters): it changes in place, whatever is under the hand here
  const pic = !back && !!window.signsLater?.same(d, p);
  if (pic && window.signsLater.show(d, p)) return;
  const held = MG.applyRun || (typeof HI !== "undefined" && HI.busy) || (typeof FR !== "undefined" && FR.drag)
    || (typeof MS !== "undefined" && MS.adding) || $("#ms-card") || OV.open;
  if (held) { LN.wait = setTimeout(mgShowNew, 1000); return; }
  if (pic) { window.signsLater.rows(); return; }
  mgRender();
  if (MG.dirty.has(MG.page)) lnDirtySet();   // (what was changed here is in the project by now: nothing left to apply)
}
window.mgShowNew = mgShowNew;
function lnWire() {
  const ed = $(".mg-edit"); if (!ed || ed.dataset.lnWired) return;
  ed.dataset.lnWired = "1";
  $("#ln-next")?.addEventListener("click", lnNext);
  $("#mg-units")?.addEventListener("keydown", lnKey);
  // a row's number (↑3): back to its box on the page (web/reader.js rdBackTo)
  $("#mg-units")?.addEventListener("click", (e) => {
    const b = e.target.closest?.("[data-back]"); if (!b || typeof window.rdBackTo !== "function") return;
    e.preventDefault(); window.rdBackTo(Number(b.dataset.back));
  });
}
function mgRenderUnits() {
  lnWire();
  const p = mgCur(), box = $("#mg-units");
  const here = MG.job.id + ":" + p.name;   // (its name: a page's number is another one when a page before it comes or goes)
  if (LN.comp?.isConnected && box.contains(LN.comp) && box.dataset.pg === here) { LN.later = true; return; }
  LN.later = false;
  kpCarry(p);   // (changed lines that are not where they were)
  const typed = mgUnitsTyped(), back = kpAgain(p);   // (back: what the changed lines were when they were changed, web/collect.js)
  // a redraw of the same page (a refresh while the project is being lettered, an event) keeps the keyboard's place: the
  // focused row, or its open field with the caret
  const a = document.activeElement;
  const was = box.dataset.pg === here && a && a !== box && box.contains(a)
    ? { u: a.closest(".mg-unit")?.dataset.u, f: ["textarea[data-tr]", "textarea[data-src]"].find((s) => a.matches(s)), s: a.selectionStart, e: a.selectionEnd } : null;
  box.dataset.pg = here;
  MG.drawn = { job: MG.job.id, page: p.name, units: p.units, p, rev: Number(MG.job.rev || 0), back };
  if (!p.units.length) { lnPut(box, `<div class="mg-empty">${esc(t(p.w ? "unit.noText" : MG.job.state === "failed" ? "view.failedPage" : "unit.notRead"))}</div>`); lnApplySet(); lnHead(); window.mkAfterRender?.(); return; }
  // each row is a group named by its number, its source line (in the source language) and its state; the translation
  // field is described by the source line. The number is the way back to its box on the page ("Show 3 on the page"; the
  // row's name takes only the digits inside it)
  const toBox = (n) => esc(typeof rt === "function" ? rt("toBox", { n }) : String(n));
  lnPut(box, p.units.map((u, i) => {
    const e = lnEditor(u), id = esc(String(u.id));
    return `<div class="mg-unit${mgFlagged(u) ? " over" : ""}${u.keep ? " skip" : ""}${u.pending || u.sent ? " pending" : ""}" data-u="${u.id}" role="group" tabindex="${i ? "-1" : "0"}" aria-labelledby="ln-n-${id} ln-s-${id} ln-c-${id}">
      <div class="ln-grid"><button type="button" class="ln-n${String(u.id).length > 2 ? " ln-n3" : ""}" data-back="${id}" title="${toBox(u.id)}" aria-label="${toBox(u.id)}"><span class="ln-up" aria-hidden="true">↑</span><span id="ln-n-${id}">${u.id}</span></button>${e.src}<div class="ln-tr">${e.tr}</div><span class="ln-st" id="ln-c-${id}">${lnChip(u)}</span></div>
      <div class="ln-ctl">${e.head}${e.tools}</div></div>`; }).join(""));
  cssApply(box);   // the fonts now, so the page's later data-css pass cannot undo an unsaved one put back right after this
  lnRows().forEach((row) => {
    const id = row.dataset.u, s = row.querySelector(".mg-src-text"), tr = row.querySelector("textarea[data-tr]");
    if (s) s.id = "ln-s-" + id;
    if (tr) tr.setAttribute("aria-describedby", "ln-s-" + id);
  });
  const dirty = () => { if (LN.draw) return; lnSizeHold(); const run = MG.applyRun || (typeof HI === "undefined" ? null : HI.run); if (run) run.late = true;
    lnDirtySet(run); };
  $$("#mg-units textarea, #mg-units input[data-keep], #mg-units input[data-scale], #mg-units select[data-font], #mg-units select[data-dir]").forEach((el) => el.oninput = el.onchange = () => { dirty();
    if (el.dataset.font != null) { const ta = $(`#mg-units textarea[data-tr="${el.dataset.font}"]`); if (ta) ta.style.cssText = mgFontStyle(el.value || MG.job.options?.font || targetOf(mgDst()).default_font); }
    if (el.dataset.keep) el.closest(".mg-unit").classList.toggle("skip", el.checked);
    if (el.dataset.src) el.closest(".mg-unit").classList.toggle("src-changed", el.value.trim() !== (mgCur().units.find((x) => String(x.id) === el.dataset.src)?.src || ""));
    if (el.dataset.scale != null) window.frSized?.(Number(el.dataset.scale));   // (on the page at once: web/frames.js)
    lnRowSync(el.closest(".mg-unit")); });
  $$("#mg-units [data-src-edit]").forEach((b) => b.onclick = () => {
    const ta = $(`#mg-units textarea[data-src="${b.dataset.srcEdit}"]`); ta.hidden = !ta.hidden; if (!ta.hidden) ta.focus(); });
  $$("#mg-units [data-line-redo]").forEach((b) => b.onclick = () => {
    const u = mgCur().units.find((x) => String(x.id) === b.dataset.lineRedo);
    if (!b.classList.contains("on") && !lnAsks(u, lnSrcOf(u))) { toast(tLater(mkT, "app.no_source")); return; }
    const on = b.classList.toggle("on"); b.textContent = t(on ? "unit.redoOn" : "unit.redo"); dirty(); lnRowSync(b.closest(".mg-unit")); });
  $$("#mg-units [data-app-look]").forEach((b) => b.onclick = () => {
    lnAppLookSet(b, !b.classList.contains("on")); dirty(); lnRowSync(b.closest(".mg-unit")); });
  lnRows().forEach((el) => {
    el.onmouseenter = () => mgHi(el.dataset.u, true); el.onmouseleave = () => mgHi(el.dataset.u, false);
    // a click or the focus in a row marks it (and its box on the page) as the chosen line; it becomes the table's tab stop
    // (✎ Edit mode: a mouse press marks its row once let go, web/reader.js: the chosen row shows its tools, and that shift
    // under a held button would carry the release to another row)
    el.addEventListener("focusin", () => { if (!window.edHeld?.()) lnRowMark(el); });
  });
  if (typed.length) mgUnitsBack(typed);   // (what was changed by hand on this page and is not applied stays)
  lnApplySet();
  if (was?.u != null) {
    const row = lnRows().find((r) => r.dataset.u === was.u), f = was.f && row?.querySelector(was.f);
    if (f && !f.hidden) { f.focus({ preventScroll: true }); try { f.setSelectionRange(was.s, was.e); } catch (e) { /* (the text is shorter now) */ } }
    else if (row) { lnRows().forEach((r) => r.setAttribute("tabindex", r === row ? "0" : "-1")); row.focus({ preventScroll: true }); }
  }
  lnHead();
  // unsaved values put back right after drawing (a language switch, a failed edit) show in the chips too
  queueMicrotask(() => { lnRows().forEach(lnRowSync); lnNextSync(); });
  window.mkAfterRender?.();   // ☑ marked lines: the ticks and what shows under a line (web/marks.js)
}
function mgHi(id, on) { $$(`.mg-box[data-u="${id}"]`).forEach((b) => b.classList.toggle("hi", on)); }
/** Why an edit would be refused now ("" = it would not): the project is being worked on. On your own PC a project that only
 * waits in the queue still takes an edit; the hosted service takes none until the project has ended. */
function lnRunWhy() {
  const j = MG.job;
  return j && mgJobActive(j) && (inCloud() || j.state !== "queued") ? t("looks.anywayWait") : "";
}
/** Why 💾 Apply would be refused now ("" = it would not). An Apply on its way is no reason: the button follows that one itself. */
function lnApplyWhy() {
  const why = lnRunWhy(); if (!why || MG.applyRun) return "";
  // (only the drawing was changed: Apply saves it, as Draw's own Save does, and sends no edit; a run does not keep it from that)
  // Lines kept of other pages (web/collect.js) go out with this Apply: with those it waits for the run
  if (typeof drDirty === "function" && drDirty() && !window.lnFormChanged() && !(kpOn() && [...MG.dirty].some((i) => i !== MG.page))) return "";
  return why;
}
/** 💾 Apply as things stand now: whether it can be pressed, and beside it (✎ Edit mode's row 1) what keeps it from it: the
 * project's state while a run has it (an Apply on its way says its own words: mgApplyWord).
 * Called after every change on the page and whenever the project's state is drawn, so it lights up by itself. */
function lnApplySet() {
  const a = $("#mg-apply"); if (!a) return;
  const why = lnApplyWhy(), changed = kpAny();   // (this page's changes, or those kept of others: web/collect.js)
  a.disabled = !changed || !!MG.applyRun || !!why;
  if (MG.applying) mgApplyWord();
  const w = $("#ed-why");
  if (w) {
    const s = why && changed ? prWord(MG.job, { stage: true }) : "", was = w.hidden;
    w.hidden = !s; $("#ed-why-s").textContent = s; $("#ed-why-f").textContent = why; w.title = why;
    if (s) a.setAttribute("aria-describedby", "ed-why"); else a.removeAttribute("aria-describedby");
    if (s || !was) window.edRowFold?.();
  }
  kpLabel();
  window.edAskWhy?.(); window.msCardWhy?.();   // (the open question's Apply, a text box's Add)
}
// a line's original text as its row shows it now
const lnSrcOf = (u) => { const el = $(`#mg-units textarea[data-src="${u.id}"]`); return el ? el.value.trim().replace(/\s+/g, " ") : u.src || ""; };
// 🈂 has something to translate on this line, with this original text (web/redo_pages.js rpAsks); else it is never marked for it
const lnAsks = (u, src) => rpAsks({ src, stray: u.stray && src === (u.src || "") });
/** The open page's changed lines, ticks, choices and text boxes, as an edit takes them: every line by its number, of its
 * fields only what was changed here: what an agent or another tab changed on the page meanwhile (another line, or another
 * field of the same line) stays as they left it. The one place a page's edit is put together (one page or several). */
function lnEditUnits(p, fx = window.frApplyFields?.(p) || null) {   // (fx: ▭ moved / resized text boxes, web/frames.js: box per line)
  if (!lnOf(p)) return [];   // (another page's rows are never sent as this one's)
  const q = (s) => $(`#mg-units ${s}`);
  const typed = new Set(mgUnitsKeep(true).map((k) => k.sel)), qt = (s) => (typed.has(s) ? q(s) : null), drawn = lnDrawn(p);
  return p.units.map((now) => {
    const u = drawn(now);
    const ta = qt(`textarea[data-tr="${u.id}"]`), kp = qt(`input[data-keep="${u.id}"]`), src = lnSrcOf(u),
      sz = qt(`input[data-scale="${u.id}"]`), sc = sz && !lnSizeSame(u, lnScaleOf(sz)) ? sz : null, fs = qt(`select[data-font="${u.id}"]`), dr = qt(`select[data-dir="${u.id}"]`), again = q(`[data-line-redo="${u.id}"]`)?.classList.contains("on"),
      app = q(`[data-app-look="${u.id}"]`)?.classList.contains("on");   // 🤖 "Use this app's lettering"
    // a corrected source line is translated again unless the translation was changed by hand too
    const srcChanged = src !== (u.src || ""), trChanged = !!ta;
    // a frame that was only moved keeps the size its letters have (`px`), × the size chosen in the same edit
    const px = fx?.px?.[String(u.id)];
    const c = { id: u.id, ...(ta ? { tr: ta.value } : {}), ...(kp ? { keep: kp.checked } : {}), ...(sc ? { scale: lnScaleOf(sc) } : {}), ...(fs ? { font: fs.value } : {}), ...(dr ? { dir: dr.value } : {}),
      ...(srcChanged ? { src } : {}), ...((again && lnAsks(u, src)) || (srcChanged && !trChanged) ? { retranslate: true } : {}), ...(app ? { look: "app" } : {}),
      ...(fx && String(u.id) in fx.units ? { box: fx.units[String(u.id)], ...(px ? { px } : {}) } : {}) };
    if (sc && lnOwnStays(u, c)) c.scale = lnSizeFit(u, c.scale, p);   // (a size typed and not left yet)
    if (sc && mgNorm("scale", c.scale) === mgNorm("scale", u.scale)) delete c.scale;
    return c;
  });
}
/** 💾 Apply. One edit is sent once: from the press until its answer is on the page (its drawing saved, its price asked, the
 * request on its way), a second press, wherever it comes from, is this same one and never another task (on the hosted
 * service that would be another charge). Resolves true when the edit was applied. MG.applyRun = the one on its way; Edit
 * mode's ways out wait for it (web/reader.js edAfterApply), a page turn only on the hosted service, until the task is taken
 * (your own PC: web/collect.js kpGone). */
function mgApply() {
  if (MG.applyRun) return MG.applyRun.done;
  if (lnApplyWhy()) { toast(tLater(t, "looks.anywayWait"), true); lnApplySet(); return Promise.resolve(false); }   // (a run began a moment ago)
  const run = MG.applyRun = {}, keys = document.activeElement === $("#mg-apply");
  run.done = mgApplySend(run).finally(() => {
    if (MG.applyRun !== run) return;   // (the session ended meanwhile: mgWipe)
    MG.applyRun = null;
    lnApplySet();
    if (keys && document.activeElement === document.body) $("#mg-apply").focus({ preventScroll: true });   // (nothing went out: the keyboard is where it was)
  });
  return run.done;
}
// the button's words while a 💾 Apply is on its way: on your own PC it first waits for the graphics card while another
// project is at work, and says so until this page is really being erased or lettered (mgRenderHead calls it again)
function mgApplyWord() {
  const here = MG.job && ["erasing", "lettering"].includes(MG.job.state);
  const waits = !inCloud() && !here && MG.jobs.some((j) => j.id !== MG.job?.id && mgJobActive(j) && j.state !== "queued");
  btnText($("#mg-apply"), t(waits ? "state.waiting" : "edit.lettering"));
}
async function mgApplySend(run) {
  if (!mgCur()) return false;
  const at = mgCur().name, id = MG.job.id, left = () => MG.applyRun !== run || MG.job?.id !== id || mgCur()?.name !== at;
  // the cloud: an earlier 💾 Apply still shown as sent may have failed a moment ago (the service takes one edit at a time).
  // The project is read first, so its lines are back, unsaved, before this one is put together from the page
  if (inCloud() && (kpOn() ? mgSentFor(id) : MG_SENT.has(id + "|" + mgCur().name))) {
    await mgRefresh();
    if (left()) return false;
  }
  const p = mgCur(); if (!p) return false;
  const strokes = typeof drDirty === "function" && drDirty();
  if (window.drBeforeApply && !(await window.drBeforeApply())) return false;   // 🎨 unsaved drawing is saved first (web/draw.js)
  if (left()) return false;
  const fx = window.frApplyFields?.() || null, plan = kpPlan(), { send } = plan, open = send.find((x) => x.open);
  const blank = send.find((x) => x.s.body.units.some((u) => "src" in u && !u.src));
  if (blank) { if (!blank.open) { kpLeave(true); MG.page = blank.i; mgRender(); } toast(tLater(t, "toast.srcEmpty"), true); return false; }
  // no line of this page differs from the page as it was drawn, or only the drawing was changed and is saved now: there is
  // nothing to letter, so nothing is sent of it (it would cost credits)
  if (!open && !plan.alone.some((x) => x.open) && !kpWaits(p) && !(typeof drDirty === "function" && drDirty())) MG.dirty.delete(MG.page);   // (a stroke made while the drawing was being saved stays, not saved)
  if (!send.length) { if (strokes) window.drSaid?.(); kpSay(plan.moved.map((x) => x.i)); return !plan.moved.length; }
  const body = kpFields(send), many = !!body.edits, units = open ? open.s.body.units : [];
  run.many = kpOn() && (many || !open);   // (the pages that are on their way are not left or shown anew meanwhile: projects.js mgLeave)
  const part = kpPart(plan);   // (which pages go, which stay: the price question says it, else a word after the Apply)
  if (inCloud()) KP_TASKS.set(body, part);
  const late = mgLateEdits(run, fx), here = () => MG.job?.id === id;   // (here: not when another project was opened meanwhile)
  // (the project as it was sent from: its rev tells a sent edit from a lettered one, also when the answer comes late)
  const from = { id, rev: MG.job.rev, updated: MG.job.updated };
  if (!inCloud()) run.out = { id, send, late };   // (from here on its pages can be left: web/collect.js kpGone)
  MG.applying = true; lnApplySet();
  try {
    const r = inCloud() ? await cloudTask(id, "edit", body)
      : await postJSON(`/api/projects/${encodeURIComponent(id)}/${many ? "edits" : "edit"}`, many ? { what: "edit", pages: body.edits } : body);
    if (MG.applyRun !== run) return false;
    run.out = null;
    if (run.gone) kpLanded(run); else kpSent(send, body, from);   // the cloud: shown as sent until the GPU job lettered it (mgSentSync)
    const same = many && !inCloud() ? kpSkipped(r, send, id) : [];
    const show = () => (run.gone ? mgRefresh() : mgOpen(id, true));   // (its page was left: nothing is taken from under the hand)
    if (here()) { if (run.gone) await show(); else { await mgOpen(id, true, late); if (!run.drawn) late()?.(); } }   // (not drawn: its read failed, or a newer one drew the page)
    // 🤖 lines whose own lettering by the agent this change dropped (a new text, size, font, direction, Keep): said once
    // (not for a lettering this app's own translator model had planned: there is no agent to speak of)
    const own = new Set(p.units.filter((u) => u.look && u.look.by !== "model").map((u) => u.id));
    const lost = !inCloud() && r?.looks_dropped > 0 && units.some((u) => own.has(u.id) && Object.keys(u).length > 1), lostW = () => (lost ? " " + t("toast.looksDropped") : "");
    // the cloud letters every edit in the pipeline (a task, answered {queued: 1}): the page follows it by polling
    if (inCloud()) { await mgLoad(); if (here()) mgOpen(id, true); toast(tLater(t, "cloud.applying"), false, 5000); }
    else if (r?.queued) { await mgLoad(); if (here()) show();
      toast(() => (tNow(r.queued > 1 ? "toast.queuedMany" : "toast.queuedOne", { n: r.queued }) + lostW()), false, lost ? 10000 : 7000); }
    else if (r?.lettering === "queued") { await mgLoad(); if (here()) show(); toast(tLater(fdT, "find.queued"), false, 7000); }   // (many pages: they join the line)
    else toast(() => (t("toast.applied") + lostW()), false, lost ? 9000 : undefined);
    kpSay([...same, ...plan.moved.map((x) => x.i)]);
    if (plan.alone.length && !part.said) toast(() => lnT("part", part), false, 9000);
    return true;
  } catch (e) { if (run.gone && run.out) { if (MG.applyRun === run) await kpRefused(run, e.message); }
    else if (!e.stale && !e.cancelled) toast(() => t("toast.applyFail", { msg: inCloud() ? cryptText(e) : e.message }), true); return false; }
  finally { if (!MG.applyRun || MG.applyRun === run) { MG.applying = false; btnText($("#mg-apply"), t("edit.apply")); kpLabel(); } }
}
/** Are the rows on the screen this page's? (the project was read again and another page has its place, not drawn yet: no) */
function lnOf(p) { return !MG.drawn || (MG.drawn.job === MG.job?.id && MG.drawn.page === p?.name); }
/** the line as its row was drawn (the project may have been read again since): what a change made here is measured against */
function lnDrawn(p) {
  const d = MG.drawn, list = d && d.job === MG.job.id && d.page === p.name ? d.units : [];
  return (u) => list.find((x) => x.id === u.id) || u;
}
/** The page's 💾 Apply was answered: what was sent is no change any more, and what was changed on the page meanwhile stays,
 * not applied, over the page as it comes back. For mgOpen: called once, right before the page is drawn again, it returns
 * what to call right after. Another page open by now: only the sent page's flag goes, the open page keeps its own.
 * run.late: a line's field was changed by hand meanwhile. fx = the frames as they were sent (web/frames.js frApplyFields). */
function mgLateEdits(run, fx) {
  const at = mgCur().name, id = MG.job.id, J = JSON.stringify;
  const fields = () => new Map(mgUnitsKeep().map((k) => [k.sel, k])), val = (k) => (k ? J([k.v, !!k.redo, !!k.app]) : "");
  const was = fields(), box = fx?.units || {};
  return () => {
    run.drawn = true;
    if (MG.job?.id !== id) return null;
    if (mgCur()?.name !== at) { MG.dirty.delete(MG.job.pages.findIndex((x) => x.name === at)); return null; }
    const lines = run.late ? [...fields().values()].filter((k) => val(k) !== val(was.get(k.sel))) : [];
    const now = window.frApplyFields?.() || null;
    // (each with the letter size it was made for; a stored frame that only goes along with its letters does so again by itself)
    const sizeOf = (u) => { const f = $(`#mg-units input[data-scale="${u}"]`); return f ? { scale: lnScaleOf(f) } : {}; };
    const units = Object.entries(now?.units || {}).filter(([u, b]) => J(b) !== J(box[u]) && window.frTouched?.(Number(u)) !== false)
      .map(([u, b]) => ({ id: Number(u), box: b, ...sizeOf(u) }));
    const any = lines.length > 0 || units.length > 0, drawn = MG.drawn;
    // (the rows and the frames as they were sent are not put back; a drawing begun meanwhile keeps the page's flag)
    MG.drawn = null;
    if (typeof FR !== "undefined") FR.ed = null;
    if (typeof drDirty === "function" && drDirty()) DR.ed.other = any; else MG.dirty.delete(MG.page);
    return () => {
      if (!MG.drawn) MG.drawn = drawn;   // (the page was not drawn)
      if (!any) return;
      MG.dirty.add(MG.page);
      if (!LN.later) mgUnitsBack(lines);   // (a syllable is being composed: the rows still stand as they were typed)
      if (units.length) { window.frPutBack?.({ units }); window.frRender?.(); }
      lnApplySet();
      if (typeof edSync === "function") edSync();
    };
  };
}
// the lines' keep choices and corrected source texts as the form now stands: what decides a page's text boxes
// (lnEditUnits sends the same values)
window.lnUnitsNow = (p) => { const drawn = lnDrawn(p); return p.units.map((now) => {
  const u = drawn(now), kp = $(`#mg-units input[data-keep="${u.id}"]`), sr = $(`#mg-units textarea[data-src="${u.id}"]`);
  const src = sr ? sr.value.trim().replace(/\s+/g, " ") : u.src;
  return { id: u.id, ...(kp && kp.checked !== kp.defaultChecked ? { keep: kp.checked } : {}), ...(src !== (u.src || "") ? { src } : {}) };
}); };

// SPDX-License-Identifier: AGPL-3.0-only
// 💾 One Apply for the changes of several pages. A page with changes not applied can be left without a question: what was
// changed on it is kept in this tab's memory (MG_BACK, projects.js: the same store that gives a failed edit's lines back),
// is laid over the page when it is shown again (lines.js mgBackApply), and goes out with the next 💾 Apply together with
// the other pages' changes: on the hosted service one task, one fixed setup, one ↶ for all its pages.
// MG.dirty (page numbers) holds every page with changes, shown or not, so what asks about unsaved pages stays right.
// One page goes as {page, units}, as ever; several as {edits: [{page, units}], what: "edit"} (your own PC: POST …/edits),
// each changed line with the text it was changed from (`was`): a line somebody else changed meanwhile is never overwritten.
// A service that does not take several pages at once (GET /api/info, features.edits_full) keeps the question at the turn.
// While your own PC letters what an Apply sent, pages turn too: a page left meanwhile is shown as sent until the answer, and
// what was not applied after all comes back as changes, the pages named (kpGone, kpRefused; the hosted service: MG_SENT).
// Not kept: a drawing's strokes (a picture, saved by itself, free): the question at the turn is about them alone.
// A sign-out, another project, a deleted project and a reload end what this tab holds (projects.js, cloud.js). Another
// project, a sample, the sign-out button and a reload ask first, also when the only page with changes is hidden (kpLost).
"use strict";
const KP_PAGES = 500, KP_BYTES = 900000;
const KP_SEALED = 1040000, KP_UTF8 = new TextEncoder();   // (the pages of a sealed task as they go: crypto.js TASK_MAX, with room for the rest of it)
const KP_FIELDS = ["tr", "src", "keep", "scale", "font", "dir", "box"];
const KP_TASKS = new WeakMap();

const kpOn = () => !!MG.job && (!inCloud() || APP.info?.features?.edits_full === true);
const kpKey = (id, name) => id + "|" + name;
const kpPlace = (u) => JSON.stringify(u?.bbox ?? null);
const kpSpace = (k, v) => mgNorm(k, k === "tr" || k === "src" ? String(v ?? "").replace(/\s+/g, " ").trim() : v);
/** A line's field as its row shows it: the font is the one its letters stand in (lines.js lnFontOf). A lettering by numbers of
 * its own can stand in another font than the line's stored one, which stays as it was when the project's is chosen for it. */
const kpOf = (u, k) => (k === "font" ? lnFontOf(u) : u[k]);
/** Where a lettering of its own was dragged to: such a move is no text box of the line (transapp/letter_write.py edit_look). */
const kpOff = (u) => JSON.stringify(u?.look?.off ?? null);
/** What a line was when it was changed: its fields and its place on the page. */
const kpWas = (u) => ({ ...Object.fromEntries(KP_FIELDS.map((k) => [k, kpOf(u, k)])), at: kpPlace(u), off: kpOff(u) });
/** A size that would change nothing: the line's own lettering has no more room, or this app's letters stay as they are
 * (lines.js lnSizeFit, lnSizeAt). */
const kpFull = (u, now, p) => "scale" in u && (lnOwnStays(now, u) ? mgNorm("scale", lnSizeFit(now, Number(u.scale) || 1, p)) === mgNorm("scale", now.scale)
  : !lnOwnFont(now) && !!now.fit && Object.keys(u).every((k) => k === "id" || k === "scale") && lnSizeAt(now, Number(u.scale) || 1) === Number(now.fit.size));

/** The open page's changes, as they are kept: {job, page, body: {page, units: the changed lines}, on: {line: kpWas}}, or
 * null when no line and no text box is changed. (`leave`: the page is about to be left, kpBase) */
function kpForm(p, leave = false) {
  const units = lnEditUnits(p).filter((u) => Object.keys(u).length > 1);
  if (!units.length) return null;
  return { job: MG.job.id, page: p.name, body: { page: p.name, units }, on: kpBase(p, units, leave), kept: true };
}
/** What the open page's changed lines were when they were changed: as their rows were drawn. But a line somebody else changed
 * since keeps what it was before that (MG.drawn.back = {on: {line: kpWas}, told: {line: the kept change}}), else the next
 * 💾 Apply would take their text for the one that was changed here, and write over it without a word. The person was told
 * of it (`told`: the page said so when it opened, kpTold): an Apply on this page sends the line, and once it is changed
 * again it counts as drawn; only passed by (`leave`), its page is held back as before. */
function kpBase(p, units, leave = false) {
  const d = MG.drawn, b = d?.job === MG.job.id && d.page === p.name ? d.back : null, drawn = lnDrawn(p), on = {};
  units.forEach((x) => {
    const u = p.units.find((y) => y.id === x.id), c = b?.told[x.id]; if (!u) return;
    const same = !!c && KP_FIELDS.every((k) => (k in c) === (k in x) && kpSpace(k, c[k]) === kpSpace(k, x[k]));
    on[x.id] = b?.on[x.id] && (!c || (leave && same)) ? b.on[x.id] : kpWas({ ...drawn(u), bbox: u.bbox });
  });
  return on;
}
/** The open page's rows are about to be drawn again (lines.js mgRenderUnits), and the page was read again elsewhere: a line
 * changed here has another place or number by now, or is not there (the page is still being read, or the line is gone).
 * Its change goes the way of a page not shown: kept, it finds its line (kpSync) and is laid over it (lines.js mgBackApply). */
function kpCarry(p) {
  const d = MG.drawn; if (!kpOn() || d?.job !== MG.job.id || d.page !== p.name || !MG.dirty.has(MG.page)) return;
  const at = (list, id) => kpPlace(list.find((y) => y.id === id)), was = { ...(d.p || p), units: d.units };
  const units = lnEditUnits(was).filter((u) => Object.keys(u).length > 1 && at(d.units, u.id) !== at(p.units, u.id));
  if (!units.length) return;
  kpKeep({ job: MG.job.id, page: p.name, body: { page: p.name, units }, on: kpBase(was, units, true), kept: true });
  if (typeof FR !== "undefined" && FR.ed) units.forEach((u) => { FR.ed.units.delete(Number(u.id)); FR.ed.at.delete(Number(u.id)); });   // (a moved text box goes with its line)
  kpSync();
}
/** A line's newer change over an older one, field by field. A translation typed since is the line's text: it is not
 * translated again any more (as in the open page's rows, lines.js lnEditUnits). */
function kpOver(x, u) {
  if ("tr" in u && !("tr" in x) && !u.retranslate) delete x.retranslate;
  return Object.assign(x, u);
}
/** Changes to keep of a page, over what is kept of it and not laid over its lines yet. */
function kpKeep(e) {
  const k = kpKey(e.job, e.page), s = MG_BACK.get(k); if (!s?.on) { MG_BACK.set(k, e); return; }
  // (what waits has the numbers of before: each goes to its line as the rows stand now; one without a line gets a number no line has)
  const d = MG.drawn, to = kpTo({ units: d?.job === e.job && d.page === e.page ? d.units : [] }, s), on = { ...e.on };
  let none = Math.min(0, ...s.body.units.map((u) => u.id));
  const units = s.body.units.map((u, n) => { const id = to[n] ? to[n].id : --none; on[id] = s.on[u.id]; return { ...u, id }; });
  e.body.units.forEach((u) => { const x = units.find((y) => y.id === u.id); if (x) kpOver(x, u); else units.push(u); });
  MG_BACK.set(k, { ...e, body: { page: e.page, units }, on, kept: s.kept && e.kept });
}
/** The open page's rows are about to be drawn again, under changes not applied (lines.js mgRenderUnits): -> its new
 * MG.drawn.back. A line that stands elsewhere by now has none (its change: kpCarry). */
function kpAgain(p) {
  const d = MG.drawn; if (!kpOn() || d?.job !== MG.job.id || d.page !== p.name || !MG.dirty.has(MG.page)) return null;
  const at = (list, id) => kpPlace(list.find((y) => y.id === id)), was = d.back?.told || {};
  const units = lnEditUnits(p).filter((u) => Object.keys(u).length > 1 && at(d.units, u.id) === at(p.units, u.id)), on = kpBase(p, units, true);
  return { on, told: Object.fromEntries(units.filter((u) => was[u.id] && on[u.id] === d.back.on[u.id]).map((u) => [u.id, was[u.id]])) };
}
/** Kept changes (`s`) were laid over the open page. Lines somebody else changed since: that is said (`s.said`: it was, a
 * moment ago), and what they were stays known. */
function kpTold(p, s) {
  if (!kpOn() || !s.on || !MG.drawn) return;
  const on = { ...MG.drawn.back?.on }, told = { ...MG.drawn.back?.told }; let n = 0;
  s.body.units.forEach((u) => {
    if (s.on[u.id] && kpMoved(u, s.on[u.id], p.units.find((l) => l.id === u.id))) { on[u.id] = s.on[u.id]; told[u.id] = u; n++; }
    else { delete on[u.id]; delete told[u.id]; }
  });
  MG.drawn.back = { on, told };
  if (n && !s.said) kpSay([MG.page]);
}
/** The open page is about to be left. -> true: it may be (its changes, if any, are kept); false: the caller asks first.
 * (`own`: 💾 Apply itself goes to another page, its strokes are saved by then) */
function kpLeave(own = false) {
  const wait = !own && !!MG.applyRun && !kpGone(MG.applyRun), at = MG.page, p = MG.job && mgCur();
  if (!p || !MG.dirty.has(at)) return true;
  if (!kpOn() || wait || (typeof drDirty === "function" && drDirty())) return false;
  const e = kpForm(p, true);
  if (e) kpKeep(e); else if (!kpWaits(p)) MG.dirty.delete(at);
  return true;
}
/** An edit that did not take effect (lines.js mgSentSync: it failed; below: a line left as it was) is a change not applied
 * again. What was changed on the page since then, and is kept, wins field by field; both are measured against the line as
 * the project has it (never against the text of the edit that failed: kpMoved would take that for somebody's change). */
function kpBack(k, s, said = false) {   // (said: the caller says that the page changed, kpSay)
  MG_BACK.n = (MG_BACK.n || 0) + 1;   // (projects.js mgRefresh: something came back)
  if (!kpOn()) { MG_BACK.set(k, s); return; }
  const j = MG.job, i = j.pages.findIndex((p) => p.name === s.page), now = MG_BACK.get(k), on = { ...now?.on };
  const units = (s.body.units || []).filter((u) => Object.keys(u).length > 1).map(({ was, ...u }) => u);
  units.forEach((u) => { const l = j.pages[i]?.units?.find((x) => x.id === u.id), was = s.on?.[u.id] || (l && kpWas(l)); if (was) on[u.id] = was; });
  (now?.body.units || []).forEach((u) => { const x = units.find((y) => y.id === u.id); if (x) kpOver(x, u); else units.push(u); });
  if (!units.length) return;
  MG_BACK.set(k, { job: s.job, page: s.page, body: { page: s.page, units }, on, kept: !!now, said: said && i === MG.page });
  if (i >= 0) MG.dirty.add(i);
}
/** The project was read again: a kept change that the project has by now is none any more. On a page whose text was read
 * again elsewhere the lines can have other places and numbers: a change goes with its line (kpLine) and waits until the
 * person has looked at it (kpMoved). Only a line that is gone takes its change with it, and that is said; not while a run has
 * the project, or the page has no picture yet (its lines come). The flags of the pages follow (pages can come and go). */
function kpSync() {
  const j = MG.job, gone = []; if (!j || !kpOn()) return;
  for (const [k, s] of MG_BACK) {
    if (s.job !== j.id || !s.on) continue;
    const i = j.pages.findIndex((x) => x.name === s.page), p = j.pages[i]; if (!p) continue;   // (hidden meanwhile: kept until it is shown again)
    if (kpWaits(p)) continue;
    const to = kpTo(p, s); if (to.includes(undefined)) gone.push(i);
    const units = [], on = {};
    s.body.units.forEach((u, n) => { const l = to[n], r = l && kpRest(u, l, p); if (r) { units.push({ ...r, id: l.id }); on[l.id] = s.on[u.id]; } });
    if (units.length) Object.assign(s, { body: { page: s.page, units }, on }); else MG_BACK.delete(k);
  }
  kpFlags();
  const pages = kpNums(gone);
  if (pages) toast(() => lnT("gone", { pages }), true, 12000);
}
/** The lines of the page that its kept changes belong to, one for each (undefined: it has none). */
function kpTo(p, s) {
  const taken = new Set();
  return s.body.units.map((u) => { const l = kpLine(p.units || [], u.id, s.on[u.id], taken); if (l) taken.add(l.id); return l; });
}
/** Kept changes of a page that is being read again and does not have all their lines yet: they wait, also while it is open. */
function kpWaits(p) {
  const s = p && MG.job && MG_BACK.get(kpKey(MG.job.id, p.name));
  return !!s?.on && kpOn() && (mgActive(MG.job.state) || !p.done) && kpTo(p, s).includes(undefined);
}
/** The line a kept change belongs to, among the page's lines as they are now (`taken`: those that have theirs): its number at
 * its place; else, of the lines with the same original text, the one nearest to its place. None: the line is gone. */
function kpLine(units, id, on, taken) {
  const l = units.find((x) => x.id === id && !taken.has(id)); if (l && (!on || on.at === kpPlace(l))) return l;
  const at = on && JSON.parse(on.at), far = (x) => (at && x.bbox ? at.reduce((n, v, i) => n + Math.abs(v - x.bbox[i]), 0) : 0);
  return units.filter((x) => on && !taken.has(x.id) && kpSpace("src", x.src) === kpSpace("src", on.src)).sort((a, b) => far(a) - far(b))[0];
}
function kpRest(u, now, p) {
  const r = { ...u }; if (kpFull(u, now, p)) delete r.scale;
  if ("look" in r && !now.lettering) delete r.look;   // (🤖 "Use this app's lettering": it has it)
  KP_FIELDS.forEach((k) => {
    if (!(k in r) || mgNorm(k, r[k]) !== mgNorm(k, kpOf(now, k))) return;
    delete r[k];
    if (k === "src" && !("tr" in u)) delete r.retranslate;
    if (k === "box") delete r.px;
  });
  return Object.keys(r).length > 1 ? r : null;
}
function kpFlags() {
  const j = MG.job, names = new Set([...MG_BACK.values()].filter((s) => s.job === j.id).map((s) => s.page));
  const want = new Set(j.pages.flatMap((p, i) => (names.has(p.name) ? [i] : [])));
  [...MG.dirty].forEach((i) => { if (i !== MG.page && !want.has(i)) MG.dirty.delete(i); });
  want.forEach((i) => { if (!MG.dirty.has(i)) MG.dirty.add(i); });
}
/** Kept changes let go: of one page, or of the whole project (thrown away, deleted, another one opened). */
function kpDrop(id, name = null) {
  for (const [k, s] of MG_BACK) if (s.job === id && (name == null || s.page === name)) MG_BACK.delete(k);
}
window.kpDrop = kpDrop;
/** The project as its lines stand with the changes not applied yet, for Find (web/find.js): a copy, the same pages. */
function kpLines() {
  const j = MG.job, here = mgCur(), own = here && MG.dirty.has(MG.page) ? kpForm(here) : null;
  return { ...j, pages: j.pages.map((p) => {
    const s = p === here ? own : MG_BACK.get(kpKey(j.id, p.name)); if (!s?.on) return p;
    return { ...p, units: (p.units || []).map((u) => {
      const c = s.body.units.find((x) => x.id === u.id); if (!c) return u;
      return { ...u, ...("tr" in c ? { tr: c.tr } : {}), ...("src" in c ? { src: c.src } : {}), ...("keep" in c ? { keep: c.keep } : {}), ...(c.retranslate ? { pending: true } : {}) };
    }) };
  }) };
}
/** New texts for lines of any pages, made by one press (Find's Replace, a proper noun's new reading): changes like typed
 * ones, in the open page's lines or kept for a page not shown. list: [{page, units: [{id, tr, was}]}]; a line that reads
 * otherwise than `was` by now is left alone. -> {pages, lines, put: what was changed, as `list`} */
function kpPut(list) {
  const j = MG.job, now = kpLines(), did = { pages: 0, lines: 0, put: [] };
  list.forEach(({ page, units }) => {
    const i = j.pages.findIndex((p) => p.name === page), p = j.pages[i]; if (!p) return;
    const field = (u) => $(`#mg-units textarea[data-tr="${u.id}"]`), open = i === MG.page;
    const some = units.filter((u) => (!open || field(u)) && now.pages[i].units?.some((x) => x.id === u.id && String(x.tr ?? "") === String(u.was ?? ""))); if (!some.length) return;
    did.pages++; did.lines += some.length; did.put.push({ page, units: some });
    // (Undo all: what the line had before any change here is no change, also when somebody else changed the line since: theirs stands)
    const none = (u, was) => !!was && kpSpace("tr", u.tr) === kpSpace("tr", was.tr);
    if (open) { some.forEach((u) => { const el = field(u); el.value = none(u, MG.drawn?.back?.on[u.id]) ? el.defaultValue : u.tr; el.dispatchEvent(new Event("input", { bubbles: true })); }); return; }
    const k = kpKey(j.id, page), s = MG_BACK.get(k), on = { ...s?.on }, all = (s?.body.units || []).map((u) => ({ ...u }));
    some.forEach((u) => {
      on[u.id] = on[u.id] || kpWas(p.units.find((x) => x.id === u.id));
      const x = all.find((y) => y.id === u.id) || all[all.push({ id: u.id }) - 1];
      if (none(u, on[u.id])) delete x.tr; else x.tr = u.tr;
    });
    const left = all.filter((u) => Object.keys(u).length > 1);
    if (left.length) MG_BACK.set(k, { job: j.id, page, body: { page, units: left }, on, kept: s ? s.kept : true }); else MG_BACK.delete(k);
  });
  kpSync();   // (a line that reads as it is saved is no change)
  window.rdPull?.(); lnApplySet(); kpLabel();
  return did;
}

/** Of what kpPut changed: the lines whose new text is not on the page yet (neither applied nor sent, nor thrown away). */
function kpPutOpen(list) {
  const j = MG.job; if (!j || !kpOn()) return [];
  return (list || []).map(({ page, units }) => {
    const i = j.pages.findIndex((p) => p.name === page), p = j.pages[i];
    return { page, units: p && MG.dirty.has(i) ? units.filter((u) => p.units?.some((x) => x.id === u.id && String(x.tr ?? "") !== String(u.tr ?? ""))) : [] };
  }).filter((x) => x.units.length);
}

/** What 💾 Apply sends as things stand now, in page order: {send: [{i, p, s, open}], alone, moved}. A page that has to go
 * alone (it needs text boxes beyond the paid ones, or lines this app may not translate: the price and the question of a
 * one-page edit) goes alone, the open page first; `alone` = the pages that wait for that, and those one task has no
 * more room for: they stay for the next Apply. `moved` = kept pages with a line somebody else changed since: not sent
 * before the person has seen them. The price on the button, the question and the task are all made from this one answer. */
function kpPlan() {
  const j = MG.job, here = j && mgCur(), all = [], moved = [], alone = [];
  if (!here) return { send: [], alone, moved };
  const own = MG.dirty.has(MG.page) ? kpForm(here) : null;
  if (own) all.push({ i: MG.page, p: here, s: own, open: true });
  if (kpOn()) j.pages.forEach((p, i) => { const s = p === here && !kpWaits(p) ? null : MG_BACK.get(kpKey(j.id, p.name)); if (s?.on) all.push({ i, p, s: { ...s }, open: false }); });   // (as it is now)
  const send = [];
  all.sort((a, b) => a.i - b.i).forEach((x) => {
    const f = { page: x.p.name, units: x.s.body.units };
    if (!x.open && f.units.some((u) => kpMoved(u, x.s.on[u.id], x.p.units.find((l) => l.id === u.id)))) moved.push(x);
    else if (window.WhoCore?.refusedForPage(j, x.p.name, "edit", f)) alone.push(x);
    else send.push(x);
  });
  const first = alone.find((x) => x.open) || (!send.length && alone[0]);
  if (first) return { send: [first], alone: [...send, ...alone.filter((x) => x !== first)], moved };
  let room = KP_BYTES, seal = KP_SEALED, n = 0;   // (what does not fit in one task stays for the next Apply; the open page always goes)
  const fit = new Set([...send].sort((a, b) => b.open - a.open).filter((x) => {
    room -= JSON.stringify(x.s.body).length * 3; if (inCloud()) seal -= KP_UTF8.encode(JSON.stringify(kpWith(x))).length + 1;
    return !n++ || (n <= KP_PAGES && room > 0 && seal > 0);
  }));
  return { send: send.filter((x) => fit.has(x)), alone: [...alone, ...send.filter((x) => !fit.has(x))], moved };
}
const kpMoved = (u, on, now) => !now || !on || on.at !== kpPlace(now) || ["tr", ...Object.keys(u)].some((k) => KP_FIELDS.includes(k) && kpSpace(k, on[k]) !== kpSpace(k, kpOf(now, k)));
/** The fields of the edit for these pages: one page as ever, several with `was` on every line (and `dir` on one whose text
 * alone changed, so that it goes by the rules of a one-page edit: transapp/jobs.py _many_read). Both as the project has
 * them now: it keeps a typed text without the spaces at its ends, and a direction somebody else chose stays. */
function kpFields(send) {
  if (send.length === 1) return { page: send[0].p.name, units: send[0].open ? lnEditUnits(send[0].p) : send[0].s.body.units };
  return { edits: send.map(kpWith), what: "edit" };
}
/** One of several pages, as it goes in their task. */
function kpWith({ p, s }) {
  const as = (u, on) => { const l = p.units.find((x) => x.id === u.id), same = l && kpSpace("tr", l.tr) === kpSpace("tr", on?.tr);
    return { dir: (l || on)?.dir || "", ...u, was: String((same ? l : on)?.tr ?? "") }; };
  return { page: p.name, units: s.body.units.map((u) => as(u, s.on[u.id])) };
}
/** The pages of a sent edit: shown as sent (the hosted service), no change any more. `from` = the project it was sent from. */
function kpSent(send, body, from) {
  const on = (typeof CLOUD_SENT_ON !== "undefined" && CLOUD_SENT_ON.get(body)) || from;
  const now = MG.job?.id === from.id ? MG.job.pages.map((x) => x.name) : null;
  send.forEach(({ p, s, open }) => {
    // (what waits for its lines was not sent; of a page hidden meanwhile what is kept stays: kpSync settles it once it is shown)
    if ((!open || !kpWaits(p)) && (!now || now.includes(p.name))) MG_BACK.delete(kpKey(from.id, p.name));
    if (inCloud()) mgSentAdd({ id: from.id, rev: on.rev, updated: on.updated }, p, body.edits ? s.body : body, body.edits ? s.on : null, s.on);
    if (!open && now) MG.dirty.delete(now.indexOf(p.name));
  });
}
/** The open page is about to be left while your own PC letters what `run` sent (run.out: lines.js mgApplySend). The pages in
 * it are shown as sent until its answer and are no changes any more; what was changed on the open one since stays one.
 * -> false: the turn waits (nothing is out yet, the answer is just there, strokes not saved; the hosted service) */
function kpGone(run) {
  const { id, send, late } = run.out || {};
  if (run.gone || (id && MG.job?.id !== id)) return true;
  if (!id || (typeof drDirty === "function" && drDirty())) return false;
  run.gone = true;
  send.forEach(({ p, s, open }) => {
    const k = kpKey(id, p.name); MG_SENT.set(k, { job: id, page: p.name, body: s.body, on: s.on, run });
    const n = MG.job.pages.findIndex((x) => x.name === p.name);
    if ((!open || !kpWaits(p)) && n >= 0) MG_BACK.delete(k);   // (as kpSent)
    if (n !== MG.page) MG.dirty.delete(n);
  });
  const after = late(); mgSentSync(); mgRender(); after?.();
  return true;
}
/** Its answer is there: its pages are no longer on their way, their lines are what the project has. -> [[key, entry]] */
function kpLanded(run) {
  return [...MG_SENT].filter(([, s]) => s.run === run).map(([k, s]) => {
    MG_SENT.delete(k);
    const i = MG.job?.id === s.job ? MG.job.pages.indexOf(s.over) : -1; if (i >= 0) MG.job.pages[i] = s.was;
    return [k, s];
  });
}
/** It was not applied (`why`): its changes are changes again, over the project as it is now (lines.js mgSentSync, kpFailed).
 * Another project is open: they are back when this one is opened again. */
async function kpRefused(run, why) {
  const { id } = run.out; run.why = why || "?";
  if (MG.job?.id === id) {
    await mgRefresh();
    if (MG.job?.id === id && mgSentFor(id)) { mgSentSync(); mgRender(); }   // (it could not be read)
    return;
  }
  if (!MG.jobs.some((j) => j.id === id)) kpLanded(run);   // (deleted meanwhile)
  toast(() => t("toast.applyFail", { msg: why }), true);
}
function kpFailed(run) {
  const all = kpLanded(run); all.forEach(([k, s]) => kpBack(k, s));
  kpSync();   // (saved, and only its lettering failed: no change any more)
  const back = all.filter(([k]) => MG_BACK.has(k)).map(([, s]) => s.page);
  toast(() => (back.length ? t("edit.back", { page: back.map((x) => mgPageName(x)).join(", "), code: run.why }) : t("toast.applyFail", { msg: run.why })), true, 12000);
}
/** Does a line read as this text was sent? The project keeps a label typed into it ("SFX: …", "[SFX] …") and shows the text
 * without it (transapp/translate.py strip_tag): only something left out, and only from a text with a label's sign. */
function kpReads(now, sent) {
  const [a, b] = [now, sent].map((v) => String(v ?? "").replace(/\s+/g, "")); if (a === b) return true;
  let i = 0;
  if (/[[【〔<＜(（:：]/.test(b)) for (const c of b.split("")) if (c === a[i]) i++;
  return i > 0 && i === a.length;
}
/** A sent page as the project has it after its lettering: the lines that are still what they were (the page was left as it
 * is, or the line), or that hold somebody else's text by now (the service leaves such a line, `was`), come back as changes
 * not applied. -> are there any? */
function kpMissed(j, k, s) {
  const p = s.on && j.pages.find((x) => x.name === s.page), units = p ? kpLeft(p, s, s.on, s.still) : [];   // (s.still: kept_cloud.js)
  if (!units.length) return false;
  kpBack(k, { ...s, body: { page: s.page, units } }, true);
  return true;
}
/** The lines of a sent page that the edit did not change (`on`: what they were; `still`: only those that are still that,
 * not those with somebody else's text). */
function kpLeft(p, s, on, still = false) {
  return s.body.units.filter((u) => {
    const now = p.units?.find((x) => x.id === u.id), was = on[u.id], ks = KP_FIELDS.filter((x) => x in u && kpSpace(x, u[x]) !== kpSpace(x, was?.[x]));
    if (now && ks.includes("scale") && kpFull(u, now, p)) ks.splice(ks.indexOf("scale"), 1);   // (asked again, it would be the same)
    if (!now || !was || !ks.length) return false;
    return ks.every((x) => kpSpace(x, kpOf(now, x)) === kpSpace(x, was[x]) && !(x === "box" && was.off !== kpOff(now)))
      || (!still && ks.includes("tr") && !u.retranslate && !kpReads(now.tr, u.tr) && kpSpace("tr", now.tr) !== kpSpace("tr", was.tr));
  });
}
/** Your own PC's answer to an edit of several pages: the lines it left as they are, by page. -> the pages' numbers
 * (`on`: what they were when they were changed; the project can have been read again since, with somebody else's text) */
function kpSkipped(r, send, id) {
  const left = (r?.skipped || []).filter((x) => x.why !== "same"), out = [];
  send.forEach(({ i, p, s }) => {
    const units = s.body.units.filter((u) => left.some((x) => x.page === p.name && Number(x.line) === Number(u.id)));
    if (!units.length || MG.job?.id !== id) return;
    kpBack(kpKey(id, p.name), { job: id, page: p.name, body: { page: p.name, units }, on: s.on }, true);
    out.push(i);
  });
  return out;
}
/** The words on 💾 Apply: "Apply", with the pages when others than the open one go with it, with the price where there is
 * one ("Apply · 3 pages · 91 credits"). Word, pages and price stand apart: where the row is too narrow the word is cut,
 * then the pages go, never the price. */
function kpLabel() {
  const a = $("#mg-apply"); if (!a || MG.applying) return;
  const { send } = kpPlan(), word = t("edit.apply"), el = a.querySelector("span") || a, parts = [["ap-w", word]];
  if (send.length > 1 || (send.length && !send[0].open)) parts.push(["ap-s ap-n", " · "], ["ap-n", tn("who.nPages", send.length)]);
  const full = parts.map((x) => x[1]).join("");
  if (el.textContent === full && (parts.length > 1) === !!el.querySelector(".ap-w")) return;
  if (parts.length === 1) { el.textContent = full; return; }
  el.replaceChildren(...parts.map(([c, s]) => { const x = document.createElement("span"); x.className = c; x.textContent = s; return x; }));
}
/** The number of changes on the pages not shown (web/reader.js edCount counts the open one's; a page hidden meanwhile has none to apply). */
const kpCount = () => (MG.job && kpOn() ? [...MG_BACK.values()].filter((s) => s.job === MG.job.id && s.on && s.page !== mgCur()?.name && MG.job.pages.some((p) => p.name === s.page)).reduce((n, s) => n + s.body.units.length, 0) : 0);
/** Is any page's change not applied? (without several pages in one Apply: the open page's) */
const kpAny = () => (kpOn() ? MG.dirty.size > 0 : MG.dirty.has(MG.page));
/** The hidden pages with changes kept (hidden in another tab or by an agent, or typed on while they were being hidden here):
 * they come back with their page, so what would end them asks about them too. MG.dirty has only pages that are there. */
const kpHid = () => (MG.job && kpOn() ? mgHiddenOf(MG.job).filter((p) => MG_BACK.get(kpKey(MG.job.id, p.name))?.on).length : 0);
/** How many pages have changes that would be lost with the project, the tab or the session: hidden ones count too. */
const kpAll = () => MG.dirty.size + kpHid();
/** Would leaving lose changes not applied? */
function kpLost() {
  return kpAll() > 0;
}
/** The question before every page's changes are lost (another project, a sample, the sign-out): their number first where
 * they are on more than the open page. */
const kpLeaveWords = () => (edMany() || kpHid() ? lnTn("pages", kpAll()) + "\n\n" : "") + t("confirm.leave");
/** The changes not applied of one page as they are now, as kpKeep takes them: the open page's from its rows. */
const kpNow = (name) => { const p = mgCur(); return p?.name !== name ? MG_BACK.get(kpKey(MG.job.id, name)) : MG.dirty.has(MG.page) ? kpForm(p, true) : null; };
const kpList = (e) => (e?.body.units || []).map((u) => JSON.stringify(Object.entries(u).sort()));
/** What was changed on a page since `asked` (kpList(kpNow(name)) at that moment), or null: its lines, each with all its changes. */
function kpSince(name, asked) {
  const e = kpNow(name), now = kpList(e), units = (e?.on ? e.body.units : []).filter((u, i) => !asked.includes(now[i]));
  return units.length ? { ...e, body: { ...e.body, units }, kept: true } : null;
}
/** "3, 5": pages by their numbers, counted from 1; in a project of more than 200 pages three and more in a row as "1–250"
 * (Replace all changes hundreds of them). */
function kpNums(list) {
  const ns = [...new Set(list)].filter((i) => i >= 0).sort((a, b) => a - b).map((i) => i + 1);
  if (!(MG.job?.pages?.length > 200)) return ns.join(", ");
  const runs = [];
  ns.forEach((n) => { const r = runs[runs.length - 1]; if (r && r[1] === n - 1) r[1] = n; else runs.push([n, n]); });
  return runs.map(([a, b]) => (b - a > 1 ? `${a}–${b}` : b > a ? `${a}, ${b}` : `${a}`)).join(", ");
}
const kpPart = ({ send, alone, moved }) => ({ now: kpNums(send.map((x) => x.i)), rest: kpNums([...alone, ...moved].map((x) => x.i)) });
/** Pages whose changes were not applied, because the page itself changed meanwhile (their numbers): said once, together. */
function kpSay(list) {
  const pages = kpNums(list);
  if (pages) toast(() => lnT("moved", { pages }), true, 12000);
}

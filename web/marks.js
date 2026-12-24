// SPDX-License-Identifier: AGPL-3.0-only
// Comic translation app: marked lines. A tick at the start of every row of ✎ Edit mode's lines column marks the line to be
// done again, with an optional comment; two doers can take the marks: the person's own AI agent (it reads them with the
// MCP tool list_marked_lines, changes the lines or answers with reply_to_mark) or this app's translator ("Redo with this
// app": the comment goes along as a hint about the wording; lettering wishes are not followed). A finished mark stays as
// a record under its line and in the panel (Original | New lettering, Keep, Tick again, Undo this change) until removed.
// Loaded after lines.js (lnRows, mgRenderUnits calls window.mkAfterRender) and marks_i18n.js (mkT, mkTn).
//
// Storage goes through window.markStore:
//   load(projectId) -> the mark set          apply(projectId, ops) -> the set after the changes
//   redoApp(projectId, pages) -> {queued, skipped}          undoLine(projectId, page, line, force) -> {ok}
//   a store tells of changes made elsewhere (the agent, another tab) with window.mkOnEvent({id, rev}); a store that
//   keeps the set itself (the cloud's) hands a set it changed to window.mkOnStore(id, set), and a write that failed for
//   good to window.mkOnStore(id, null, error)
// This file sets the local app's routes; the cloud sets its own (marks_cloud.js: one object sealed in this browser).
// A tick is saved at once and is no unsaved change of the page: it is neither part of Apply nor a step of the history.
"use strict";
const MK = { id: null, set: null, off: null, gen: 0, panel: false, dlg: false, drafts: new Map(), timers: new Map(), focus: null, chain: Promise.resolve(),
  sig: new Map(), wired: false, peekEl: null, peekCard: null, lastTop: "" };
const MK_NOTE_MAX = 500;
const mkPath = (id, tail = "") => `/api/projects/${encodeURIComponent(id)}/marks${tail}`;
const mkLocalStore = {
  hosted: false,
  load: (id) => api(mkPath(id)),
  apply: (id, ops) => postJSON(mkPath(id), { ops }),
  redoApp: (id, pages) => postJSON(mkPath(id, "/redo"), { pages }),
  undoLine: (id, page, line, force) => postJSON(mkPath(id, "/undo"), { page, line, force: !!force }),
};
if (!window.markStore) window.markStore = mkLocalStore;
const mkStore = () => window.markStore;
// marks changed elsewhere: the local app's event stream (web/app.js eventsStart, the "marks" event) and the cloud's store call this
window.mkOnEvent = (d) => { if (d && d.id === MK.id && !(MK.set && Number(d.rev) <= Number(MK.set.rev))) mkLoad(MK.id); };
window.mkOnStore = (id, set, err) => {
  if (id !== MK.id) return;
  if (err) {
    if (err.stale) return;
    toast(() => (err.code === "too_many" ? mkT("err.full") : err.code === "unsafe" ? mkT("err.unsafe") : mkT("err.save", { msg: err.message })), true, 8000);
    if (err.code !== "unsafe") { MK.set = null; mkLoad(id); }
    return;
  }
  mkTake(set); mkPaint();
};
// the page forgets the project: nothing of its marks stays here
window.mkWipe = () => {
  MK.gen++; MK.id = null; MK.set = null; MK.off = null; MK.focus = null; MK.lastTop = "";
  for (const t of MK.timers.values()) clearTimeout(t);
  MK.timers.clear(); MK.drafts.clear(); MK.sig.clear(); MK.chain = Promise.resolve();
  try { mkAppClose(); mkPanel(false); } catch (e) { /* not built yet */ }
  const pop = $("#mk-pop"); if (pop) pop.innerHTML = "";
  mkTop();
};

// ---------------------------------------------------------------- the set
const mkPageSet = (page) => MK.set?.pages?.[page] || null;
const mkOf = (page, id) => mkPageSet(page)?.lines?.[String(id)] || null;
const mkKey = (page, id) => page + "|" + id;
function mkEach(state) {
  const out = [];
  if (!MK.set || !MG.job) return out;
  for (const p of MG.job.pages) {
    const ps = mkPageSet(p.name); if (!ps) continue;
    for (const u of p.units || []) { const m = ps.lines[String(u.id)]; if (m && m.state === state) out.push({ p, u, m }); }
  }
  return out;
}
// (marks of pages the open project does not show, e.g. a hidden page, still count: they wait all the same)
function mkCount(state = "waiting") {
  let n = 0;
  for (const ps of Object.values(MK.set?.pages || {})) for (const m of Object.values(ps.lines || {})) if (m.state === state) n++;
  return n;
}
const mkUnseen = () => Object.values(MK.set?.pages || {}).some((ps) => Object.values(ps.lines || {}).some((m) => m.state !== "waiting" && !m.seen));
const mkPageNo = (p) => (MG.job ? MG.job.pages.indexOf(p) + 1 : 0);
function mkTake(set) {
  if (!set || typeof set !== "object" || typeof set.pages !== "object") return;
  if (!MK.set || !(Number(set.rev) < Number(MK.set.rev))) MK.set = set;
}
async function mkLoad(projectId) {
  const gen = ++MK.gen;
  if (MK.id !== projectId) { MK.id = projectId; MK.set = null; MK.off = null; MK.drafts.clear(); MK.sig.clear(); mkPaint(); }
  try {
    const set = await mkStore().load(projectId);
    if (gen !== MK.gen || MK.id !== projectId) return;
    MK.set = null; mkTake(set);
  } catch (e) {
    if (gen !== MK.gen || e.stale) return;
    // a server without marked lines (one from before them; the cloud's service before its marks route): no ticks, and
    // no word about it — the page works as it did
    if (e.status === 404 || e.status === 405) { MK.off = projectId; MK.set = null; mkStrip(); mkTop(); return; }
    if (!MK.set) MK.set = { v: 1, rev: 0, pages: {} };
    toast(tLater(mkT, e.code === "unsafe" ? "err.unsafe" : "err.load"), true, 8000);
  }
  mkPaint();
}
window.mkLoad = mkLoad;
// one change after the other: the answer of each is the set the next one starts from
function mkDo(ops) {
  const id = MK.id;
  const run = MK.chain.then(async () => {
    if (!id || MK.id !== id) return;
    try { mkTake(await mkStore().apply(id, ops)); }
    catch (e) {
      if (e.stale) return;
      toast(() => (e.body?.code === "too_many" || e.code === "too_many" ? mkT("err.full") : mkT("err.save", { msg: e.message })), true, 8000);
      try { MK.set = null; mkTake(await mkStore().load(id)); } catch (e2) { /* the marks as they were */ }
    }
    if (MK.id === id) mkPaint();
  });
  MK.chain = run.catch(() => {});
  return run;
}

// ---------------------------------------------------------------- words of a mark
function mkStateKey(m) {
  if (m.state === "waiting") return m.queued === "app" ? "st.queued" : "st.waiting";
  if (m.undone) return "st.undone";
  const app = m.by === "app";
  return m.state === "done" ? (app ? "st.doneApp" : "st.doneAgent") : (app ? "st.answeredApp" : "st.answeredAgent");
}
const mkChip = (m) => `<span class="mk-chip ${m.state === "waiting" ? "" : m.state === "done" ? "fin" : "ans"}">${esc(mkT(mkStateKey(m)))}</span>`;
function mkAnswer(m) {
  if (m.reply) return { lab: mkT("answer.agent"), text: m.reply };
  if (m.code) return { lab: mkT("answer.app"), text: mkT("app." + m.code) };
  return m.state === "done" && m.by !== "app" ? { lab: mkT("answer.agent"), text: mkT("noAnswer") } : null;
}
const mkCanUndo = (m) => m.state === "done" && !m.undone && !!m.was;

// ---------------------------------------------------------------- the lines table: the ticks and what shows under a line
function mkNoteBox(page, u, m) {
  const k = mkKey(page, u.id), v = MK.drafts.has(k) ? MK.drafts.get(k) : m.note || "", id = "mk-nt-" + u.id;
  return `<div class="mk-note"><div class="mk-head">${mkChip(m)}<label for="${id}">${esc(mkT("note.label"))}</label></div>
    <textarea id="${id}" rows="2" maxlength="${MK_NOTE_MAX}" data-mknote="${esc(String(u.id))}" aria-label="${esc(mkT("note.aria", { id: u.id }))}" placeholder="${esc(mkT("note.ph"))}"${m.queued ? " disabled" : ""}>${esc(v)}</textarea>
    <div class="hint">${esc(mkT("note.hint"))}</div></div>`;
}
function mkRecBox(page, u, m) {
  const a = mkAnswer(m), id = esc(String(u.id));
  return `<div class="mk-rec"><div class="mk-head">${mkChip(m)}</div>
    ${m.note ? `<div><span class="mk-lab">${esc(mkT("mine"))}</span><span class="mk-txt">${esc(m.note)}</span></div>` : ""}
    ${a ? `<div><span class="mk-lab">${esc(a.lab)}</span><span class="mk-txt">${esc(a.text)}</span></div>` : ""}
    <div class="mk-acts">${m.state === "done" && !m.undone ? `<button type="button" class="ghost sm" data-mk-peek="${id}" title="${esc(mkT("peekTitle"))}">${esc(mkT("peek"))}</button>` : ""}
      ${mkCanUndo(m) ? `<button type="button" class="ghost sm" data-mk-undo="${id}" title="${esc(mkT("undoTitle"))}">${esc(mkT("undo"))}</button>` : ""}
      <button type="button" class="ghost sm" data-mk-again="${id}">${esc(mkT("again"))}</button>
      <button type="button" class="link" data-mk-remove="${id}">${esc(mkT("remove"))}</button></div></div>`;
}
function mkRows() {
  const p = mgCur(), box = $("#mg-units"); if (!p || !box) return;
  for (const row of lnRows()) {
    const u = lnUnitOf(row); if (!u) continue;
    const m = mkOf(p.name, u.id), tick = row.querySelector("input[data-mk]"), holder = row.querySelector(".ln-mkbox");
    if (tick) { tick.checked = !!m && m.state === "waiting"; tick.disabled = !MK.set || !!m?.queued; }
    if (!holder) continue;
    // the box is built again only when the mark itself changed (a comment being typed stays as it is)
    const sig = !m ? "" : JSON.stringify([m.state, m.queued || "", m.by || "", m.reply || "", m.code || "", !!m.undone, !!m.was, m.state === "waiting" ? "" : m.note, mkLang()]);
    if (holder.dataset.sig === sig && (sig === "" ? !holder.firstChild : holder.firstChild)) continue;
    holder.dataset.sig = sig;
    holder.innerHTML = !m ? "" : m.state === "waiting" ? mkNoteBox(p.name, u, m) : mkRecBox(p.name, u, m);
  }
  // the comment being typed keeps the keyboard over a redraw of the table
  const f = MK.focus;
  if (f && MG.job && f.job === MG.job.id && f.page === p.name) {
    const ta = box.querySelector(`textarea[data-mknote="${CSS.escape(f.id)}"]`), a = document.activeElement;
    if (ta && !ta.disabled && a !== ta && (!a || a === document.body || a.closest?.("#mg-units"))) {
      ta.focus({ preventScroll: true }); try { ta.setSelectionRange(f.s, f.e); } catch (e) { /* (the text is shorter now) */ }
    }
  }
}
function mkPageHead() {
  const list = $("#mg-units"), p = MG.job ? mgCur() : null; if (!list) return;
  let lab = $("#mk-all");
  if (!lab) {
    // its own row right above the lines (not in the tools' head: that goes into ✎ Edit mode's rail)
    lab = document.createElement("label"); lab.id = "mk-all"; lab.className = "mk-all";
    lab.innerHTML = '<input type="checkbox" id="mk-all-box"> <span></span>';
    list.before(lab);
    lab.querySelector("input").addEventListener("change", mkAllToggle);
  }
  const units = p?.units || [], n = units.filter((u) => mkOf(p.name, u.id)?.state === "waiting").length, inp = lab.querySelector("input");
  lab.hidden = !units.length;
  lab.querySelector("span").textContent = mkT("all"); lab.title = mkT("allTitle");
  inp.checked = !!units.length && n === units.length; inp.indeterminate = n > 0 && n < units.length; inp.disabled = !MK.set;
  // the page's comment: while every line is ticked, or while a comment written before still has lines waiting
  const ps = p ? mkPageSet(p.name) : null, show = !!units.length && n > 0 && (n === units.length || !!ps?.note || MK.drafts.has(mkKey(p.name, "page")));
  let box = $("#mk-page-note");
  if (!show) { box?.remove(); return; }
  if (!box) {
    box = document.createElement("div"); box.id = "mk-page-note"; box.className = "mk-note mk-page-note";
    box.innerHTML = '<label for="mk-page-ta"></label><textarea id="mk-page-ta" rows="2" data-mkpage="1"></textarea>';
    $("#mg-units").before(box);
  }
  const ta = box.querySelector("textarea"), k = mkKey(p.name, "page");
  box.querySelector("label").textContent = mkT("note.page");
  ta.maxLength = MK_NOTE_MAX; ta.placeholder = mkT("note.ph");
  if (box.dataset.pg !== MG.job.id + ":" + p.name || document.activeElement !== ta) ta.value = MK.drafts.has(k) ? MK.drafts.get(k) : ps?.note || "";
  box.dataset.pg = MG.job.id + ":" + p.name;
}
function mkAllToggle(e) {
  const p = mgCur(); if (!p || !MK.set) return;
  const units = p.units || [], all = units.every((u) => mkOf(p.name, u.id)?.state === "waiting");
  const ops = all ? units.map((u) => ({ op: "clear", page: p.name, line: u.id }))
    : units.filter((u) => mkOf(p.name, u.id)?.state !== "waiting").map((u) => ({ op: "set", page: p.name, line: u.id, note: "" }));
  if (all) { ops.push({ op: "page_note", page: p.name, note: "" }); MK.drafts.delete(mkKey(p.name, "page")); }
  e.target.blur?.();
  if (ops.length) mkDo(ops).then(() => { if (!all) $("#mk-page-ta")?.focus({ preventScroll: true }); });
}
/** Called by lines.js after the table of the page was drawn: the tick cells, the boxes, the page tick, the buttons. */
function mkAfterRender() {
  mkWire();
  const box = $("#mg-units"); if (!box || !MG.job) { mkTop(); return; }
  if (MK.id !== MG.job.id) mkLoad(MG.job.id);
  if (MK.off === MG.job.id) { mkStrip(); mkTop(); return; }
  const p = mgCur(), rows = lnRows();
  box.classList.toggle("mk-on", rows.length > 0);
  for (const row of rows) {
    const grid = row.querySelector(".ln-grid"), id = row.dataset.u; if (!grid || grid.querySelector(".ln-mk")) continue;
    grid.insertAdjacentHTML("afterbegin", `<label class="ln-mk"><input type="checkbox" data-mk="${esc(id)}" aria-label="${esc(mkT("tick", { id }))}"></label>`);
    row.insertAdjacentHTML("beforeend", `<div class="ln-mkbox" data-mkbox="${esc(id)}"></div>`);
  }
  if (p) mkStore().settle?.(MG.job);   // (the cloud: what this app's redo made of the marks it took)
  mkRows(); mkPageHead(); mkTop();
  if (MK.panel) mkPanelRender();
}
window.mkAfterRender = mkAfterRender;
// the ticks and what shows under the lines taken out again (a server without marked lines: MK.off)
function mkStrip() {
  $("#mg-units")?.classList.remove("mk-on");
  document.querySelectorAll("#mg-units .ln-mk, #mg-units .ln-mkbox, #mk-all, #mk-page-note").forEach((el) => el.remove());
}
function mkPaint() {
  if (MK.off && MK.off === MK.id) { mkStrip(); mkTop(); return; }
  if (MG.job && MK.id === MG.job.id && $("#mg-units .mg-unit")) { mkRows(); mkPageHead(); }
  mkTop();
  if (MK.panel) mkPanelRender();
  window.msLeftPaint?.();   // the leftover spots called "Not a miss" are kept in this set (web/missed.js)
}

// ---------------------------------------------------------------- saving a comment
function mkNoteSave(page, id, now = false) {
  const k = mkKey(page, id);
  clearTimeout(MK.timers.get(k));
  const go = () => {
    MK.timers.delete(k);
    if (!MK.drafts.has(k)) return;
    const note = MK.drafts.get(k).slice(0, MK_NOTE_MAX);
    const done = () => { if (MK.drafts.get(k) === note) MK.drafts.delete(k); };
    if (id === "page") { if ((mkPageSet(page)?.note || "") === note.trim()) { done(); return; } mkDo([{ op: "page_note", page, note }]).then(done); return; }
    const m = mkOf(page, id);
    if (!m || m.state !== "waiting" || m.note === note.trim()) { done(); return; }
    mkDo([{ op: "set", page, line: Number(id), note }]).then(done);
  };
  if (now) go(); else MK.timers.set(k, setTimeout(go, 600));
}
function mkFlush() { for (const k of [...MK.timers.keys()]) { const i = k.lastIndexOf("|"); mkNoteSave(k.slice(0, i), k.slice(i + 1), true); } }

// ---------------------------------------------------------------- the two buttons (✎ Edit mode's lines' foot)
function mkAgentState() {
  let st = "off";
  try { st = window.AgentPresence?.state(MG.job?.id) || "off"; } catch (e) { st = "off"; }   // off / ready / connected (10 min)
  return { connected: st !== "off", live: st === "connected" };
}
function mkTop() {
  let top = $("#mk-top");
  if (!top) {
    const home = $("#ed-foot-b"); if (!home) return;   // (✎ Edit mode's lines' foot, index.html)
    top = document.createElement("span"); top.id = "mk-top"; top.hidden = true;
    top.innerHTML = `<button type="button" class="ghost sm" id="mk-agent" aria-expanded="false" aria-controls="mk-pop"><span class="mk-ico" aria-hidden="true">🤖<span class="mk-badge"></span></span><span class="mk-lbl"></span></button><button type="button" class="ghost sm" id="mk-app"><span aria-hidden="true">⚙</span><span class="mk-lbl"></span></button>`;
    home.append(top);
    top.querySelector("#mk-agent").addEventListener("click", () => mkPanel(!MK.panel));
    top.querySelector("#mk-app").addEventListener("click", mkAppAsk);
  }
  const v = $("#mg-viewer");   // (✎ Edit mode's: in its lines' foot; none on the reading page)
  const open = !!MG.job && !!v && !v.hidden && v.classList.contains("ed-open") && MK.id === MG.job.id && !!MK.set;
  const n = open ? mkCount() : 0, unseen = open && mkUnseen(), show = open && (n > 0 || unseen || MK.panel);
  const free = open ? Object.values(MK.set.pages).reduce((a, ps) => a + Object.values(ps.lines).filter((m) => m.state === "waiting" && !m.queued).length, 0) : 0;
  const ag = mkAgentState(), a = top.querySelector("#mk-agent"), b = top.querySelector("#mk-app");
  const sig = [show, n, unseen, free, ag.connected, ag.live, MK.panel, mkLang()].join("|");
  if (sig === MK.lastTop) return;
  MK.lastTop = sig;
  top.hidden = !show;
  if (typeof edFootRender === "function") edFootRender();   // (the foot shows while they do)
  const badge = a.querySelector(".mk-badge");
  badge.textContent = n ? (n > 99 ? "99+" : String(n)) : "✓"; badge.classList.toggle("ok", !n);
  a.querySelector(".mk-lbl").textContent = mkT("btn.agent");
  a.classList.toggle("off", !ag.connected);   // (no dot of its own: the top bar's "My AI Agent" button shows the state)
  const title = (n ? mkTn("btn.agentTitle", n) : mkT("btn.doneTitle")) + (ag.connected ? "" : "\n" + mkT("btn.off"));
  a.title = title; a.setAttribute("aria-label", title); a.setAttribute("aria-expanded", String(MK.panel));
  b.hidden = !free;
  b.querySelector(".mk-lbl").textContent = mkT("btn.app");
  b.title = mkTn("btn.appTitle", free); b.setAttribute("aria-label", b.title);
  window.topFit?.();
}

// ---------------------------------------------------------------- the pictures of a line: the original and the new lettering
function mkRegion(p, u, pad = 0.12) {
  let [x0, y0, x1, y1] = u.bbox.map(Number);
  if (Array.isArray(u.box) && u.box.length === 4) { x0 = Math.min(x0, u.box[0]); y0 = Math.min(y0, u.box[1]); x1 = Math.max(x1, u.box[2]); y1 = Math.max(y1, u.box[3]); }
  const d = Math.max(16, Math.round(Math.max(x1 - x0, y1 - y0) * pad)), W = Number(p.w) || x1, H = Number(p.h) || y1;
  return [Math.max(0, x0 - d), Math.max(0, y0 - d), Math.min(W, x1 + d), Math.min(H, y1 + d), W, H];
}
// a piece of a page picture: the whole picture, moved and sized so that only the region shows (sizes through the CSSOM)
function mkCropFit(el, r) {
  const [x0, y0, x1, y1, W, H] = r, w = Math.max(1, x1 - x0), h = Math.max(1, y1 - y0), im = el.querySelector("img");
  el.style.aspectRatio = `${w} / ${h}`;
  if (el.classList.contains("mk-crop")) el.style.maxWidth = Math.round(220 * w / h) + "px";
  if (!im) return;
  im.style.width = (W / w * 100) + "%"; im.style.height = (H / h * 100) + "%";
  im.style.left = (-x0 / w * 100) + "%"; im.style.top = (-y0 / h * 100) + "%";
}
function mkCrop(kind, p, u) {
  if (kind === "out" && !p.done) return `<div class="mk-empty">–</div>`;
  return `<div class="mk-crop" data-crop="${esc(mkRegion(p, u).join(","))}"><img alt="" src="${esc(mgUrl(kind, p))}"></div>`;
}
// hold to see the original in the line's place, over the translated page; when that place is not on the screen (that
// part of a tall page scrolled away, a view without the translated page), the same piece shows in a small card beside the button
function mkPeek(id) {
  MK.peekEl?.remove(); MK.peekEl = null;
  MK.peekCard?.remove(); MK.peekCard = null;
  $$("[data-mk-peek].down").forEach((b) => b.classList.remove("down"));
  if (id == null) return;
  const p = mgCur(), u = p?.units.find((x) => String(x.id) === String(id)), btn = $(`[data-mk-peek="${CSS.escape(String(id))}"]`); if (!u || !p.w) return;
  const wrap = $("#mg-stage .mg-tr .mg-imgwrap");
  let seen = false;
  if (wrap) {
    const r = mkRegion(p, u, 0.05), el = document.createElement("div");
    el.className = "mk-peek"; el.innerHTML = `<img alt="" src="${esc(mgUrl("src", p))}">`;
    el.style.left = (r[0] / r[4] * 100) + "%"; el.style.top = (r[1] / r[5] * 100) + "%";
    el.style.width = ((r[2] - r[0]) / r[4] * 100) + "%"; el.style.height = ((r[3] - r[1]) / r[5] * 100) + "%";
    wrap.appendChild(el); mkCropFit(el, r); el.style.aspectRatio = "";
    MK.peekEl = el;
    const b = el.getBoundingClientRect(), cx = (b.left + b.right) / 2, cy = (b.top + b.bottom) / 2;
    seen = b.width > 4 && b.height > 4 && cx > 0 && cx < innerWidth && cy > 0 && cy < innerHeight && !!document.elementFromPoint(cx, cy)?.closest?.(".mg-imgwrap");
  }
  if (!seen && btn) {
    const card = document.createElement("div"), k = btn.getBoundingClientRect();
    card.className = "mk-peek-card"; card.innerHTML = `<div class="mk-lab">${esc(mkT("rv.orig"))}</div>${mkCrop("src", p, u)}`;
    document.body.appendChild(card);
    const crop = card.querySelector("[data-crop]"); if (crop) mkCropFit(crop, crop.dataset.crop.split(",").map(Number));
    const c = card.getBoundingClientRect(), above = k.top - c.height - 8;
    card.style.left = Math.max(8, Math.min(k.left, innerWidth - c.width - 8)) + "px";
    card.style.top = (above >= 8 ? above : Math.min(k.bottom + 8, innerHeight - c.height - 8)) + "px";
    MK.peekCard = card;
  }
  btn?.classList.add("down");
}

// ---------------------------------------------------------------- the panel
function mkItem(x, kind) {
  const { p, u, m } = x, key = esc(p.name) + "|" + esc(String(u.id)), a = mkAnswer(m);
  const where = `<div class="mk-where">${esc(mkT("pg", { p: mkPageNo(p) }))} · ${esc(mkT("line", { id: u.id }))} ${mkChip(m)}<button type="button" class="link" data-mk-go="${key}">${esc(mkT("go"))}</button></div>`;
  const note = m.note ? `<div><span class="mk-lab">${esc(mkT("mine"))}</span><span class="mk-txt">${esc(m.note)}</span></div>` : "";
  const ans = a ? `<div><span class="mk-lab">${esc(a.lab)}</span><span class="mk-txt">${esc(a.text)}</span></div>` : "";
  const lines = `<div class="mk-lines"><span lang="${esc(mgSrc())}">${esc(u.src || "")}</span> → <span lang="${esc(mgDst())}">${esc(u.tr || "")}</span></div>`;
  if (kind === "waiting") return `<div class="mk-item">${where}${lines}${note}</div>`;
  const pair = kind === "done" ? `<div class="mk-pair"><figure><figcaption>${esc(mkT("rv.orig"))}</figcaption>${mkCrop("src", p, u)}</figure><figure><figcaption>${esc(mkT("rv.new"))}</figcaption>${mkCrop("out", p, u)}</figure></div>` : "";
  const keep = kind !== "done" || m.undone ? "" : m.kept ? `<span class="mk-chip fin">${esc(mkT("rv.kept"))}</span>` : `<button type="button" class="primary sm" data-mk-keep="${key}">✓ ${esc(mkT("rv.keep"))}</button>`;
  return `<div class="mk-item mk-rec${m.kept ? " kept" : ""}">${where}${pair}${lines}${note}${ans}
    <div class="mk-acts">${keep}<button type="button" class="ghost sm" data-mk-again2="${key}">${esc(mkT("again"))}</button>
      ${mkCanUndo(m) ? `<button type="button" class="ghost sm" data-mk-undo2="${key}" title="${esc(mkT("undoTitle"))}">${esc(mkT("undo"))}</button>` : ""}
      <button type="button" class="link" data-mk-remove2="${key}">${esc(mkT("remove"))}</button></div></div>`;
}
function mkPanelRender() {
  const pop = $("#mk-pop"); if (!pop || !MG.job) return;
  const w = mkEach("waiting"), d = mkEach("done"), a = mkEach("answered"), ag = mkAgentState();
  const byPage = MG.job.pages.map((p) => { const n = w.filter((x) => x.p === p).length;
    return n ? `<li><b>${esc(mkT("pg", { p: mkPageNo(p) }))}</b><span>${esc(n === p.units.length && n > 1 ? mkT("pg.all", { n }) : mkTn("pg.n", n))}</span><button type="button" class="link" data-mk-page="${esc(p.name)}">${esc(mkT("goPage"))}</button></li>` : ""; }).join("");
  const sec = (key, list) => `<section class="mk-sec"><h4><span class="mk-chip ${key === "waiting" ? "" : key === "done" ? "fin" : "ans"}">${esc(mkT("sec." + key))}</span> ${list.length}${key === "done" && list.some((x) => !x.m.kept && !x.m.undone) ? `<button type="button" class="link" data-mk-keep-all>${esc(mkT("rv.keepAll"))}</button>` : ""}</h4>${list.length ? list.map((x) => mkItem(x, key)).join("") : `<div class="mk-empty">${esc(mkT("none"))}</div>`}</section>`;
  const keepScroll = pop.querySelector(".mk-pop-body")?.scrollTop || 0;
  pop.innerHTML = `<div class="mk-pop-head"><b id="mk-pop-title" tabindex="-1">${esc(mkT("panel.title"))}</b><button type="button" class="ghost sm" data-mk-close aria-label="${esc(mkT("close"))}">✕</button></div>
    <div class="mk-pop-body">
      <div class="mk-conn"><span class="mk-dot${ag.live ? " on" : ""}" aria-hidden="true"></span>${esc(mkT(ag.connected ? "conn.on" : "conn.off"))}${ag.connected ? "" : ` · <button type="button" class="link" data-mk-how>${esc(mkT("conn.how"))}</button>`}</div>
      ${ag.connected ? "" : `<div class="mk-off">${esc(mkT("btn.off"))}</div>`}
      ${w.length ? `<div><div class="mk-lab">${esc(mkT("panel.marked"))}</div><ul class="mk-pages">${byPage}</ul></div>
      <div class="mk-copy"><button type="button" class="primary sm" data-mk-copy>${esc(mkT("copy"))}</button><code id="mk-req">${esc(mkT("request", { id: MG.job.id }))}</code><div class="hint">${esc(mkT("copy.hint"))}</div></div>` : ""}
      ${sec("waiting", w)}${sec("done", d)}${sec("answered", a)}
      ${d.length + a.length ? `<div class="mk-foot"><button type="button" class="link" data-mk-clear>${esc(mkT("clear"))}</button></div>` : ""}</div>`;
  pop.querySelectorAll("[data-crop]").forEach((el) => mkCropFit(el, el.dataset.crop.split(",").map(Number)));
  const body = pop.querySelector(".mk-pop-body"); if (body) body.scrollTop = keepScroll;
}
function mkPanel(open) {
  mkWire();
  let pop = $("#mk-pop"), scrim = $("#mk-scrim");
  if (!pop) {
    scrim = document.createElement("div"); scrim.id = "mk-scrim"; scrim.className = "mk-scrim"; scrim.hidden = true;
    pop = document.createElement("div"); pop.id = "mk-pop"; pop.className = "mk-pop"; pop.hidden = true;
    pop.setAttribute("role", "dialog"); pop.setAttribute("aria-labelledby", "mk-pop-title");
    document.body.append(scrim, pop);
    scrim.addEventListener("click", () => mkPanel(false));
    pop.addEventListener("click", mkPanelClick);
  }
  open = !!open && !!MG.job && !!MK.set;
  if (open === MK.panel) return;
  MK.panel = open; pop.hidden = scrim.hidden = !open;
  if (open) {
    mkFlush();
    mkPanelRender();
    pop.querySelector("#mk-pop-title")?.focus({ preventScroll: true });
    if (mkUnseen()) mkDo([{ op: "seen" }]);   // the results were looked at: the button's ✓ has done its work
  } else { pop.innerHTML = ""; $("#mk-agent")?.focus({ preventScroll: true }); }
  MK.lastTop = ""; mkTop();
}
const mkSplit = (s) => { const i = s.lastIndexOf("|"); return [s.slice(0, i), s.slice(i + 1)]; };
function mkPanelClick(e) {
  const q = (s) => e.target.closest?.(s);
  let b;
  if (q("[data-mk-close]")) { mkPanel(false); return; }
  if ((b = q("[data-mk-go]"))) { mkGo(...mkSplit(b.dataset.mkGo)); return; }
  if ((b = q("[data-mk-page]"))) { mkGo(b.dataset.mkPage, null); return; }
  if (q("[data-mk-how]")) { mkPanel(false); mkHow(); return; }
  if (q("[data-mk-copy]")) { mkCopy(); return; }
  if ((b = q("[data-mk-keep]"))) { const [page, id] = mkSplit(b.dataset.mkKeep); mkDo([{ op: "keep", page, line: Number(id) }]); return; }
  if (q("[data-mk-keep-all]")) { mkDo([{ op: "keep_all" }]); return; }
  if ((b = q("[data-mk-again2]"))) { const [page, id] = mkSplit(b.dataset.mkAgain2); mkDo([{ op: "set", page, line: Number(id), note: "" }]).then(() => mkGo(page, id, true)); return; }
  if ((b = q("[data-mk-remove2]"))) { const [page, id] = mkSplit(b.dataset.mkRemove2); mkDo([{ op: "remove", page, line: Number(id) }]); return; }
  if ((b = q("[data-mk-undo2]"))) { mkUndo(...mkSplit(b.dataset.mkUndo2)); return; }
  if (q("[data-mk-clear]")) { mkDo([{ op: "clear_finished" }]); }
}
async function mkCopy() {
  const text = mkT("request", { id: MG.job.id });
  try { await navigator.clipboard.writeText(text); toast(tLater(mkT, "copied"), false, 5000); }
  catch (e) {
    const code = $("#mk-req"), sel = getSelection();
    if (code && sel) { const r = document.createRange(); r.selectNodeContents(code); sel.removeAllRanges(); sel.addRange(r); }
    toast(tLater(mkT, "copyFail"), true, 6000);
  }
}
// "Agent connection": the place where an agent is connected (the cloud: the agent box; the local app: Settings)
function mkHow() {
  if (typeof window.agentConnectOpen === "function") { window.agentConnectOpen(); return; }
  const b = $("#agent-btn");
  if (b && !b.hidden) b.click(); else if (typeof settingsOpen === "function") settingsOpen();
}
/** Go to a line: ✎ Edit mode at its page (Edit mode's own question first when this page has changes not applied), the
 * line chosen (its box and its row in sight; a phone: its card), the row marked for a moment (note = its comment box). */
function mkGo(page, id, note = false) {
  if (!MG.job) return;
  const i = MG.job.pages.findIndex((p) => p.name === page); if (i < 0) return;
  const ed = typeof ED !== "undefined" && ED.open;
  if (i !== MG.page) {
    if (!mgLeave(() => mkGo(page, id, note))) return;
    MG.page = i;
  }
  if (matchMedia("(max-width: 520px)").matches || id == null) mkPanel(false);
  mgRender();
  if (!ed && typeof edOpen === "function") edOpen({ keepFocus: true });
  if (id == null) { if (!ed) window.mgToViewer?.(); return; }
  if (typeof edPick === "function") edPick(Number(id), { open: true });
  const row = lnRows().find((r) => r.dataset.u === String(id)); if (!row) return;
  row.classList.remove("mk-flash"); void row.offsetWidth; row.classList.add("mk-flash");
  if (typeof edPhone === "function" && edPhone()) return;   // (a phone: the line's card has it)
  const ta = note ? row.querySelector("textarea[data-mknote]") : null;
  if (ta) ta.focus({ preventScroll: true }); else lnFocusRow(row);
}
async function mkUndo(page, id) {
  if (MK.undoing) return;   // (a double click: one undo)
  MK.undoing = true;
  try { await mkUndoRun(page, id); } finally { MK.undoing = false; }
}
async function mkUndoRun(page, id) {
  const store = mkStore(), pid = MK.id;
  const run = (force) => store.undoLine(pid, page, Number(id), force);
  try {
    try { await run(false); }
    catch (e) {
      if ((e.body?.code || e.code) !== "changed_since") throw e;
      if (!confirm(mkT("undoAsk", { id }))) return;
      await run(true);
    }
    toast(tLater(mkT, "undoDone", { id }), false, 5000);
    if (MG.job?.id === pid) { await mgLoad(); mgOpen(pid, true); mkLoad(pid); }
  } catch (e) {
    if (e.stale) return;
    const code = e.body?.code || e.code;
    // (look_not_kept: the line's own lettering before was too large to keep in the mark; the page's history has it)
    toast(() => (code === "no_undo" || code === "look_not_kept" ? mkT("undoNo") : code === "busy" ? mkT("app.busy") : e.message), true, 8000);
  }
}

// ---------------------------------------------------------------- "Redo with this app"
function mkAppList() {
  // the waiting marks this app can take, by page; a page another doer translates (window.whoOfPage: "agent" / "me") is left out
  const pages = [], other = [];
  for (const p of MG.job?.pages || []) {
    const n = (p.units || []).filter((u) => { const m = mkOf(p.name, u.id); return m && m.state === "waiting" && !m.queued; }).length;
    if (!n) continue;
    const who = typeof window.whoOfPage === "function" ? window.whoOfPage(MG.job.id, p.name) : "app";
    if (who && who !== "app") other.push(p); else pages.push({ p, n });
  }
  return { pages, other, n: pages.reduce((a, x) => a + x.n, 0) };
}
function mkAppAsk() {
  mkWire(); mkFlush();
  const L = mkAppList();
  if (L.other.length) {
    toast(tLater(mkT, "app.who", { p: L.other.map(mkPageNo).join(", ") }), true, 9000);
    try { window.whoChangeAsk?.(MG.job.id, L.other.map((p) => p.name), "app"); } catch (e) { /* (the who map is not there) */ }
  }
  if (!L.n) { if (!L.other.length) toast(tLater(mkT, "app.none"), true); return; }
  if (MG.dirty.size) { toast(tLater(mkT, "app.unsaved", { pages: kpNums(MG.dirty) }), true, 8000); return; }
  let dlg = $("#mk-dlg");
  if (!dlg) {
    dlg = document.createElement("div"); dlg.id = "mk-dlg"; dlg.className = "mk-dlg";
    document.body.appendChild(dlg);
    dlg.addEventListener("click", (e) => { if (e.target === dlg || e.target.closest("[data-mk-cancel]")) mkAppClose(); else if (e.target.closest("[data-mk-app-go]")) mkAppGo(); });
  }
  dlg.innerHTML = `<div class="mk-dlg-box" role="dialog" aria-modal="true" aria-labelledby="mk-dlg-title"><h3 id="mk-dlg-title" tabindex="-1">⚙ ${esc(mkT("appdlg.title"))}</h3>
    <p>${esc(mkTn("appdlg.body", L.n))}</p><div class="mk-callout">${esc(mkT("appdlg.limit"))}</div>
    <div class="mk-acts"><button type="button" class="primary" data-mk-app-go>${esc(mkTn("appdlg.go", L.n))}</button><button type="button" class="ghost" data-mk-cancel>${esc(mkT("cancel"))}</button></div></div>`;
  dlg.hidden = false; MK.dlg = true;
  dlg.querySelector("[data-mk-app-go]").focus({ preventScroll: true });
}
function mkAppClose() { const d = $("#mk-dlg"); if (d) { d.hidden = true; d.innerHTML = ""; } if (MK.dlg) { MK.dlg = false; $("#mk-app")?.focus({ preventScroll: true }); } }
async function mkAppGo() {
  const L = mkAppList(), pid = MK.id, go = $("#mk-dlg [data-mk-app-go]");
  if (!L.n || !pid) { mkAppClose(); return; }
  if (go) go.disabled = true;
  try {
    await MK.chain;
    const r = await mkStore().redoApp(pid, L.pages.map((x) => x.p.name));
    mkAppClose();
    const n = Number(r?.queued) || 0;
    if (n) toast(tLater(mkTn, "app.started", n), false, 6000); else toast(tLater(mkT, "app.none"), true, 6000);
    if (MG.job?.id === pid) { await mkLoad(pid); await mgLoad(); mgOpen(pid, true); }
  } catch (e) {
    mkAppClose();
    if (!e.stale && !e.cancelled) toast(() => ((e.body?.code || e.code) === "busy" ? mkT("app.busy") : e.message), true, 8000);   // (cancelled: the price was not accepted)
  }
}

// ---------------------------------------------------------------- wiring (once)
function mkWire() {
  if (MK.wired) return;
  const box = $("#mg-units"); if (!box) return;
  MK.wired = true;
  box.addEventListener("change", (e) => {
    const tick = e.target.closest?.("input[data-mk]");
    if (tick) {
      const p = mgCur(), id = tick.dataset.mk; if (!p || !MK.set) { tick.checked = false; return; }
      if (tick.checked) { MK.focus = { job: MG.job.id, page: p.name, id, s: 0, e: 0 }; mkDo([{ op: "set", page: p.name, line: Number(id), note: "" }]); }
      else { MK.drafts.delete(mkKey(p.name, id)); MK.focus = null; mkDo([{ op: "clear", page: p.name, line: Number(id) }]); }
      return;
    }
    const ta = e.target.closest?.("textarea[data-mknote]");
    if (ta && mgCur()) mkNoteSave(mgCur().name, ta.dataset.mknote, true);
  });
  box.addEventListener("input", (e) => {
    const ta = e.target.closest?.("textarea[data-mknote]"); if (!ta || !mgCur()) return;
    e.stopPropagation();
    MK.drafts.set(mkKey(mgCur().name, ta.dataset.mknote), ta.value);
    MK.focus = { job: MG.job.id, page: mgCur().name, id: ta.dataset.mknote, s: ta.selectionStart, e: ta.selectionEnd };
    mkNoteSave(mgCur().name, ta.dataset.mknote);
  });
  box.addEventListener("focusin", (e) => { const ta = e.target.closest?.("textarea[data-mknote]"); if (ta && mgCur()) MK.focus = { job: MG.job.id, page: mgCur().name, id: ta.dataset.mknote, s: ta.selectionStart, e: ta.selectionEnd }; });
  box.addEventListener("focusout", (e) => { if (e.target.closest?.("textarea[data-mknote]") && e.target.isConnected) MK.focus = null; });
  // keys typed in a comment are the comment's: the table's own keys (↑ ↓ Enter) do not act on them; Esc goes back to the row
  box.addEventListener("keydown", (e) => {
    const ta = e.target.closest?.("textarea[data-mknote]");
    if (ta && e.key !== "Escape") { e.stopPropagation(); return; }
    const pk = e.target.closest?.("[data-mk-peek]");
    if (pk && (e.key === " " || e.key === "Enter")) { e.preventDefault(); e.stopPropagation(); if (!e.repeat) mkPeek(pk.dataset.mkPeek); }
  }, true);
  box.addEventListener("keyup", (e) => { if (e.target.closest?.("[data-mk-peek]") && (e.key === " " || e.key === "Enter")) { e.preventDefault(); mkPeek(null); } });
  box.addEventListener("pointerdown", (e) => { const pk = e.target.closest?.("[data-mk-peek]"); if (pk && e.button === 0) { try { pk.setPointerCapture(e.pointerId); } catch (err) { /* no capture */ } mkPeek(pk.dataset.mkPeek); } });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) box.addEventListener(ev, (e) => { if ((MK.peekEl || MK.peekCard) && e.target.closest?.("[data-mk-peek]")) mkPeek(null); });
  box.addEventListener("focusout", (e) => { if ((MK.peekEl || MK.peekCard) && e.target.closest?.("[data-mk-peek]")) mkPeek(null); });
  box.addEventListener("click", (e) => {
    const p = mgCur(); if (!p) return;
    let b;
    if ((b = e.target.closest?.("[data-mk-again]"))) { const id = b.dataset.mkAgain; MK.focus = { job: MG.job.id, page: p.name, id, s: 0, e: 0 }; mkDo([{ op: "set", page: p.name, line: Number(id), note: "" }]); }
    else if ((b = e.target.closest?.("[data-mk-remove]"))) mkDo([{ op: "remove", page: p.name, line: Number(b.dataset.mkRemove) }]);
    else if ((b = e.target.closest?.("[data-mk-undo]"))) mkUndo(p.name, b.dataset.mkUndo);
  });
  // the page comment sits above the table
  document.addEventListener("input", (e) => {
    const ta = e.target.closest?.("textarea[data-mkpage]"); if (!ta || !mgCur()) return;
    MK.drafts.set(mkKey(mgCur().name, "page"), ta.value); mkNoteSave(mgCur().name, "page");
  });
  document.addEventListener("change", (e) => { if (e.target.closest?.("textarea[data-mkpage]") && mgCur()) mkNoteSave(mgCur().name, "page", true); });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (MK.dlg) { e.preventDefault(); e.stopPropagation(); mkAppClose(); }
    else if (MK.panel && !e.defaultPrevented) { e.preventDefault(); mkPanel(false); }
  });
  window.addEventListener("pagehide", mkFlush);
  // the buttons belong to ✎ Edit mode of the open project: they go when it closes or the project's view goes
  const v = $("#mg-viewer");
  if (v) new MutationObserver(() => {
    const on = !v.hidden && v.classList.contains("ed-open"); if (on === MK.edOn) return;
    MK.edOn = on; MK.lastTop = ""; if (!on && MK.panel) mkPanel(false); mkTop();
  }).observe(v, { attributes: true, attributeFilter: ["hidden", "class"] });
  try { window.AgentPresence?.on(() => { MK.lastTop = ""; mkTop(); if (MK.panel) mkPanelRender(); }); } catch (e) { /* no presence: the dot stays grey */ }
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mkWire); else mkWire();

// ---------------------------------------------------------------- for the agent's side of this tab (the cloud)
/** window.marks.agentChanged(page, lineIds, {projectId, before, after}): an agent task of this tab changed these lines;
    their marks are done (the cloud: the store of this browser keeps them; the local app's server does it itself). */
window.marks = {
  async agentChanged(page, lineIds, opts = {}) {
    const id = opts.projectId || MG.job?.id, store = mkStore();
    if (!id || typeof store.agentChanged !== "function") return [];
    try {
      const done = await store.agentChanged(id, page, lineIds, opts);
      if (done?.length && id === MK.id) mkLoad(id);
      return done || [];
    } catch (e) { return []; }
  },
  count: () => mkCount(),
};

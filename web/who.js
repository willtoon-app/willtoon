// SPDX-License-Identifier: AGPL-3.0-only
// Comic translation app: who translates a project's pages (the server: transapp/who.py, docs/CONTRACT.md).
// - The start choice in the new-project form: ⚙ This app · 🤖 My AI agent · ✍ Me · ▦ Mix, its hint, the 🤖 choice dimmed
//   while no agent was ever seen, and the style note box. newproject.js sends whoFormOptions() with the options and asks
//   whoGoLabel() for the ▶ button's words; the default is ⚙ Settings › New projects "Who translates new projects".
// - The open project (projects.js mgRenderHead calls whoRender): its waiting lines (🤖 n of m lines, ✍ n of m filled,
//   ▦ choose), Copy the request, the page grid (Mix's "Start translating", later changes of pages that still wait) and
//   the project's style note.
// - The list cover's badge (whoBadge, in projects.js mgStatusLine) and the Settings row (whoSetRender / whoSetValue).
// - The agent's state for every part of the page: whoAgentState(projectId) -> {state: "off" | "ready" | "connected"},
//   also as AgentPresence.state(projectId) (the top bar's "My AI Agent" button reads it). It comes from the one
//   AgentPresence (web/agent_presence.js): off = never seen, ready = seen but not in the last 10 minutes,
//   connected = seen in the last 10 minutes. The 🤖 choices are offered when the state is not off (the same rule in
//   the hosted page, whose AgentPresence answers from its relay links).
// Finish the rest with this app: a button in the 🤖 waiting line (a confirm with the counts), POST finish.
// Loaded after projects.js and newproject.js; the page works without this file (every project is then this app's).
"use strict";
const WHO = { pick: "", touched: false, sub: null, cache: {}, draft: null, last: -1, kbAt: 0, saving: false,
  gridOpen: false, noteOpen: false, noteDirty: "", noteText: "", lang: "" };
const WHO_KINDS = ["app", "agent", "me"];
const WHO_ICO = { app: "⚙", agent: "🤖", me: "✍", mix: "▦" };
const WHO_GO = { agent: "who.goAgent", me: "who.goMe", mix: "who.goMix" };
const WHO_NOTE_MAX = 2000;            // characters of a style note (transapp/who.py STYLE_MAX)
const whoFeat = () => APP.info?.features?.who || null;
const whoOn = () => !!whoFeat() && (!inCloud() || typeof window.cloudWho === "function");
const whoModes = () => (Array.isArray(whoFeat()?.modes) ? whoFeat().modes.filter((m) => Object.hasOwn(WHO_ICO, m)) : []);
const whoNoteOn = () => whoOn() && whoFeat().style_note !== false;
const whoFinishOn = () => whoOn() && whoFeat().finish_rest !== false;
// may a project's pages wait for words (the server's who.waits_for_words)? Only then the grid is offered
const whoWaits = (j) => { const w = j?.options?.who; return (!!w && w !== "app") || Object.values(j?.who_pages || {}).some((k) => k === "agent" || k === "me"); };

// ---------------------------------------------------------------- the agent's state (the one AgentPresence)
// off / ready / connected = web/agent_presence.js state(projectId) (never seen / not in the last 10 minutes / in them),
// with get(projectId).lastSeen for the words; without AgentPresence (the page works without it) the agent is off
function whoAgentState(projectId = null) {
  const P = window.AgentPresence, id = projectId == null ? null : String(projectId);
  try {
    if (P && typeof P.state === "function") {
      const s = P.state(id);
      if (s === "off" || s === "ready" || s === "connected") return { state: s, lastSeen: s === "off" ? 0 : Number(P.get(id)?.lastSeen) || 0 };
    }
  } catch (e) { /* no answer: off */ }
  return { state: "off", lastSeen: 0 };
}
window.whoAgentState = whoAgentState;
const whoAgentOk = (id) => whoAgentState(id).state !== "off";
// redraw what depends on the agent when the answer may have changed (AgentPresence.on also ticks every 30 s)
function whoSub() {
  if (WHO.sub || typeof window.AgentPresence?.on !== "function") return;
  WHO.sub = window.AgentPresence.on(() => { whoFormRedraw(); whoAgentSetRender(); if (typeof MG !== "undefined" && MG.job) whoRender(); });
}
// the form with the ▶ button's words (newproject.js mgFormTexts, once the form has its languages; it calls whoFormTexts)
function whoFormRedraw() {
  if (typeof mgFormTexts === "function" && $("#mg-src")?.options.length) mgFormTexts(); else whoFormTexts();
}

// ---------------------------------------------------------------- the new-project form
function whoFormBox() {
  const box = $("#who-form");
  if (!box) return null;
  const on = whoOn() && whoModes().length > 1;
  box.hidden = !on;
  if (!on) return null;
  if (box.dataset.built !== "1") {
    box.dataset.built = "1";
    box.innerHTML = `<fieldset class="who-pick"><legend id="who-legend"></legend>
      <div class="who-opts" role="radiogroup" aria-labelledby="who-legend" aria-describedby="who-hint">${whoModes().map((m) => `<label class="who-opt" data-who="${m}"><input type="radio" name="who-pick" value="${m}"><span class="who-ico" aria-hidden="true">${WHO_ICO[m]}</span><span class="who-name"></span></label>`).join("")}</div>
      <p class="mg-hint who-hint" id="who-hint"></p><p class="mg-hint who-usual" id="who-usual" hidden></p></fieldset>
      <div class="who-note-part" id="who-note-part"><label for="who-note" id="who-note-label"></label>
        <textarea id="who-note" rows="2" maxlength="${WHO_NOTE_MAX}" aria-describedby="who-note-room who-note-goes"></textarea>
        <small class="hint who-room" id="who-note-room" hidden></small><p class="mg-hint who-hint" id="who-note-goes"></p></div>`;
    box.querySelectorAll('input[name="who-pick"]').forEach((r) => {
      // a dimmed choice stays focusable (its tooltip says why) but cannot be taken: mouse, touch and arrow keys alike
      r.addEventListener("click", (e) => { if (r.getAttribute("aria-disabled") === "true") { e.preventDefault(); toast(tLater(t, "who.dimAgent"), true, 6000); } });
      r.addEventListener("change", () => {
        if (r.getAttribute("aria-disabled") === "true") { whoFormTexts(); return; }
        WHO.pick = r.value; WHO.touched = true;
        whoFormRedraw();   // (the ▶ button's words follow)
      });
    });
    const ta = $("#who-note");
    ta.addEventListener("input", () => whoRoom(ta, $("#who-note-room")));
  }
  return box;
}
// the default: ⚙ Settings › New projects; "My AI agent" there while no agent was ever seen = ⚙ with a note
function whoDefault() {
  const usual = APP.settings?.form?.who;
  if (usual === "agent" && !whoAgentOk(null)) return "app";
  return whoModes().includes(usual) ? usual : "app";
}
function whoRoom(ta, out) {
  const n = ta.value.length;
  out.hidden = n < WHO_NOTE_MAX * 0.8;   // (said only near the end)
  out.textContent = t("who.noteRoom", { n, max: WHO_NOTE_MAX });
}
// the form's words and marks; newproject.js mgFormTexts calls it (also after a language switch and after Settings were saved)
function whoFormTexts() {
  const box = whoFormBox();
  if (!box) return;
  whoSub();
  if (!WHO.touched || !whoModes().includes(WHO.pick)) WHO.pick = whoDefault();
  const ok = whoAgentOk(null);
  $("#who-legend").textContent = t("who.legend");
  box.querySelectorAll(".who-opt").forEach((l) => {
    const m = l.dataset.who, inp = l.querySelector("input"), dim = m === "agent" && !ok;
    l.querySelector(".who-name").textContent = t("who." + m);
    l.classList.toggle("dim", dim);
    l.title = dim ? t("who.dimAgent") : t("who.hint." + m);
    if (dim) inp.setAttribute("aria-disabled", "true"); else inp.removeAttribute("aria-disabled");
    inp.checked = m === WHO.pick;
    l.classList.toggle("on", inp.checked);
  });
  $("#who-hint").textContent = t("who.hint." + WHO.pick);
  const usual = $("#who-usual");
  usual.hidden = !(APP.settings?.form?.who === "agent" && !ok && WHO.pick !== "agent");
  usual.textContent = t("who.usualAgent");
  $("#who-note-part").hidden = !whoNoteOn();
  $("#who-note-label").textContent = t("who.noteLabel");
  $("#who-note").placeholder = t("who.notePh");
  $("#who-note-goes").textContent = t("who.noteGoes");
  whoRoom($("#who-note"), $("#who-note-room"));
}
window.whoFormTexts = whoFormTexts;
// what the form adds to a new project's options: who always (a ⚙ choice must win over a Settings default of 🤖),
// the note only when written
window.whoFormOptions = () => {
  if (!whoFormBox()) return {};
  const o = { who: whoModes().includes(WHO.pick) ? WHO.pick : "app" };
  const note = whoNoteOn() ? $("#who-note").value.trim() : "";
  if (note) o.style_note = note.slice(0, WHO_NOTE_MAX);
  return o;
};
// the ▶ button's words for a choice other than ⚙ ("" = newproject.js keeps its own "Translate KO → EN")
window.whoGoLabel = () => (whoFormBox() && WHO_GO[WHO.pick] ? t(WHO_GO[WHO.pick]) : "");
// after a start: the next project begins from the default again, without the last note
window.whoFormReset = () => {
  WHO.touched = false;
  const ta = $("#who-note"); if (ta) ta.value = "";
  whoFormTexts();
};

// ---------------------------------------------------------------- the open project
// the server's answer to who / finish / style_note: locally the routes, hosted the sealed task (cloud.js cloudWho)
function whoSend(id, act, body) {
  if (inCloud()) return window.cloudWho(id, act, body);
  return postJSON(`/api/projects/${encodeURIComponent(id)}/${act}`, body);
}
// a part of the box drawn again only when its markup changed (the keyboard keeps its place)
function whoPart(el, html, wire) {
  if (!el || WHO.cache[el.id] === html) return false;
  WHO.cache[el.id] = html;
  const f = document.activeElement, key = el.contains(f) ? f.getAttribute("data-who-key") : null;
  el.innerHTML = html;
  if (html && wire) wire(el);
  if (key) el.querySelector(`[data-who-key="${CSS.escape(key)}"]`)?.focus({ preventScroll: true });
  return true;
}
function whoRender() {
  const box = $("#who-box"), j = typeof MG !== "undefined" ? MG.job : null;
  if (!box) return;
  if (!j || !whoOn()) { box.hidden = true; if (box.innerHTML) { box.innerHTML = ""; delete box.dataset.for; WHO.cache = {}; } return; }
  whoSub();
  if (box.dataset.for !== j.id) {   // another project: its own parts, its own draft
    box.dataset.for = j.id; WHO.cache = {}; WHO.draft = null; WHO.last = -1; WHO.gridOpen = false; WHO.noteOpen = false;
    WHO.noteDirty = ""; WHO.noteText = "";
    box.innerHTML = '<div class="who-wait" id="who-wait"></div><div class="who-grid-part" id="who-grid-part"></div><div class="who-note-edit" id="who-note-edit"></div>';
  }
  // the folds as they are now (read from the page, not from their toggle events, which come a moment after a click):
  // a part drawn again opens as its fold was
  const gb = $("#who-grid-box"), nb = $("#who-note-box");
  if (gb) WHO.gridOpen = gb.open;
  if (nb) WHO.noteOpen = nb.open;
  const wait = whoWaitHtml(j), grid = whoGridHtml(j), note = whoNoteHtml(j);
  whoPart($("#who-wait"), wait, whoWireWait);
  whoPart($("#who-grid-part"), grid, whoWireGrid);
  whoPart($("#who-note-edit"), note, whoWireNote);
  whoGridSync();
  whoNoteSync(j);
  box.hidden = !(wait || grid || note);
}
window.whoRender = whoRender;

// ---- the waiting lines (state "awaiting"; the counts are job.json "awaiting", transapp/who.py summary)
function whoWaitHtml(j) {
  const aw = j.awaiting;
  if (j.state !== "awaiting" || !aw || typeof aw !== "object") return "";
  const n = (v) => Math.max(0, Number(v) || 0), rows = [];
  if (n(aw.choose)) rows.push(`<p class="who-line who-l-choose">${esc(t("who.waitChoose"))}</p>`);
  const a = aw.agent || {}, m = aw.me || {};
  if (n(a.pages_done) < n(a.pages)) {
    // n of m = translated AND lettered (decision c)
    rows.push(`<p class="who-line who-l-agent"><span>${esc(t("who.waitAgent", { done: n(a.lettered), n: n(a.lines) }))}</span>
      <button type="button" class="ghost sm" data-who-key="copy" data-who-act="copy" title="${esc(t("who.copyTitle"))}">${esc(t("who.copy"))}</button>${whoFinishOn()
        ? `<button type="button" class="ghost sm" data-who-key="finish" data-who-act="finish" title="${esc(t("who.finishTitle"))}">${esc(t("who.finish"))}</button>` : ""}</p>`);
    if (whoAgentState(j.id).state !== "connected") rows.push(`<p class="mg-hint who-gone">${esc(t("who.agentGone"))}</p>`);
    // on the hosted site: the agent works through this open tab: keep it open, or why it cannot reach the project
    // (web/who_cloud.js)
    const cn = inCloud() && typeof window.whoCloudNote === "function" ? window.whoCloudNote(j) : "";
    if (cn) rows.push(`<p class="mg-hint who-cloud-note">${esc(cn)}</p>`);
  }
  if (n(m.pages_done) < n(m.pages)) rows.push(`<p class="who-line who-l-me">${esc(t("who.waitMe", { done: n(m.filled), n: n(m.lines) }))}</p>`);
  return rows.join("");
}
function whoWireWait(el) {
  el.querySelector('[data-who-act="copy"]')?.addEventListener("click", whoCopy);
  el.querySelector('[data-who-act="finish"]')?.addEventListener("click", whoFinish);
}
// ---- Finish the rest with this app (the agent stopped halfway; transapp/who.py finish): every 🤖 page that still waits
// goes to this app's model (its filled lines stay, the empty ones are translated), and filled lines still waiting for the
// agent's lettering get this app's lettering. ✍ pages stay yours. The counts come from the pages' "lines".
function whoFinishCounts(j) {
  const c = { empty: 0, pages: 0, waiting: 0 };
  for (const p of j.pages || []) {
    if (p.who !== "agent" || !p.lines || p.hidden) continue;   // (as the server's plan: shown pages only)
    const of = Math.max(0, Number(p.lines.of) || 0), filled = Math.min(of, Math.max(0, Number(p.lines.filled) || 0));
    const lettered = Math.min(filled, Math.max(0, Number(p.lines.lettered) || 0));
    if (of > filled) { c.empty += of - filled; c.pages++; }
    c.waiting += filled - lettered;
  }
  return c;
}
async function whoFinish() {
  const j = MG.job; if (!j || WHO.saving) return;
  const c = whoFinishCounts(j), v = { empty: tn("who.nEmpty", c.empty), pages: tn("who.nPages", c.pages), waiting: tn("who.nWaiting", c.waiting) };
  let ask = t(c.empty && c.waiting ? "who.finishAskBoth" : c.empty ? "who.finishAskEmpty" : c.waiting ? "who.finishAskLetter" : "who.finishAsk", v);
  if (!confirm(ask)) return;
  WHO.saving = true;
  try {
    await whoSend(j.id, "finish", {});
    toast(tLater(t, "who.finishing"), false, 6000);
    WHO.draft = null;
    // the list again, then this project again - unless the person opened another one meanwhile (the newest open owns
    // the screen: a re-open after it would replace their choice)
    const gen0 = mgOpenGen;
    await mgLoad(); if (mgOpenGen === gen0 && MG.job?.id === j.id) await mgOpen(j.id, true);
  } catch (e) { if (!e.stale) toast(() => (inCloud() && typeof cryptText === "function" ? cryptText(e) : e.message), true, 9000); }
  finally { WHO.saving = false; whoGridSync(); }
}
// "Copy the request": a short sentence for the person to paste to their agent (the agent's own prompt is the MCP's)
async function whoCopy() {
  const j = MG.job; if (!j) return;
  const text = t("who.copyText", { name: mgName(j), id: j.id });
  try { await navigator.clipboard.writeText(text); toast(tLater(t, "who.copied")); }
  catch (e) { toast(tLater(t, "who.copyFail", { text }), false, 12000); }   // (no clipboard here: the words to copy by hand)
}

// ---- the page grid: one tile per page, its mark ⚙ / 🤖 / ✍ (✓ = translated by this app: locked)
const whoLocked = (p) => p.who === "app" && !!p.done;
function whoGridHtml(j) {
  if (!whoWaits(j) || !j.pages.length || mgJobActive(j)) return "";
  const choose = j.pages.some((p) => p.who === "choose");
  const tiles = j.pages.map((p, i) => {
    const base = WHO_KINDS.includes(p.who) || p.who === "choose" ? p.who : "app", lock = whoLocked(p);
    return `<button type="button" class="who-tile" data-who-key="t${i}" data-i="${i}" data-page="${esc(p.name)}" data-base="${base}"${lock ? ' data-locked="1" aria-disabled="true"' : ""}>`
      + `<span class="who-thumb"><img loading="lazy" decoding="async" alt="" src="${esc(mgUrl("src", p))}"></span>`
      + `<span class="who-n">${i + 1}</span><span class="who-mark" aria-hidden="true"></span></button>`;
  }).join("");
  const tools = `<div class="who-tools" role="group" aria-label="${esc(t("who.gridLabel"))}">`
    + WHO_KINDS.map((k) => `<button type="button" class="ghost sm" data-who-key="all-${k}" data-who-all="${k}" title="${esc(t("who.allTitle"))}">${esc(t("who.all" + k[0].toUpperCase() + k.slice(1)))}</button>`).join("")
    + `<span class="who-sum" id="who-sum" aria-live="polite"></span>`
    + `<button type="button" class="primary sm who-save" id="who-save" data-who-key="save" data-who-act="save">${esc(t(choose ? "who.start" : "who.save"))}</button></div>`;
  const body = `<div class="who-grid" id="who-grid" data-choose="${choose ? 1 : 0}" role="group" aria-label="${esc(t("who.gridLabel"))}" aria-describedby="who-keys">${tiles}</div>`
    + tools + `<p class="hint who-keys" id="who-keys">${esc(t("who.gridKeys"))}</p>`;
  // Mix before its start: the grid is the next step, always open; later changes: folded
  return choose ? `<div class="who-grid-box open">${body}</div>`
    : `<details class="who-grid-box" id="who-grid-box"><summary data-who-key="gsum">${esc(t("who.gridOpen"))}</summary>${body}</details>`;
}
// the draft: the marks chosen here and not sent yet (an undecided page starts as ⚙)
function whoDraft(j) {
  if (!WHO.draft || WHO.draft.id !== j.id) WHO.draft = { id: j.id, kinds: {} };
  for (const p of j.pages) if (!Object.hasOwn(WHO.draft.kinds, p.name)) WHO.draft.kinds[p.name] = WHO_KINDS.includes(p.who) ? p.who : "app";
  return WHO.draft;
}
const whoTiles = () => [...document.querySelectorAll("#who-grid .who-tile")];
function whoGridSync() {
  const j = MG.job, grid = $("#who-grid");
  if (!j || !grid) return;
  const d = whoDraft(j), ok = whoAgentOk(j.id), counts = { app: 0, agent: 0, me: 0 };
  let changes = 0;
  for (const b of whoTiles()) {
    const lock = !!b.dataset.locked, k = lock ? "app" : d.kinds[b.dataset.page] || "app", n = +b.dataset.i + 1;
    counts[k]++;
    if (!lock && k !== b.dataset.base) changes++;
    b.className = `who-tile k-${k}${lock ? " locked" : ""}${!lock && k !== b.dataset.base ? " changed" : ""}`;
    b.querySelector(".who-mark").textContent = lock ? "✓" : WHO_ICO[k];
    b.setAttribute("aria-label", lock ? t("who.tileLocked", { n }) : t("who.tile", { n, who: t("who." + k) }));
    b.title = lock ? t("who.lockedTip") : t("who.tile", { n, who: t("who." + k) });
  }
  $("#who-sum").textContent = t("who.sum", counts);
  const all = grid.parentElement.querySelector('[data-who-all="agent"]');
  if (all) { all.setAttribute("aria-disabled", ok ? "false" : "true"); all.title = ok ? t("who.allTitle") : t("who.dimAgent"); all.classList.toggle("dim", !ok); }
  const save = $("#who-save");
  if (save) save.disabled = WHO.saving || (grid.dataset.choose !== "1" && !changes);
}
function whoWireGrid(el) {
  const grid = el.querySelector("#who-grid");
  const fold = el.querySelector("#who-grid-box"); if (fold) fold.open = WHO.gridOpen;
  grid.addEventListener("click", (e) => {
    const b = e.target.closest(".who-tile"); if (!b) return;
    if (Date.now() - WHO.kbAt < 400) return;   // (Shift + Space filled already; the button's own click follows it)
    whoTile(b, e.shiftKey);
  });
  grid.addEventListener("keydown", whoGridKey);
  el.querySelectorAll("[data-who-all]").forEach((b) => b.addEventListener("click", () => whoAll(b.dataset.whoAll)));
  el.querySelector('[data-who-act="save"]')?.addEventListener("click", whoSave);
}
// a click: the next mark (⚙ → 🤖 → ✍; 🤖 left out while no agent was ever seen); Shift: the pages from the last tile
// clicked to this one get the last tile's mark
function whoTile(b, shift) {
  const j = MG.job; if (!j) return;
  if (b.dataset.locked) { toast(tLater(t, "who.lockedTip"), false, 7000); return; }
  const d = whoDraft(j), tiles = whoTiles(), i = +b.dataset.i;
  if (shift && WHO.last >= 0 && WHO.last !== i && tiles[WHO.last]) {
    const k = d.kinds[tiles[WHO.last].dataset.page] || "app";
    for (let x = Math.min(i, WHO.last); x <= Math.max(i, WHO.last); x++) if (!tiles[x].dataset.locked) d.kinds[tiles[x].dataset.page] = k;
  } else {
    const order = whoAgentOk(j.id) ? WHO_KINDS : ["app", "me"], cur = d.kinds[b.dataset.page];
    d.kinds[b.dataset.page] = order[(order.indexOf(cur) + 1) % order.length];
    WHO.last = i;
  }
  whoGridSync();
}
function whoAll(k) {
  const j = MG.job; if (!j || !WHO_KINDS.includes(k)) return;
  if (k === "agent" && !whoAgentOk(j.id)) { toast(tLater(t, "who.dimAgent"), true, 6000); return; }
  const d = whoDraft(j);
  for (const b of whoTiles()) if (!b.dataset.locked) d.kinds[b.dataset.page] = k;
  whoGridSync();
}
// keyboard: arrows move between the tiles (up / down by a row as the grid wraps), Space / Enter change the mark (the
// button's own click), Shift + Space fills the range
function whoGridKey(e) {
  const b = e.target.closest?.(".who-tile"); if (!b) return;
  const tiles = whoTiles(), i = +b.dataset.i;
  if (e.key === " " && e.shiftKey) { e.preventDefault(); WHO.kbAt = Date.now(); whoTile(b, true); return; }
  const top = tiles[0]?.offsetTop ?? 0, cols = Math.max(1, tiles.findIndex((x) => x.offsetTop !== top) === -1 ? tiles.length : tiles.findIndex((x) => x.offsetTop !== top));
  const to = { ArrowRight: i + 1, ArrowLeft: i - 1, ArrowDown: i + cols, ArrowUp: i - cols, Home: 0, End: tiles.length - 1 }[e.key];
  if (to == null) return;
  e.preventDefault();
  tiles[Math.max(0, Math.min(tiles.length - 1, to))]?.focus();
}
// Start translating (Mix) / Save the choices: only the pages whose mark changed (an undecided page always does)
async function whoSave() {
  const j = MG.job, grid = $("#who-grid"); if (!j || !grid || WHO.saving) return;
  const d = whoDraft(j), pages = {};
  for (const b of whoTiles()) if (!b.dataset.locked && d.kinds[b.dataset.page] !== b.dataset.base) pages[b.dataset.page] = d.kinds[b.dataset.page];
  const n = Object.keys(pages).length, start = grid.dataset.choose === "1";
  if (!n) return;
  WHO.saving = true; whoGridSync();
  try {
    await whoSend(j.id, "who", { pages });
    toast(() => (start ? t("who.started") : tn("who.saved", n)), false, 6000);
    WHO.draft = null; WHO.last = -1;
    const gen0 = mgOpenGen;   // (as in whoFinish: a project the person opened meanwhile keeps the screen)
    await mgLoad(); if (mgOpenGen === gen0 && MG.job?.id === j.id) await mgOpen(j.id, true);
  } catch (e) { if (!e.stale) toast(() => (inCloud() && typeof cryptText === "function" ? cryptText(e) : e.message), true, 9000); }
  finally { WHO.saving = false; whoGridSync(); }
}

// ---- the project's style note (options.style_note): for its AI agent and for this app's translator alike
function whoNoteHtml() {
  if (!whoNoteOn()) return "";
  return `<details class="who-note-box" id="who-note-box"><summary data-who-key="nsum">${esc(t("who.noteH"))}</summary>
    <label for="who-pnote" class="who-label">${esc(t("who.noteLabel"))}</label>
    <textarea id="who-pnote" data-who-key="pnote" rows="3" maxlength="${WHO_NOTE_MAX}" placeholder="${esc(t("who.notePh"))}" aria-describedby="who-pnote-room who-pnote-goes"></textarea>
    <div class="who-note-row"><small class="hint who-room" id="who-pnote-room" hidden></small>
      <button type="button" class="ghost sm" data-who-key="nsave" data-who-act="nsave">${esc(t("who.noteSave"))}</button></div>
    <p class="mg-hint who-hint" id="who-pnote-goes">${esc(t("who.noteGoes"))}</p></details>`;
}
function whoWireNote(el) {
  const ta = el.querySelector("#who-pnote"), id = MG.job?.id;
  el.querySelector("#who-note-box").open = WHO.noteOpen;
  ta.addEventListener("input", () => { WHO.noteDirty = id; WHO.noteText = ta.value; whoRoom(ta, $("#who-pnote-room")); });
  el.querySelector('[data-who-act="nsave"]').addEventListener("click", whoNoteSave);
  // (a part drawn again, e.g. after a language switch, gets the words being written back)
  ta.value = WHO.noteDirty === id ? WHO.noteText : MG.job?.options?.style_note || "";
}
function whoNoteSync(j) {
  const ta = $("#who-pnote"), box = $("#who-note-box");
  if (!ta || !box) return;
  const stored = typeof j.options?.style_note === "string" ? j.options.style_note : "";
  if (WHO.noteDirty !== j.id && document.activeElement !== ta && ta.value !== stored) ta.value = stored;
  box.classList.toggle("has", !!stored);
  whoRoom(ta, $("#who-pnote-room"));
}
async function whoNoteSave() {
  const j = MG.job, ta = $("#who-pnote"); if (!j || !ta) return;
  const v = ta.value.trim();
  if (v.length > WHO_NOTE_MAX) { toast(tLater(t, "who.noteLong", { max: WHO_NOTE_MAX }), true); return; }
  try {
    const r = await whoSend(j.id, "style_note", { style_note: v });
    const kept = typeof r?.style_note === "string" ? r.style_note : v;
    if (MG.job?.id === j.id) MG.job.options = { ...(MG.job.options || {}), style_note: kept };
    WHO.noteDirty = ""; WHO.noteText = "";
    ta.value = kept;
    toast(tLater(t, kept ? "who.noteSaved" : "who.noteCleared"));
    whoRender();
  } catch (e) { if (!e.stale) toast(() => (inCloud() && typeof cryptText === "function" ? cryptText(e) : e.message), true, 9000); }
}

// ---------------------------------------------------------------- the Lines panel's counter (a ✍ / 🤖 page)
// "✍ 3 of 12 lines filled" / "🤖 translated 9 · lettered 7 of 12" beside the panel's line count (lines.js lnHead calls
// whoLinesHead). Counted as the server counts (transapp/who.py line_counts): lines with a source text that are not kept as
// drawn; filled = a translation that is not empty — here the fields as typed, saved or not, so it moves while you type.
// "lettered" is the server's (p.lines.lettered: the page drawn with the line's lettering in force).
function whoLinesCount(p) {
  let of = 0, filled = 0;
  for (const u of p.units || []) {
    if (!u.src) continue;
    const row = document.querySelector(`#mg-units .mg-unit[data-u="${CSS.escape(String(u.id))}"]`);
    const kp = row?.querySelector("input[data-keep]"), ta = row?.querySelector("textarea[data-tr]");
    if (kp ? kp.checked : u.keep) continue;
    of++;
    if (String(ta ? ta.value : u.tr || "").trim()) filled++;
  }
  return { of, filled };
}
window.whoLinesHead = () => {
  const el = $("#who-ln"); if (!el) return;
  const p = whoOn() && typeof MG !== "undefined" && MG.job ? mgCur() : null, k = p?.who;
  if (!p || (k !== "agent" && k !== "me")) { el.hidden = true; if (el.textContent) el.textContent = ""; return; }
  const c = whoLinesCount(p);
  const s = k === "me" ? t("who.lnMe", { done: c.filled, n: c.of })
    : t("who.lnAgent", { done: c.filled, lettered: Math.min(c.filled, Math.max(0, Number(p.lines?.lettered) || 0)), n: c.of });
  if (el.textContent !== s) el.textContent = s;   // (a polite live region: read out when it changes)
  el.hidden = !c.of;
  el.classList.toggle("all", c.of > 0 && c.filled === c.of);
};
// every change in the panel's fields (their own handlers are oninput / onchange): once a frame
let whoLnFrame = 0;
const whoLinesQueue = (e) => {
  if (!e.target?.closest?.("#mg-units") || whoLnFrame) return;
  whoLnFrame = requestAnimationFrame(() => { whoLnFrame = 0; window.whoLinesHead(); });
};
document.addEventListener("input", whoLinesQueue);
document.addEventListener("change", whoLinesQueue);

// ---------------------------------------------------------------- the list cover and ⚙ Settings
// " · 🤖 7/30 · ✍ 3/12 · ▦" after the state of a waiting project (projects.js mgStatusLine), else ""
window.whoBadge = (j) => {
  const aw = j?.awaiting;
  if (!j || j.state !== "awaiting" || !aw || typeof aw !== "object") return "";
  const n = (v) => Math.max(0, Number(v) || 0), out = [];
  if (n(aw.choose)) out.push(t("who.badgeChoose"));
  const a = aw.agent || {}, m = aw.me || {};
  if (n(a.pages_done) < n(a.pages)) out.push(t("who.badgeAgent", { done: n(a.lettered), n: n(a.lines) }));
  if (n(m.pages_done) < n(m.pages)) out.push(t("who.badgeMe", { done: n(m.filled), n: n(m.lines) }));
  return out.length ? " · " + out.join(" · ") : "";
};
// ⚙ Settings › New projects "Who translates new projects" (app.js settingsRender / settingsSave)
window.whoSetRender = () => {
  whoAgentSetRender();
  const row = $("#who-set-row");
  if (!row) return;
  const on = whoOn() && whoModes().length > 1;
  row.hidden = !on;
  if (!on) { row.innerHTML = ""; return; }
  const cur = whoModes().includes(APP.settings?.form?.who) ? APP.settings.form.who : "app";
  row.innerHTML = `<label for="set-who">${esc(t("who.setLabel"))}</label> <select id="set-who">${whoModes().map((m) => `<option value="${m}"${m === cur ? " selected" : ""}>${WHO_ICO[m]} ${esc(t("who." + m))}</option>`).join("")}</select>`;
};
window.whoSetValue = () => (whoOn() && $("#set-who") ? $("#set-who").value : null);

// ⚙ Settings › Agent connection, the local app: its agent connects through the MCP bridge on this computer (docs/MCP.md
// §3), not through the relay's box (hosted, web/agent.js), so the section gets its own part here: the state with its
// dot (● seen in the last 10 minutes, ○ not), then the agent connection (acFold below). app.js shows the section
// in the local app (whoAgentLocal); the top bar's "My AI Agent" button opens it there (web/agent_status.js click).
// (not before GET /api/info has answered: until then the hosted page looks like the local app)
const whoAgentLocal = () => !inCloud() && !!APP.info;
window.whoAgentLocal = whoAgentLocal;
function whoAgo(ms) {
  const s = Math.max(0, (Date.now() - ms) / 1000);
  let f;
  try { f = new Intl.RelativeTimeFormat(typeof UI_LANG === "string" ? UI_LANG : "en", { numeric: "auto" }); }
  catch (e) { f = new Intl.RelativeTimeFormat("en", { numeric: "auto" }); }
  return s < 60 ? f.format(0, "minute") : s < 3600 ? f.format(-Math.round(s / 60), "minute")
    : s < 48 * 3600 ? f.format(-Math.round(s / 3600), "hour") : f.format(-Math.round(s / 86400), "day");
}
// ---------------------------------------------------------------- 🤖 connect your own agent: the parts of both places
// One design in ⚙ Settings → Agent connection (here, the app on your own computer) and in the hosted 🤖 box's "Connect an
// agent" (web/agent.js): 💬 one line, the sentence for an agent that asks how (+ Copy), then the fold "Set it up by hand":
// the apps that take the address or the bridge in their own settings first, then one line per agent that runs commands,
// then the line for any other app. Words: WHO_I18N ac.* via acT (web/who_i18n.js). A local address (this page's origin) appears only
// inside the command blocks, never in a line meant for people.
// a path in a command line, quoted so that no shell expands or ends it: plain when it holds only safe characters, else
// in double quotes (a space, "<folder>"…); a POSIX path holding $ ` " \ or ! (which bash still reads inside double quotes)
// in single quotes, a ' in it written '\''; a Windows folder (backslashes) holding $ or ` (PowerShell reads them inside
// double quotes) in PowerShell's single quotes, a ' in it written ''
const acWin = (p) => p.includes("\\") && !p.includes("/");
const acSq = (s, win) => `'${s.replace(/'/g, win ? "''" : "'\\''")}'`;
const acQ = (p) => {
  const win = acWin(p);
  if ((win ? /^[A-Za-z0-9_.:\\@%+,=-]+$/ : /^[A-Za-z0-9_./:@%+,=-]+$/).test(p)) return p;
  return (win ? /[$`]/ : /[$`"\\!]/).test(p) ? acSq(p, win) : `"${p}"`;
};
// the bridge's file in the app's folder (a Windows folder keeps its backslashes); no folder known: "<folder>/…"
function acBridge(folder) {
  const f = folder || "<folder>", sep = folder && folder.includes("\\") && !folder.includes("/") ? "\\" : "/";
  return f.replace(/[\\/]+$/, "") + sep + "mcp" + sep + "willtoon_mcp.mjs";
}
/** The command lines: [label, line] per agent app. hosted: the willtoon.com address; local: the folder + this server. */
window.acCmds = (o) => {
  if (o.address !== undefined) {
    const a = o.address;
    return [["Claude Code", `claude mcp add --scope user --transport http willtoon ${a}`],
      ["Codex", `codex mcp add willtoon --url ${a}`],
      ["Gemini CLI", `gemini mcp add -s user --transport http willtoon ${a}`],
      ["VS Code · Copilot", `code --add-mcp '${JSON.stringify({ name: "willtoon", type: "http", url: a })}'`]];
  }
  const br = acBridge(o.folder), q = acQ(br), srv = o.server;
  return [["Claude Code", `claude mcp add --scope user --transport stdio willtoon -- node ${q} --server ${srv}`],
    ["Codex", `codex mcp add willtoon -- node ${q} --server ${srv}`],
    ["Gemini CLI", `gemini mcp add -s user willtoon node ${q} -- --server ${srv}`],
    ["VS Code · Copilot", `code --add-mcp ${acSq(JSON.stringify({ name: "willtoon", type: "stdio", command: "node", args: [br, "--server", srv] }), acWin(br))}`],
    [acT("ac.args"), `${q} --server ${srv}`],
    [acT("ac.json"), JSON.stringify({ mcpServers: { willtoon: { command: "node", args: [br, "--server", srv] } } })]];
};
/** A text to copy: <code class="ac-clip">; on a phone it shows its first lines and opens fully when tapped (acClipSet). */
window.acClip = (text, id = "") => `<code class="ac-clip"${id ? ` id="${id}"` : ""} data-ac-text><span class="ac-t">${esc(text)}</span></code>`;
const acCopyB = (copy, main) => `<button type="button" class="${main ? "ac-main " : ""}ghost sm" data-ac-copy>${esc(copy)}</button>`;
/** A line to copy and its Copy button (window.acCopyWire); main: the panel's first Copy (full-width accent on a phone). */
window.acLine = (text, copy, id = "", main = false) => `<div class="ac-line">${window.acClip(text, id)}${acCopyB(copy, main)}</div>`;
/** One row per app: its name, its line, Copy (a phone puts Copy on the name's row, the line below). */
window.acRows = (rows, copy) => rows.map(([lab, line]) => `<div class="ac-cmd ac-line"><span class="ac-lab">${esc(lab)}</span>${window.acClip(line)}${acCopyB(copy)}</div>`).join("");
// the phone's "tap to show all": only under 520 px is a text to copy a button (role, tab stop, aria-expanded); wider,
// the whole text shows and nothing is added (the one toggle of design A)
const acPhone = typeof matchMedia === "function" ? matchMedia("(max-width: 520px)") : null;
function acClipSet(root) {
  const on = !!acPhone?.matches;
  root.querySelectorAll(".ac-clip").forEach((c) => {
    if (on) { c.setAttribute("role", "button"); c.tabIndex = 0; if (!c.hasAttribute("aria-expanded")) c.setAttribute("aria-expanded", "false"); }
    else { c.removeAttribute("role"); c.removeAttribute("tabindex"); c.removeAttribute("aria-expanded"); }
  });
}
acPhone?.addEventListener?.("change", () => acClipSet(document));
/** The fold "Set it up by hand" around its body; open as the person left it (the part is drawn again on a change). */
window.acFold = (body, open) => `<details class="ac-fold"${open ? " open" : ""}><summary data-who-key="acfold">${esc(acT("ac.fold"))}</summary><div class="ac-body">${body}</div></details>`;
/** Copy buttons: the text before each button goes to the clipboard ("Copied." after it for a moment); no clipboard here:
 * the text is selected, to copy by hand. onFold(open) follows the fold's state; word: the "Copied." of the caller's table. */
window.acCopyWire = (root, onFold, word) => {
  acClipSet(root);
  root.querySelectorAll(".ac-clip").forEach((c) => {
    const tog = () => { if (c.getAttribute("role") === "button") c.setAttribute("aria-expanded", c.getAttribute("aria-expanded") === "true" ? "false" : "true"); };
    c.addEventListener("click", tog);
    c.addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && c.getAttribute("role") === "button") { e.preventDefault(); tog(); } });
  });
  root.querySelectorAll("[data-ac-copy]").forEach((b) => b.addEventListener("click", async () => {
    const el = b.closest(".ac-line, .agent-addr")?.querySelector("[data-ac-text]"), v = el ? el.textContent : "";
    root.querySelectorAll(".ac-copied").forEach((s) => s.remove());
    try {
      await navigator.clipboard.writeText(v);
      const s = document.createElement("span"); s.className = "ac-copied"; s.setAttribute("role", "status"); s.textContent = word || acT("ac.copied");
      b.after(s); setTimeout(() => s.remove(), 2500);
    } catch (e) {
      if (el) { const r = document.createRange(); r.selectNodeContents(el); getSelection().removeAllRanges(); getSelection().addRange(r); }
    }
  }));
  const f = root.querySelector(".ac-fold");
  if (f && onFold) f.addEventListener("toggle", () => onFold(f.open));
};
let whoAcOpen = false;   // the Settings fold's state while the page is open
function whoAgentSetRender() {
  const box = $("#who-agent-set");
  if (!box) return;
  const on = whoAgentLocal();
  box.hidden = !on;
  // the relay box's row ("Open the agent connection") is the hosted page's: locally the top bar's button opens this section
  const relay = $("#set-agent-open")?.closest(".set-row");
  if (relay) relay.hidden = on;
  if (!on) { if (box.innerHTML) { box.innerHTML = ""; delete WHO.cache["who-agent-set"]; } return; }
  whoSub();   // (the words follow the agent, also without features.who)
  // the fold as the person left it, read before drawing (its "toggle" event comes a task later than the click)
  const shown = box.querySelector(".ac-fold");
  if (shown) whoAcOpen = shown.open;
  const g = whoAgentState(null);
  const say = g.state === "connected" ? t("who.agOn", { ago: whoAgo(g.lastSeen) })
    : g.state === "ready" ? t("who.agReady", { ago: whoAgo(g.lastSeen) }) : t("who.agOff");
  // the app's folder: GET /api/info `folder`, told only to this computer or behind the access key (transapp/server.py
  // install_folder); not told: "<folder>" in the lines and a sentence that asks the agent to find it
  const folder = typeof APP !== "undefined" && typeof APP.info?.folder === "string" ? APP.info.folder : "";
  const copy = t("who.agCopy");
  const apps = [["Claude Desktop", acT("ac.desk.claude")], [acT("ac.gptDesk"), acT("ac.desk.gpt")]];
  const body = `<h4 class="ac-h">${esc(acT("ac.deskH"))}</h4>
    <ul class="ac-apps">${apps.map(([n, l]) => `<li><b>${esc(n)}</b>: ${esc(l)}</li>`).join("")}<li>${esc(acT("ac.desk.browser"))}</li></ul>
    <h4 class="ac-h">${esc(acT("ac.cmdH"))}</h4>
    ${window.acRows(window.acCmds({ folder, server: location.origin }), copy)}
    ${folder ? "" : `<p class="ac-note">${esc(acT("ac.noFolder"))}</p>`}
    <p class="ac-note">${esc(acT("ac.keyL"))}</p>
    <p class="ac-other">${esc(acT("ac.otherL"))}</p>`;
  const html = `<p class="who-ag-state ${g.state}"><span class="who-dot" aria-hidden="true"></span>${esc(say)}</p>
    <p class="ac-lead"><span aria-hidden="true">💬 </span>${esc(acT("ac.leadL"))}</p>
    <p class="ac-intro">${esc(acT("ac.sayIntro"))}</p>
    ${window.acLine(folder ? acT("ac.sayL", { folder }) : acT("ac.sayL0"), copy, "who-ag-say", true)}
    ${window.acFold(body, whoAcOpen)}`;
  whoPart(box, html, (el) => window.acCopyWire(el, (open) => { whoAcOpen = open; }));
}

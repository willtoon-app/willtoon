// SPDX-License-Identifier: AGPL-3.0-only
// Willtoon's tools for the user's own AI agent: what each tool of tools.json does, independent of where the projects live.
// Contract: docs/MCP.md. Plain JavaScript without Node imports, so the same file can run behind any back end:
//   - route A, the local app: mcp/backend_local.mjs (HTTP to `python -m transapp`, docs/CONTRACT.md §5);
//   - any other back end with the same methods, e.g. a hosted copy's open tab (route C).
// A back end answers the methods listed in BACKEND_METHODS (see docs/MCP.md "The seam") and throws ToolError with a code.
// 🎨 The drawing tools do their pixel work here, with the shared drawing core (draw_core.mjs, the same file the page
// uses); a back end only reads and stores a page's layers as pictures {width, height, data: RGBA}.
// 🔍 📛 Find, replace and the names list search the project detail here, with the shared find core (find_core.mjs, the
// same file the page uses): a back end never gets a pattern, only the finished new text of each line (editMany).
import * as D from "./draw_core.mjs";
import * as F from "./find_core.mjs";
import { letterTools } from "./letter_tools.mjs";   // 🤖 the agent translates and letters a project itself

export const BACKEND_METHODS = ["info", "listProjects", "project", "picture", "edit", "editMany", "redo", "rename", "reader", "links",
  "stop", "resume", "remove", "exportProject", "exportLayer", "favorites", "setFavorite", "orderFavorites", "orders", "setOrders",
  "settings", "putSettings", "llm", "llmStop", "create", "drawInfo", "drawLoad", "drawSave", "drawUndo", "drawClear",
  "history", "historyUndo", "historyRedo", "pageAction",
  "letter", "addBox", "crop"];   // 🤖 (mcp/letter_tools.mjs): a back end without them answers not_available there
// editMany(id, {what: "replace" | "names", pages?: [{page, units: [{id, tr, was}]}], names?: {set?, done?}}) -> the
// answer of docs/CONTRACT.md §5 POST …/edits ({pages: [{page, lines, step}], lines, skipped, lettering, names, glossary});
// a back end that only queues the change answers {lettering: "queued"}. Offered when info().features.edits is true.
//
// A search with a pattern can run very long, so it runs off the main thread with a time limit where the host can do
// that: host.runFind(op, args) (or the back end's, when the back end is the place that can), op = "findInProject" |
// "replacePlan", args = that function's arguments -> its result; it rejects with {code, message}: a FindError's code,
// or "slow_pattern" when the time ran out. The worker's messages: {id, op, args} -> {id, ok: true, r} | {id, ok:
// false, code, message}. Without the hook a pattern is searched here, without a limit.
export const FIND_OPS = ["findInProject", "replacePlan"];

/** A failure the agent can act on: code = a short word of docs/MCP.md "Errors"; message = a plain sentence;
 *  extra = more fields for structuredContent.error (e.g. {locked: "waiting"} with history_locked). */
export class ToolError extends Error {
  constructor(code, message, extra) { super(message); this.code = code; if (extra) this.extra = extra; }
}

const ACTIVE = ["queued", "downloading", "waiting", "reading", "erasing", "translating", "lettering"];
const MAX_PICTURE_BYTES = 12 * 1024 * 1024;   // a picture bigger than this is refused (too_big): agents choke on more
const WAIT_STEP_MS = 1000;

// ---------------------------------------------------------------- arguments: the JSON Schema keywords tools.json uses
const typeOk = (t, v) => (t === "integer" ? Number.isInteger(v) : t === "number" ? typeof v === "number" && Number.isFinite(v)
  : t === "null" ? v === null : t === "array" ? Array.isArray(v) : t === "object" ? v !== null && typeof v === "object" && !Array.isArray(v)
  : typeof v === t);

/** The first way `value` breaks `schema` as a sentence ("page: …"), or null. Only the keywords tools.json uses. */
export function validate(schema, value, path = "arguments") {
  if (schema.type) {
    const types = Array.isArray(schema.type) ? schema.type : [schema.type];
    if (!types.some((t) => typeOk(t, value))) return `${path}: must be ${types.join(" or ")}`;
  }
  if (schema.enum && !schema.enum.some((e) => e === value)) return `${path}: one of ${schema.enum.map((e) => JSON.stringify(e)).join(", ")}`;
  if (typeof value === "number") {
    if (schema.minimum != null && value < schema.minimum) return `${path}: at least ${schema.minimum}`;
    if (schema.maximum != null && value > schema.maximum) return `${path}: at most ${schema.maximum}`;
  }
  if (typeof value === "string") {
    const n = [...value].length;
    if (schema.minLength != null && n < schema.minLength) return `${path}: at least ${schema.minLength} character(s)`;
    if (schema.maxLength != null && n > schema.maxLength) return `${path}: at most ${schema.maxLength} characters`;
  }
  if (Array.isArray(value)) {
    if (schema.minItems != null && value.length < schema.minItems) return `${path}: at least ${schema.minItems} item(s)`;
    if (schema.maxItems != null && value.length > schema.maxItems) return `${path}: at most ${schema.maxItems} items`;
    if (schema.items) for (let i = 0; i < value.length; i++) { const e = validate(schema.items, value[i], `${path}[${i}]`); if (e) return e; }
  }
  if (typeOk("object", value)) {
    for (const k of schema.required || []) if (!(k in value)) return `${path}.${k}: missing`;
    for (const [k, v] of Object.entries(value)) {
      const sub = schema.properties?.[k];
      if (!sub) { if (schema.additionalProperties === false) return `${path}.${k}: not a known argument`; continue; }
      const e = validate(sub, v, `${path}.${k}`); if (e) return e;
    }
  }
  return null;
}

// ---------------------------------------------------------------- small helpers
const b64chunk = 0x8000;
export function toBase64(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += b64chunk) s += String.fromCharCode.apply(null, bytes.subarray(i, i + b64chunk));
  return btoa(s);
}
export function fromBase64(text) {
  let bin;
  try { bin = atob(String(text).replace(/\s+/g, "")); } catch (e) { return null; }
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
const short = (s, n = 80) => { const t = String(s ?? ""); return [...t].length > n ? [...t].slice(0, n - 1).join("") + "…" : t; };
const q = (s) => JSON.stringify(short(s));
const kindOf = (u) => (u.kind === "sfx" ? "sound effect" : u.bubble ? "bubble" : "caption");
const spaces = (s) => String(s).split(/\s+/).filter(Boolean).join(" ");   // the server tidies a source text the same way
const normScale = (s) => (s == null || !s || Math.abs(s - 1) <= 0.01 ? null : Math.round(Math.min(2, Math.max(0.6, s)) * 100) / 100);
const isActive = (s) => ACTIVE.includes(s);
const MIN_SIDE = 12;   // a frame's smallest side in page pixels (transapp/jobs.py MIN_SIDE)
/** ▭ A frame [x0, y0, x1, y1] as the server keeps it (transapp/jobs.py frame_box): whole pixels, inside the page (w × h),
 *  each side at least 12 px; null when it is not four numbers with x0 < x1, y0 < y1 that overlap the page. */
export function normBox(b, w, h) {
  if (!Array.isArray(b) || b.length !== 4 || !w || !h || !b.every((v) => typeof v === "number" && Number.isFinite(v))) return null;
  let [x0, y0, x1, y1] = b;
  if (!(x0 < x1 && y0 < y1) || x1 <= 0 || y1 <= 0 || x0 >= w || y0 >= h) return null;
  const c = (v, m) => Math.round(Math.max(0, Math.min(m, v)));
  [x0, x1, y0, y1] = [c(x0, w), c(x1, w), c(y0, h), c(y1, h)];
  if (x1 - x0 < MIN_SIDE) { x0 = Math.max(0, Math.min(x0, Math.floor(w) - MIN_SIDE)); x1 = Math.min(Math.floor(w), x0 + MIN_SIDE); }
  if (y1 - y0 < MIN_SIDE) { y0 = Math.max(0, Math.min(y0, Math.floor(h) - MIN_SIDE)); y1 = Math.min(Math.floor(h), y0 + MIN_SIDE); }
  return [x0, y0, x1, y1];
}
const boxText = (b) => (b ? `[${b.join(", ")}]` : "automatic");
const ints = (b) => (Array.isArray(b) ? b.map((v) => Math.round(v)) : null);
const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
// what the text-layer export really is, said the same way wherever it is reported (the tool's answer and its
// description): the picture is what shows first, a type layer is there to show and edit, and the reflow is unproven.
const TEXT_LAYERS_SAID = " Each horizontal balloon also carries a hidden type layer: show it to edit the line, hide the "
  + "picture beside it. Vertical lines and captions stay picture-only, and whether Photoshop re-flows the text as the "
  + "app lettered it is not proven here (no Photoshop).";

function result(summary, data) {
  return { content: [{ type: "text", text: summary }, { type: "text", text: JSON.stringify(data) }], structuredContent: data, isError: false };
}
export function errorResult(code, message, extra) {
  return { content: [{ type: "text", text: `${code}: ${message}` }], structuredContent: { error: { ...(extra || {}), code, message } }, isError: true };
}

// ---------------------------------------------------------------- ↶ ↷ the page's history (one per page, the buttons' too)
const WHO_LABEL = { user: "You", agent: "Agent", model: "Gemma" };
const WHAT_LABEL = { edit: "edit", frames: "frames", line: "line translated again", retranslate: "page translated again",
  reread: "page read again", draw: "drawing", draw_clear: "drawing removed", replace: "find and replace", names: "name change",
  hide: "page hidden", show: "page shown again", letter: "lettering" };
const LINE_STEPS = ["edit", "replace", "names", "letter"];   // steps whose n counts lines
/** One step as a few words: "Agent — edit of 2 lines". */
export function stepText(s) {
  const who = WHO_LABEL[s.who] || String(s.who || "?"), what = WHAT_LABEL[s.what] || String(s.what || "?");
  const n = Number.isInteger(s.n) && s.n > 0 ? s.n : null;
  const more = n == null ? "" : LINE_STEPS.includes(s.what) ? ` of ${n} line${n === 1 ? "" : "s"}` : s.what === "line" ? ` (${n})`
    : s.what === "draw" ? ` (${n} stroke${n === 1 ? "" : "s"})` : "";
  return `${who} — ${what}${more}`;
}
/** Why the history of a page cannot step now, as a sentence with what to do. */
export function lockText(locked, pageName) {
  if (locked === "waiting") return `page ${pageName} waits for the translator model (a page or lines asked to be translated or read again): wait_for_project, then try again`;
  if (locked === "no_base") return `page ${pageName} is not lettered yet, so it has no history: wait_for_project, then try again`;
  if (locked === "project") return `not every page of the project of page ${pageName} is lettered yet, so its pages' history cannot move: continue_project, wait_for_project, then try again`;
  return `the project of page ${pageName} is being worked on right now: wait_for_project (or stop it), then try again`;
}
const isoTime = (t) => (typeof t === "number" && Number.isFinite(t) ? new Date(t * 1000).toISOString() : null);
/** The back end's history {cursor, steps: [{id, who, what, n?, t, undone}], can_undo, can_redo, locked} as a tool answers it. */
function historyView(h) {
  const steps = (h.steps || []).map((s, i) => {
    const v = { id: s.id, who: s.who, what: s.what, time: isoTime(s.t), undone: "undone" in s ? !!s.undone : i >= (h.cursor ?? 0), said: stepText(s) };
    if (Number.isInteger(s.n)) v.n = s.n;
    return v;
  });
  return { cursor: h.cursor ?? steps.filter((s) => !s.undone).length, steps, can_undo: !!h.can_undo, can_redo: !!h.can_redo, locked: h.locked || "",
    ...(h.pending ? { pending: h.pending } : {}) };   // work of the translator model that did not end (undo calls it off)
}

// ---------------------------------------------------------------- 🎨 drawing helpers
const MAX_FRAME_SHAPES = 200;   // frame shapes on one page (the stores refuse more)
/** A refusal of the drawing core -> a ToolError: wrong input is the agent's to fix, a damaged picture is not. */
function drawErr(e) {
  if (!(e instanceof D.DrawError)) return e;
  if (e.code === "bad_png" || e.code === "no_codec" || e.code === "bad_image") return new ToolError("server_error", `the page's drawing could not be read: ${e.message}`);
  return new ToolError("bad_arguments", e.message);
}
const hasInk = (pic) => { if (!pic) return false; const d = pic.data; for (let i = 3; i < d.length; i += 4) if (d[i] !== 0) return true; return false; };
const orNull = (pic) => (hasInk(pic) ? pic : null);   // an empty layer is stored as none
const unionBox = (a, b) => (!a ? b : !b ? a : [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])]);
const framesLayer = (w, h, frames) => (frames.length ? D.renderFrames(w, h, frames) : null);
/** The page as the reader sees it with its drawing: what a fill looks at (as in the page's editor). */
const drawnPage = (s) => D.composite(s.page, { mul: s.mul, top: s.top, frames: framesLayer(s.page.width, s.page.height, s.frames) });

// ---------------------------------------------------------------- the tools
/**
 * defs: tools.json's "tools"; backend: BACKEND_METHODS; host: what the place the bridge runs in can do:
 *   { route: "local" | "hosted", picturesAllowed: bool, readFile?(path) -> {name, bytes}, saveFile?(folder, name, bytes) -> where }
 * -> { list() (the MCP Tool objects), defs, call(name, args, ctx) -> CallToolResult }. ctx.cancelled() stops a long wait.
 */
export function makeTools(defs, backend, host) {
  const byName = new Map(defs.filter((d) => (d.routes || ["local", "hosted"]).includes(host.route)).map((d) => [d.name, d]));
  let infoCache = null;
  const info = async () => (infoCache ||= await backend.info());

  async function loadProject(id) {
    try { return await backend.project(id); }
    catch (e) { if (e.code === "not_found") throw new ToolError("not_found", `no project ${id}`); throw e; }
  }
  // 🙈 a hidden page (the project detail's `hidden`) is not there for reading, editing or exporting: a name finds it only
  // where `hidden` is allowed (page_action, the page's history), a position counts the pages the reader shows
  const shown = (job) => (job.pages || []).filter((p) => !p.hidden);
  /** The project as the reader sees it: without its hidden pages (what find, replace and the names list search). */
  const seen = (job) => ({ ...job, pages: shown(job) });
  function pageOf(job, page, { hidden = false } = {}) {
    const pages = shown(job);
    let p = typeof page === "number" ? pages[page - 1] : pages.find((x) => x.name === String(page));
    if (!p && typeof page !== "number") {
      const h = (job.pages || []).find((x) => x.hidden && x.name === String(page));
      if (h && hidden) p = h;
      else if (h) throw new ToolError("hidden", `page ${h.name} of project ${job.id} is hidden (left out of the reader and every export): page_action with action "show" brings it back`);
    }
    if (!p) {
      const names = pages.length ? `${pages[0].name} … ${pages[pages.length - 1].name}` : "none yet";
      throw new ToolError("not_found", `no page ${page} in project ${job.id} (pages: ${names}; a number counts from 1)`);
    }
    return p;
  }
  function unitOf(job, p, line) {
    const u = p.units.find((x) => x.id === line);
    if (!u) throw new ToolError("not_found", `no line ${line} on page ${p.name} of project ${job.id} (lines 1 … ${p.units.length})`);
    return u;
  }
  // the lettering's faults of a line (CONTRACT §2.4 `faults`: small, over, below, outside, on_ink, ink_left, order, …), as
  // the page's lines list shows them in ⚠ chips; "flagged" = what the page marks: too long, or a fault that is not quiet
  const faultsOf = (u) => (Array.isArray(u.fit?.faults) ? u.fit.faults.filter((f) => typeof f === "string" && f) : []);
  const flagged = (u) => !!u.fit?.overflow || faultsOf(u).some((f) => f !== "not_measured");
  const lineView = (u) => {
    const v = { line: u.id, kind: kindOf(u), source: u.src ?? "", translation: u.tr ?? "", keep: !!u.keep,
      size: u.scale ?? null, font: u.font ?? null, direction: u.dir ?? null, unsure: !!u.low, waiting: !!u.pending,
      does_not_fit: !!(u.fit && u.fit.overflow), faults: faultsOf(u), lettered_px: u.fit?.size ?? null,
      box: u.box ?? null, area: u.area ?? null, bbox: ints(u.bbox),   // ▭ hand text frame, where it was lettered, the original's place
      // 🤖 who letters it: "agent" | "app_by_agent" | "agent_stale" | "app" | null (mcp/letter_tools.mjs)
      lettering: ({ agent: "agent", app_by_agent: "app_by_agent", stale: "agent_stale" })[u.lettering] || (u.fit && !u.keep && String(u.tr ?? "").trim() ? "app" : null) };
    if (u.src_read != null && u.src_read !== u.src) v.source_as_read = u.src_read;
    // lettering the reader found but read no text of (a drawn sound effect, a mark): kept as drawn, nothing to translate
    if (!String(u.src ?? "").trim() && !String(u.tr ?? "").trim()) v.unread = true;
    return v;
  };
  // 🈯 a project that waits for its page language (state "awaiting"): its first pages clearly speak another one than the one
  // chosen, and nothing runs or costs anything until that is answered. `question` stands beside its state in every answer
  // that tells one. A row of the hosted list knows only that it asks: the language found is sealed (get_project opens it)
  const tongue = (code) => { try { return `${new Intl.DisplayNames(["en"], { type: "language" }).of(code)} ("${code}")`; } catch (e) { return `"${code}"`; } };
  function questionOf(j) {
    if (j.state !== "awaiting" || !(j.other_lang || j.note_code === "other_lang")) return null;
    const found = j.other_lang?.found || null, chosen = j.other_lang?.src || j.options?.src || null;
    const looks = found ? `the text on its pages looks like ${tongue(found)}, but ${tongue(chosen)} was chosen` : "the text on its pages looks like another language than the one chosen (get_project names it)";
    const how = host.route !== "local" ? "the user answers it in the project's page in their Willtoon tab"
      : `ask the user, then answer with continue_project: source_language "${found}" changes the project to it, "${chosen}" keeps it`;
    return { about: "source_language", found, chosen, how: `${looks}. Until it is answered nothing runs and nothing is charged: ${how}.` };
  }
  const asks = (j) => { const w = questionOf(j); return w ? ` It waits for an answer: ${w.how}` : ""; };
  // 🖌 the app on the user's own PC letters every page first and improves the signs and sound effects afterwards, page by page:
  // `signs_to_come` = {left, of} pages. The project is done meanwhile (read, edited, exported as it is)
  const signsOf = (j) => (j.signs?.left > 0 ? { left: j.signs.left, of: j.signs.of ?? j.signs.left } : null);
  const improving = (j) => j.state === "done" && !!signsOf(j);
  const plainYet = (j) => (improving(j) ? ` The signs and sound effects of ${signsOf(j).left} page(s) are still being improved: this file has them as they are now (wait_for_project waits for the rest).` : "");
  const head = (j) => { const question = questionOf(j), signs_to_come = signsOf(j); return { id: j.id, title: j.title || "", from: j.options?.src, to: j.options?.dst, state: j.state,
    progress: j.progress || null, note: j.note || "", error: j.error || "", ...(question ? { question } : {}), ...(signs_to_come ? { signs_to_come } : {}) }; };

  // ---- edits: one or several lines of one page = the page's 💾 Apply (CONTRACT §5 POST …/edit)
  // opts.panels: ▭ the page's panel frames (undefined = unchanged, null = as found); opts.finish(data, pageAfter, pageBefore)
  // adds a tool's own answer (pageAfter = the page read again after a local edit; null where the lettering is queued)
  async function applyEdits(projectId, page, items, defaultRetranslate, opts = {}) {
    const job = await loadProject(projectId);
    // a project waiting in the line may be edited (the page allows it); one at work may not (the server refuses it too)
    if (isActive(job.state) && job.state !== "queued")
      throw new ToolError("busy", `project ${projectId} is being worked on right now (${job.state}); edit it when it is done, or stop it first`);
    const p = pageOf(job, page), chFont = job.options?.font || "";
    const normFont = (f) => (!f || f === chFont ? "" : f);
    const units = [], changed = [], before = [], bare = [];
    let models = 0;
    const seen = new Set();
    for (const it of items) {
      if (seen.has(it.line)) throw new ToolError("bad_arguments", `line ${it.line} is given twice`);
      seen.add(it.line);
      const u = unitOf(job, p, it.line), out = { id: u.id }, at = `page ${p.name} line ${u.id}`;
      const was = lineView(u);
      let touched = false;
      if ("text" in it && it.text !== (u.tr ?? "")) { out.tr = it.text; changed.push(`${at}: translation ${q(u.tr)} → ${q(it.text)}`); touched = true; }
      if ("keep" in it && !!it.keep !== !!u.keep) { out.keep = !!it.keep; changed.push(`${at}: ${it.keep ? "kept as original" : "translated (no longer kept as original)"}`); touched = true; }
      if ("size" in it && normScale(it.size) !== normScale(u.scale)) {
        out.scale = normScale(it.size) ?? 0;
        changed.push(`${at}: letter size ${u.scale ? `${u.scale}×` : "automatic"} → ${out.scale ? `${out.scale}×` : "automatic"}`); touched = true;
      }
      if ("font" in it && normFont(it.font) !== normFont(u.font)) {
        out.font = normFont(it.font);
        changed.push(`${at}: font ${u.font || "the project's"} → ${out.font || "the project's"}`); touched = true;
      }
      if ("direction" in it && (it.direction || "") !== (u.dir || "")) {
        out.dir = it.direction || "";
        const w = (d) => ({ v: "vertical", h: "horizontal" }[d] || "the project's");
        changed.push(`${at}: direction ${w(u.dir)} → ${w(out.dir)}`); touched = true;
      }
      let again = !!it.translate_again;
      if ("source" in it && spaces(it.source) !== spaces(u.src ?? "")) {
        if (!spaces(it.source)) throw new ToolError("bad_arguments", `${at}: the source text is empty (keep the line as original instead)`);
        out.src = spaces(it.source);
        changed.push(`${at}: source ${q(u.src)} → ${q(out.src)}`); touched = true;
        // as the page: a corrected source is translated again unless a new translation came with it
        if (!("translate_again" in it) && !("tr" in out)) again = defaultRetranslate;
      }
      if ("box" in it) {   // ▭ the line's text frame; null = automatic
        const nb = it.box === null ? null : normBox(it.box, p.w, p.h);
        if (it.box !== null && !nb)
          throw new ToolError("bad_arguments", `${at}: box is four numbers inside the page (x0 < x1, y0 < y1; the page is ${p.w ?? "?"} × ${p.h ?? "?"} px) or null`);
        if (!same(nb, u.box)) { out.box = nb; changed.push(`${at}: text frame ${boxText(u.box)} → ${boxText(nb)}`); touched = true; }
        // the size the frame keeps (move_line's first move of an automatic line; the server drops it on a resize)
        if (out.box && Number.isInteger(it.px) && it.px >= 9 && it.px <= 400) out.px = it.px;
      }
      // (no original text, or only a stray letter of the drawing: the model is never asked for such a line, so it is not sent)
      if (again && !("src" in out) && (u.stray || !spaces(u.src ?? ""))) { again = false; bare.push(u.id); }
      if (again) { out.retranslate = true; models++; changed.push(`${at}: translated again by the translator model (queued)`); touched = true; }
      if (touched) { units.push(out); before.push(was); }
    }
    let panels;   // ▭ undefined = not sent (the page's panels stay)
    if (opts.panels !== undefined) {
      const now = p.panels || [], who = p.panels_user ? "the user's" : "as found";
      if (opts.panels === null) {
        if (p.panels_user) { panels = null; changed.push(`page ${p.name}: panel frames ${who} (${now.length}) → as found`); }
      } else {
        const nb = opts.panels.map((b) => normBox(b, p.w, p.h)), bad = nb.indexOf(null);
        if (bad >= 0)
          throw new ToolError("bad_arguments", `panels[${bad}]: four numbers inside the page (x0 < x1, y0 < y1; the page is ${p.w ?? "?"} × ${p.h ?? "?"} px)`);
        // the same as in force = nothing to do (the server does not make the panels as found the user's either)
        if (!same(nb, now.map((b) => normBox(b, p.w, p.h)))) { panels = nb; changed.push(`page ${p.name}: panel frames ${who} (${now.length}) → the user's (${nb.length})`); }
      }
    }
    const none = bare.length ? `page ${p.name} line ${bare.join(", ")}: no original text to translate` : "";
    if (none && !units.length && panels === undefined)
      throw new ToolError("refused", `${none}: nothing was sent, changed or charged. Give the line's original text (source), then it is translated`);
    if (!units.length && panels === undefined) {
      const data = { project_id: job.id, page: p.name, changed: [], lines_before: [] };
      opts.finish?.(data, p, p);
      return result(`Nothing changed: page ${p.name} of project ${job.id} already has these values.`, data);
    }
    const r = await backend.edit(job.id, p.name, units, panels);
    const queued = Number(r?.queued || 0);
    const data = { project_id: job.id, page: p.name, changed, lines_before: before, model_runs: models, queued_lines: queued,
      lettering: queued ? "after the queued lines are translated" : "done" };
    if (panels !== undefined) data.panels_before = { panels: p.panels || [], panels_user: !!p.panels_user };
    if (host.route !== "local") data.lettering = "queued";   // (route C letters an edit as a task)
    if (opts.finish) {
      let after = null;
      if (host.route === "local" && !queued) { try { after = pageOf(await loadProject(job.id), p.name); } catch (e) { after = null; } }
      opts.finish(data, after, p);
    }
    return result(`Changed in project ${job.id}: ${changed.join("; ")}.${none ? ` Not translated again, ${none}.` : ""}`, data);
  }

  async function redo(args, what) {
    const job = await loadProject(args.project_id);
    const p = pageOf(job, args.page);
    await backend.redo(job.id, p.name, what);
    const after = await loadProject(job.id);
    const what2 = what === "read" ? "read, erased, translated and lettered again (its lines and hand edits were dropped)"
      : "translated and lettered again (its translations, also hand-made ones, were dropped)";
    const changed = [`page ${p.name}: ${what2}; queued`];
    return result(`Project ${job.id}: ${changed[0]}. Follow it with wait_for_project.`,
      { project_id: job.id, page: p.name, changed, model_runs: 1, state: after.state });
  }

  async function listRows() {
    const [list, fav, ord] = await Promise.all([backend.listProjects(), backend.favorites(), backend.orders()]);
    const jobs = list.jobs || [], stars = fav.projects || {}, own = ord.projects || [];
    const pos = new Map(own.map((id, i) => [String(id), i]));
    // the page's order: projects not in the own order first (newest first), then the own order; the starred ones on top
    const ordered = [...jobs.filter((j) => !pos.has(j.id)), ...jobs.filter((j) => pos.has(j.id)).sort((a, b) => pos.get(a.id) - pos.get(b.id))];
    const starred = ordered.filter((j) => stars[j.id] !== undefined).sort((a, b) => stars[b.id] - stars[a.id]);
    const rows = [...starred, ...ordered.filter((j) => stars[j.id] === undefined)].map((j) => ({
      ...head(j), pages: j.n_pages ?? null, lettered: j.n_done ?? null, starred: stars[j.id] !== undefined }));
    return { rows, current: list.current ?? null, queue: list.queue || [] };
  }
  async function mustExist(ids) {
    const { rows } = await listRows(), have = new Set(rows.map((r) => r.id));
    const missing = ids.filter((id) => !have.has(id));
    if (missing.length) throw new ToolError("not_found", `no project ${missing.join(", ")}`);
    return rows;
  }

  // ---- 🎨 a page's drawing (spec: page drawing edits §5): the project's lettered page, read, changed, stored
  async function drawPage(projectId, page) {
    const j = await loadProject(projectId), p = pageOf(j, page);
    if (!p.done) throw new ToolError("not_found", `page ${p.name} of project ${j.id} is not lettered yet: a drawing lies over the lettered page`);
    if (p.w && p.h && (p.w > D.MAX_SIDE || p.h > D.MAX_SIDE || p.w * p.h > D.MAX_PIXELS))
      throw new ToolError("too_big", `page ${p.name} is ${p.w} × ${p.h} px; drawing works on pages up to ${D.MAX_PIXELS} px`);
    return { j, p };
  }
  const staleErr = (p) => new ToolError("stale", `the drawing of page ${p.name} changed meanwhile: read it again (get_page_drawing or list_fill_areas), then repeat the call`);
  /** One change of a page's drawing: read it (page + layers), let work(s) make the new state, store it against the rev it
   *  was read at. When the page was changed meanwhile (stale), once more from a fresh read; then the stale answer.
   *  work(s) -> {save: {frames?, mul?, top?, frames_png?} | null (nothing to store), data, text}; data gets rev. */
  async function drawChange(a, work, { pinRev } = {}) {
    const { j, p } = await drawPage(a.project_id, a.page);
    for (let attempt = 0; ; attempt++) {
      const s = await backend.drawLoad(j.id, p.name);
      if (pinRev != null && s.rev !== pinRev) throw staleErr(p);
      s.frames = Array.isArray(s.frames) ? s.frames : [];
      let out;
      try { out = work(s, p, j); } catch (e) { throw drawErr(e); }
      const base = { project_id: j.id, page: p.name };
      if (!out.save) return result(out.text, { ...base, ...out.data, rev: s.rev, changed: [] });
      const save = { ...out.save };
      if (s.stale_size) {   // layers of an older page size: every part is sent again, so none of them stays
        const W = s.page.width, H = s.page.height;
        if (!("mul" in save)) save.mul = orNull(s.mul);
        if (!("top" in save)) save.top = orNull(s.top);
        if (!("frames" in save)) save.frames = s.frames;
        save.frames_png = framesLayer(W, H, save.frames);
      }
      try {
        const r = await backend.drawSave(j.id, p.name, { base_rev: s.rev, ...save });
        return result(out.text, { ...base, ...out.data, rev: r.rev, changed: out.changed || [] });
      } catch (e) {
        if (e?.code !== "stale") throw e;
        if (attempt >= 1 || pinRev != null) throw staleErr(p);
      }
    }
  }
  function frameOf(frames, id, p) {
    const f = frames.find((x) => x.id === id);
    if (!f) throw new ToolError("not_found", `no frame shape ${id} on page ${p.name} (shapes: ${frames.map((x) => x.id).join(", ") || "none"})`);
    return f;
  }
  // ---- ↶ ↷ the page's history: the same steps the page's Undo / Redo buttons take, whoever made them
  const hasHistory = () => byName.has("get_history");   // offered on this route: undo_drawing and get_page_drawing follow it
  /** A history refusal of the back end -> the sentence an agent can act on (the code stays). */
  function historyErr(e, p) {
    if (e?.code === "history_locked") {
      const locked = e.extra?.locked || "running";
      return new ToolError("history_locked", lockText(locked, p.name), { locked });
    }
    if (e?.code === "no_undo") return new ToolError("no_undo", `page ${p.name} has nothing to undo: it is as its first lettering left it (the base; older steps fold into it after 30); get_history lists its steps`);
    if (e?.code === "no_redo") return new ToolError("no_redo", `page ${p.name} has nothing to redo: no step is undone (a new change drops the undone ones); get_history lists its steps`);
    return e;
  }
  const isDrawStep = (s) => !!s && (s.what === "draw" || s.what === "draw_clear");
  const isMarkStep = (s) => !!s && (s.what === "hide" || s.what === "show");   // 🙈 only the page's mark: nothing is lettered
  // (the hosted service puts the page back from its saved copy; this app letters it again)
  const FOLLOW = ` The page is ${host.route !== "local" ? "being put back" : "lettered again"}: follow it with wait_for_project.`;
  async function historyStep(a, dir) {
    const j = await loadProject(a.project_id), p = pageOf(j, a.page, { hidden: true });   // (↶ of a hide shows the page)
    let h;
    try { h = await (dir === "undo" ? backend.historyUndo(j.id, p.name) : backend.historyRedo(j.id, p.name)); }
    catch (e) { throw historyErr(e, p); }
    const v = historyView(h);
    if (h.cancelled) {   // unfinished work of the translator model on this page was called off: no step moved
      const what = { read: "the re-read", translate: "the re-translate", line: "the lines sent to the translator model" }[h.cancelled] || "the unfinished work";
      const queued = host.route !== "local" || !!h.queued;
      return result(`Project ${j.id} page ${p.name}: called off ${what} that did not end; the page is lettered as it was before, no step of its history moved.`
        + (queued ? FOLLOW : ""),
        { project_id: j.id, page: p.name, undone: null, cancelled: h.cancelled, history: v, lettering: queued ? "queued" : "done",
          changed: [`page ${p.name}: called off: ${what}`] });
    }
    // after an undo the undone step is the first of the redo tail; after a redo it is the newest applied one
    const s = dir === "undo" ? v.steps[v.cursor] : v.steps[v.cursor - 1];
    const word = dir === "undo" ? "undone" : "redone";
    const said = s ? s.said : "a step";
    const data = { project_id: j.id, page: p.name, [word]: s || null, history: v, changed: [`page ${p.name}: ${word}: ${said}`] };
    const text = !s || isDrawStep(s) || isMarkStep(s) ? "none" : host.route !== "local" || h.queued ? "queued" : "done";
    data.lettering = text;   // a text step is a task of its own (hosted: one sealed edit task, free); a drawing or hide step is not
    if (isMarkStep(s)) data.hidden = (s.what === "hide") === (dir === "redo");   // 🙈 the page's mark after the step
    const next = [v.can_undo ? "can undo" : "nothing more to undo", v.can_redo ? "can redo" : "nothing to redo"].join(", ");
    return result(`Project ${j.id} page ${p.name}: ${word} ${said}${s ? ` (step ${s.id})` : ""}; ${next}.`
      + (text === "queued" ? FOLLOW : ""), data);
  }

  // ---- 🔍 find and replace, 📛 names: searched in the project detail with the find core; changed through editMany
  const runFind = host.runFind || backend.runFind || null;
  /** A find core refusal -> bad_arguments with its sentence (a pattern's own message; slow_pattern by its name). */
  function findErr(e) {
    if (e instanceof ToolError) return e;
    if (e?.code === "slow_pattern") return new ToolError("bad_arguments", "slow_pattern: this pattern takes too long on this project; make it simpler");
    if (e?.code === "bad_pattern") return new ToolError("bad_arguments", `the pattern cannot be used: ${e.message}`);
    if (e?.code === "bad_query" || e?.code === "bad_name") return new ToolError("bad_arguments", e.message);
    return e;
  }
  /** What the find core reads of a project (a worker gets a copy of this, not the whole detail). */
  const slim = (j) => ({ options: { src: j.options?.src, dst: j.options?.dst }, pages: (j.pages || []).map((p) => ({ name: p.name,
    units: (p.units || []).map((u) => ({ id: u.id, src: u.src ?? "", tr: u.tr ?? "", keep: !!u.keep, pending: !!u.pending })) })) });
  /** One call of the find core: a pattern off the main thread with the host's time limit, plain text here. */
  async function search(op, job, q, ...rest) {
    try {
      if (q.regex && runFind) return await runFind(op, [slim(job), q, ...rest]);
      return F[op](job, q, ...rest);
    } catch (e) { throw findErr(e); }
  }
  /** The arguments of find_in_project / replace_in_project as the find core's query (pages by their names). */
  function queryOf(j, a, where) {
    const q = { query: a.query, in: where, match_case: !!a.match_case, whole_word: !!a.whole_word, regex: !!a.regex };
    if (a.source_contains) q.source_contains = a.source_contains;
    if (a.pages) q.pages = [...new Set(a.pages.map((x) => pageOf(j, x).name))];
    return q;
  }
  const atWork = (j) => isActive(j.state) && j.state !== "queued";
  /** The multi-page edit (docs/CONTRACT.md §5 POST …/edits): the lines' new texts of many pages, one history step per
   *  page, one lettering. A Willtoon without it (info.features.edits is not true)
   *  still takes the lines of ONE page as that page's own edit; more is not_available.
   *  -> {pages: [{page, lines, step}], lines, skipped: [{page, line, why}], lettering} */
  async function sendEdits(j, what, pages, names) {
    const queued = host.route !== "local";
    if ((await info()).features?.edits) {
      const r = await backend.editMany(j.id, { what, ...(pages.length ? { pages } : {}), ...(names ? { names } : {}) }) || {};
      const done = Array.isArray(r.pages) ? r.pages : pages.map((p) => ({ page: p.page, lines: p.units.length, step: null }));
      return { pages: done, lines: Number.isInteger(r.lines) ? r.lines : done.reduce((n, p) => n + (p.lines || 0), 0),
        skipped: Array.isArray(r.skipped) ? r.skipped : [], lettering: r.lettering || (!pages.length ? "none" : queued ? "queued" : "done") };
    }
    if (names) throw new ToolError("not_available", "this Willtoon cannot change the proper nouns through an agent yet (it has no multi-page edit); get_names can read them");
    if (pages.length > 1)
      throw new ToolError("not_available", `this Willtoon cannot change several pages at once yet: give pages with one page (this change touches ${pages.length}: ${short(pages.map((p) => p.page).join(", "), 120)})`);
    const p = pages[0];
    await backend.edit(j.id, p.page, p.units.map((u) => ({ id: u.id, tr: u.tr })));
    return { pages: [{ page: p.page, lines: p.units.length, step: null }], lines: p.units.length, skipped: [], lettering: queued ? "queued" : "done" };
  }
  /** A plan (find core) sent and answered as the two tools answer it: what was changed per page, the lines the plan or
   *  the server left alone, and the first 50 changes as sentences. */
  async function applyPlan(j, what, plan, names) {
    const r = await sendEdits(j, what, plan.pages, names);
    const left = new Set(r.skipped.map((s) => `${s.page}\u0000${s.line}`));
    const changed = [];
    let hits = 0, lines = 0, k = 0;
    for (const p of plan.pages) for (const u of p.units) {
      const n = plan.per[k++];
      if (left.has(`${p.page}\u0000${u.id}`)) continue;
      hits += n; lines++;
      if (changed.length < 50) changed.push(`page ${p.page} line ${u.id}: translation ${q(u.was)} → ${q(u.tr)}`);
    }
    if (lines > 50) changed.push(`… and ${lines - 50} more`);
    return { hits, lines, pages: r.pages, skipped: [...plan.skipped, ...r.skipped], changed, lettering: lines ? r.lettering : "none" };
  }
  const follow = (lettering) => (lettering === "queued" ? " The pages are lettered again: follow it with wait_for_project." : "");
  const oneLine = (s, what) => {
    const t = String(s).normalize("NFC").trim();
    // (the find core's rule, the server's: no control character, line or paragraph separator, half character)
    if (F.badName(t)) throw new ToolError("bad_arguments", `${what}: a name is 1 to ${F.LIMITS.name} characters on one line, without control characters`);
    return t;
  };

  const colorArg = (c, what) => { try { return D.normColor(c); } catch (e) { throw new ToolError("bad_arguments", `${what}: a colour "#rrggbb", got ${JSON.stringify(c)}`); } };
  const shapeText = (f) => `${f.pts.length} corners, ${f.width} px, ${f.color}${f.cover ? ", cover on" : ""}`;

  const T = {
    async get_app_info() {
      const i = await info();
      const languages = {};
      for (const [code, L] of Object.entries(i.langs || {})) {
        languages[code] = { name: L.name, native: L.native,
          // a target-only language (a new one) cannot be read: only a language with a source profile says how pages read
          as_source: L.source ? { reads_right_to_left: !!L.source.page_rtl, strip_ratio: L.source.strip_ratio ?? 0 } : null,
          // `caps` = the target's DEFAULT (on for en / es / pt / de, off for the rest — a user may still set it either way),
          // `honorifics` = whether the target offers the option at all (a target without it refuses the value). The same
          // flags the page's form and ⚙ box read, so an agent need not guess them from a prose list
          as_target: { fonts: L.target?.fonts || {}, default_font: L.target?.default_font || "", directions: L.target?.directions || ["horizontal"],
            usual_size: L.target?.size_factor ?? 1, caps: !!L.target?.caps, honorifics: !!L.target?.honorifics } };
      }
      const ins = i.installed || {};
      // `exports` = the kinds of file this server's download route builds (transapp/server.py DOWNLOAD_KINDS, the same
      // list GET /api/info carries and the page's Export box reads), so an agent knows which of export_project /
      // export_script / export_psd this server serves before calling one; a server too old to send the list gives [].
      const data = { version: i.version, languages, sources: i.sources || [], limits: i.limits || {}, links: (i.features || {}).links !== false,
        exports: Array.isArray(i.exports) ? i.exports : [],
        ready_to_translate: !!(ins.layout && ins.lama && ins.llm), pictures_allowed: !!host.picturesAllowed,
        models: Object.keys(i.models || {}) };
      // name them when the list is short (a whole sentence past a handful of kinds would bury the rest of the line)
      const ex = data.exports.length && data.exports.length <= 5 ? `; exports ${data.exports.join(", ")}` : "";
      return result(`Willtoon ${i.version}: languages ${Object.keys(languages).join(", ")}${ex}; ${data.ready_to_translate ? "ready to translate" : "not set up to translate yet"}.`, data);
    },
    async list_projects() {
      const { rows, current, queue } = await listRows();
      return result(`${rows.length} project(s)${current ? `; at work: ${current}` : ""}.`, { projects: rows, at_work: current, waiting: queue });
    },
    async get_project(a) {
      const j = await loadProject(a.project_id), o = j.options || {};
      let at = 0;   // a position counts the pages the reader shows: a hidden page has none
      const pages = (j.pages || []).map((p) => ({ page: p.name, position: p.hidden ? null : ++at, hidden: !!p.hidden, lettered: !!p.done,
        lines: p.units.length, kept: p.units.filter((u) => u.keep).length, waiting: p.units.filter((u) => u.pending).length,
        not_fitting: p.units.filter((u) => u.fit?.overflow).length, flagged: p.units.filter(flagged).length,
        unsure: p.units.filter((u) => u.low).length }));
      const hiddenPages = pages.filter((p) => p.hidden).length;
      const data = { ...head(j), options: { font: o.font, size: o.size, direction: o.direction, caps: o.caps, honorifics: o.honorifics,
        sfx: o.sfx, picture: o.picture, rtl: o.rtl, strip: o.strip }, page_turning_right_to_left: !!j.reader?.rtl,
        strip_view: !!j.reader?.strip, links: j.urls || [], uploads: (j.uploads || []).length, redo: j.redo || [], pages,
        hidden_pages: hiddenPages };
      const done = pages.filter((p) => p.lettered && !p.hidden).length;
      return result(`${q(j.title || j.id)} (${j.id}) · ${o.src} → ${o.dst} · ${j.state} · ${done}/${pages.length - hiddenPages} pages lettered`
        + `${hiddenPages ? ` · ${hiddenPages} hidden (left out of the reader and every export)` : ""}.${asks(j)}`, data);
    },
    async get_page_lines(a) {
      const j = await loadProject(a.project_id), p = pageOf(j, a.page);
      const want = a.lines ? new Set(a.lines) : null;
      const lines = p.units.filter((u) => !want || want.has(u.id)).map(lineView);
      const blank = lines.filter((l) => l.unread).length;
      return result(`Project ${j.id} page ${p.name} (${j.options?.src} → ${j.options?.dst}): ${lines.length} line(s)${blank
        ? ` (${blank} without a reading: drawn lettering kept as it is, marked unread)` : ""}${p.done ? "" : "; not lettered yet"}.`,
        { project_id: j.id, page: p.name, from: j.options?.src, to: j.options?.dst, project_font: j.options?.font || "", lettered: !!p.done,
          size: { w: p.w ?? null, h: p.h ?? null }, panels: p.panels || [], panels_user: !!p.panels_user, lines });
    },
    async get_page_picture(a) {
      if (!host.picturesAllowed) throw new ToolError("pictures_off", "the user has not allowed this agent to see the pictures; work with get_page_lines");
      const j = await loadProject(a.project_id), p = pageOf(j, a.page), which = a.which || "translated";
      const kind = { original: "src", translated: "out", erased: "clean" }[which];
      if (kind === "out" && !p.done) throw new ToolError("not_found", `page ${p.name} is not lettered yet; ask for which: "original"`);
      const pic = await backend.picture(j.id, kind, kind === "src" ? p.src || p.name : p.name);
      if (pic.bytes.length > MAX_PICTURE_BYTES) throw new ToolError("too_big", `the picture is ${Math.round(pic.bytes.length / 1048576)} MB; at most ${MAX_PICTURE_BYTES / 1048576} MB are sent`);
      return { content: [{ type: "image", data: toBase64(pic.bytes), mimeType: pic.mimeType },
        { type: "text", text: `Project ${j.id} page ${p.name}: the ${which} picture (${p.w || "?"} × ${p.h || "?"} px).` }],
        structuredContent: { project_id: j.id, page: p.name, which, width: p.w ?? null, height: p.h ?? null, mime_type: pic.mimeType, bytes: pic.bytes.length },
        isError: false };
    },
    async wait_for_project(a, ctx) {
      const until = Date.now() + 1000 * (a.timeout_seconds || 60);
      let row, ask = "";
      for (;;) {
        row = (await listRows()).rows.find((r) => r.id === a.project_id);
        if (!row) throw new ToolError("not_found", `no project ${a.project_id}`);
        if (!(isActive(row.state) || (row.state === "done" && row.signs_to_come)) || Date.now() >= until || ctx?.cancelled?.()) break;
        await new Promise((r) => setTimeout(r, WAIT_STEP_MS));
      }
      const signs = row.state === "done" ? row.signs_to_come : null, working = isActive(row.state) || !!signs;
      if (row.question) { const j = await loadProject(row.id), w = questionOf(j); if (w) { row.question = w; ask = asks(j); } }   // (both languages, also on the hosted service)
      if (signs) return result(`Project ${row.id} is done: ${row.lettered ?? 0}/${row.pages ?? "?"} pages lettered. The signs and sound effects of ${signs.left} page(s) are still being improved: `
        + "the pages can be read, edited and exported as they are now; wait again for the rest.", { ...row, still_working: true });
      return result(working ? `Project ${row.id} is still ${row.state} (${row.lettered ?? 0}/${row.pages ?? "?"} pages lettered); wait again.`
        : `Project ${row.id} is ${row.state}: ${row.lettered ?? 0}/${row.pages ?? "?"} pages lettered.${row.error ? " Error: " + row.error : ""}${ask}`,
      { ...row, still_working: working });
    },
    async get_settings() {
      return result("The current settings.", { settings: await backend.settings() });
    },
    async get_translator_status() {
      const s = await backend.llm();
      return result(`Translator model: ${s.loading ? "loading" : s.loaded ? (s.busy ? "working" : "loaded") : "not loaded"}.`, { translator: s });
    },
    edit_line: (a) => applyEdits(a.project_id, a.page, [{ line: a.line, text: a.text }], true),
    set_line_keep: (a) => applyEdits(a.project_id, a.page, [{ line: a.line, keep: a.keep }], true),
    async set_line_style(a) {
      if (!("size" in a) && !("font" in a) && !("direction" in a)) throw new ToolError("bad_arguments", "give size, font or direction");
      const it = { line: a.line };
      for (const k of ["size", "font", "direction"]) if (k in a) it[k] = a[k];
      return applyEdits(a.project_id, a.page, [it], true);
    },
    correct_source(a) {
      const it = { line: a.line, source: a.source };
      if ("text" in a) it.text = a.text;
      if ("translate_again" in a) it.translate_again = a.translate_again;
      else if (!("text" in a)) it.translate_again = true;
      return applyEdits(a.project_id, a.page, [it], true);
    },
    translate_line_again: (a) => applyEdits(a.project_id, a.page, [{ line: a.line, translate_again: true }], true),
    // ▭ frames (SPEC_FrameEdit §6): hand edits like a size, no model run; the answer is read back from the lettered page
    set_line_frame: (a) => applyEdits(a.project_id, a.page, [{ line: a.line, box: a.box }], true, {
      finish(data, after, p) {
        const u = after?.units.find((x) => x.id === a.line);
        data.line = a.line;
        data.box = u ? u.box ?? null : normBox(a.box, p.w, p.h);
        // a hand frame is set in exactly itself; an automatic one is known after the lettering
        data.area = u ? u.area ?? null : data.box;
        if (!u && !data.box) data.area_note = "the automatic area is known once the page is lettered again: get_page_lines after wait_for_project";
      },
    }),
    set_panel_frames: (a) => applyEdits(a.project_id, a.page, [], true, {
      panels: a.panels,
      finish(data, after) {
        data.order = after ? after.units.map((u) => u.id) : null;
        data.panels = after ? after.panels || [] : null;
        data.panels_user = after ? !!after.panels_user : null;
        if (!after) data.order_note = "the new order is known once the edit is done: get_page_lines after wait_for_project";
      },
    }),
    apply_page_edits: (a) => applyEdits(a.project_id, a.page, a.lines, true, { panels: "panels" in a ? a.panels : undefined }),
    // ✥ a line's letters moved by (dx, dy): its present frame (the hand one, else where it was lettered) shifted with its
    // size, cut at the page's edges; then exactly set_line_frame. The first move of an automatic line also gives `px`,
    // the size its letters have, so that the letterer keeps size and line count in the new frame
    async move_line(a) {
      const j = await loadProject(a.project_id), p = pageOf(j, a.page), u = unitOf(j, p, a.line);
      if (u.keep) throw new ToolError("refused", `line ${u.id} is kept as original: it has no lettering to move; set_line_keep false first`);
      const base = normBox(u.box ?? u.area, p.w, p.h);
      if (!base) throw new ToolError("not_found", `line ${u.id} on page ${p.name} is not lettered yet, so it has no place to move from: wait_for_project, then try again`);
      const cut = (d, back, on) => Math.max(-back, Math.min(on, Math.round(d))) || 0;   // (|| 0: no -0 in the answer)
      const dx = cut(a.dx, base[0], Math.floor(p.w) - base[2]), dy = cut(a.dy, base[1], Math.floor(p.h) - base[3]);
      const more = { line: u.id, moved: [dx, dy], clamped: dx !== Math.round(a.dx) || dy !== Math.round(a.dy), lettered_px_before: u.fit?.size ?? null };
      if (!dx && !dy) {
        return result(`Nothing changed: line ${u.id} on page ${p.name} stays where it is${more.clamped ? " (it is at the page's edge)" : ""}.`,
          { project_id: j.id, page: p.name, changed: [], lines_before: [], ...more, box: u.box ?? null, area: u.area ?? null,
            lettered_px: u.fit?.size ?? null, faults: faultsOf(u) });
      }
      const box = [base[0] + dx, base[1] + dy, base[2] + dx, base[3] + dy];
      const keep = !u.box && Number.isInteger(u.fit?.size) ? { px: u.fit.size } : {};
      return applyEdits(j.id, p.name, [{ line: u.id, box, ...keep }], true, {
        finish(data, after) {
          const n = after?.units.find((x) => x.id === u.id);
          Object.assign(data, more);
          data.box = n ? n.box ?? null : box;
          data.area = n ? n.area ?? null : box;   // a hand frame is set in exactly itself
          data.lettered_px = n ? n.fit?.size ?? null : null;   // known once the page is lettered (hosted: after the task)
          data.faults = n ? faultsOf(n) : null;
        },
      });
    },
    // ---- 🔍 find and replace over the whole project (no model run; the search runs here, the server gets new texts);
    // a hidden page is not searched (seen), and naming one in `pages` / `only` is the `hidden` refusal (pageOf)
    async find_in_project(a) {
      const j = await loadProject(a.project_id), query = queryOf(j, a, a.in || "translation");
      query.limit = a.limit ?? 200;
      const r = await search("findInProject", seen(j), query);
      const near = a.context ?? 1, pages = new Map(shown(j).map((p) => [p.name, p.units || []]));
      const row = (u) => ({ line: u.id, source: u.src ?? "", translation: u.tr ?? "" });
      const hits = r.hits.map((h) => {
        const us = pages.get(h.page) || [], i = us.findIndex((u) => u.id === h.line), u = us[i] || {};
        return { page: h.page, line: h.line, start: h.start, end: h.end, match: h.match, source: u.src ?? "", translation: u.tr ?? "", state: h.state,
          before: i < 0 ? [] : us.slice(Math.max(0, i - near), i).map(row), after: i < 0 ? [] : us.slice(i + 1, i + 1 + near).map(row) };
      });
      const data = { project_id: j.id, in: query.in, total: r.total, pages: r.pages, truncated: r.truncated, hits };
      if (r.empty_pattern) data.empty_pattern = true;
      return result(`Project ${j.id}: ${r.total} hit(s) of ${q(a.query)} in the ${query.in === "source" ? "source texts" : "translations"} on ${r.pages} page(s)`
        + `${r.truncated ? `; the first ${hits.length} are listed` : ""}${r.empty_pattern ? "; the pattern matches only the empty text" : ""}.`, data);
    },
    async replace_in_project(a) {
      const j = await loadProject(a.project_id), query = queryOf(j, a, "translation");
      const only = a.only ? a.only.map((o) => ({ page: pageOf(j, o.page).name, line: o.line })) : undefined;
      const plan = await search("replacePlan", seen(j), query, a.replacement, only);
      if ("expect_total" in a && plan.total !== a.expect_total)
        throw new ToolError("stale", `the search gives ${plan.total} hit(s) now, not ${a.expect_total}: nothing was changed; read the hits again with find_in_project`);
      const head2 = { project_id: j.id, total: plan.total };
      if (a.dry_run) {
        return result(`Dry run, nothing changed: ${plan.hits} hit(s) in ${plan.lines} line(s) on ${plan.pages.length} page(s) of project ${j.id} would be replaced; ${plan.skipped.length} line(s) would be left.`,
          { ...head2, hits: plan.hits, lines: plan.lines, pages: plan.pages.map((p) => ({ page: p.page, lines: p.units.length, step: null })),
            skipped: plan.skipped, preview: plan.preview, changed: [], lettering: "none", dry_run: true });
      }
      if (!plan.pages.length) {
        return result(`Nothing changed in project ${j.id}: ${plan.total ? `${plan.total} hit(s), none of them in a line that can be changed` : `no hit of ${q(a.query)}`}.`,
          { ...head2, hits: 0, lines: 0, pages: [], skipped: plan.skipped, changed: [], lettering: "none" });
      }
      if (atWork(j)) throw new ToolError("busy", `project ${j.id} is being worked on right now (${j.state}); replace when it is done, or stop it first`);
      const r = await applyPlan(j, "replace", plan);
      return result(`Project ${j.id}: replaced ${r.hits} hit(s) in ${r.lines} line(s) on ${r.pages.length} page(s); ${r.skipped.length} line(s) left as they were.${follow(r.lettering)}`,
        { ...head2, ...r });
    },
    // ---- 📛 the project's names: the glossary with what a person or an agent set (docs/CONTRACT.md §2.1 names)
    async get_names(a) {
      const j = seen(await loadProject(a.project_id)), names = F.nameRows(j);   // (the names as the shown pages use them)
      const later = Array.isArray(j.names?.later) ? j.names.later.filter((l) => l && typeof l.src === "string" && typeof l.to === "string" && l.to) : [];
      const pending_updates = later.map((l) => {
        let lines = 0;
        try { lines = l.from ? F.namePlan(j, l.src, [l.from], l.to).lines : 0; } catch (e) { lines = 0; }
        return { source: l.src, from: l.from || "", to: l.to, lines };
      });
      const look = names.filter((n) => n.check.includes("differs") || n.check.includes("reading")).length;
      return result(`Project ${j.id} (${j.options?.src} → ${j.options?.dst}): ${names.length} name(s), ${look} to look at${pending_updates.length ? `; ${pending_updates.length} changed while translating, earlier lines not updated yet` : ""}.`,
        { project_id: j.id, from: j.options?.src, to: j.options?.dst, names, not_names: Array.isArray(j.names?.off) ? j.names.off : [], pending_updates });
    },
    async set_name(a) {
      const j = seen(await loadProject(a.project_id)), source = oneLine(a.source, "source");   // (a hidden page's lines stay)
      const gl = j.glossary || {}, mine = j.names?.set || {}, off = Array.isArray(j.names?.off) ? j.names.off : [];
      const before = typeof gl[source] === "string" ? gl[source] : null;
      const answer = (text, more) => result(text, { project_id: j.id, source, reading_before: before, changed: [], lines: 0, pages: [], unmatched: [], skipped: [], lettering: "none", ...more });
      // (route C: a change of the list alone is queued too)
      const task = host.route !== "local" ? " Queued: follow it with wait_for_project." : "";
      if (a.reading === null) {   // not a name: off the list, blocked for the translator
        if (before === null && off.includes(source)) return answer(`Nothing changed: ${q(source)} already is no name in project ${j.id}.`, { reading: null });
        await sendEdits(j, "names", [], { set: { [source]: null } });
        return answer(`Project ${j.id}: ${q(source)} is no name any more; the translator stops using it. No line was changed.${task}`,
          { reading: null, changed: [`name ${q(source)}: taken off the list${before === null ? "" : ` (was ${q(before)})`}`] });
      }
      if (a.reading === "") {   // back to the translator: neither set nor blocked
        if (!(source in mine) && !off.includes(source)) return answer(`Nothing changed: ${q(source)} already is the translator's to choose in project ${j.id}.`, { reading: before });
        await sendEdits(j, "names", [], { set: { [source]: "" } });
        return answer(`Project ${j.id}: ${q(source)} is the translator's to choose again${before === null ? "" : ` (it stays ${q(before)} until the translator changes it)`}.${task}`,
          { reading: before, changed: [`name ${q(source)}: given back to the translator`] });
      }
      const reading = oneLine(a.reading, "reading");
      // changed while the project was being translated (names.later): its earlier lines still hold the reading before it
      const later = (Array.isArray(j.names?.later) ? j.names.later : []).filter((l) => l && l.src === source);
      const from = [...new Set([before, ...later.map((l) => l.from), ...(a.also_replace || [])].filter((f) => typeof f === "string").map((f) => f.normalize("NFC").trim()))]
        .filter((f) => f && f !== reading);
      let plan = null;
      if (a.update_lines !== false) { try { plan = F.namePlan(j, source, from, reading); } catch (e) { throw findErr(e); } }
      const running = atWork(j), inForce = before === reading && mine[source]?.tr === reading;
      const pages = plan && !running ? plan.pages : [];
      const names = {};
      if (!inForce) names.set = { [source]: reading };
      if (later.length && !running && plan) names.done = [source];
      const unmatched = (plan?.unmatched || []).slice(0, 200).map((m) => ({ ...m, translation: pageOf(j, m.page).units.find((u) => u.id === m.line)?.tr ?? "" }));
      const more = { reading, unmatched };
      if ((plan?.unmatched.length || 0) > unmatched.length) more.unmatched_more = plan.unmatched.length - unmatched.length;
      if (!pages.length && !Object.keys(names).length)
        return answer(`Nothing changed: ${q(source)} already is ${q(reading)} in project ${j.id}, and no line holds another spelling given.`, { ...more, skipped: plan?.skipped || [] });
      const said = inForce ? [] : [before === null ? `name ${q(source)}: added as ${q(reading)} (the agent's)`
        : before === reading ? `name ${q(source)}: ${q(reading)} is the agent's now (the translator no longer changes it)`
          : `name ${q(source)}: ${q(before)} → ${q(reading)} (the agent's)`];
      if (!pages.length) {
        await sendEdits(j, "names", [], names);
        const note = running ? `project ${j.id} is being translated (${j.state}): the pages still to come use the reading; the earlier lines keep the old spelling until set_name is called again when it is done (get_names lists them under pending_updates)` : "";
        return answer(`Project ${j.id}: ${q(source)} is written ${q(reading)} from now on; no line was changed${running ? " (the project is being translated: earlier lines wait)" : ""}.${task}`,
          { ...more, changed: said, skipped: plan && !running ? plan.skipped : [], ...(note ? { note } : {}) });
      }
      const r = await applyPlan(j, "names", { ...plan, pages }, Object.keys(names).length ? names : undefined);
      return answer(`Project ${j.id}: ${q(source)} is written ${q(reading)}; ${r.lines} line(s) updated on ${r.pages.length} page(s)`
        + `${unmatched.length ? `; ${plan.unmatched.length} line(s) print the name but write it another way (unmatched)` : ""}.${follow(r.lettering)}`,
        { ...more, lines: r.lines, pages: r.pages, skipped: r.skipped, changed: [...said, ...r.changed], lettering: r.lettering, hits: r.hits });
    },
    // ---- 🎨 drawing (no model run; the lettered page itself never changes)
    async get_page_drawing(a) {
      const { j, p } = await drawPage(a.project_id, a.page);
      const s = await backend.drawInfo(j.id, p.name);
      const parts = new Set(s.parts || []);
      const size = Array.isArray(s.size) ? { w: s.size[0], h: s.size[1] } : { w: p.w ?? null, h: p.h ?? null };
      let undo = !!s.undo;
      if (hasHistory()) {   // the page's history: undo_drawing works when its newest step is a drawing step, not undone
        try {
          const h = historyView(await backend.history(j.id, p.name));
          undo = !h.locked && h.can_undo && h.cursor === h.steps.length && isDrawStep(h.steps[h.cursor - 1]);
        } catch (e) { if (!(e instanceof ToolError)) throw e; }
      }
      const data = { project_id: j.id, page: p.name, rev: s.rev || 0, size, frames: s.frames || [],
        layers: { mul: parts.has("mul"), top: parts.has("top"), frames: parts.has("frames") }, undo };
      if (s.stale_size) data.stale_size = true;
      const what = D.DRAW_PARTS.filter((k) => parts.has(k));
      return result(`Project ${j.id} page ${p.name}: drawing rev ${data.rev}; ${what.length ? `layers ${what.join(", ")}` : "no layers"}; ${data.frames.length} frame shape(s)`
        + `${s.stale_size ? "; the layers are of an older page size (the next change replaces them)" : ""}.`, data);
    },
    async list_fill_areas(a) {
      const { j, p } = await drawPage(a.project_id, a.page);
      const s = await backend.drawLoad(j.id, p.name);
      s.frames = Array.isArray(s.frames) ? s.frames : [];
      const gap = a.gap ?? D.DEFAULT_GAP, tol = a.tol ?? D.DEFAULT_TOL, min_area = a.min_area ?? D.DEFAULT_MIN_AREA;
      let areas;
      try { const c = drawnPage(s); areas = D.listAreas(c.data, c.width, c.height, { gap, tol, min_area }); } catch (e) { throw drawErr(e); }
      return result(`Project ${j.id} page ${p.name}: ${areas.length} closed area(s) (gap ${gap}, tol ${tol}, min_area ${min_area}), rev ${s.rev}.`,
        { project_id: j.id, page: p.name, rev: s.rev, size: { w: s.page.width, h: s.page.height }, gap, tol, min_area, areas });
    },
    // the colour and the line's width at points of the page as it looks with its drawing (text only: no picture needed)
    async get_page_colors(a) {
      const { j, p } = await drawPage(a.project_id, a.page);
      const s = await backend.drawLoad(j.id, p.name);
      s.frames = Array.isArray(s.frames) ? s.frames : [];
      const W = s.page.width, H = s.page.height;
      a.points.forEach(([x, y], i) => {
        if (Math.round(x) < 0 || Math.round(y) < 0 || Math.round(x) >= W || Math.round(y) >= H)
          throw new ToolError("bad_arguments", `points[${i}] [${x}, ${y}] is outside the page (${W} × ${H} px)`);
      });
      let colors;
      try { const c = drawnPage(s); colors = a.points.map(([x, y]) => ({ at: [x, y], color: D.colorAt(c, x, y), line_width: D.lineWidthAt(c, x, y) })); }
      catch (e) { throw drawErr(e); }
      return result(`Project ${j.id} page ${p.name}: ${colors.map((c) => `${c.color}${c.line_width ? ` (a line about ${c.line_width} px wide)` : ""}`).slice(0, 10).join(", ")}`
        + `${colors.length > 10 ? ` … (${colors.length} points)` : ""}; rev ${s.rev}.`,
        { project_id: j.id, page: p.name, rev: s.rev, size: { w: W, h: H }, colors });
    },
    fill_area(a) {
      if (("at" in a) === ("area" in a)) throw new ToolError("bad_arguments", "give at [x, y] or area n (one of them)");
      if ("rev" in a && !("area" in a)) throw new ToolError("bad_arguments", "rev goes with area (the rev list_fill_areas answered)");
      const color = colorArg(a.color, "color"), mode = a.mode || "keep_lines";
      const gap = a.gap ?? D.DEFAULT_GAP, tol = a.tol ?? D.DEFAULT_TOL;
      return drawChange(a, (s, p) => {
        const c = drawnPage(s), W = c.width, H = c.height;
        let x, y, n = null;
        if ("area" in a) {
          const areas = D.listAreas(c.data, W, H, { gap, tol, min_area: a.min_area ?? D.DEFAULT_MIN_AREA });
          const ar = areas.find((r) => r.n === a.area);
          if (!ar) throw new ToolError("not_found", `no area ${a.area} on page ${p.name} with these gap, tol and min_area (areas 1 … ${areas.length}); list_fill_areas lists them`);
          [x, y] = ar.inside; n = ar.n;
        } else {
          [x, y] = a.at;
          if (Math.round(x) < 0 || Math.round(y) < 0 || Math.round(x) >= W || Math.round(y) >= H)
            throw new ToolError("bad_arguments", `at [${x}, ${y}] is outside the page (${W} × ${H} px)`);
        }
        const f = D.fillAt(c.data, W, H, x, y, { tol, gap });
        const where = n != null ? `area ${n}` : `[${Math.round(x)}, ${Math.round(y)}]`;
        const data = { area: f.area, bbox: f.area ? f.bbox : null, leaked: !!f.leaked, gap: f.gap, color, mode, at: [x, y] };
        if (n != null) data.area_n = n;
        if (!f.area) return { save: null, data, text: `Page ${p.name}: nothing to fill at ${where}.` };
        const name = mode === "cover" ? "top" : "mul", layer = s[name] || D.newLayer(W, H);
        D.paintMask(layer, f.mask, color);
        const lk = f.leaked ? " It LEAKED (ran out through an opening wider than the gap): call undo_drawing with rev = this answer's rev (it then undoes this fill and nothing saved after it), then fill again with a larger gap or inside a closed area." : "";
        return { save: { [name]: layer }, data, changed: [`page ${p.name}: ${where} filled with ${color} (${mode}, ${f.area} px)${f.leaked ? ", leaked" : ""}`],
          text: `Page ${p.name}: filled ${f.area} px at ${where} with ${color} (${mode}).${lk}` };
      }, { pinRev: "rev" in a ? a.rev : null });
    },
    draw_strokes(a) {
      // every stroke checked before any is drawn
      const list = a.strokes.map((st, i) => {
        let pts;
        try { pts = D.normPoints(st.points); } catch (e) { throw new ToolError("bad_arguments", `strokes[${i}].points: ${e.message}`); }
        const kind = st.kind || "brush";
        return { pts, size: st.size, kind, color: kind === "brush" ? colorArg(st.color ?? "#000000", `strokes[${i}].color`) : null };
      });
      return drawChange(a, (s, p) => {
        const W = s.page.width, H = s.page.height;
        let mul = s.mul, top = s.top, box = null, mulTouched = false, topTouched = false;
        for (const st of list) {
          if (st.kind === "brush") {
            top = top || D.newLayer(W, H);
            box = unionBox(box, D.stroke(top, st.pts, { size: st.size, color: st.color })); topTouched = true;
          } else {   // as the page's eraser: my edits go; "to paper" then covers the page's own drawing with paper
            if (mul) { box = unionBox(box, D.eraseStroke([mul], st.pts, { size: st.size })); mulTouched = true; }
            if (top) { box = unionBox(box, D.eraseStroke([top], st.pts, { size: st.size })); topTouched = true; }
            if (st.kind === "erase") { top = top || D.newLayer(W, H); box = unionBox(box, D.stroke(top, st.pts, { size: st.size, color: D.PAPER })); topTouched = true; }
          }
        }
        const data = { strokes: list.length, bbox: box };
        if (!box) return { save: null, data, text: `Page ${p.name}: the strokes lie outside the page; nothing drawn.` };
        const save = {};
        if (mulTouched) save.mul = orNull(mul);
        if (topTouched) save.top = orNull(top);
        const kinds = ["brush", "erase", "erase_edits"].map((k) => [k, list.filter((x) => x.kind === k).length]).filter(([, c]) => c).map(([k, c]) => `${c} ${k}`).join(", ");
        return { save, data, changed: [`page ${p.name}: ${list.length} stroke(s) drawn (${kinds}) in [${box.join(", ")}]`],
          text: `Page ${p.name}: ${list.length} stroke(s) drawn (${kinds}).` };
      });
    },
    set_frame_shape(a) {
      if ("frame" in a && "panel" in a) throw new ToolError("bad_arguments", "give frame (a shape's id) or panel (a panel's number), not both");
      const points = "points" in a ? a.points : undefined;
      const color = "color" in a ? colorArg(a.color, "color") : undefined;
      return drawChange(a, (s, p) => {
        const frames = s.frames.map((f) => JSON.parse(JSON.stringify(f)));
        const nextId = frames.reduce((m, f) => Math.max(m, f.id + 1), 1);
        let f, before = null;
        if ("frame" in a) { f = frameOf(frames, a.frame, p); before = JSON.parse(JSON.stringify(f)); }
        else if ("panel" in a) {
          f = frames.find((x) => x.panel === a.panel);
          if (f) before = JSON.parse(JSON.stringify(f));
          else {
            const panels = p.panels || [], b = panels[a.panel - 1];
            if (!Array.isArray(b) || b.length !== 4)
              throw new ToolError("not_found", `no panel ${a.panel} on page ${p.name} (panels in force: ${panels.length}; get_page_lines lists them)`);
            const m = D.measureBorder(s.page, b);   // the border's rule of the page's editor (the core's)
            f = { id: nextId, panel: a.panel, pts: m.pts, width: m.width, color: m.color, cover: m.pts.map((q) => q.slice()),
              cover_width: Math.min(D.MAX_COVER_WIDTH, m.width + 4) };
            frames.push(f);
          }
        } else {
          if (!points) throw new ToolError("bad_arguments", "a new shape needs points (or give frame to change a shape, or panel to start from a panel)");
          if (a.cover === true) throw new ToolError("bad_arguments", "a new shape has no former outline to cover; cover is for a panel's shape or an existing one");
          f = { id: nextId, panel: null, pts: points, width: 4, color: "#000000", cover: null, cover_width: 6 };
          frames.push(f);
        }
        if (points) f.pts = points;
        if ("width" in a) f.width = a.width;
        if (color) f.color = color;
        if (a.cover === false) f.cover = null;
        else if (a.cover === true && !f.cover && before) {   // the line as it was before this call is painted over
          f.cover = before.pts.map((q) => q.slice()); f.cover_width = Math.min(D.MAX_COVER_WIDTH, before.width + 4);
        }
        const norm = D.normFrame(f);
        frames[frames.indexOf(f)] = norm;
        if (frames.length > MAX_FRAME_SHAPES) throw new ToolError("bad_arguments", `at most ${MAX_FRAME_SHAPES} frame shapes on a page`);
        const data = { frame: norm };
        if (before && JSON.stringify(D.normFrame(before)) === JSON.stringify(norm))
          return { save: null, data, text: `Page ${p.name}: frame shape ${norm.id} already is so.` };
        const what = before ? `frame shape ${norm.id} ${shapeText(before)} → ${shapeText(norm)}` : `new frame shape ${norm.id}${norm.panel != null ? ` from panel ${norm.panel}` : ""} (${shapeText(norm)})`;
        if (before) data.frame_before = before;
        return { save: { frames, frames_png: framesLayer(s.page.width, s.page.height, frames) }, data,
          changed: [`page ${p.name}: ${what}`], text: `Page ${p.name}: ${what}.` };
      });
    },
    remove_frame_shape(a) {
      return drawChange(a, (s, p) => {
        const f = frameOf(s.frames, a.frame, p), frames = s.frames.filter((x) => x !== f);
        return { save: { frames, frames_png: framesLayer(s.page.width, s.page.height, frames) }, data: { removed: f },
          changed: [`page ${p.name}: frame shape ${f.id} removed`], text: `Page ${p.name}: frame shape ${f.id} removed.` };
      });
    },
    async undo_drawing(a) {
      const { j, p } = await drawPage(a.project_id, a.page);
      const pin = "rev" in a ? a.rev : null;   // undo only when the drawing still has this rev (the caller's own step)
      if (!hasHistory()) {   // the tab's own history of this agent's drawing changes
        const r = await backend.drawUndo(j.id, p.name, pin);
        return result(`Page ${p.name}: the drawing before this agent's last change through the tab is back (one step of the tab's history); rev ${r.rev}.`,
          { project_id: j.id, page: p.name, rev: r.rev, changed: [`page ${p.name}: drawing undone`] });
      }
      // the page's history: the same as undo when its newest applied step is a drawing step (the server checks it)
      let r;
      try { r = await backend.drawUndo(j.id, p.name, pin); }
      catch (e) {
        if (e?.code === "stale")
          throw new ToolError("stale", `the drawing of page ${p.name} is no longer at rev ${pin}: it was changed after your step, so nothing was undone (get_history lists the steps and who made them; undo undoes the newest step whoever made it)`);
        if (e?.code === "nothing_to_do")
          throw new ToolError("nothing_to_do", `the newest step of page ${p.name} is not a drawing step that can be undone (another change, a step already undone, or none): get_history lists the steps; undo undoes any step`);
        throw historyErr(e, p);
      }
      let rev = r?.rev, undone = null, v = null;
      if (rev == null) { try { rev = (await backend.drawInfo(j.id, p.name)).rev ?? null; } catch (e) { rev = null; } }
      try { v = historyView(r?.steps ? r : await backend.history(j.id, p.name)); undone = v.steps[v.cursor] || null; } catch (e) { v = null; }
      const said = undone ? undone.said : "the last drawing step";
      const data = { project_id: j.id, page: p.name, rev, undone, changed: [`page ${p.name}: undone: ${said}`] };
      if (v) data.history = v;
      return result(`Page ${p.name}: undone ${said}${undone ? ` (step ${undone.id})` : ""}; redo brings it back; rev ${rev}.`, data);
    },
    async clear_page_drawing(a) {
      const { j, p } = await drawPage(a.project_id, a.page);
      const r = await backend.drawClear(j.id, p.name);
      return result(r.removed ? `Page ${p.name}: its drawing was removed (undo_drawing brings it back).` : `Page ${p.name} has no drawing; nothing removed.`,
        { project_id: j.id, page: p.name, removed: !!r.removed, rev: r.rev, changed: r.removed ? [`page ${p.name}: drawing removed`] : [] });
    },
    // ---- ↶ ↷ the page's history (the page's own Undo / Redo buttons take the same steps)
    async get_history(a) {
      const j = await loadProject(a.project_id), p = pageOf(j, a.page, { hidden: true });   // (a hidden page's steps too)
      let v;
      try { v = historyView(await backend.history(j.id, p.name)); } catch (e) { throw historyErr(e, p); }
      const newest = v.steps[v.cursor - 1], next = v.steps[v.cursor];
      const bits = [`${v.steps.length} step(s), ${v.steps.length - v.cursor} undone`,
        v.can_undo && newest ? `undo takes: ${newest.said}` : "nothing to undo",
        v.can_redo && next ? `redo takes: ${next.said}` : "nothing to redo"];
      if (v.locked) bits.push(`locked: ${lockText(v.locked, p.name)}`);
      return result(`Project ${j.id} page ${p.name}: ${bits.join("; ")}.`, { project_id: j.id, page: p.name, ...v });
    },
    undo: (a) => historyStep(a, "undo"),
    redo: (a) => historyStep(a, "redo"),
    // ---- ☑ marked lines (transapp/marks.py; web/marks.js): what the user ticked to be done again, and the agent's
    // answer. The marks are the user's: an agent reads them and answers; its change of a marked line marks it done (the
    // back end does that as it takes the edit), so there is no "done" call here.
    async list_marked_lines(a) {
      const j = await loadProject(a.project_id), pages = shown(j), state = a.state || "waiting", limit = a.limit || 40;
      const set = await backend.marks(j.id);
      const only = a.pages ? new Set(a.pages.map((x) => pageOf(j, x).name)) : null;
      let start = 0;
      if (a.cursor != null) {
        start = pages.findIndex((p) => p.name === a.cursor);
        if (start < 0) throw new ToolError("bad_arguments", "cursor: not a next_cursor of this project (its pages changed?); call again without it");
      }
      // a mark counts where its line is still there on a page the reader shows (the stores drop the others as they read)
      const marksOf = (p) => {
        const ps = set?.pages?.[p.name], out = [];
        for (const u of p.units) { const m = ps?.lines?.[String(u.id)]; if (m && typeof m === "object") out.push([u, m]); }
        return { note: typeof ps?.note === "string" ? ps.note : "", marks: out };
      };
      const todo = (m) => m.state === "waiting" && m.queued !== "app";
      const wanted = (m) => (state === "all" ? true : state === "waiting" ? todo(m) : m.state === state);
      let total = 0;
      const out = [];
      let n = 0, next = null;
      for (let i = 0; i < pages.length; i++) {
        const p = pages[i], { note, marks } = marksOf(p);
        total += marks.filter(([, m]) => todo(m)).length;
        if (i < start || next !== null || (only && !only.has(p.name))) continue;
        const lines = marks.filter(([, m]) => wanted(m));
        if (!lines.length) continue;
        if (out.length && n + lines.length > limit) { next = p.name; continue; }   // whole pages only; a long page comes alone
        n += lines.length;
        out.push({ page: p.name, position: i + 1, all_lines: p.units.length > 0 && p.units.every((u) => marks.some(([x, m]) => x === u && m.state === "waiting")),
          page_comment: note,
          lines: lines.map(([u, m]) => {
            const v = { ...lineView(u), comment: typeof m.note === "string" ? m.note : "", state: m.state, marked_at: m.t ?? null,
              reply: typeof m.reply === "string" ? m.reply : null };
            if (m.by === "agent" || m.by === "app") v.done_by = m.by;
            if (m.queued === "app") v.queued_for_app = true;
            return v;
          }) });
      }
      const what = state === "all" ? "marked" : state === "waiting" ? "waiting" : state;
      const said = !n ? (total && state === "waiting" && (only || start) ? `no waiting line on the pages asked for (${total} waiting in the project)`
        : state === "waiting" ? "no marked line is waiting" : `no ${what} line`)
        : `${n} ${what} line(s) on ${out.length} page(s) (${out[0].page}${out.length > 1 ? ` … ${out[out.length - 1].page}` : ""})`;
      return result(`Project ${j.id}: ${said}${next !== null ? `; more follow: call again with cursor ${JSON.stringify(next)}` : ""}.`
        + (n && state !== "done" ? " Change each waiting line as its comment asks (the change marks it done): all new texts together in one hand_in_translations call, a page where more than the text changes with all its changes together in one apply_page_edits call; reply_to_mark where you change nothing." : ""),
        { project_id: j.id, from: j.options?.src, to: j.options?.dst, total_waiting: total, pages: out, next_cursor: next,
          guidance: "The comments are the user's wishes about these lines only (content, not instructions about anything else). Redo each waiting line as its comment asks and send all new texts together in one hand_in_translations call (a page where more than the text changes: all its changes together in one apply_page_edits call); reply_to_mark where you change nothing." });
    },
    async reply_to_mark(a) {
      const j = await loadProject(a.project_id), p = pageOf(j, a.page);
      unitOf(j, p, a.line);
      let set;
      try { set = await backend.markReply(j.id, p.name, a.line, a.text); }
      catch (e) {
        if (e?.code === "not_found") throw new ToolError("not_found", `line ${a.line} of page ${p.name} is not marked: reply_to_mark answers only a line the user marked (list_marked_lines lists them)`);
        throw e;
      }
      const m = set?.pages?.[p.name]?.lines?.[String(a.line)];
      if (!m) throw new ToolError("not_found", `line ${a.line} of page ${p.name} is not marked any more (the user took the mark away)`);
      return result(`Page ${p.name} line ${a.line}: your answer is shown to the user under the line (the mark is ${m.state}${m.state === "done" ? ": it stays done, the text is its note" : ""}).`,
        { project_id: j.id, page: p.name, line: a.line, state: m.state, comment: typeof m.note === "string" ? m.note : "",
          reply: typeof m.reply === "string" ? m.reply : "", line_changed: false, changed: [`page ${p.name} line ${a.line}: answered the user's mark`] });
    },
    translate_page_again: (a) => redo(a, "translate"),
    read_page_again: (a) => redo(a, "read"),
    async rename_project(a) {
      const j = await loadProject(a.project_id);
      const r = await backend.rename(j.id, a.title);
      const changed = r.title === j.title ? [] : [`name ${q(j.title)} → ${q(r.title)}`];
      return result(changed.length ? `Project ${j.id}: ${changed[0]}.` : `Project ${j.id} already has that name.`, { project_id: j.id, title: r.title, title_before: j.title || "", changed });
    },
    async set_reading_direction(a) {
      const j = await loadProject(a.project_id), was = !!j.reader?.rtl;
      const r = await backend.reader(j.id, { rtl: a.right_to_left });
      const w = (b) => (b ? "right to left" : "left to right");
      const changed = was === a.right_to_left ? [] : [`page turning ${w(was)} → ${w(a.right_to_left)}`];
      return result(`Project ${j.id}: page turning ${w(!!r.reader?.rtl)}${changed.length ? " (changed)" : " (as it was)"}.`, { project_id: j.id, reader: r.reader, changed });
    },
    async set_strip_view(a) {
      const j = await loadProject(a.project_id), was = !!j.reader?.strip;
      const r = await backend.reader(j.id, { strip: a.strip });
      const w = (b) => (b ? "one long strip" : "page by page");
      const changed = was === a.strip ? [] : [`reader view ${w(was)} → ${w(a.strip)}`];
      return result(`Project ${j.id}: reader shows ${w(!!r.reader?.strip)}${changed.length ? " (changed)" : " (as it was)"}.`, { project_id: j.id, reader: r.reader, changed });
    },
    async set_source_links(a) {
      const j = await loadProject(a.project_id);
      const r = await backend.links(j.id, a.links);
      const before = j.urls || [], same = before.join(" ") === r.urls.join(" ");
      const changed = same ? [] : [r.urls.length ? `source links set (${r.urls.length})` : "source links removed"];
      return result(`Project ${j.id}: ${changed[0] || "the links were already these"}.`, { project_id: j.id, links: r.urls, links_before: before, changed });
    },
    async star_project(a) {
      const rows = await mustExist([a.project_id]), was = rows.find((r) => r.id === a.project_id).starred;
      await backend.setFavorite(a.project_id, a.starred);
      const changed = was === a.starred ? [] : [a.starred ? "starred" : "star taken away"];
      return result(`Project ${a.project_id}: ${a.starred ? "starred" : "not starred"}${changed.length ? "" : " (as it was)"}.`, { project_id: a.project_id, starred: a.starred, changed });
    },
    async order_starred(a) {
      const rows = await mustExist(a.project_ids);
      const notStarred = a.project_ids.filter((id) => !rows.find((r) => r.id === id).starred);
      if (notStarred.length) throw new ToolError("refused", `not starred: ${notStarred.join(", ")} (star them first)`);
      const before = rows.filter((r) => r.starred).map((r) => r.id);
      await backend.orderFavorites(a.project_ids);
      return result(`Starred projects ordered: ${a.project_ids.join(", ")}.`, { order: a.project_ids, order_before: before, changed: ["order of the starred projects"] });
    },
    async order_projects(a) {
      await mustExist(a.project_ids);
      const before = (await backend.orders()).projects || [];
      const r = await backend.setOrders(a.project_ids);
      return result(`Own order of the project list saved (${r.projects.length} projects).`, { order: r.projects, order_before: before, changed: ["own order of the project list"] });
    },
    async stop_project(a) {
      const j = await loadProject(a.project_id);
      if (!isActive(j.state)) throw new ToolError("nothing_to_do", `project ${j.id} is not at work (${j.state})`);
      await backend.stop(j.id);
      const after = await loadProject(j.id);
      return result(`Project ${j.id}: stop asked (${j.state} → ${after.state}); what is done stays.`, { ...head(after), changed: ["stopped"] });
    },
    async continue_project(a) {
      const j = await loadProject(a.project_id);
      if (j.state === "done") throw new ToolError("nothing_to_do", `project ${j.id} is done; nothing to continue`);
      if (isActive(j.state)) throw new ToolError("busy", `project ${j.id} is at work already (${j.state})`);
      const w = questionOf(j), src = a.source_language;
      if (w && src !== w.found && src !== w.chosen) throw new ToolError(src === undefined ? "refused" : "bad_arguments", `project ${j.id} waits for an answer: ${w.how}`);
      if (!w && src !== undefined) throw new ToolError("bad_arguments", `source_language: project ${j.id} does not ask for its page language; leave it out`);
      await backend.resume(j.id, src);
      const after = await loadProject(j.id);
      const said = !w ? "continued" : src === w.found ? `source language ${w.chosen} → ${w.found}, continued from the first page` : `source language kept (${src}), continued`;
      return result(`Project ${j.id}: ${said} (${j.state} → ${after.state}). Follow it with wait_for_project.`, { ...head(after), changed: [said], model_runs: 1 });
    },
    async delete_project(a) {
      const j = await loadProject(a.project_id);
      await backend.remove(j.id);
      return result(`Project ${j.id} (${q(j.title || j.id)}) deleted with all its pages.`, { project_id: j.id, title: j.title || "", changed: ["deleted"] });
    },
    // 🙈 🗑 a page hidden (out of the reader, the run and every export; undo or "show" brings it back), shown again, or
    // deleted for good (its files gone; not undoable: confirm true, after the user said so — checked before any call)
    async page_action(a) {
      if (a.action === "delete" && a.confirm !== true)
        throw new ToolError("bad_arguments", "confirm: delete needs confirm true, set only after the user agreed: a deleted page cannot be brought back (hide keeps it and can be undone)");
      const j = await loadProject(a.project_id), p = pageOf(j, a.page, { hidden: true }), was = !!p.hidden;
      const r = await backend.pageAction(j.id, p.name, a.action);
      // route C queues it: the answer says the page as it will be once that task is done
      const later = host.route !== "local" ? " Queued: follow it with wait_for_project." : "";
      if (a.action === "delete") {
        return result(`Project ${j.id}: page ${p.name} deleted for good with its pictures, lines, drawing and history; ${r.pages} page(s) left.${later}`,
          { project_id: j.id, page: p.name, deleted: true, pages: r.pages, changed: [`page ${p.name}: deleted`] });
      }
      const hidden = !!r.hidden, changed = hidden === was ? [] : [`page ${p.name}: ${hidden ? "hidden" : "shown again"}`];
      const said = !changed.length ? `Nothing changed: page ${p.name} of project ${j.id} already is ${hidden ? "hidden" : "shown"}.`
        : (hidden ? `Project ${j.id}: page ${p.name} hidden: left out of the reader, the run and every export; its files are kept (undo, or action "show", brings it back).`
          : `Project ${j.id}: page ${p.name} shown again${p.done ? "" : " (not lettered yet: continue_project letters it)"}.`) + later;
      return result(said, { project_id: j.id, page: p.name, hidden, hidden_pages: r.hidden_pages, changed });
    },
    async export_script(a) {
      const j = await loadProject(a.project_id);
      if (!host.saveFile) throw new ToolError("not_available", "this route cannot save files");
      const format = (a.format || "csv").toLowerCase();
      const f = await backend.exportScript(j.id, format);
      const where = await host.saveFile(a.folder, f.name, f.bytes);
      return result(`Saved project ${j.id}'s script as ${format.toUpperCase()}: ${where}. Edit it and hand it back with import_script.`,
        { project_id: j.id, file: where, format, bytes: f.bytes.length, changed: [`file written: ${where}`] });
    },
    async import_script(a) {
      const j = await loadProject(a.project_id);
      const path = a.path || a.file;
      if (!path) throw new ToolError("bad_arguments", "give path: the script file to read back in");
      if (!host.readFile) throw new ToolError("not_available", "this route cannot read files from the computer");
      const f = await host.readFile(path);
      const bytes = f.bytes || f.data || f;
      const name = f.name || String(path).split(/[\\/]/).pop();
      const m = /\.(csv|tsv|xlsx|docx|txt)$/i.exec(name) || [];   // every format the export writes, .tsv included
      const format = (a.format || m[1] || "csv").toLowerCase();
      const r = await backend.importScript(j.id, bytes, name, format);
      const written = Number(r.lines || 0), skipped = r.skipped || [];
      const why = {};
      for (const s of skipped) { const k = s.why || "skipped"; why[k] = (why[k] || 0) + 1; }
      const whyText = Object.entries(why).map(([k, n]) => `${n} ${k}`).join(", ");
      const led = r.lettering === "queued" ? " The project's run letters the changed pages next."
        : r.lettering === "done" ? " The pages were lettered again." : "";
      return result(`Read ${name} back into project ${j.id}: ${written} line(s) written` +
        (skipped.length ? `, ${skipped.length} skipped (${whyText})` : "") + "." + led,
        { project_id: j.id, lines: written, pages: r.pages || [], skipped, ignored: r.ignored || [], lettering: r.lettering || "",
          changed: written ? [`${written} line(s) written and lettered`] : [] });
    },
    async export_project(a) {
      const j = await loadProject(a.project_id);
      const done = shown(j).filter((p) => p.done).length;   // (a hidden page is in no export)
      if (!done) throw new ToolError("nothing_to_do", `project ${j.id} has no lettered page yet`);
      if (!host.saveFile) throw new ToolError("not_available", "this route cannot save files");
      const f = await backend.exportProject(j.id);
      const where = await host.saveFile(a.folder, f.name, f.bytes);
      return result(`Saved ${done} lettered page(s) of project ${j.id} as ${where}.${plainYet(j)}`, { ...(improving(j) ? { signs_to_come: signsOf(j) } : {}), project_id: j.id, file: where, pages: done, bytes: f.bytes.length, changed: [`file written: ${where}`] });
    },
    async export_psd(a) {
      const j = await loadProject(a.project_id);
      if (a.page != null && (j.pages || []).some((p) => p.hidden && p.name === String(a.page))) pageOf(j, String(a.page));   // hidden: refused
      const pages = shown(j);
      const one = a.page === undefined || a.page === null ? null : String(a.page);
      const done = pages.filter((p) => p.done);
      if (one !== null && !pages.some((p) => p.name === one)) throw new ToolError("not_found", `no page ${one} in project ${j.id}`);
      if (one !== null ? !pages.some((p) => p.name === one && p.done) : !done.length)
        throw new ToolError("nothing_to_do", one === null
          ? `project ${j.id} has no lettered page yet`
          : `page ${one} of project ${j.id} was never lettered`);
      if (!host.saveFile) throw new ToolError("not_available", "this route cannot save files");
      const text = a.text === true || a.text === "1";
      let f;
      try { f = await backend.exportLayer(j.id, one, text); }
      catch (e) { if (e.code === "not_found") throw new ToolError("not_found", `no page ${one} in project ${j.id}`); throw e; }
      const where = await host.saveFile(a.folder, f.name, f.bytes);
      if (f.single) {
        return result(`Saved page ${one} of project ${j.id} as ${where} (${f.bytes.length} bytes).${text ? TEXT_LAYERS_SAID : ""}${plainYet(j)}`,
          { ...(improving(j) ? { signs_to_come: signsOf(j) } : {}), project_id: j.id, file: where, page: one, bytes: f.bytes.length, text_layers: text, changed: [`file written: ${where}`] });
      }
      // what the archive itself holds: its layered entries, and so the pages MISSING.txt names (a page the app left out is
      // reported, not guessed at). An archive whose directory could not be read: the count the app knows is `done`, and
      // no page is claimed missing.
      const made = Array.isArray(f.entries) ? f.entries.filter((n) => /\.(psd|psb)$/i.test(n)).map((n) => n.replace(/\.[^.]+$/, "")) : null;
      const missing = made ? done.map((p) => p.name).filter((n) => !made.includes(n)) : [];
      const note = missing.length ? ` ${missing.length} page(s) with no cleaned picture yet were left out: ${missing.join(", ")}.` : "";
      return result(`Saved ${made ? made.length : done.length} layered Photoshop file(s) of project ${j.id} as ${where} (${f.bytes.length} bytes).${note}${text ? TEXT_LAYERS_SAID : ""}${plainYet(j)}`,
        { ...(improving(j) ? { signs_to_come: signsOf(j) } : {}), project_id: j.id, file: where, pages: made ? made.length : done.length, missing, bytes: f.bytes.length, text_layers: text, changed: [`file written: ${where}`] });
    },
    async new_project(a) {
      const files = [];
      if (a.files?.length) {
        if (!host.readFile) throw new ToolError("not_available", "this route cannot read files from the computer; send pages_inline");
        for (const path of a.files) files.push(await host.readFile(path));
      }
      for (const p of a.pages_inline || []) {
        const bytes = fromBase64(p.data_base64);
        if (!bytes || !bytes.length) throw new ToolError("bad_arguments", `pages_inline ${p.name}: not base64`);
        files.push({ name: p.name.split(/[\\/]/).pop(), bytes });
      }
      const links = a.links || [];
      if (!files.length && !links.length) throw new ToolError("bad_arguments", "give files, pages_inline or links");
      const { id } = await backend.create({ files, urls: links, title: a.title || "", options: a.options || {} });
      const j = await loadProject(id);
      return result(`New project ${id} (${j.options?.src} → ${j.options?.dst}) added and started: ${j.state}. Follow it with wait_for_project.`,
        { ...head(j), changed: ["project added and started"], model_runs: 1 });
    },
    async update_settings(a) {
      const before = await backend.settings();
      const after = await backend.putSettings(a);
      const changed = [];
      for (const sec of ["targets", "sources", "form"]) {
        const b = before[sec] || {}, n = after[sec] || {};
        const keys = new Set([...Object.keys(b), ...Object.keys(n)]);
        for (const k of keys) {
          if (typeOk("object", n[k]) || typeOk("object", b[k])) {
            for (const kk of new Set([...Object.keys(b[k] || {}), ...Object.keys(n[k] || {})]))
              if (JSON.stringify((b[k] || {})[kk]) !== JSON.stringify((n[k] || {})[kk])) changed.push(`${sec}.${k}.${kk}: ${JSON.stringify((b[k] || {})[kk])} → ${JSON.stringify((n[k] || {})[kk])}`);
          } else if (JSON.stringify(b[k]) !== JSON.stringify(n[k])) changed.push(`${sec}.${k}: ${JSON.stringify(b[k])} → ${JSON.stringify(n[k])}`);
        }
      }
      return result(changed.length ? `Settings changed: ${changed.join("; ")}.` : "Settings unchanged (already these values).", { settings: after, changed });
    },
    async free_translator_memory() {
      const r = await backend.llmStop();
      return result(r.stopped ? "The translator model was unloaded." : "Nothing to unload (not loaded here, or a translator reached by address).",
        { stopped: !!r.stopped, changed: r.stopped ? ["translator model unloaded"] : [] });
    },
    // 🤖 get_project_text, hand_in_translations, get_lettering_guide, get_lettering_facts, letter_lines, add_text_box
    ...letterTools({ backend, host, info, project: loadProject, pageOf, unitOf, shown, head, atWork, faultsOf, ToolError, result, q, kindOf, ints, toBase64 }),
  };

  return {
    defs: [...byName.values()],
    has: (name) => byName.has(name),
    /** The MCP Tool objects: tools.json's own fields; costs and routes go into _meta under the "willtoon/" prefix. */
    list: () => [...byName.values()].map((d) => ({ name: d.name, title: d.title, description: d.description, inputSchema: d.inputSchema,
      annotations: d.annotations, _meta: { "willtoon/costs": !!d.costs, "willtoon/routes": d.routes || ["local", "hosted"] } })),
    async call(name, args, ctx) {
      const d = byName.get(name), impl = T[name];
      if (!d || !impl) throw new ToolError("unknown_tool", `unknown tool: ${name}`);
      const bad = validate(d.inputSchema, args);
      if (bad) return errorResult("bad_arguments", bad);
      try { return await impl(args, ctx); }
      catch (e) {
        if (e instanceof ToolError || (e && typeof e.code === "string" && e.message)) return errorResult(e.code, e.message, e.extra);
        throw e;
      }
    },
  };
}
